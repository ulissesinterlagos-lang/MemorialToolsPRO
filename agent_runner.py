import json
import os
import subprocess
import sys
from google import genai
from google.genai import types

TASKS_FILE = "TASKS.json"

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

def write_generated_files(files_dict):
    for rel_path, content in files_dict.items():
        clean_path = rel_path.replace("\\", "/").lstrip("/")
        dir_name = os.path.dirname(clean_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
            init_file = os.path.join(dir_name, "__init__.py")
            if dir_name in ["core", "ui"] and not os.path.exists(init_file):
                open(init_file, "a").close()
        with open(clean_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"[ARQUIVO CRIADO/ATUALIZADO]: {clean_path}")

def call_gemini_agent(prompt):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY nao encontrada nos Secrets do GitHub!")

    client = genai.Client(api_key=api_key)

    system_instruction = (
        "Você é um Engenheiro de Software Sênior especialista em Topografia, Geodésia (INCRA/SIGEF) e CAD em Python. "
        "Responda EXCLUSIVAMENTE com um objeto JSON válido no formato: "
        '{"files": {"caminho/do/arquivo.py": "codigo completo aqui", "tests/test_arquivo.py": "codigo dos testes aqui"}}. '
        "Nunca use placeholders como '# TODO' ou '...'. Escreva o código completo e funcional."
    )

    for model_name in ["gemini-3.1-pro-preview", "gemini-3.8-flash"]:

        try:
            print(f"Chamando modelo {model_name}...")
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            data = json.loads(response.text)
            if "files" in data and isinstance(data["files"], dict) and len(data["files"]) > 0:
                write_generated_files(data["files"])
                return True
        except Exception as e:
            print(f"Aviso ao usar {model_name}: {e}")
    return False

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
        f"Gere todos os arquivos necessarios para implementar esta tarefa e seus respectivos testes unitarios em tests/."
    )

    if not call_gemini_agent(prompt):
        print("Falha ao obter resposta valida da API do Gemini.")
        sys.exit(1)

    for attempt in range(3):
        passed, logs = run_validation(current_task["id"])
        print(logs[-2500:])
        if passed:
            print(f"=== SUCESSO CONFIRMADO NA {current_task['id']} ===")
            current_task["status"] = "done"
            save_tasks(tasks)
            sys.exit(0)

        print(f"Testes falharam (tentativa {attempt + 1}/3). Solicitando correcao ao Gemini...")
        fix_prompt = (
            f"CONTEXTO ATUAL DO PROJETO:\n{get_project_context()}\n\n"
            f"ERRO NA VALIDACAO DA {current_task['id']}:\n{logs[-3000:]}\n\n"
            f"Corrija os arquivos necessarios para que todos os testes passem."
        )
        call_gemini_agent(fix_prompt)

    print("Tarefa nao passou nos testes apos 3 tentativas. Sera retomada no proximo ciclo.")

if __name__ == "__main__":
    main()
