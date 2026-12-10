#!/usr/bin/env python3
"""Un solo comando para todo el entrenamiento: `python iniciar.py`.

Solo usa la biblioteca estándar (vale cualquier Python 3.8 o posterior del sistema) y hace, de
forma idempotente:

1. Descarga `uv` (versión fijada, suma SHA-256 comprobada) a `.herramientas/uv/`.
2. Crea el entorno virtual `.venv/` con un Python 3.12 gestionado por uv (`.herramientas/python/`),
   sin tocar el Python del sistema.
3. Instala `requirements.txt` eligiendo la variante de PyTorch según la GPU (`--torch-backend auto`).
4. Lanza dentro del entorno `python -m motor todo`: autotest → descarga del modelo → validación de
   datos → entrenamiento → evaluación → fusión → (GGUF opcional).

Si uv no se puede descargar, recurre a `python -m venv` + `pip` con el Python que ejecuta este
archivo (necesita 3.11 o superior).

Argumentos extra se pasan al motor: `python iniciar.py entrenar`, `python iniciar.py charlar`,
`python iniciar.py --solo-entorno` (prepara el entorno y no ejecuta nada más).
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
HERRAMIENTAS = RAIZ / ".herramientas"
CARPETA_UV = HERRAMIENTAS / "uv"
CARPETA_PYTHON = HERRAMIENTAS / "python"
CACHE_UV = HERRAMIENTAS / "cache"
VENV = RAIZ / ".venv"
REQUISITOS = RAIZ / "requirements.txt"
MARCADOR_REQUISITOS = VENV / "requisitos_instalados.sha256"

VERSION_UV = "0.13.13"
URL_UV = f"https://github.com/astral-sh/uv/releases/download/{VERSION_UV}/"
VERSION_PYTHON = "3.12"
INDICE_TORCH_CUDA_PIP = "https://download.pytorch.org/whl/cu128"  # solo para el camino de emergencia sin uv
ES_WINDOWS = platform.system() == "Windows"


def decir(mensaje: str) -> None:
    print(f"[iniciar] {mensaje}", flush=True)


def fallar(mensaje: str) -> None:
    print(f"[iniciar] ERROR: {mensaje}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def ejecutar(argumentos: list[str], entorno: dict[str, str] | None = None, cwd: Path = RAIZ) -> None:
    decir("$ " + " ".join(str(a) for a in argumentos))
    env = dict(os.environ)
    if entorno:
        env.update(entorno)
    resultado = subprocess.run([str(a) for a in argumentos], cwd=str(cwd), env=env)
    if resultado.returncode != 0:
        raise subprocess.CalledProcessError(resultado.returncode, argumentos)


# --------------------------------------------------------------------------- uv


def nombre_del_paquete_uv() -> str:
    maquina = platform.machine().lower()
    arm = maquina in ("arm64", "aarch64")
    sistema = platform.system()
    if sistema == "Windows":
        return "uv-aarch64-pc-windows-msvc.zip" if arm else "uv-x86_64-pc-windows-msvc.zip"
    if sistema == "Darwin":
        return "uv-aarch64-apple-darwin.tar.gz" if arm else "uv-x86_64-apple-darwin.tar.gz"
    return "uv-aarch64-unknown-linux-gnu.tar.gz" if arm else "uv-x86_64-unknown-linux-gnu.tar.gz"


def ejecutable_uv() -> Path:
    return CARPETA_UV / ("uv.exe" if ES_WINDOWS else "uv")


def descargar(url: str, destino: Path) -> None:
    peticion = urllib.request.Request(url, headers={"User-Agent": "iniciar.py"})
    with urllib.request.urlopen(peticion, timeout=120) as respuesta, open(destino, "wb") as archivo:
        shutil.copyfileobj(respuesta, archivo)


def sha256_de(ruta: Path) -> str:
    resumen = hashlib.sha256()
    with open(ruta, "rb") as archivo:
        for bloque in iter(lambda: archivo.read(1024 * 1024), b""):
            resumen.update(bloque)
    return resumen.hexdigest()


def extraer_uv(paquete: Path, destino: Path) -> Path:
    with tempfile.TemporaryDirectory(dir=str(destino.parent)) as temporal:
        if paquete.suffix == ".zip":
            with zipfile.ZipFile(paquete) as archivo:
                archivo.extractall(temporal)
        else:
            with tarfile.open(paquete) as archivo:
                archivo.extractall(temporal)  # noqa: S202 - archivo de una release firmada con suma comprobada
        nombre = "uv.exe" if ES_WINDOWS else "uv"
        encontrados = list(Path(temporal).rglob(nombre))
        if not encontrados:
            fallar(f"el paquete {paquete.name} no contiene {nombre}")
        destino.mkdir(parents=True, exist_ok=True)
        shutil.copy2(encontrados[0], destino / nombre)
    ejecutable = destino / nombre
    if not ES_WINDOWS:
        ejecutable.chmod(0o755)
    return ejecutable


def asegurar_uv() -> Path | None:
    """Devuelve la ruta de uv (descargándolo si hace falta) o None si no se pudo obtener."""
    ejecutable = ejecutable_uv()
    if ejecutable.is_file():
        return ejecutable
    nombre = nombre_del_paquete_uv()
    decir(f"descargando uv {VERSION_UV} ({nombre})")
    try:
        with tempfile.TemporaryDirectory() as temporal:
            paquete = Path(temporal) / nombre
            suma = Path(temporal) / (nombre + ".sha256")
            descargar(URL_UV + nombre, paquete)
            descargar(URL_UV + nombre + ".sha256", suma)
            esperada = suma.read_text(encoding="utf-8").split()[0].lower()
            real = sha256_de(paquete)
            if real != esperada:
                fallar(f"la suma SHA-256 de {nombre} no coincide ({real} ≠ {esperada}); descarga corrupta o manipulada")
            return extraer_uv(paquete, CARPETA_UV)
    except (OSError, ValueError) as exc:
        decir(f"no se pudo obtener uv ({exc}); se usará venv + pip como alternativa")
        return None


# --------------------------------------------------------------------------- entorno


def python_del_venv() -> Path:
    return VENV / ("Scripts" if ES_WINDOWS else "bin") / ("python.exe" if ES_WINDOWS else "python")


def hay_gpu_nvidia() -> bool:
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is None:
        return False
    try:
        salida = subprocess.run(
            [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if salida.returncode != 0 or not salida.stdout.strip():
        return False
    decir("GPU detectada: " + salida.stdout.strip().splitlines()[0])
    return True


def entorno_uv() -> dict[str, str]:
    return {"UV_PYTHON_INSTALL_DIR": str(CARPETA_PYTHON), "UV_CACHE_DIR": str(CACHE_UV), "UV_NO_PROGRESS": "1"}


def crear_venv_con_uv(uv: Path) -> None:
    if python_del_venv().is_file():
        return
    decir(f"creando .venv con Python {VERSION_PYTHON} gestionado por uv")
    ejecutar([uv, "python", "install", VERSION_PYTHON], entorno_uv())
    ejecutar([uv, "venv", "--python", VERSION_PYTHON, str(VENV)], entorno_uv())


def crear_venv_sin_uv() -> None:
    if python_del_venv().is_file():
        return
    if sys.version_info < (3, 11):
        fallar(
            f"sin uv hace falta Python 3.11 o superior y este es {platform.python_version()}; "
            "instala Python 3.12 desde python.org o permite la descarga de uv"
        )
    decir(f"creando .venv con el Python actual ({platform.python_version()})")
    ejecutar([sys.executable, "-m", "venv", str(VENV)])
    ejecutar([python_del_venv(), "-m", "pip", "install", "--upgrade", "pip"])


def requisitos_al_dia() -> bool:
    return MARCADOR_REQUISITOS.is_file() and MARCADOR_REQUISITOS.read_text(encoding="utf-8").strip() == sha256_de(
        REQUISITOS
    )


def instalar_requisitos(uv: Path | None) -> None:
    if requisitos_al_dia():
        decir("dependencias ya instaladas (requirements.txt sin cambios)")
        return
    gpu = hay_gpu_nvidia()
    if uv is not None:
        ejecutar(
            [uv, "pip", "install", "--python", python_del_venv(), "--torch-backend", "auto", "-r", REQUISITOS],
            entorno_uv(),
        )
    else:
        argumentos = [python_del_venv(), "-m", "pip", "install", "-r", REQUISITOS]
        if gpu and platform.system() != "Darwin":
            argumentos += ["--extra-index-url", INDICE_TORCH_CUDA_PIP]
        ejecutar(argumentos)
    MARCADOR_REQUISITOS.write_text(sha256_de(REQUISITOS), encoding="utf-8")


def comprobar_entorno() -> None:
    codigo = (
        "import torch, transformers, peft, safetensors, huggingface_hub; "
        "print('torch', torch.__version__, '| CUDA', torch.cuda.is_available(), "
        "'| transformers', transformers.__version__)"
    )
    ejecutar([python_del_venv(), "-c", codigo])


# --------------------------------------------------------------------------- principal


def main(argv: list[str]) -> int:
    if not REQUISITOS.is_file():
        fallar(f"no existe {REQUISITOS}")
    solo_entorno = "--solo-entorno" in argv
    argumentos_motor = [a for a in argv if a != "--solo-entorno"] or ["todo"]
    HERRAMIENTAS.mkdir(exist_ok=True)
    uv = asegurar_uv()
    try:
        if uv is not None:
            crear_venv_con_uv(uv)
        else:
            crear_venv_sin_uv()
        instalar_requisitos(uv)
        comprobar_entorno()
    except subprocess.CalledProcessError as exc:
        fallar(
            f"falló un paso de la instalación (código {exc.returncode}); corrige el error de arriba y vuelve a ejecutar"
        )
    if solo_entorno:
        decir(f"entorno listo en {VENV}")
        return 0
    decir("entorno listo; lanzando el motor")
    resultado = subprocess.run([str(python_del_venv()), "-m", "motor", *argumentos_motor], cwd=str(RAIZ))
    return resultado.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
