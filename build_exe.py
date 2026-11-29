"""Script de empacotamento e verificacao do executavel TopoCAD via PyInstaller."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def run_build() -> int:
    """Executa o empacotamento via PyInstaller utilizando topocad.spec."""
    print("=== Iniciando empacotamento do Software Topográfico CAD ===")
    root_dir = Path(__file__).parent.resolve()
    spec_file = root_dir / "topocad.spec"

    if not spec_file.exists():
        print(f"Erro: Arquivo spec não encontrado em {spec_file}")
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(spec_file),
    ]

    print(f"Executando comando: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(root_dir))

    if result.returncode == 0:
        dist_dir = root_dir / "dist"
        exe_file = dist_dir / ("TopoCAD.exe" if sys.platform == "win32" else "TopoCAD")
        print("=" * 60)
        print("Empacotamento concluído com sucesso!")
        if exe_file.exists():
            print(f"Executável gerado em: {exe_file} (Tamanho: {exe_file.stat().st_size / (1024*1024):.2f} MB)")
        else:
            print(f"Diretório de saída: {dist_dir}")
        print("=" * 60)
    else:
        print("Erro durante a compilação com PyInstaller.")

    return result.returncode


if __name__ == "__main__":
    sys.exit(run_build())
