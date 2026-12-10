"""Exportación opcional del checkpoint fusionado a GGUF con el conversor de llama.cpp.

NO VERIFICADO en la máquina donde se escribió el motor (sin GPU ni red para clonar llama.cpp).
Se usa la etiqueta de llama.cpp que cita la ficha del modelo (b11459). Si el conversor cambia
de nombre o de argumentos, el error se muestra tal cual para poder ajustarlo.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_LLAMA_CPP = "https://github.com/ggml-org/llama.cpp"
CONVERSOR = "convert_hf_to_gguf.py"


class ErrorGguf(RuntimeError):
    pass


def _ejecutar(argumentos: list[str], cwd: Path | None = None) -> None:
    proceso = subprocess.run(argumentos, cwd=str(cwd) if cwd else None, text=True, capture_output=True)
    if proceso.returncode != 0:
        raise ErrorGguf(f"falló `{' '.join(argumentos)}`:\n{proceso.stdout[-2000:]}\n{proceso.stderr[-4000:]}")


def preparar_llama_cpp(carpeta: Path, etiqueta: str) -> Path:
    if (carpeta / CONVERSOR).is_file():
        return carpeta
    if shutil.which("git") is None:
        raise ErrorGguf("hace falta `git` en el PATH para clonar llama.cpp")
    _ejecutar(["git", "clone", "--depth", "1", "--branch", etiqueta, REPO_LLAMA_CPP, str(carpeta)])
    return carpeta


def instalar_dependencias(carpeta_llama: Path) -> None:
    """Instala el paquete `gguf` del propio clon (y lo que pida el conversor) en el intérprete actual."""
    requisitos = carpeta_llama / "requirements" / "requirements-convert_hf_to_gguf.txt"
    argumentos = [sys.executable, "-m", "pip", "install", "--quiet", str(carpeta_llama / "gguf-py")]
    if requisitos.is_file():
        argumentos += ["-r", str(requisitos)]
    _ejecutar(argumentos)


def exportar(fusionado: Path, destino: Path, carpeta_llama: Path, etiqueta: str, tipo: str) -> Path:
    preparar_llama_cpp(carpeta_llama, etiqueta)
    instalar_dependencias(carpeta_llama)
    destino.parent.mkdir(parents=True, exist_ok=True)
    _ejecutar(
        [sys.executable, str(carpeta_llama / CONVERSOR), str(fusionado), "--outfile", str(destino), "--outtype", tipo]
    )
    if not destino.is_file():
        raise ErrorGguf(f"el conversor terminó sin crear {destino}")
    return destino
