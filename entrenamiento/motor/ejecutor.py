"""Ejecución aislada de código Python no confiable (soluciones de datasets, salidas del modelo) contra tests.

El código se ejecuta en un proceso aparte (`python -I -S`, carpeta temporal vacía, entorno mínimo, sin
entrada estándar) con límite de tiempo y, donde el sistema lo permite, de memoria, de tamaño de archivo
y de CPU. Antes de ejecutar nada, un análisis estático rechaza los módulos y nombres que dan acceso al
sistema (procesos, red, archivos, carga dinámica de código). No es una caja de arena completa: no
bloquea la red por sí mismo, y conviene correr la preparación de datos y los bancos en una máquina o
contenedor que no guarde nada valioso. Solo biblioteca estándar.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ARNES = Path(__file__).with_name("arnes_ejecucion.py")
TIEMPO_POR_DEFECTO = 10.0  # segundos de reloj para código y tests juntos
MEMORIA_POR_DEFECTO_MB = 1024
LIMITE_DETALLE = 600  # caracteres del primer fallo que se conservan
MODULOS_PROHIBIDOS = frozenset(
    {
        "os",
        "posix",
        "nt",
        "subprocess",
        "multiprocessing",
        "socket",
        "_socket",
        "ssl",
        "select",
        "selectors",
        "signal",
        "shutil",
        "pathlib",
        "glob",
        "fnmatch",
        "tempfile",
        "io",
        "fileinput",
        "pickle",
        "shelve",
        "marshal",
        "ctypes",
        "cffi",
        "importlib",
        "imp",
        "pkgutil",
        "runpy",
        "code",
        "codeop",
        "pty",
        "tty",
        "termios",
        "resource",
        "gc",
        "inspect",
        "threading",
        "_thread",
        "asyncio",
        "concurrent",
        "sched",
        "webbrowser",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "poplib",
        "imaplib",
        "telnetlib",
        "xmlrpc",
        "socketserver",
        "wsgiref",
        "requests",
        "httpx",
        "aiohttp",
        "paramiko",
        "sqlite3",
        "dbm",
        "mmap",
        "faulthandler",
        "tracemalloc",
        "atexit",
        "site",
        "sysconfig",
        "platform",
        "pwd",
        "grp",
        "crypt",
        "winreg",
        "msvcrt",
        "_winapi",
        "builtins",
        "__main__",
    }
)
NOMBRES_PROHIBIDOS = frozenset(
    {"eval", "exec", "compile", "__import__", "open", "globals", "vars", "breakpoint", "exit", "quit", "input", "help"}
)
ATRIBUTOS_PROHIBIDOS = frozenset(
    {
        "__subclasses__",
        "__globals__",
        "__builtins__",
        "__import__",
        "__loader__",
        "__spec__",
        "__code__",
        "__closure__",
        "__class__",
        "__bases__",
        "__mro__",
        "__dict__",
        "__reduce__",
        "__reduce_ex__",
        "f_globals",
        "f_locals",
        "f_back",
        "gi_frame",
        "cr_frame",
        "modules",
        "setrecursionlimit",
        "settrace",
        "setprofile",
    }
)
ESTADOS = ("ok", "falla", "error", "timeout", "rechazado")


@dataclass(frozen=True)
class ResultadoEjecucion:
    estado: str  # uno de ESTADOS
    tests_superados: int
    tests_total: int
    detalle: str  # motivo del rechazo, excepción al cargar el código o primer test que falló

    @property
    def ok(self) -> bool:
        return self.estado == "ok"


def _raiz_de_import(nombre: str | None) -> str:
    return (nombre or "").split(".", 1)[0]


def analizar(codigo: str) -> str | None:
    """Motivo por el que el código no debe ejecutarse, o None si pasa el análisis estático."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)  # secuencias de escape raras en código ajeno
            arbol = ast.parse(codigo)
    except (SyntaxError, ValueError) as exc:
        return f"sintaxis: {exc}"
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            modulos = [_raiz_de_import(alias.name) for alias in nodo.names]
        elif isinstance(nodo, ast.ImportFrom):
            modulos = [_raiz_de_import(nodo.module)] if nodo.level == 0 else ["."]
        else:
            modulos = []
        for modulo in modulos:
            if modulo in MODULOS_PROHIBIDOS or modulo == ".":
                return f"módulo prohibido: {modulo}"
        if isinstance(nodo, ast.Name) and nodo.id in NOMBRES_PROHIBIDOS:
            return f"nombre prohibido: {nodo.id}"
        if isinstance(nodo, ast.Attribute) and nodo.attr in ATRIBUTOS_PROHIBIDOS:
            return f"atributo prohibido: {nodo.attr}"
    return None


def _entorno_minimo() -> dict[str, str]:
    entorno = {"PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8", "PATH": os.environ.get("PATH", "")}
    for clave in ("SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "LANG", "LC_ALL"):
        if clave in os.environ:
            entorno[clave] = os.environ[clave]
    return entorno


def ejecutar(
    codigo: str,
    tests: Sequence[str],
    tiempo_maximo: float = TIEMPO_POR_DEFECTO,
    memoria_mb: int = MEMORIA_POR_DEFECTO_MB,
    python: str | None = None,
) -> ResultadoEjecucion:
    """Ejecuta `codigo` y luego cada test (código Python que lanza si falla) en un proceso aislado."""
    tests = list(tests)
    motivo = analizar(codigo + "\n" + "\n".join(tests))
    if motivo is not None:
        return ResultadoEjecucion("rechazado", 0, len(tests), motivo)
    with tempfile.TemporaryDirectory(prefix="ejecutor-") as carpeta:
        carga = Path(carpeta) / "carga.json"
        resultado = Path(carpeta) / "resultado.json"
        carga.write_text(
            json.dumps({"codigo": codigo, "tests": tests, "memoria_mb": memoria_mb, "limite_detalle": LIMITE_DETALLE}),
            encoding="utf-8",
        )
        orden = [python or sys.executable, "-I", "-S", str(ARNES), str(carga), str(resultado)]
        try:
            proceso = subprocess.run(
                orden,
                cwd=carpeta,
                env=_entorno_minimo(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=tiempo_maximo,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ResultadoEjecucion("timeout", 0, len(tests), f"más de {tiempo_maximo:g} s")
        if not resultado.is_file():
            salida = (proceso.stderr or b"").decode("utf-8", "replace")[-LIMITE_DETALLE:]
            detalle = f"el arnés terminó con código {proceso.returncode}: {salida}"
            return ResultadoEjecucion("error", 0, len(tests), detalle)
        datos = json.loads(resultado.read_text(encoding="utf-8"))
    return ResultadoEjecucion(datos["estado"], int(datos["superados"]), len(tests), str(datos["detalle"]))


def asertos_a_tests(asertos: Sequence[str], preambulo: str = "") -> list[str]:
    """Convierte una lista de `assert ...` (como las de MBPP u OpenCodeInstruct) en tests ejecutables."""
    cabecera = preambulo.strip() + "\n" if preambulo.strip() else ""
    return [cabecera + aserto.strip() for aserto in asertos if aserto.strip()]
