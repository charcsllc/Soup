"""Prepara el bloque `07_datos_abiertos`: muestras verificadas de dos datasets abiertos (CC-BY-4.0) de NVIDIA.

- `nvidia/OpenMathReasoning` (split `cot`): problemas de matemáticas de olimpiada y universidad con solución
  de DeepSeek-R1 o QwQ-32B. Se conserva solo la solución final visible (lo que sigue al bloque de pensamiento),
  se exige que su `\\boxed{}` coincida con `expected_answer`, que la respuesta sea un número o una fracción
  sencilla, y se añade la línea `#### <respuesta>`: el archivo es un GRPO verificable para `motor/evaluar.py`.
- `nvidia/OpenCodeInstruct`: problemas de programación en Python cuya solución superó todos sus tests
  unitarios (`average_test_score == 1.0`, al menos 3 tests) y recibió la máxima nota de corrección lógica del
  juez. Se convierten en conversaciones usuario/asistente.

Uso, desde `entrenamiento/` y con el venv del motor (`uv pip install pyarrow` si falta):

    .venv/bin/python -I _fuentes/07_datos_abiertos/_preparar.py [--sin-descarga] [--mates N] [--codigo N]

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
CARPETA_SALIDA = RAIZ / "07_datos_abiertos"
CARPETA_CACHE = RAIZ / ".herramientas" / "datos_abiertos"
MANIFIESTO = Path(__file__).resolve().parent / "manifiesto.json"
CANDIDATOS_TOKENIZADOR = (RAIZ / "modelos" / "base", RAIZ / ".herramientas" / "tokenizador")

SEMILLA = 20261213
MAX_TOKENS_FILA = 1400  # usuario + asistente; por debajo de la menor longitud candidata de la sonda (1024 + margen)
MARGEN_PLANTILLA = 48  # tokens de la plantilla de chat y de la indicación verificable
MIN_CHARS_SOLUCION = 200
MIN_CHARS_CODIGO = 120
MIN_TESTS = 3
FILAS_EVALUACION_ENTERAS = 10  # las últimas filas del GRPO se evalúan: se dejan respuestas enteras

FUENTES = {
    "mates": {
        "repo": "nvidia/OpenMathReasoning",
        "revision": "d3d08664755704f422af97d43a7ff0ded4bd95df",
        "licencia": "CC-BY-4.0",
        "archivos": ("data/cot-00012-of-00144.parquet", "data/cot-00099-of-00144.parquet"),
        "columnas": ("problem", "problem_type", "expected_answer", "generated_solution", "pass_rate_72b_tir"),
        "salida": "01_grpo_matematicas_openmathreasoning.jsonl",
        "objetivo": 4500,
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
    },
}

RE_NUMERO = re.compile(r"^-?\d+(?:\.\d+)?$")
RE_FRACCION_LATEX = re.compile(r"^(-?)\\frac\{(\d+)\}\{(\d+)\}$")
RE_FRACCION_SIMPLE = re.compile(r"^-?\d+/\d+$")
RE_FIGURA = re.compile(r"(?i)\b(figure|diagram|shown below|shown in|picture|as shown)\b|\[asy\]")
RE_THINK = re.compile(r"</?think>")
RE_PENDIENTE = re.compile(r"\b(TODO|FIXME)\b")
BLOQUE_PYTHON = "```python"
FIN_PENSAMIENTO = "</think>"


# --- Utilidades puras (con tests en tests/test_datos_abiertos.py) ------------------------------------------------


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


def respuesta_sencilla(expected_answer: str) -> str | None:
    """Número o fracción en forma canónica (`-3`, `2.5`, `7/4`), o None si la respuesta no es de ese tipo."""
    limpio = normalizar_respuesta(expected_answer)
    if RE_NUMERO.match(limpio):
        return limpio
    fraccion = RE_FRACCION_LATEX.match(limpio)
    if fraccion:
        signo, numerador, denominador = fraccion.groups()
        return f"{signo}{numerador}/{denominador}" if denominador != "0" else None
    if RE_FRACCION_SIMPLE.match(limpio):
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
    if "messages" in fila:
        return "\n".join(m["content"] for m in fila["messages"])
    return f"{fila['instruction']}\n{fila['output']}"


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


def preparar_fuente(nombre: str, objetivo: int, sin_descarga: bool, tokenizador, generar) -> dict:
    fuente = FUENTES[nombre]
    convertir = fila_matematica if nombre == "mates" else fila_codigo
    es_grpo = "grpo" in fuente["salida"]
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
            if clave in vistas:
                motivos["duplicada"] += 1
                continue
            if contar_tokens(tokenizador, texto_de(fila)) > MAX_TOKENS_FILA:
                motivos[f"más de {MAX_TOKENS_FILA} tokens"] += 1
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
    return {
        "repo": fuente["repo"],
        "revision": fuente["revision"],
        "licencia": fuente["licencia"],
        "archivos": list(fuente["archivos"]),
        "salida": destino.relative_to(RAIZ).as_posix(),
        "candidatas": len(candidatas),
        "descartes": dict(motivos.most_common()),
        "quitadas_por_el_validador": quitadas,
        "filas": len(elegidas),
        "tokens": sum(tokens),
        "tokens_mediana": sorted(tokens)[len(tokens) // 2],
        "tokens_max": max(tokens),
    }


def main(argv: list[str]) -> int:
    analizador = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analizador.add_argument("--sin-descarga", action="store_true", help="falla si falta algún parquet en la caché")
    analizador.add_argument("--mates", type=int, default=FUENTES["mates"]["objetivo"], help="filas de matemáticas")
    analizador.add_argument("--codigo", type=int, default=FUENTES["codigo"]["objetivo"], help="filas de programación")
    opciones = analizador.parse_args(argv)
    inicio = time.time()
    generar = cargar_generar()
    tokenizador = cargar_tokenizador()
    informe = {
        "semilla": SEMILLA,
        "max_tokens_fila": MAX_TOKENS_FILA,
        "fuentes": {
            "mates": preparar_fuente("mates", opciones.mates, opciones.sin_descarga, tokenizador, generar),
            "codigo": preparar_fuente("codigo", opciones.codigo, opciones.sin_descarga, tokenizador, generar),
        },
    }
    MANIFIESTO.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for datos in informe["fuentes"].values():
        print(
            f"[OK] {datos['salida']}: {datos['filas']} filas · {datos['tokens']} tokens · "
            f"mediana {datos['tokens_mediana']} · máx {datos['tokens_max']} · {datos['candidatas']} candidatas · "
            f"descartes {datos['descartes']}"
        )
    print(f"manifiesto en {MANIFIESTO.relative_to(RAIZ).as_posix()} · {time.time() - inicio:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
