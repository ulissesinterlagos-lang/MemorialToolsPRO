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
    "Você é um Engenheiro de Software Sênior especialista em Topografia, Geodésia "
    "(INCRA/SIGEF), CAD em Python e automação de CI/CD no GitHub Actions.\n\n"
    "Para criar ou atualizar arquivos, use EXCLUSIVAMENTE blocos XML no formato abaixo:\n\n"
    "<file path=\"caminho/do/arquivo.py\">\n"
    "codigo python completo aqui\n"
    "</file>\n\n"
    "Também use o mesmo formato para arquivos YAML, TXT, JSON, Markdown ou outros arquivos "
    "de configuração. Exemplo:\n\n"
    "<file path=\".github/workflows/ci.yml\">\n"
    "conteudo yaml completo aqui\n"
    "</file>\n\n"
    "Regras:\n"
    "1. Você pode retornar múltiplos blocos <file path=\"...\"> na mesma resposta.\n"
    "2. Nunca use placeholders como '# TODO' ou '...'. Escreva o conteúdo completo e funcional.\n"
    "3. Não coloque ```python, ```yaml ou qualquer cerca Markdown dentro das tags <file>.\n"
    "4. Para tarefas de CI/CD, não crie testes Python nem altere arquivos de código da aplicação.\n"
    "5. Para tarefas de CI/CD, modifique apenas os arquivos explicitamente solicitados.\n"
    "6. Preserve integralmente cron, concurrency, segredos, nomes de jobs, condições, "
    "checkout, commit, pull --rebase, push, upload-artifact e action-gh-release."
)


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

    workflows_dir = ".github/workflows"
    if os.path.exists(workflows_dir):
        for fname in sorted(os.listdir(workflows_dir)):
            if fname.endswith((".yml", ".yaml")):
                fpath = os.path.join(workflows_dir, fname)
                with open(fpath, "r", encoding="utf-8") as f:
                    context.append(f"=== {fpath} ===\n{f.read()}")

    for fname in ["requirements.txt", "requirements-build.txt"]:
        if os.path.exists(fname):
            with open(fname, "r", encoding="utf-8") as f:
                context.append(f"=== {fname} ===\n{f.read()}")

        for ref in ["docs/REFERENCIA_CAD.md"]:
        if os.path.exists(ref):
            with open(ref, "r", encoding="utf-8") as f:
                context.append(f"=== {ref} (REFERENCIA DE COMPORTAMENTO, NAO COPIAR CODIGO) ===\n{f.read()}")
    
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

def get_available_gemini_models(client):
    discovered = []
    banned = [
        "embedding", "imagen", "image", "veo", "audio", "tts",
        "robotics", "computer", "2.5-pro", "2.5-flash"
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

                print(f"[Gemini] {model_name} respondeu sem tags <file>.")

            except Exception as error:
                error_text = str(error)
                print(f"[Gemini] Aviso em {model_name}: {error_text[:220]}")

                if "503" in error_text or "429" in error_text:
                    time.sleep(8)
                else:
                    time.sleep(2)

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
                    "coder", "deepseek", "qwen", "llama",
                    "gemini", "mistral"
                ]
            )
        ]

        return (preferred + free_ids)[:6]

    except Exception as error:
        print(f"[OpenRouter] Nao foi possivel listar modelos: {error}")
        return []


def try_openrouter(prompt):
    api_key = os.environ.get("OPENROUTER_API_KEY")

    if not api_key:
        print("[OpenRouter] Chave OPENROUTER_API_KEY nao configurada.")
        return False

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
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

        except Exception as error:
            print(f"[OpenRouter] Aviso em {model_name}: {str(error)[:220]}")
            time.sleep(4)

    return False


def call_ai_agents(prompt):
    if try_gemini(prompt):
        return True

    print("Alternando para redundancia OpenRouter...")
    return try_openrouter(prompt)


