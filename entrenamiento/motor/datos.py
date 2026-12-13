"""Lectura de los JSONL, reparto entrenamiento/validación y tokenización con máscara de pérdida.

Independiente de torch: produce listas de enteros. El tokenizador se recibe como un objeto con
`apply_chat_template` (el de transformers) para poder sustituirlo en los tests.
"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

IGNORAR = -100
INDICACION_VERIFICABLE = "\n\nResuelve paso a paso y termina con una línea exacta `#### <respuesta>`."
ID_FIN_DE_TURNO = 106  # <turn|> en el tokenizador de Gemma 4 / Nemotron 3.5 Bolt
ID_INICIO_CANAL = 100  # <|channel> abre el canal de pensamiento que la plantilla renderiza desde `reasoning`
ID_FIN_CANAL = 101  # <channel|> lo cierra; después viene la respuesta visible
CAMPO_RAZONAMIENTO = "reasoning"  # nombre que entiende la plantilla de chat del modelo


class Tokenizador(Protocol):
    def apply_chat_template(self, conversation: list[dict], **kwargs: object) -> object: ...


@dataclass(frozen=True)
class Fila:
    mensajes: tuple[dict, ...]
    origen: str  # ruta relativa del JSONL, para estratificar y para los informes


@dataclass(frozen=True)
class Ejemplo:
    input_ids: tuple[int, ...]
    etiquetas: tuple[int, ...]
    origen: str

    @property
    def tokens_asistente(self) -> int:
        return sum(1 for e in self.etiquetas if e != IGNORAR)


@dataclass(frozen=True)
class Particion:
    entrenamiento: list[Fila]
    validacion: list[Fila]
    evaluacion_verificable: list[dict]  # filas alpaca reservadas (instruction/output)


def leer_jsonl(ruta: Path) -> list[dict]:
    filas: list[dict] = []
    with open(ruta, encoding="utf-8") as entrada:
        for numero, linea in enumerate(entrada, start=1):
            if not linea.strip():
                continue
            try:
                filas.append(json.loads(linea))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{ruta}:{numero}: JSON inválido: {exc}") from exc
    return filas


def alpaca_a_mensajes(fila: dict) -> list[dict]:
    """Convierte una fila alpaca (instruction/input/output[/reasoning]) en una conversación de dos turnos."""
    pregunta = fila["instruction"].rstrip()
    entrada = (fila.get("input") or "").strip()
    if entrada:
        pregunta = f"{pregunta}\n\n{entrada}"
    asistente = {"role": "assistant", "content": fila["output"]}
    if fila.get(CAMPO_RAZONAMIENTO):
        asistente[CAMPO_RAZONAMIENTO] = fila[CAMPO_RAZONAMIENTO]
    return [{"role": "user", "content": pregunta + INDICACION_VERIFICABLE}, asistente]


def tiene_razonamiento(mensajes: Sequence[dict]) -> bool:
    """True si algún turno del asistente trae razonamiento nativo (campo `reasoning`)."""
    return any(m.get("role") == "assistant" and m.get(CAMPO_RAZONAMIENTO) for m in mensajes)


def es_verificable(ruta: Path) -> bool:
    return "grpo" in ruta.stem


def _barajar(elementos: list, semilla: int, sal: str) -> None:
    random.Random(f"{semilla}:{sal}").shuffle(elementos)


def leer_carpetas(raiz: Path, carpetas: Sequence[str], filas_grpo_evaluacion: int) -> list[tuple[Path, list[dict]]]:
    """Devuelve (ruta, filas) por archivo JSONL. Las carpetas inexistentes se ignoran con aviso."""
    resultado: list[tuple[Path, list[dict]]] = []
    for nombre in carpetas:
        carpeta = raiz / nombre
        if not carpeta.is_dir():
            print(f"[datos] aviso: no existe la carpeta {carpeta}; se omite")
            continue
        for ruta in sorted(carpeta.glob("*.jsonl")):
            filas = leer_jsonl(ruta)
            if filas:
                resultado.append((ruta, filas))
    if not resultado:
        raise ValueError(f"no se encontró ningún JSONL con filas en {raiz} para {list(carpetas)}")
    return resultado


def excluir_filas(
    archivos: list[tuple[Path, list[dict]]], raiz: Path, excluidas: set[tuple[str, int]]
) -> list[tuple[Path, list[dict]]]:
    """Quita las filas (origen relativo, índice) señaladas, por ejemplo por la descontaminación."""
    if not excluidas:
        return archivos
    resultado = []
    for ruta, filas in archivos:
        origen = ruta.relative_to(raiz).as_posix()
        limpias = [f for i, f in enumerate(filas) if (origen, i) not in excluidas]
        if limpias:
            resultado.append((ruta, limpias))
    return resultado


def repartir(
    archivos: list[tuple[Path, list[dict]]],
    raiz: Path,
    fraccion_validacion: float,
    semilla: int,
    filas_grpo_evaluacion: int,
    max_validacion: int | None = None,
) -> Particion:
    """Reparte por archivo (estratificado) y aparta las últimas filas del GRPO para la evaluación.

    Con `max_validacion`, la validación se recorta a ese número de filas (elegidas de forma determinista) y las
    sobrantes vuelven al entrenamiento: la pérdida de validación se mide en cada checkpoint y con un dataset
    grande costaría más que los propios pasos.
    """
    entrenamiento: list[Fila] = []
    validacion: list[Fila] = []
    evaluacion: list[dict] = []
    for ruta, filas in archivos:
        origen = ruta.relative_to(raiz).as_posix()
        if es_verificable(ruta):
            corte = len(filas) - filas_grpo_evaluacion if filas_grpo_evaluacion else len(filas)
            evaluacion.extend(filas[corte:])
            candidatas = [Fila(tuple(alpaca_a_mensajes(f)), origen) for f in filas[:corte]]
        else:
            candidatas = [Fila(tuple(f["messages"]), origen) for f in filas]
        _barajar(candidatas, semilla, origen)
        n_val = int(round(len(candidatas) * fraccion_validacion)) if len(candidatas) >= 5 else 0
        validacion.extend(candidatas[:n_val])
        entrenamiento.extend(candidatas[n_val:])
    if max_validacion is not None and len(validacion) > max_validacion:
        _barajar(validacion, semilla, "validacion")
        entrenamiento.extend(validacion[max_validacion:])
        del validacion[max_validacion:]
    _barajar(entrenamiento, semilla, "entrenamiento")
    return Particion(entrenamiento, validacion, evaluacion)


def _ids(tokenizador: Tokenizador, mensajes: list[dict], generacion: bool = False, pensar: bool = False) -> list[int]:
    salida = tokenizador.apply_chat_template(
        mensajes, tokenize=True, add_generation_prompt=generacion, enable_thinking=pensar
    )
    if hasattr(salida, "keys"):
        salida = salida["input_ids"]
    return [int(x) for x in salida]


def tokenizar(tokenizador: Tokenizador, fila: Fila, id_fin_de_turno: int = ID_FIN_DE_TURNO) -> Ejemplo:
    """Tokeniza una conversación y marca como etiquetas solo los turnos del asistente.

    La máscara se construye por diferencia de prefijos con la plantilla real: para cada turno del
    asistente, los ids de la conversación hasta el turno anterior más el prompt de generación son
    un prefijo de los ids que incluyen el turno completo. Se etiqueta desde ahí hasta el `<turn|>`
    de cierre inclusive; el salto de línea que la plantilla añade después no se aprende.

    Si la fila trae razonamiento nativo (`reasoning` en el último turno del asistente), la plantilla
    se aplica con el modo de pensamiento activado: el turno de sistema lleva el interruptor
    `<|think|>` y el asistente abre el canal `<|channel>thought … <channel|>` antes de responder;
    todo ello forma parte de las etiquetas.
    """
    mensajes = list(fila.mensajes)
    pensar = tiene_razonamiento(mensajes)
    completo = _ids(tokenizador, mensajes, pensar=pensar)
    etiquetas = [IGNORAR] * len(completo)
    for indice, mensaje in enumerate(mensajes):
        if mensaje["role"] != "assistant":
            continue
        prefijo = _ids(tokenizador, mensajes[:indice], generacion=True, pensar=pensar)
        hasta = _ids(tokenizador, mensajes[: indice + 1], pensar=pensar)
        if hasta[: len(prefijo)] != prefijo or completo[: len(hasta)] != hasta:
            raise ValueError(
                f"{fila.origen}: la plantilla de chat no cumple la propiedad de prefijo en el turno {indice}"
            )
        fin = len(hasta)
        while fin > len(prefijo) and hasta[fin - 1] != id_fin_de_turno:
            fin -= 1
        if fin == len(prefijo):  # sin <turn|> reconocible: se etiqueta el turno entero
            fin = len(hasta)
        etiquetas[len(prefijo) : fin] = completo[len(prefijo) : fin]
    return Ejemplo(tuple(completo), tuple(etiquetas), fila.origen)


def _canal_abierto(ids: Sequence[int], id_inicio_canal: int, id_fin_canal: int) -> bool:
    """True si los ids abren un canal de pensamiento que no llegan a cerrar."""
    return sum(1 for x in ids if x == id_inicio_canal) > sum(1 for x in ids if x == id_fin_canal)


def ajustar_longitud(
    ejemplo: Ejemplo,
    max_longitud: int,
    modo: str,
    id_inicio_canal: int = ID_INICIO_CANAL,
    id_fin_canal: int = ID_FIN_CANAL,
) -> Ejemplo | None:
    """Trunca o descarta los ejemplos que superan `max_longitud`. Devuelve None si no debe usarse.

    Un ejemplo nunca se trunca dentro del canal de pensamiento: el modelo aprendería a pensar sin
    cerrar nunca el canal ni responder. En ese caso se descarta aunque el modo sea `truncar`.
    """
    if len(ejemplo.input_ids) <= max_longitud:
        return ejemplo
    if modo == "descartar":
        return None
    recortado = Ejemplo(ejemplo.input_ids[:max_longitud], ejemplo.etiquetas[:max_longitud], ejemplo.origen)
    if recortado.tokens_asistente == 0 or _canal_abierto(recortado.input_ids, id_inicio_canal, id_fin_canal):
        return None
    return recortado


@dataclass
class ResumenDatos:
    ejemplos: int
    tokens: int
    tokens_asistente: int
    truncados: int
    descartados: int

    def __str__(self) -> str:
        return (
            f"{self.ejemplos} ejemplos · {self.tokens} tokens · {self.tokens_asistente} tokens de asistente · "
            f"{self.truncados} truncados · {self.descartados} descartados"
        )


def preparar_ejemplos(
    tokenizador: Tokenizador, filas: Sequence[Fila], max_longitud: int, modo_largas: str
) -> tuple[list[Ejemplo], ResumenDatos]:
    ejemplos: list[Ejemplo] = []
    truncados = descartados = 0
    for fila in filas:
        ejemplo = tokenizar(tokenizador, fila)
        ajustado = ajustar_longitud(ejemplo, max_longitud, modo_largas)
        if ajustado is None:
            descartados += 1
            continue
        truncados += len(ajustado.input_ids) < len(ejemplo.input_ids)
        ejemplos.append(ajustado)
    resumen = ResumenDatos(
        ejemplos=len(ejemplos),
        tokens=sum(len(e.input_ids) for e in ejemplos),
        tokens_asistente=sum(e.tokens_asistente for e in ejemplos),
        truncados=truncados,
        descartados=descartados,
    )
    return ejemplos, resumen


def filas_que_caben(tokenizador: Tokenizador, filas: Sequence[Fila], max_longitud: int, cuantas: int) -> list[Fila]:
    """Las primeras `cuantas` filas que, tokenizadas, caben en `max_longitud` sin truncar y enseñan al asistente.

    Para muestras pequeñas (autotest) no basta con tomar las primeras filas de la mezcla: una fila cuyo
    prompt ya desborda la longitud se descartaría y la muestra dependería de la composición del dataset.
    """
    elegidas: list[Fila] = []
    for fila in filas:
        ejemplo = tokenizar(tokenizador, fila)
        if len(ejemplo.input_ids) <= max_longitud and ejemplo.tokens_asistente > 0:
            elegidas.append(fila)
            if len(elegidas) == cuantas:
                return elegidas
    raise ValueError(
        f"solo {len(elegidas)} de {len(filas)} filas caben en {max_longitud} tokens; se necesitan {cuantas}"
    )


def orden_de_epoca(n_ejemplos: int, epoca: int, semilla: int) -> list[int]:
    """Permutación determinista de los índices para una época dada (reanudable)."""
    orden = list(range(n_ejemplos))
    _barajar(orden, semilla, f"epoca-{epoca}")
    return orden
