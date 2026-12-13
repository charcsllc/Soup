"""Prepara el bloque `07_datos_abiertos`: muestras verificadas de dos datasets abiertos (CC-BY-4.0) de NVIDIA.

- `nvidia/OpenMathReasoning` (split `cot`): problemas de matemáticas de olimpiada y universidad con solución
  de DeepSeek-R1 o QwQ-32B. Se conserva solo la solución final visible (lo que sigue al bloque de pensamiento),
  se exige que su `\\boxed{}` coincida con `expected_answer`, que la respuesta sea un número o una fracción
  sencilla, y se añade la línea `#### <respuesta>`: el archivo es un GRPO verificable para `motor/evaluar.py`.
- `nvidia/OpenCodeInstruct`: problemas de programación en Python cuya solución superó todos sus tests
  unitarios (`average_test_score == 1.0`, al menos 3 tests) y recibió la máxima nota de corrección lógica del
  juez. Se convierten en conversaciones usuario/asistente.
- `nvidia/OpenMathReasoning` otra vez, como **matemáticas razonadas**: las mismas filas verificadas pero
  conservando también el bloque de pensamiento del modelo que las resolvió, en el campo `reasoning` que la
  plantilla de chat del modelo renderiza como canal de pensamiento nativo. Solo entran las filas que, con el
  pensamiento, caben en 2000 tokens, y problemas distintos de los del archivo sin razonamiento.

Uso, desde `entrenamiento/` y con el venv del motor (`uv pip install pyarrow` si falta):

    .venv/bin/python -I _fuentes/07_datos_abiertos/_preparar.py [--sin-descarga] [--mates N] [--codigo N]
                                                                  [--razonadas N]

Los parquet se descargan a `.herramientas/datos_abiertos/` (ignorado por git) fijando la revisión del dataset.
La salida son los JSONL de `07_datos_abiertos/` más `manifiesto.json` junto a este archivo con revisiones,
filtros, descartes y recuentos. El contenido descargado es texto no confiable: no se ejecuta nada de él.
"""

import argparse
import collections
import importlib.util
import json
import random
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]  # entrenamiento/
sys.path.insert(0, str(RAIZ))
from motor.verificadores import normalizar_respuesta, respuesta_sencilla, ultimo_boxed  # noqa: E402

__all__ = ["normalizar_respuesta", "respuesta_sencilla", "ultimo_boxed"]
CARPETA_SALIDA = RAIZ / "07_datos_abiertos"
CARPETA_CACHE = RAIZ / ".herramientas" / "datos_abiertos"
MANIFIESTO = Path(__file__).resolve().parent / "manifiesto.json"
CANDIDATOS_TOKENIZADOR = (RAIZ / "modelos" / "base", RAIZ / ".herramientas" / "tokenizador")

SEMILLA = 20261213
MAX_TOKENS_FILA = 1400  # usuario + asistente; por debajo de la menor longitud candidata de la sonda (1024 + margen)
MAX_TOKENS_FILA_RAZONADA = 2000  # con el canal de pensamiento; exige que la sonda elija al menos 2048 tokens
MARGEN_PLANTILLA = 48  # tokens de la plantilla de chat y de la indicación verificable
MIN_CHARS_SOLUCION = 200
MIN_CHARS_PENSAMIENTO = 200
MIN_CHARS_CODIGO = 120
MIN_TESTS = 3
FILAS_EVALUACION_ENTERAS = 10  # las últimas filas del GRPO se evalúan: se dejan respuestas enteras

OPENMATHREASONING = {
    "repo": "nvidia/OpenMathReasoning",
    "revision": "d3d08664755704f422af97d43a7ff0ded4bd95df",
    "licencia": "CC-BY-4.0",
    "archivos": ("data/cot-00012-of-00144.parquet", "data/cot-00099-of-00144.parquet"),
    "columnas": ("problem", "problem_type", "expected_answer", "generated_solution", "pass_rate_72b_tir"),
}
FUENTES = {
    "mates": {
        **OPENMATHREASONING,
        "salida": "01_grpo_matematicas_openmathreasoning.jsonl",
        "objetivo": 4500,
        "max_tokens": MAX_TOKENS_FILA,
    },
    "codigo": {
        "repo": "nvidia/OpenCodeInstruct",
        "revision": "8f3ba5bafe4d6e8db46082cf7ae6741bc370604d",
        "licencia": "CC-BY-4.0",
        "archivos": ("data/train-00003-of-00050.parquet", "data/train-00037-of-00050.parquet"),
        "columnas": (
            "input",
            "output",
            "domain",
            "llm_judgement",
            "unit_tests",
            "tests_execution_status",
            "average_test_score",
        ),
        "salida": "02_programacion_opencodeinstruct.jsonl",
        "objetivo": 7000,
        "max_tokens": MAX_TOKENS_FILA,
    },
    "mates_razonadas": {
        **OPENMATHREASONING,
        "salida": "04_grpo_matematicas_razonadas_openmathreasoning.jsonl",
        "objetivo": 500,  # con dos fragmentos hay ~505 candidatas de ≤ 2000 tokens ajenas al archivo 01
        "max_tokens": MAX_TOKENS_FILA_RAZONADA,
    },
}

