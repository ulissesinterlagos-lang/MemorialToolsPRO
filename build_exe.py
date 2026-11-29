"""Script de automacao para empacotamento desktop do executavel TopoCad via PyInstaller."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def build():
    """Executa a compilacao completa do executavel para Windows."""
    print("=" * 70)
    print("INICIANDO EMPACOTAMENTO DO SOFTWARE TOPOGRAFICO CAD COM PYINSTALLER")
    print("=" * 70)

    project_root = Path(__file__).parent.resolve()
    spec_file = project_root / "topocad.spec"

    if not spec_file.exists():
        print(f"Erro: Arquivo spec nao encontrado em {spec_file}")
        sys.exit(1)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(spec_file),
    ]

    print(f"Comando de build: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(project_root))

    if result.returncode == 0:
        dist_dir = project_root / "dist" / "TopoCad"
        print("=" * 70)
        print("COMPILACAO CONCLUIDA COM SUCESSO!")
        print(f"Executavel gerado em: {dist_dir}")
        print("=" * 70)
    else:
        print("ERRO NA COMPILACAO DO EXECUTAVEL.")
        sys.exit(result.returncode)


if __name__ == "__main__":
    build()
