"""Script utilitário para automatizar a compilação do executável via PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def build() -> None:
    spec_file = Path("VitaCAD.spec")

    if not spec_file.exists():
        print(
            "Erro: Arquivo VitaCAD.spec não encontrado na raiz do projeto.",
            file=sys.stderr,
        )
        sys.exit(1)

    if shutil.which("pyinstaller") is None:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            print(
                "Erro: PyInstaller não está instalado neste ambiente Python.\n"
                "Instale com: python -m pip install pyinstaller",
                file=sys.stderr,
            )
            sys.exit(1)

    print("Iniciando compilação do executável VitaCAD com PyInstaller...")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(spec_file),
    ]

    result = subprocess.run(cmd)

    if result.returncode == 0:
        print(
            "\n[SUCESSO] Compilação concluída com êxito! "
            "Executável gerado na pasta dist/."
        )
    else:
        print(
            "\n[ERRO] Falha durante a compilação do PyInstaller.",
            file=sys.stderr,
        )
        sys.exit(result.returncode)


if __name__ == "__main__":
    build()