RE_FIGURA = re.compile(r"(?i)\b(figure|diagram|shown below|shown in|picture|as shown)\b|\[asy\]")
RE_THINK = re.compile(r"</?think>")
RE_PENDIENTE = re.compile(r"\b(TODO|FIXME)\b")
BLOQUE_PYTHON = "```python"
FIN_PENSAMIENTO = "</think>"


# --- Utilidades puras (con tests en tests/test_datos_abiertos.py; las de respuestas, en motor/verificadores.py) ---


def solucion_visible(generated_solution: str) -> str | None:
    """La parte posterior al bloque de pensamiento, o None si no hay bloque o quedan etiquetas sueltas."""
    if FIN_PENSAMIENTO not in generated_solution:
        return None
    final = generated_solution.rsplit(FIN_PENSAMIENTO, 1)[1].strip()
    if not final or RE_THINK.search(final):
        return None
    return final


def fila_matematica(bruta: dict) -> tuple[dict | None, str]:
    """Convierte una fila de OpenMathReasoning en alpaca GRPO, o devuelve (None, motivo del descarte)."""
    if bruta.get("problem_type") != "has_answer_extracted":
        return None, "sin respuesta extraída"
    problema = (bruta.get("problem") or "").strip()
    if not problema or RE_FIGURA.search(problema):
        return None, "enunciado vacío o con figura"
    respuesta = respuesta_sencilla(bruta.get("expected_answer") or "")
    if respuesta is None:
        return None, "respuesta no numérica"
    solucion = solucion_visible(bruta.get("generated_solution") or "")
    if solucion is None:
        return None, "sin bloque de pensamiento cerrado"
    if len(solucion) < MIN_CHARS_SOLUCION:
        return None, "solución demasiado corta"
    caja = ultimo_boxed(solucion)
    if caja is None or respuesta_sencilla(caja) != respuesta:
        return None, "boxed distinto de la respuesta esperada"
    if RE_THINK.search(problema):
        return None, "etiqueta think en el enunciado"
    return {"instruction": problema, "input": "", "output": f"{solucion}\n\n#### {respuesta}"}, "ok"


def pensamiento_de(generated_solution: str) -> str | None:
    """El bloque de pensamiento (antes de `</think>`), limpio; None si falta, es corto o quedan etiquetas."""
    if FIN_PENSAMIENTO not in generated_solution:
        return None
    pensamiento = generated_solution.split(FIN_PENSAMIENTO, 1)[0].replace("<think>", "").strip()
    if len(pensamiento) < MIN_CHARS_PENSAMIENTO or RE_THINK.search(pensamiento):
        return None
    return pensamiento


def fila_matematica_razonada(bruta: dict) -> tuple[dict | None, str]:
    """Como `fila_matematica`, pero conserva el pensamiento en `reasoning` (canal nativo del modelo)."""
    fila, motivo = fila_matematica(bruta)
    if fila is None:
        return None, motivo
    pensamiento = pensamiento_de(bruta.get("generated_solution") or "")
    if pensamiento is None:
        return None, "pensamiento corto o con etiquetas sueltas"
    return {**fila, "reasoning": pensamiento}, "ok"


def _json_o_nada(texto: object) -> object:
    try:
        return json.loads(texto) if isinstance(texto, str) else texto
    except json.JSONDecodeError:
        return None


def _puntuacion(juicio: object, criterio: str) -> int:
    if not isinstance(juicio, dict) or not isinstance(juicio.get(criterio), dict):
        return 0
    try:
        return int(juicio[criterio].get("score", 0))
    except (TypeError, ValueError):
        return 0


def fila_codigo(bruta: dict) -> tuple[dict | None, str]:
    """Convierte una fila de OpenCodeInstruct en una conversación, o devuelve (None, motivo del descarte)."""
    if float(bruta.get("average_test_score") or 0.0) != 1.0:
        return None, "algún test falló"
    estados = _json_o_nada(bruta.get("tests_execution_status"))
    tests = _json_o_nada(bruta.get("unit_tests"))
    if not isinstance(tests, list) or len(tests) < MIN_TESTS or estados != ["pass"] * len(tests):
        return None, "menos de 3 tests o estados incompletos"
    juicio = _json_o_nada(bruta.get("llm_judgement"))
    if _puntuacion(juicio, "logical_correctness") < 5 or _puntuacion(juicio, "requirement_conformance") < 4:
        return None, "nota del juez insuficiente"
    pregunta = (bruta.get("input") or "").strip()
    respuesta = (bruta.get("output") or "").strip()
    if not pregunta or len(respuesta) < MIN_CHARS_CODIGO or BLOQUE_PYTHON not in respuesta:
        return None, "sin bloque de código o demasiado corto"
    if RE_THINK.search(pregunta + respuesta) or RE_PENDIENTE.search(respuesta):
        return None, "think o TODO en el texto"
    return {"messages": [{"role": "user", "content": pregunta}, {"role": "assistant", "content": respuesta}]}, "ok"


