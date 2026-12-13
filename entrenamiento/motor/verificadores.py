"""Verificadores puros de respuestas y extracción de código. Solo biblioteca estándar.

Aquí vive la lógica que comparten la evaluación verificable (`evaluar.py`), los bancos externos
(`banco.py`), el bucle de rechazo (`rechazo.py`) y la preparación de datos abiertos
(`_fuentes/07_datos_abiertos/_preparar.py`): cómo se lee una respuesta final (`#### x` o
`\\boxed{x}`), cuándo dos respuestas numéricas son la misma y cómo se saca el bloque de código
de una respuesta del modelo.
"""

from __future__ import annotations

import ast
import re
from fractions import Fraction

RE_RESPUESTA = re.compile(r"^####\s*(.+?)\s*$", re.MULTILINE)
RE_NUMERO = re.compile(r"-?\d+(?:[.,]\d+)?")
RE_NUMERO_CANONICO = re.compile(r"^-?\d+(?:\.\d+)?$")
RE_FRACCION_LATEX = re.compile(r"^(-?)\\frac\{(\d+)\}\{(\d+)\}$")
RE_FRACCION_SIMPLE = re.compile(r"^-?\d+/\d+$")
RE_BLOQUE_CODIGO = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.DOTALL)
TOLERANCIA = 1e-6
ETIQUETAS_PYTHON = ("python", "py", "python3", "")


def extraer_respuesta(texto: str) -> str:
    """La última línea `#### <respuesta>` del texto, sin la marca; vacío si no hay ninguna."""
    coincidencias = RE_RESPUESTA.findall(texto)
    return coincidencias[-1].strip() if coincidencias else ""


def _normalizar(valor: str) -> str:
    return " ".join(valor.lower().replace("€", "").replace("$", "").split())


def respuestas_coinciden(esperada: str, obtenida: str) -> bool:
    """Compara numéricamente si ambas son números (acepta coma decimal); si no, texto normalizado."""
    a, b = _normalizar(esperada), _normalizar(obtenida)
    if not b:
        return False
    numero_a, numero_b = RE_NUMERO.fullmatch(a.replace(" ", "")), RE_NUMERO.fullmatch(b.replace(" ", ""))
    if numero_a and numero_b:
        return abs(float(numero_a.group().replace(",", ".")) - float(numero_b.group().replace(",", "."))) < TOLERANCIA
    return a == b


def normalizar_respuesta(texto: str) -> str:
    """Quita delimitadores de LaTeX, espacios y adornos que no cambian el valor."""
    limpio = texto.strip()
    for envoltura in ("\\(", "\\)", "\\[", "\\]", "$"):
        limpio = limpio.replace(envoltura, "")
    limpio = limpio.replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac").replace("\\,", "").replace("\\!", "")
    limpio = limpio.replace("\\left", "").replace("\\right", "")
    limpio = re.sub(r"\s+", "", limpio).rstrip(".")
    if limpio.startswith("+"):
        limpio = limpio[1:]
    return limpio


def respuesta_sencilla(texto: str) -> str | None:
    """Número o fracción en forma canónica (`-3`, `2.5`, `7/4`), o None si la respuesta no es de ese tipo."""
    limpio = normalizar_respuesta(texto)
    if RE_NUMERO_CANONICO.match(limpio):
        return limpio
    fraccion = RE_FRACCION_LATEX.match(limpio)
    if fraccion:
        signo, numerador, denominador = fraccion.groups()
        return f"{signo}{numerador}/{denominador}" if denominador != "0" else None
    if RE_FRACCION_SIMPLE.match(limpio) and not limpio.endswith("/0"):
        return limpio
    return None


def ultimo_boxed(texto: str) -> str | None:
    """Contenido del último `\\boxed{...}` respetando llaves anidadas."""
    inicio = texto.rfind("\\boxed{")
    if inicio < 0:
        return None
    profundidad = 0
    for posicion in range(inicio + len("\\boxed"), len(texto)):
        caracter = texto[posicion]
        if caracter == "{":
            profundidad += 1
        elif caracter == "}":
            profundidad -= 1
            if profundidad == 0:
                return texto[inicio + len("\\boxed{") : posicion]
    return None


def respuestas_equivalentes(esperada: str, obtenida: str) -> bool:
    """Como `respuestas_coinciden`, pero además entiende fracciones (`7/4`, `\\frac{7}{4}`) y decimales."""
    a, b = respuesta_sencilla(esperada), respuesta_sencilla(obtenida)
    if a is not None and b is not None:
        return abs(Fraction(a) - Fraction(b)) < TOLERANCIA
    return respuestas_coinciden(esperada, obtenida)


def respuesta_final(texto: str) -> str:
    """La respuesta que declara un texto: la línea `####` si la hay; si no, el último `\\boxed{}`."""
    marcada = extraer_respuesta(texto)
    if marcada:
        return marcada
    return ultimo_boxed(texto) or ""


def verificar_respuesta(texto: str, esperada: str) -> bool:
    return respuestas_equivalentes(esperada, respuesta_final(texto))


def extraer_codigo(texto: str) -> str | None:
    """El último bloque de código Python de una respuesta; sin bloques, el texto entero si es Python válido."""
    bloques = [(etiqueta.lower(), cuerpo) for etiqueta, cuerpo in RE_BLOQUE_CODIGO.findall(texto)]
    python = [cuerpo for etiqueta, cuerpo in bloques if etiqueta in ETIQUETAS_PYTHON]
    if python:
        return python[-1].strip("\n") or None
    if bloques:
        return None
    limpio = texto.strip()
    if not limpio:
        return None
    try:
        ast.parse(limpio)
    except (SyntaxError, ValueError):
        return None
    return limpio
