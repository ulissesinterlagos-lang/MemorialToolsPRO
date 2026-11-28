import json
import os
import subprocess
import sys

TASKS_FILE = "TASKS.json"

def load_tasks():
    with open(TASKS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_tasks(tasks):
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2, ensure_ascii=False)

def check_files_exist(task_id):
    # Garante que o agente realmente criou código e testes antes de validar
    has_code = os.path.exists("core") and len(os.listdir("core")) > 0
    if task_id in ["TASK-11", "TASK-12"]:
        has_code = os.path.exists("main.py") and os.path.exists("ui")
    has_tests = os.path.exists("tests") and any(f.startswith("test_") for f in os.listdir("tests"))
    return has_code and (has_tests or task_id in ["TASK-11", "TASK-12"])

def run_tests(task_id):
    if not check_files_exist(task_id):
        return False, "ERRO CRITICO: Os arquivos esperados em core/, ui/ ou tests/ NAO foram criados."
    
    if task_id in ["TASK-11", "TASK-12"]:
        # Valida sintaxe da interface sem abrir janela grafica no servidor
        res = subprocess.run([sys.executable, "-m", "py_compile", "main.py"], capture_output=True, text=True)
        return res.returncode == 0, res.stdout + "\n" + res.stderr

    res = subprocess.run(["pytest", "-v"], capture_output=True, text=True)
    return res.returncode == 0, res.stdout + "\n" + res.stderr

def run_aider(prompt):
    # Tenta primeiro com Gemini 2.5 Pro; se falhar ou der cota, usa Gemini 2.5 Flash
    for model in ["gemini/gemini-2.5-pro", "gemini/gemini-2.5-flash"]:
        print(f"Executando Aider com modelo: {model}")
        cmd = [
            "aider",
            "--model", model,
            "--yes-always",
            "--no-auto-commits",
            "--no-show-model-warnings",
            "--message", prompt,
            "SPEC.md"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        print(res.stdout[-2000:])
        if res.stderr:
            print("STDERR:", res.stderr[-1000:])
        if res.returncode == 0 and "RateLimitError" not in res.stderr and "NotFoundError" not in res.stderr:
            break

def main():
    tasks = load_tasks()
    current_task = next((t for t in tasks if t["status"] == "pending"), None)

    if not current_task:
        print("Todas as tarefas foram concluídas!")
        return

    print(f"Iniciando {current_task['id']}: {current_task['title']}")

    prompt = (
        f"Leia o arquivo SPEC.md para seguir a arquitetura do projeto. "
        f"Sua missão atual é implementar a tarefa {current_task['id']} ({current_task['title']}): "
        f"{current_task['description']}. "
        f"Voce DEVE criar os arquivos reais no disco (ex: core/... e tests/test_....py), "
        f"escrever código limpo, completo e sem placeholders, "
        f"e garantir que todos os testes unitários passem no pytest."
    )

    run_aider(prompt)

    # Loop de validação rigorosa (até 3 tentativas de autocorreção)
    for attempt in range(3):
        passed, logs = run_tests(current_task["id"])
        if passed:
            print(f"Sucesso real confirmado na {current_task['id']}!")
            current_task["status"] = "done"
            save_tasks(tasks)
            sys.exit(0)
        
        print(f"Validação falhou (tentativa {attempt + 1}/3). Enviando erro para correção...")
        fix_prompt = (
            f"A validação da {current_task['id']} falhou. "
            f"Analise o log abaixo, crie os arquivos que faltam ou corrija os bugs até que tudo passe:\n\n{logs[-3000:]}"
        )
        run_aider(fix_prompt)

    print("Não foi possível validar a tarefa neste ciclo. Mantendo como pending para o próximo ciclo.")

if __name__ == "__main__":
    main()
