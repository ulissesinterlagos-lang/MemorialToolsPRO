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

try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

TASKS_FILE = "TASKS.json"
JOB_BUDGET_SECONDS = 20 * 60
START_TIME = time.time()
GEMINI_TIMEOUT_MS = 180_000
OPENROUTER_TIMEOUT_S = 180.0
MAX_GEMINI_MODELS = 3
MAX_OPENROUTER_MODELS = 8
TEST_TIMEOUT_S = 300

SYSTEM_INSTRUCTION = (
    "Você é um Engenheiro de Software Sênior especialista em Topografia, Geodésia "
    "(INCRA/SIGEF) e CAD em Python.\n\n"
    "Para criar ou atualizar arquivos, use EXCLUSIVAMENTE blocos XML no formato abaixo:\n\n"
    "<file path=\"caminho/do/arquivo.py\">\n"
    "codigo python completo aqui\n"
    "</file>\n\n"
    "Regras:\n"
    "1. Você pode retornar múltiplos blocos <file path=\"...\"> na mesma resposta (código + testes).\n"
    "2. Nunca use placeholders como '# TODO' ou '...'. Escreva o código completo e funcional.\n"
    "3. Não coloque ```python nem qualquer cerca Markdown dentro das tags <file>, apenas o conteúdo puro.\n"
    "4. Nunca crie nem altere arquivos dentro de .github/ (workflows são mantidos manualmente).\n"
    "5. Ao alterar um arquivo existente, retorne o arquivo COMPLETO, preservando tudo que já funciona.\n"
    "6. Testes nunca devem abrir janelas, usar GUI real nem aguardar entrada do usuário; "
    "devem terminar em poucos segundos.\n"
    "7. NUNCA remova classes, funções, imports ou atributos que outros módulos ou testes usam. "
    "Se uma refatoração for necessária, atualize todos os arquivos dependentes na mesma resposta.\n"
    "8. Antes de alterar core/cad_model.py, verifique se ArcEntity, LineEntity, PointEntity e "
    "outras entidades existentes continuam importáveis por core/__init__.py e pelos testes."
)


def time_left():
    return JOB_BUDGET_SECONDS - (time.time() - START_TIME)


def has_time(minimum=90):
    return time_left() > minimum


def load_tasks():
    with open(TASKS_FILE, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as error:
            print(
                f"ERRO: TASKS.json invalido na linha {error.lineno}, "
                f"coluna {error.colno}: {error.msg}"
            )
            sys.exit(1)


def save_tasks(tasks):
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2, ensure_ascii=False)


def to_text(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_command(command, timeout=TEST_TIMEOUT_S):
    timeout = int(min(timeout, max(60, time_left())))
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return result.returncode == 0, result.stdout + "\n" + result.stderr
    except subprocess.TimeoutExpired as error:
        partial = to_text(error.stdout) + "\n" + to_text(error.stderr)
        return False, (
            f"TIMEOUT: o comando {' '.join(command)} excedeu {timeout}s. "
            "Provavel teste travado (janela GUI, loop infinito ou espera de entrada). "
            "Corrija os testes para nao abrir janelas e terminar rapido.\n"
            f"{partial[-1500:]}"
        )


def get_project_context():
    context = []

    if os.path.exists("SPEC.md"):
        with open("SPEC.md", "r", encoding="utf-8") as f:
            context.append(f"=== SPEC.md ===\n{f.read()}")

    ref_path = "docs/REFERENCIA_CAD.md"
    if os.path.exists(ref_path):
        with open(ref_path, "r", encoding="utf-8") as f:
            context.append(
                f"=== {ref_path} (REFERENCIA DE COMPORTAMENTO, NAO COPIAR CODIGO) ===\n"
                f"{f.read()}"
            )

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
    pattern = re.compile(
        r'<file\s+path=["\']([^"\']+)["\']\s*>(.*?)</file>',
        re.DOTALL
    )
    matches = pattern.findall(raw_text)

    if not matches:
        return False

    saved_any = False

    for rel_path, content in matches:
        clean_path = rel_path.replace("\\", "/").lstrip("/")

        if clean_path.startswith(".github/") or ".." in clean_path.split("/"):
            print(f"[BLOQUEADO] Caminho protegido ignorado: {clean_path}")
            continue

        clean_code = re.sub(
            r"^```[a-zA-Z0-9_-]*\s*\n|\n```\s*$",
            "",
            content.strip()
        )

        dir_name = os.path.dirname(clean_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)

            init_file = os.path.join(dir_name, "__init__.py")
            if dir_name in ["core", "ui"] and not os.path.exists(init_file):
                open(init_file, "a").close()

        with open(clean_path, "w", encoding="utf-8") as f:
            f.write(clean_code + "\n")

        print(f"[ARQUIVO CRIADO/ATUALIZADO]: {clean_path}")
        saved_any = True

    return saved_any


def snapshot_files(paths):
    backup = {}
    for path in paths:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                backup[path] = f.read()
    return backup


def restore_files(backup):
    for path, content in backup.items():
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    print(f"[ROLLBACK] {len(backup)} arquivo(s) restaurado(s) ao estado anterior.")


def get_available_gemini_models(client):
    discovered = []
    banned = [
        "embedding", "imagen", "image", "veo", "audio", "tts",
        "robotics", "computer", "2.5-pro", "2.5-flash", "lite"
    ]

    try:
        for model in client.models.list():
            name = model.name.replace("models/", "")
            if "gemini" in name and not any(term in name for term in banned):
                discovered.append(name)
    except Exception as error:
        print(f"Aviso ao listar modelos Gemini: {error}")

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
    return models if models else [
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash"
    ]


def try_gemini(prompt):
    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        return False

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS)
    )
    models = get_available_gemini_models(client)[:MAX_GEMINI_MODELS]

    print(f"[Gemini] Modelos de texto/codigo filtrados: {models}")

    quota_exhausted = False

    for model_name in models:
        for retry in range(2):
            if not has_time():
                print("[Gemini] Orcamento de tempo esgotado; abortando chamadas.")
                return False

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

                print(f"[Gemini] {model_name} respondeu sem tags <file>.")

            except Exception as error:
                error_text = str(error)
                print(f"[Gemini] Aviso em {model_name}: {error_text[:220]}")

                if "429" in error_text:
                    quota_exhausted = True
                    time.sleep(5)
                elif "503" in error_text or "504" in error_text:
                    time.sleep(8)
                else:
                    time.sleep(2)

        if quota_exhausted:
            print("[Gemini] Cota esgotada; interrompendo Gemini e partindo para fallback.")
            break

    return False