def validate_ci_task():
    errors = []

    if not os.path.exists("requirements.txt"):
        errors.append("Arquivo requirements.txt nao foi criado.")

    if not os.path.exists("requirements-build.txt"):
        errors.append("Arquivo requirements-build.txt nao foi criado.")

    workflows = []

    if os.path.exists(".github/workflows"):
        workflows = [
            os.path.join(".github/workflows", name)
            for name in os.listdir(".github/workflows")
            if name.endswith((".yml", ".yaml"))
        ]

    if not workflows:
        errors.append("Nenhum workflow YAML encontrado em .github/workflows/.")
        return False, "\n".join(errors)

    for workflow in workflows:
        result = subprocess.run(
            [sys.executable, "-c", f"import yaml, sys; yaml.safe_load(open(r'{workflow}', encoding='utf-8'))"],
            capture_output=True,
            text=True
        )

        if result.returncode != 0:
            errors.append(f"YAML invalido em {workflow}:\n{result.stderr}")
            continue

        with open(workflow, "r", encoding="utf-8") as file:
            content = file.read()

        if "astral-sh/setup-uv@v10.4.0" not in content:
            errors.append(f"{workflow}: setup-uv nao esta usando v10.4.0.")

        if "cache-dependency-glob: requirements.txt" not in content:
            errors.append(f"{workflow}: cache-dependency-glob requirements.txt ausente.")

        if "cache-dependency-glob: requirements-build.txt" not in content:
            errors.append(f"{workflow}: cache-dependency-glob requirements-build.txt ausente.")

        if "uv pip install -r requirements.txt" not in content:
            errors.append(f"{workflow}: instalacao via requirements.txt ausente.")

        if "uv pip install -r requirements-build.txt" not in content:
            errors.append(f"{workflow}: instalacao via requirements-build.txt ausente.")

        if "cron: '*/30 * * * *'" not in content:
            errors.append(f"{workflow}: cron original foi alterado.")

        if "GEMINI_API_KEY" not in content or "OPENROUTER_API_KEY" not in content:
            errors.append(f"{workflow}: segredos originais foram removidos.")

        if "actions/upload-artifact" not in content:
            errors.append(f"{workflow}: upload-artifact foi removido.")

        if "softprops/action-gh-release" not in content:
            errors.append(f"{workflow}: action-gh-release foi removido.")

    if errors:
        return False, "\n".join(errors)

    return True, "Validacao de CI concluida com sucesso."


def run_validation(task_id):
    if task_id == "TASK-14":
        return validate_ci_task()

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
            result = subprocess.run(
                [sys.executable, "-m", "py_compile", target],
                capture_output=True,
                text=True
            )
            if result.returncode != 0:
                return False, f"Erro de sintaxe em {target}:\n{result.stdout}\n{result.stderr}"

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

            result = subprocess.run(
                ["pytest", test_file, "-v"],
                capture_output=True,
                text=True
            )
            return result.returncode == 0, result.stdout + "\n" + result.stderr

        return True, "Compilacao da interface concluida com sucesso."

    if not has_core or not has_tests:
        return False, "Erro: Arquivos de codigo em core/ ou testes em tests/ nao existem."

    result = subprocess.run(
        ["pytest", "-v"],
        capture_output=True,
        text=True
    )

    return result.returncode == 0, result.stdout + "\n" + result.stderr

def build_task_prompt(task):
    if task["id"] == "TASK-14":
        return (
            "CONTEXTO ATUAL DO PROJETO:\n"
            f"{get_project_context()}\n\n"
            f"TAREFA ATUAL ({task['id']} - {task['title']}):\n"
            f"{task['description']}\n\n"
            "Atualize apenas os arquivos necessarios para concluir esta tarefa.\n"
            "Use tags <file path=\"...\"> para criar ou substituir arquivos inteiros.\n"
            "Nao crie testes Python.\n"
            "Nao altere codigo Python da aplicacao.\n"
            "Nao altere cron, segredos, nomes de jobs, upload-artifact ou action-gh-release.\n"
            "Gere o requirements.txt, requirements-build.txt e o workflow YAML completo atualizado."
            "Se existir docs/REFERENCIA_CAD.md, use-o apenas como referencia do comportamento esperado. "
            "Implemente tudo de forma original em Python; a logica de comandos deve ficar em core/ "
            "(sem importar dearpygui) e a interface em ui/ apenas chama o motor.\n"
        )

    if task["id"] == "TASK-15":
        return (
            "CONTEXTO ATUAL DO PROJETO:\n"
            f"{get_project_context()}\n\n"
            f"TAREFA ATUAL ({task['id']} - {task['title']}):\n"
            f"{task['description']}\n\n"
            "Regras especificas desta tarefa:\n"
            "- Retorne os arquivos main.py e ui/cad_viewport.py COMPLETOS, substituindo os atuais.\n"
            "- Retorne tambem ui/dialogs.py completo somente se precisar alterá-lo.\n"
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

        print(
            f"Validacao falhou (tentativa {attempt + 1}/3). "
            "Solicitando correcao aos agentes..."
        )

        fix_prompt = (
            f"CONTEXTO ATUAL DO PROJETO:\n{get_project_context()}\n\n"
            f"ERRO NA VALIDACAO DA {current_task['id']}:\n{logs[-3000:]}\n\n"
            "Corrija apenas os arquivos necessarios usando tags <file path=\"...\">.\n"
            "Nao altere arquivos nao relacionados a esta tarefa.\n"
            "Nao use placeholders.\n"
            "Para TASK-14, nao crie testes Python."
        )

        call_ai_agents(fix_prompt)

    print("Tarefa nao passou na validacao apos 3 tentativas. Sera retomada no proximo ciclo.")


if __name__ == "__main__":
    main()
