import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from google import genai
from google.genai import types
from openai import OpenAI

TASKS_FILE = "TASKS.json"

SYSTEM_INSTRUCTION = (
    "Você é um Engenheiro de Software Sênior especialista em Topografia, Geodésia (INCRA/SIGEF) e CAD em Python.\n"
    "Para criar ou atualizar arquivos, use EXCLUSIVAMENTE blocos XML no formato abaixo:\n\n"
    "<file path=\"caminho/do/arquivo.py\">\n"
    "codigo python completo aqui\n"
    "</file>\n\n"
    "Regras:\n"
    "1. Você pode retornar múltiplos blocos <file path=\"...\"> na mesma resposta (código + testes).\n"
    "2. Nunca use placeholders como '# TODO' ou '...'. Escreva o código completo e funcional.\n"
    "3. Não coloque ```python dentro das tags <file>, coloque apenas o código puro."
)

def load_tasks():
    with open(TASKS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_tasks(tasks):
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2, ensure_ascii=False)

def get_project_context():
    context = []
    if os.path.exists("SPEC.md"):
        with open("SPEC.md", "r", encoding="utf-8") as f:
            context.append(f"=== SPEC.md ===\n{f.read()}")
    for folder in ["core", "ui", "tests"]:
        if os.path.exists(folder):
            for fname in sorted(os.listdir(folder)):
                fpath = os.path.join(folder, fname)
                if os.path.isfile(fpath) and fname.endswith(".py"):
                    with open(fpath, "r", encoding="utf-8") as f:
                        context.append(f"=== {folder}/{fname} ===\n{f.read()}")
    if os.path.exists("main.py"):
        with open("main.py", "r", encoding="utf-8") as f:
            context.append(f"=== main.py ===\n{f.read()}")
    return "\n\n".join(context)

def parse_and_save_files(raw_text):
    # Extrai todos os blocos <file path="...">...</file> sem problemas com aspas ou quebras de linha
    pattern = re.compile(r'<file\s+path=["\']([^"\']+)["\']\s*>(.*?)</file>', re.DOTALL)
    matches = pattern.findall(raw_text)
    if not matches:
        return False

    for rel_path, content in matches:
        clean_path = rel_path.replace("\\", "/").lstrip("/")
        # Remove eventuais cercas markdown ```python caso o modelo insira
        clean_code = re.sub(r"^```[a-zA-Z]*\s*\n|\n```\s*$", "", content.strip())
        dir_name = os.path.dirname(clean_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
            init_file = os.path.join(dir_name, "__init__.py")
            if dir_name in ["core", "ui"] and not os.path.exists(init_file):
                open(init_file, "a").close()
        with open(clean_path, "w", encoding="utf-8") as f:
            f.write(clean_code + "\n")
        print(f"[ARQUIVO CRIADO/ATUALIZADO]: {clean_path}")
    return True

def get_available_gemini_models(client):
    discovered = []
    banned = ["embedding", "imagen", "image", "veo", "audio", "tts", "robotics", "computer", "2.5-pro", "2.5-flash"]
    try:
        for m in client.models.list():
            name = m.name.replace("models/", "")
            if "gemini" in name and not any(x in name for x in banned):
                discovered.append(name)
    except Exception as e:
        print(f"Aviso ao listar modelos Gemini: {e}")

    def priority(name):
        score = 0
        if "3.8" in name:
            score -= 30
        elif "3.7" in name:
            score -= 25
        elif "3.6" in name:
            score -= 20
        elif "3." in name:
            score -= 15
        if "pro" in name:
            score -= 10
        if "flash" in name and "lite" not in name:
            score -= 5
        return score

    models = sorted(list(set(discovered)), key=priority)
    return models if models else ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash"]

def try_gemini(prompt):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return False

    client = genai.Client(api_key=api_key)
    models = get_available_gemini_models(client)
    print(f"[Gemini] Modelos de texto/codigo filtrados: {models[:6]}")

    for model_name in models[:6]:
        for retry in range(2):
            try:
                print(f"[Gemini] Chamando {model_name} (tentativa {retry + 1})...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        temperature=0.2,
                    ),
                )
                if response.text and parse_and_save_files(response.text):
                    return True
                else:
                    print(f"[Gemini] {model_name} respondeu sem tags <file>.")
            except Exception as e:
                err_str = str(e)
                print(f"[Gemini] Aviso em {model_name}: {err_str[:220]}")
                if "503" in err_str or "429" in err_str:
                    time.sleep(8)
                else:
                    time.sleep(2)
    return False