def get_free_openrouter_models():
    try:
        request = urllib.request.urlopen(
            "https://openrouter.ai/api/v1/models",
            timeout=10
        )
        payload = json.loads(request.read().decode("utf-8"))

        free_ids = [
            model["id"]
            for model in payload.get("data", [])
            if model.get("id", "").endswith(":free")
        ]

        preferred = [
            model_id
            for model_id in free_ids
            if any(
                keyword in model_id.lower()
                for keyword in [
                    "coder", "code", "deepseek", "qwen", "llama",
                    "mistral", "devstral", "kimi", "glm"
                ]
            )
        ]

        others = [m for m in free_ids if m not in preferred]

        return (preferred + others)[:MAX_OPENROUTER_MODELS]

    except Exception as error:
        print(f"[OpenRouter] Nao foi possivel listar modelos: {error}")
        return []


def extract_content(response):
    try:
        choices = response.choices
        if not choices:
            return None

        first = choices[0]

        if hasattr(first, "message") and first.message is not None:
            content = first.message.content
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                texts = []
                for part in content:
                    if isinstance(part, dict) and "text" in part:
                        texts.append(part.get("text", ""))
                if texts:
                    return "\n".join(texts)
                return None

        if isinstance(first, list):
            texts = []
            for part in first:
                if isinstance(part, dict) and "text" in part:
                    texts.append(part.get("text", ""))
            if texts:
                return "\n".join(texts)
            return None

        if hasattr(first, "text") and first.text:
            return first.text

        return None
    except Exception as error:
        print(f"[OpenRouter] Erro ao extrair conteudo: {str(error)[:200]}")
        return None


def try_openrouter(prompt):
    api_key = os.environ.get("OPENROUTER_API_KEY")

    if not api_key:
        print("[OpenRouter] Chave OPENROUTER_API_KEY nao configurada.")
        return False

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        timeout=OPENROUTER_TIMEOUT_S,
        max_retries=0,
    )

    free_models = get_free_openrouter_models()
    print(f"[OpenRouter] Modelos gratuitos ativos: {free_models}")

    for model_name in free_models:
        if not has_time():
            print("[OpenRouter] Orcamento de tempo esgotado; abortando chamadas.")
            return False

        try:
            print(f"[OpenRouter] Chamando fallback {model_name}...")

            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_INSTRUCTION},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.2,
                max_tokens=8000,
            )

            content = extract_content(response)

            if content and parse_and_save_files(content):
                return True

            print(f"[OpenRouter] {model_name} respondeu sem tags <file> ou conteudo vazio.")

        except Exception as error:
            error_text = str(error)
            print(f"[OpenRouter] Aviso em {model_name}: {error_text[:220]}")

            if "429" in error_text:
                time.sleep(5)
            else:
                time.sleep(3)

    return False


def call_ai_agents(prompt):
    if try_gemini(prompt):
        return True

    if not has_time():
        return False

    print("Alternando para redundancia OpenRouter...")
    return try_openrouter(prompt)


