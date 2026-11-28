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

def run_tests():
    if not os.path.exists("tests") or not os.listdir("tests"):
        return True, "Sem testes ainda."
    res = subprocess.run(["pytest", "-v"], capture_output=True, text=True)
    return res.returncode == 0, res.stdout + "\n" + res.stderr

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
        f"Crie os diretórios necessários (core/, ui/, tests/), escreva código limpo, completo e sem placeholders, "
        f"e garanta que todos os testes unitários passem no pytest."
    )

    # Executa o Aider em modo autônomo usando o Gemini 2.5 Pro
    cmd = [
        "aider",
        "--model", "gemini/gemini-2.5-pro",
        "--yes-always",
        "--no-auto-commits",
        "--message", prompt,
        "SPEC.md"
    ]

    subprocess.run(cmd, check=False)

    # Loop de validação automática (até 3 tentativas de autocorreção)
    for attempt in range(3):
        passed, logs = run_tests()
        if passed:
            print(f"Sucesso na {current_task['id']}!")
            current_task["status"] = "done"
            save_tasks(tasks)
            sys.exit(0)
        
        print(f"Testes falharam (tentativa {attempt + 1}/3). Enviando erro para correção...")
        fix_prompt = (
            f"Os testes do pytest falharam ao validar a {current_task['id']}. "
            f"Analise o log de erro abaixo e corrija o código ou os testes até que tudo passe:\n\n{logs[-3000:]}"
        )
        subprocess.run([
            "aider",
            "--model", "gemini/gemini-2.5-pro",
            "--yes-always",
            "--no-auto-commits",
            "--message", fix_prompt
        ], check=False)

    print("Não foi possível concluir a tarefa neste ciclo. Será tentado novamente no próximo ciclo.")

if __name__ == "__main__":
    main()