def get_free_openrouter_models():
    try:
        req = urllib.request.urlopen("https://openrouter.ai", timeout=10)
        payload = json.loads(req.read().decode("utf-8"))
        free_ids = [m["id"] for m in payload.get("data", []) if m.get("id", "").endswith(":free")]
        preferred = [m for m in free_ids if any(k in m.lower() for k in ["coder", "deepseek", "qwen", "llama", "gemini", "mistral"])]
        return (preferred + free_ids)[:6]
    except Exception as e:
        print(f"[OpenRouter] Nao foi possivel listar modelos: {e}")
        return []

def try_openrouter(prompt):
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("[OpenRouter] Chave OPENROUTER_API_KEY nao configurada.")
        return False

    client = OpenAI(
        base_url="https://openrouter.ai",
        api_key=api_key,
    )

    free_models = get_free_openrouter_models()
    print(f"[OpenRouter] Modelos gratuitos ativos: {free_models}")

    for model_name in free_models:
        try:
            print(f"[OpenRouter] Chamando fallback {model_name}...")
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_INSTRUCTION},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.2,
            )
            content = response.choices[0].message.content
            if content and parse_and_save_files(content):
                return True
        except Exception as e:
            print(f"[OpenRouter] Aviso em {model_name}: {str(e)[:220]}")
            time.sleep(4)
    return False

def call_ai_agents(prompt):
    if try_gemini(prompt):
        return True
    print("Alternando para redundancia OpenRouter...")
    return try_openrouter(prompt)

def run_validation(task_id):
    has_core = os.path.exists("core") and any(f.endswith(".py") and f != "__init__.py" for f in os.listdir("core"))
    has_ui = os.path.exists("main.py") and os.path.exists("ui")
    has_tests = os.path.exists("tests") and any(f.startswith("test_") for f in os.listdir("tests"))

    if task_id in ["TASK-11", "TASK-12"]:
        if not has_ui:
            return False, "Erro: main.py ou pasta ui/ nao foram criados."
        res = subprocess.run([sys.executable, "-m", "py_compile", "main.py"], capture_output=True, text=True)
        return res.returncode == 0, res.stdout + "\n" + res.stderr

    if not has_core or not has_tests:
        return False, "Erro: Arquivos de codigo em core/ ou testes em tests/ nao existem."

    res = subprocess.run(["pytest", "-v"], capture_output=True, text=True)
    return res.returncode == 0, res.stdout + "\n" + res.stderr

def main():
    tasks = load_tasks()
    current_task = next((t for t in tasks if t["status"] == "pending"), None)

    if not current_task:
        print("Todas as tarefas do TASKS.json foram concluidas!")
        return

    print(f"=== INICIANDO {current_task['id']}: {current_task['title']} ===")
    context = get_project_context()

    prompt = (
        f"CONTEXTO ATUAL DO PROJETO:\n{context}\n\n"
        f"TAREFA ATUAL ({current_task['id']} - {current_task['title']}):\n"
        f"{current_task['description']}\n\n"
        f"Gere todos os arquivos necessarios usando tags <file path=\"...\"> para implementar esta tarefa e seus respectivos testes unitarios em tests/."
    )

    if not call_ai_agents(prompt):
        print("Falha ao obter resposta valida tanto no Gemini quanto no OpenRouter.")
        sys.exit(1)

    for attempt in range(3):
        passed, logs = run_validation(current_task["id"])
        print(logs[-2500:])
        if passed:
            print(f"=== SUCESSO CONFIRMADO NA {current_task['id']} ===")
            current_task["status"] = "done"
            save_tasks(tasks)
            sys.exit(0)

        print(f"Testes falharam (tentativa {attempt + 1}/3). Solicitando correcao aos agentes...")
        fix_prompt = (
            f"CONTEXTO ATUAL DO PROJETO:\n{get_project_context()}\n\n"
            f"ERRO NA VALIDACAO DA {current_task['id']}:\n{logs[-3000:]}\n\n"
            f"Corrija os arquivos necessarios usando tags <file path=\"...\"> para que todos os testes passem."
        )
        call_ai_agents(fix_prompt)

    print("Tarefa nao passou nos testes apos 3 tentativas. Sera retomada no proximo ciclo.")

if __name__ == "__main__":
    main()