def run_validation(task_id):
    has_core = (
        os.path.exists("core")
        and any(
            file.endswith(".py") and file != "__init__.py"
            for file in os.listdir("core")
        )
    )

    has_ui = os.path.exists("main.py") and os.path.exists("ui")
    has_tests = (
        os.path.exists("tests")
        and any(file.startswith("test_") for file in os.listdir("tests"))
    )

    ui_tests = {
        "TASK-15": "tests/test_startup_state.py",
        "TASK-18": "tests/test_ui_bindings.py",
    }

    if task_id in ["TASK-11", "TASK-12", "TASK-15", "TASK-18"]:
        if not has_ui:
            return False, "Erro: main.py ou pasta ui/ nao foram criados."

        targets = ["main.py"] + [
            os.path.join("ui", name)
            for name in sorted(os.listdir("ui"))
            if name.endswith(".py")
        ]

        for target in targets:
            ok, output = run_command(
                [sys.executable, "-m", "py_compile", target],
                timeout=60
            )
            if not ok:
                return False, f"Erro de sintaxe em {target}:\n{output}"

        if task_id == "TASK-15":
            for target in targets:
                with open(target, "r", encoding="utf-8") as f:
                    if "M-01" in f.read():
                        return False, (
                            f"Erro: {target} ainda contem vertices de exemplo (M-01). "
                            "Remova a poligonal de demonstracao da inicializacao."
                        )

        if task_id in ui_tests:
            test_file = ui_tests[task_id]
            if not os.path.exists(test_file):
                return False, f"Erro: {test_file} nao foi criado."

            return run_command(["pytest", test_file, "-v", "-x"])

        return True, "Compilacao da interface concluida com sucesso."

    if not has_core or not has_tests:
        return False, "Erro: Arquivos de codigo em core/ ou testes em tests/ nao existem."

    return run_command(["pytest", "-v", "-x"])


REFERENCE_RULE = (
    "Se existir docs/REFERENCIA_CAD.md, use-o apenas como referencia do comportamento esperado. "
    "Implemente tudo de forma original em Python; a logica de comandos deve ficar em core/ "
    "(sem importar dearpygui) e a interface em ui/ apenas chama o motor.\n"
)


def build_task_prompt(task):
    if task["id"] == "TASK-15":
        return (
            "CONTEXTO ATUAL DO PROJETO:\n"
            f"{get_project_context()}\n\n"
            f"TAREFA ATUAL ({task['id']} - {task['title']}):\n"
            f"{task['description']}\n\n"
            "Regras especificas desta tarefa:\n"
            "- Retorne os arquivos main.py e ui/cad_viewport.py COMPLETOS, substituindo os atuais.\n"
            "- Retorne tambem ui/dialogs.py completo somente se precisar altera-lo.\n"
            "- Nao altere nenhum arquivo em core/.\n"
            "- Nao mantenha nenhuma poligonal ou vertice de exemplo (M-01 a M-05) no codigo.\n"
            "- Preserve todas as funcionalidades, menus, snap, camadas e ferramentas existentes.\n"
            "- Crie apenas tests/test_startup_state.py, sem abrir janela DearPyGui nos testes.\n"
            "- Nao use placeholders nem trechos omitidos."
        )

    return (
        f"CONTEXTO ATUAL DO PROJETO:\n{get_project_context()}\n\n"
        f"TAREFA ATUAL ({task['id']} - {task['title']}):\n"
        f"{task['description']}\n\n"
        f"{REFERENCE_RULE}"
        "Gere todos os arquivos necessarios usando tags <file path=\"...\"> "
        "para implementar esta tarefa e seus respectivos testes unitarios em tests/."
    )


def main():
    tasks = load_tasks()
    current_task = next(
        (task for task in tasks if task["status"] == "pending"),
        None
    )

    if not current_task:
        print("Todas as tarefas do TASKS.json foram concluidas!")
        return

    print(f"=== INICIANDO {current_task['id']}: {current_task['title']} ===")

    watched = [
        "core/cad_model.py", "core/cad_engine.py", "core/cad_io.py",
        "core/cad_commands_topo.py", "core/importers_points.py",
        "ui/cad_viewport.py", "ui/dialogs.py", "main.py"
    ]
    backup = snapshot_files(watched)

    prompt = build_task_prompt(current_task)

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

        if attempt == 2 or not has_time(120):
            restore_files(backup)
            break

        print(
            f"Validacao falhou (tentativa {attempt + 1}/3). "
            f"Solicitando correcao aos agentes... (tempo restante: {int(time_left())}s)"
        )

        fix_prompt = (
            f"CONTEXTO ATUAL DO PROJETO:\n{get_project_context()}\n\n"
            f"ERRO NA VALIDACAO DA {current_task['id']}:\n{logs[-3000:]}\n\n"
            "Corrija apenas os arquivos necessarios usando tags <file path=\"...\">.\n"
            "Retorne cada arquivo alterado COMPLETO, sem placeholders.\n"
            "Nao altere arquivos nao relacionados a esta tarefa.\n"
            "NAO REMOVA classes, funcoes ou imports que outros modulos usam. "
            "Se precisar refatorar, mantenha compatibilidade com todos os testes existentes."
        )

        call_ai_agents(fix_prompt)

    print("Tarefa nao passou na validacao dentro do limite. Sera retomada no proximo ciclo.")


if __name__ == "__main__":
    main()