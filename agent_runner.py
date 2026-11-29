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
        return result.returncode == 0, result.stdout + "\n"