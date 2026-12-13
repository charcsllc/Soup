"""Descontaminación: localiza filas de entrenamiento que comparten n-gramas con los problemas de los bancos.

Un banco externo solo mide algo si el modelo no ha visto sus enunciados. Se comparan huellas de 8 palabras
normalizadas; cualquier coincidencia marca la fila. Solo biblioteca estándar.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

N_PALABRAS = 8
RE_PALABRA = re.compile(r"[0-9a-záéíóúñü]+")


@dataclass(frozen=True)
class Contaminacion:
    origen: str  # ruta relativa del JSONL
    indice: int  # posición de la fila (desde 0)
    banco: str
    id: str


def normalizar(texto: str) -> list[str]:
    return RE_PALABRA.findall(texto.lower())


def huellas(texto: str, n: int = N_PALABRAS) -> set[tuple[str, ...]]:
    palabras = normalizar(texto)
    if len(palabras) < n:
        return {tuple(palabras)} if palabras else set()
    return {tuple(palabras[i : i + n]) for i in range(len(palabras) - n + 1)}


def texto_del_usuario(fila: dict) -> str:
    if "messages" in fila:
        return "\n".join(m.get("content", "") for m in fila["messages"] if m.get("role") == "user")
    return f"{fila.get('instruction', '')}\n{fila.get('input', '')}"


def indice_de_huellas(
    problemas: Iterable[tuple[str, str, str]], n: int = N_PALABRAS
) -> dict[tuple[str, ...], tuple[str, str]]:
    """De (banco, id, enunciado) a un diccionario huella → (banco, id)."""
    indice: dict[tuple[str, ...], tuple[str, str]] = {}
    for banco, identificador, enunciado in problemas:
        for huella in huellas(enunciado, n):
            indice.setdefault(huella, (banco, identificador))
    return indice


def contaminaciones(
    archivos: Sequence[tuple[str, Sequence[dict]]],
    problemas: Iterable[tuple[str, str, str]],
    n: int = N_PALABRAS,
) -> list[Contaminacion]:
    """Filas (por archivo e índice) cuyo texto de usuario comparte alguna huella con algún problema."""
    indice = indice_de_huellas(problemas, n)
    encontradas: list[Contaminacion] = []
    for origen, filas in archivos:
        for posicion, fila in enumerate(filas):
            for huella in huellas(texto_del_usuario(fila), n):
                if huella in indice:
                    banco, identificador = indice[huella]
                    encontradas.append(Contaminacion(origen, posicion, banco, identificador))
                    break
    return encontradas
