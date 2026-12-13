"""Resolución con verificación en tiempo de inferencia: tests que se ejecutan y votación por mayoría.

Dos bucles que no tocan los pesos pero quitan errores:
- código: generar, ejecutar los tests, devolver el fallo al modelo y reintentar hasta `intentos` veces;
- matemáticas: generar varias soluciones y quedarse con la respuesta final más votada (autoconsistencia).
Reciben un `Generador` y una función de ejecución, así que se prueban sin modelo.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from .ejecutor import ResultadoEjecucion, ejecutar
from .generacion import Generador, Respuesta
from .verificadores import extraer_codigo, respuesta_final, respuesta_sencilla

Ejecutar = Callable[[str, Sequence[str]], ResultadoEjecucion]
MENSAJE_FALLO = (
    "Al ejecutar los tests el código falla:\n\n```\n{detalle}\n```\n\n"
    "Corrige el error y devuelve la solución completa en un único bloque ```python```."
)
SIN_CODIGO = "la respuesta no contiene un bloque de código Python"


@dataclass(frozen=True)
class TareaCodigo:
    mensajes: list[dict]
    tests: tuple[str, ...]
    preambulo: str = ""  # imports que el enunciado da por supuestos (se anteponen al código)


@dataclass
class Resolucion:
    correcto: bool
    intentos: int
    respuesta: str  # última respuesta visible del modelo (o la votada)
    detalle: str  # primer fallo, motivo de rechazo o resumen de la votación
    razonamiento: str | None = None
    conversacion: list[dict] = field(default_factory=list)  # con los turnos de corrección, si los hubo


def _programa(tarea: TareaCodigo, codigo: str) -> str:
    return f"{tarea.preambulo.rstrip()}\n\n{codigo}" if tarea.preambulo.strip() else codigo


def probar_respuesta(
    tarea: TareaCodigo, respuesta: Respuesta, ejecutar_tests: Ejecutar = ejecutar
) -> ResultadoEjecucion:
    codigo = extraer_codigo(respuesta.contenido)
    if codigo is None:
        return ResultadoEjecucion("error", 0, len(tarea.tests), SIN_CODIGO)
    return ejecutar_tests(_programa(tarea, codigo), tarea.tests)


def resolver_codigo(
    generador: Generador,
    tareas: Sequence[TareaCodigo],
    intentos: int = 3,
    ejecutar_tests: Ejecutar = ejecutar,
) -> list[Resolucion]:
    """Para cada tarea genera, ejecuta los tests y reintenta con el fallo como nuevo turno del usuario."""
    if intentos < 1:
        raise ValueError("intentos debe ser al menos 1")
    conversaciones = [list(t.mensajes) for t in tareas]
    resoluciones = [Resolucion(False, 0, "", "sin intentar") for _ in tareas]
    pendientes = list(range(len(tareas)))
    for ronda in range(intentos):
        if not pendientes:
            break
        respuestas = generador.generar([conversaciones[i] for i in pendientes], 1)
        siguientes: list[int] = []
        for indice, propias in zip(pendientes, respuestas):
            respuesta = propias[0]
            resultado = probar_respuesta(tareas[indice], respuesta, ejecutar_tests)
            conversaciones[indice].append({"role": "assistant", "content": respuesta.contenido})
            actual = resoluciones[indice]
            actual.intentos += 1
            actual.respuesta, actual.razonamiento, actual.detalle = (
                respuesta.contenido,
                respuesta.razonamiento,
                resultado.detalle,
            )
            actual.correcto = resultado.ok
            actual.conversacion = conversaciones[indice]
            if not resultado.ok and ronda + 1 < intentos:  # el fallo vuelve al modelo como turno del usuario
                conversaciones[indice].append(
                    {"role": "user", "content": MENSAJE_FALLO.format(detalle=resultado.detalle)}
                )
                siguientes.append(indice)
        pendientes = siguientes
    return resoluciones


def _clave_de_voto(texto: str) -> str:
    final = respuesta_final(texto)
    canonica = respuesta_sencilla(final)
    return canonica if canonica is not None else " ".join(final.lower().split())


def votar(respuestas: Sequence[Respuesta]) -> tuple[str, int]:
    """La clave de la respuesta final más frecuente (ignorando las vacías) y cuántas muestras la dieron."""
    claves = [_clave_de_voto(r.contenido) for r in respuestas]
    recuento = Counter(c for c in claves if c)
    if not recuento:
        return "", 0
    ganadora, votos = recuento.most_common(1)[0]
    return ganadora, votos


def resolver_matematicas(
    generador: Generador, conversaciones: Sequence[list[dict]], muestras: int = 5
) -> list[Resolucion]:
    """Autoconsistencia: `muestras` soluciones por problema; se devuelve la primera que da la respuesta más votada."""
    if muestras < 1:
        raise ValueError("muestras debe ser al menos 1")
    resoluciones: list[Resolucion] = []
    for conversacion, propias in zip(conversaciones, generador.generar(conversaciones, muestras)):
        ganadora, votos = votar(propias)
        elegida = next((r for r in propias if ganadora and _clave_de_voto(r.contenido) == ganadora), propias[0])
        detalle = (
            f"{votos}/{len(propias)} muestras coinciden en {ganadora!r}"
            if ganadora
            else "ninguna muestra dio respuesta"
        )
        resoluciones.append(
            Resolucion(
                correcto=bool(ganadora),
                intentos=len(propias),
                respuesta=elegida.contenido,
                detalle=detalle,
                razonamiento=elegida.razonamiento,
                conversacion=list(conversacion) + [{"role": "assistant", "content": elegida.contenido}],
            )
        )
    return resoluciones