def texto_de(fila: dict) -> str:
    """Todo lo que se tokeniza de la fila, razonamiento incluido, para medir su longitud."""
    if "messages" in fila:
        partes = [t for m in fila["messages"] for t in (m["content"], m.get("reasoning")) if t]
    else:
        partes = [t for t in (fila["instruction"], fila.get("reasoning"), fila["output"]) if t]
    return "\n".join(partes)


def clave_de_duplicado(fila: dict) -> str:
    primero = fila["messages"][0]["content"] if "messages" in fila else fila["instruction"]
    return " ".join(primero.split()).lower()


def seleccionar(candidatas: list[dict], objetivo: int, semilla: int, enteras_al_final: int = 0) -> list[dict]:
    """Muestra determinista de `objetivo` filas; si se pide, deja al final filas GRPO con respuesta entera."""
    elegidas = list(candidatas)
    random.Random(f"{semilla}:seleccion").shuffle(elegidas)
    elegidas = elegidas[:objetivo]
    if enteras_al_final:
        enteras = [f for f in elegidas if re.search(r"^#### -?\d+$", f["output"], flags=re.M)]
        cola = enteras[-enteras_al_final:]
        if len(cola) < enteras_al_final:
            raise ValueError(f"solo {len(cola)} filas con respuesta entera; la evaluación necesita {enteras_al_final}")
        resto = [f for f in elegidas if f not in cola]
        elegidas = resto + cola
    return elegidas


# --- Entrada/salida ------------------------------------------------------------------------------------------------


def cargar_generar():
    """El módulo `_fuentes/generar.py`, para reutilizar su validador y su escritura de JSONL."""
    ruta = RAIZ / "_fuentes" / "generar.py"
    spec = importlib.util.spec_from_file_location("generar", ruta)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {ruta}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def cargar_tokenizador():
    from tokenizers import Tokenizer

    for carpeta in CANDIDATOS_TOKENIZADOR:
        if (carpeta / "tokenizer.json").is_file():
            return Tokenizer.from_file(str(carpeta / "tokenizer.json"))
    raise RuntimeError("no hay tokenizador local: ejecuta `python -m motor descargar --solo-tokenizador`")


def contar_tokens(tokenizador, texto: str) -> int:
    return len(tokenizador.encode(texto, add_special_tokens=False).ids) + MARGEN_PLANTILLA


def leer_parquet(ruta: Path, columnas: tuple[str, ...]) -> list[dict]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        mensaje = "falta pyarrow: `.herramientas/uv/uv pip install --python .venv/bin/python pyarrow`"
        raise RuntimeError(mensaje) from exc
    return pq.read_table(ruta, columns=list(columnas)).to_pylist()


def descargar(fuente: dict, sin_descarga: bool) -> list[Path]:
    """Rutas locales de los parquet de la fuente, descargándolos a la caché (revisión fijada) si faltan."""
    carpeta = CARPETA_CACHE / fuente["repo"].replace("/", "__")
    rutas: list[Path] = []
    for archivo in fuente["archivos"]:
        local = carpeta / archivo
        if not local.is_file():
            if sin_descarga:
                raise RuntimeError(f"falta {local} y se pidió --sin-descarga")
            from huggingface_hub import hf_hub_download

            hf_hub_download(
                repo_id=fuente["repo"],
                filename=archivo,
                repo_type="dataset",
                revision=fuente["revision"],
                local_dir=carpeta,
            )
        rutas.append(local)
    return rutas


def filtrar_con_validador(generar, filas: list[dict], es_grpo: bool) -> tuple[list[dict], int]:
    """Aplica el validador del repositorio y quita las filas que señala, hasta que no quede ninguna queja."""
    quitadas = 0
    while True:
        errores = [e for e in generar.validar_filas(filas, es_grpo) if e.startswith("fila ")]
        if not errores:
            return filas, quitadas
        malas = {int(e.split()[1].rstrip(":")) - 1 for e in errores}
        filas = [f for i, f in enumerate(filas) if i not in malas]
        quitadas += len(malas)


