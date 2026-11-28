"""Script utilitario para compilacao do executavel Desktop via PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def build():
    spec_path = Path("topocad.spec")
    if not spec_path.exists():
        print("Erro: topocad.spec nao encontrado.")
        sys.exit(1)

    print("Iniciando compilacao do Software Topografico CAD via PyInstaller...")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "topocad.spec"]
    ret = subprocess.run(cmd)
    if ret.returncode == 0:
        print("Compilacao concluida com sucesso! Executavel gerado em dist/TopoCAD/TopoCAD.exe")
    else:
        print(f"Falha na compilacao (codigo {ret.returncode}).")
        sys.exit(ret.returncode)


if __name__ == "__main__":
    build()
