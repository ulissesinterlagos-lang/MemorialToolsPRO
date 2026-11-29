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
    """Extrai texto da resposta de forma defensiva, lidando com formatos variados."""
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
                texts = [
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict) and "text" in part
                ]
                return "\n".join(texts) if texts else