CONVERSORES = {"mates": fila_matematica, "codigo": fila_codigo, "mates_razonadas": fila_matematica_razonada}


def preparar_fuente(
    nombre: str, objetivo: int, sin_descarga: bool, tokenizador, generar, excluir: set[str] = frozenset()
) -> tuple[dict, list[dict]]:
    """Filtra, muestrea y escribe una fuente; devuelve la entrada del manifiesto y las filas elegidas."""
    fuente = FUENTES[nombre]
    convertir = CONVERSORES[nombre]
    es_grpo = "grpo" in fuente["salida"]
    max_tokens = fuente["max_tokens"]
    motivos: collections.Counter = collections.Counter()
    candidatas: list[dict] = []
    vistas: set[str] = set()
    for ruta in descargar(fuente, sin_descarga):
        for bruta in leer_parquet(ruta, fuente["columnas"]):
            fila, motivo = convertir(bruta)
            if fila is None:
                motivos[motivo] += 1
                continue
            clave = clave_de_duplicado(fila)
            if clave in excluir:
                motivos["ya usada en otra fuente"] += 1
                continue
            if clave in vistas:
                motivos["duplicada"] += 1
                continue
            if contar_tokens(tokenizador, texto_de(fila)) > max_tokens:
                motivos[f"más de {max_tokens} tokens"] += 1
                continue
            vistas.add(clave)
            candidatas.append(fila)
    candidatas, quitadas = filtrar_con_validador(generar, candidatas, es_grpo)
    if len(candidatas) < objetivo:
        raise RuntimeError(f"{nombre}: solo {len(candidatas)} candidatas para un objetivo de {objetivo}")
    elegidas = seleccionar(candidatas, objetivo, SEMILLA, FILAS_EVALUACION_ENTERAS if es_grpo else 0)
    tokens = [contar_tokens(tokenizador, texto_de(f)) for f in elegidas]
    destino = CARPETA_SALIDA / fuente["salida"]
    generar.escribir_jsonl(elegidas, destino)
    entrada = {
        "repo": fuente["repo"],
        "revision": fuente["revision"],
        "licencia": fuente["licencia"],
        "archivos": list(fuente["archivos"]),
        "salida": destino.relative_to(RAIZ).as_posix(),
        "max_tokens_fila": max_tokens,
        "con_razonamiento": nombre == "mates_razonadas",
        "candidatas": len(candidatas),
        "descartes": dict(motivos.most_common()),
        "quitadas_por_el_validador": quitadas,
        "filas": len(elegidas),
        "tokens": sum(tokens),
        "tokens_mediana": sorted(tokens)[len(tokens) // 2],
        "tokens_max": max(tokens),
    }
    return entrada, elegidas


def main(argv: list[str]) -> int:
    analizador = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analizador.add_argument("--sin-descarga", action="store_true", help="falla si falta algún parquet en la caché")
    analizador.add_argument("--mates", type=int, default=FUENTES["mates"]["objetivo"], help="filas de matemáticas")
    analizador.add_argument("--codigo", type=int, default=FUENTES["codigo"]["objetivo"], help="filas de programación")
    analizador.add_argument(
        "--razonadas", type=int, default=FUENTES["mates_razonadas"]["objetivo"], help="filas de matemáticas razonadas"
    )
    opciones = analizador.parse_args(argv)
    inicio = time.time()
    generar = cargar_generar()
    tokenizador = cargar_tokenizador()
    informe = json.loads(MANIFIESTO.read_text(encoding="utf-8")) if MANIFIESTO.is_file() else {}
    informe.update({"semilla": SEMILLA, "max_tokens_fila": MAX_TOKENS_FILA})
    fuentes = informe.setdefault("fuentes", {})
    fuentes["mates"], mates = preparar_fuente("mates", opciones.mates, opciones.sin_descarga, tokenizador, generar)
    fuentes["codigo"], _ = preparar_fuente("codigo", opciones.codigo, opciones.sin_descarga, tokenizador, generar)
    usadas = {clave_de_duplicado(f) for f in mates}
    fuentes["mates_razonadas"], _ = preparar_fuente(
        "mates_razonadas", opciones.razonadas, opciones.sin_descarga, tokenizador, generar, excluir=usadas
    )
    MANIFIESTO.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for nombre in ("mates", "codigo", "mates_razonadas"):
        datos = fuentes[nombre]
        print(
            f"[OK] {datos['salida']}: {datos['filas']} filas · {datos['tokens']} tokens · "
            f"mediana {datos['tokens_mediana']} · máx {datos['tokens_max']} · {datos['candidatas']} candidatas · "
            f"descartes {datos['descartes']}"
        )
    print(f"manifiesto en {MANIFIESTO.relative_to(RAIZ).as_posix()} · {time.time() - inicio:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
