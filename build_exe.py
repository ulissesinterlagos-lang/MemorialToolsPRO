"""Script utilitario para automatizar a compilacao do executavel via PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def build() -> None:
    spec_file = Path("topocad.spec")
    if not spec_file.exists():
        print("Erro: Arquivo topocad.spec nao encontrado na raiz do projeto.")
        sys.exit(1)

    print("Iniciando compilacao do executavel VitaCAD com PyInstaller...")
    cmd = [sys.executable, "-m", "PyInstaller", "--clean", str(spec_file)]
    
    result = subprocess.run(cmd)
    if result.returncode == 0:
        print("\n[SUCESSO] Compilacao concluida com exito! Executavel gerado na pasta dist/.")
    else:
        print("\n[ERRO] Falha durante a compilacao do PyInstaller.", file=sys.stderr)
        sys.exit(result.returncode)


if __name__ == "__main__":
    build()
