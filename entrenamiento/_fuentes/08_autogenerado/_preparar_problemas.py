"""Bancos de problemas con verificador para el bucle de rechazo (`python -m motor rechazo`).

Escribe en `_fuentes/08_autogenerado/problemas/` un JSONL por fuente con filas
`{"id", "enunciado", "tipo": "matematicas"|"codigo", "respuesta"|"tests", "preambulo"}`:

- `matematicas_openmathreasoning.jsonl`: problemas de `nvidia/OpenMathReasoning` (CC-BY-4.0) con respuesta
  numérica o fraccionaria que NO entraron en los JSONL del bloque 07 (así el bucle practica con problemas
  que el modelo no vio resueltos).
- `matematicas_acereason.jsonl`: problemas de `nvidia/AceReason-Math` (CC-BY-4.0), un banco pensado para RL.
- `codigo_opencodeinstruct.jsonl`: problemas de `nvidia/OpenCodeInstruct` (CC-BY-4.0) con sus tests
  unitarios, excluidos los del bloque 07; el verificador es ejecutar los tests.
- `matematicas_propias.jsonl`: los problemas verificables escritos y generados en este repositorio
  (`03_razonamiento/05_grpo_verificable.jsonl` y `06_grpo_ingenieria_generado.jsonl`), sin sus filas de
  evaluación, en español.

Uso, desde `entrenamiento/` y con el venv del motor:

    .venv/bin/python -I _fuentes/08_autogenerado/_preparar_problemas.py [--sin-descarga] [--objetivo N]

Lee los parquet de la caché de `_preparar.py` (los descarga si faltan) y `math.jsonl` de AceReason-Math.
"""

import argparse
import collections
import hashlib
import importlib.util
import json
import random
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]  # entrenamiento/
sys.path.insert(0, str(RAIZ))
from motor.ejecutor import analizar  # noqa: E402
from motor.verificadores import extraer_codigo, extraer_respuesta, respuesta_sencilla  # noqa: E402

CARPETA_SALIDA = Path(__file__).resolve().parent / "problemas"
MANIFIESTO = CARPETA_SALIDA / "manifiesto.json"
RUTA_PREPARAR = RAIZ / "_fuentes" / "07_datos_abiertos" / "_preparar.py"
SEMILLA = 20261213
OBJETIVO = 3000
ACEREASON = {
    "repo": "nvidia/AceReason-Math",
    "revision": "a5cc41c5ecfc1d4a6571f98ade92d7fec100b2a8",
    "licencia": "CC-BY-4.0",
    "archivos": ("math.jsonl",),
}
PROPIOS = ("03_razonamiento/05_grpo_verificable.jsonl", "03_razonamiento/06_grpo_ingenieria_generado.jsonl")
FILAS_EVALUACION = 10  # las últimas filas de cada GRPO se evalúan: no se muestrean
MAX_CHARS_ENUNCIADO = 3000


def cargar_preparar():
    spec = importlib.util.spec_from_file_location("preparar", RUTA_PREPARAR)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def identificador(prefijo: str, enunciado: str) -> str:
    return f"{prefijo}-{hashlib.sha1(enunciado.encode('utf-8')).hexdigest()[:12]}"


def clave(texto: str) -> str:
    return " ".join(texto.split()).lower()


def claves_usadas(rutas: list[Path]) -> set[str]:
    """Enunciados que ya están en los JSONL de entrenamiento indicados (para no repetirlos en el banco)."""
    usadas: set[str] = set()
    for ruta in rutas:
        if not ruta.is_file():
            continue
        with open(ruta, encoding="utf-8") as archivo:
            for linea in archivo:
                if linea.strip():
                    fila = json.loads(linea)
                    texto = fila["instruction"] if "instruction" in fila else fila["messages"][0]["content"]
                    usadas.add(clave(texto))
    return usadas


def textos_de_usuario(ruta: Path) -> list[str]:
    """Primer turno de cada conversación, normalizado: para detectar enunciados incrustados en una plantilla."""
    if not ruta.is_file():
        return []
    with open(ruta, encoding="utf-8") as archivo:
        return [clave(json.loads(linea)["messages"][0]["content"]) for linea in archivo if linea.strip()]


def problema_matematicas(prefijo: str, enunciado: str, respuesta: str, origen: str) -> dict:
    return {
        "id": identificador(prefijo, enunciado),
        "enunciado": enunciado.strip(),
        "tipo": "matematicas",
        "respuesta": respuesta,
        "origen": origen,
    }


def problemas_openmathreasoning(preparar, sin_descarga: bool, excluir: set[str]) -> tuple[list[dict], dict]:
    fuente = preparar.FUENTES["mates"]
    motivos: collections.Counter = collections.Counter()
    problemas: list[dict] = []
    vistas: set[str] = set()
    for ruta in preparar.descargar(fuente, sin_descarga):
        for bruta in preparar.leer_parquet(ruta, fuente["columnas"]):
            fila, motivo = preparar.fila_matematica(bruta)
            if fila is None:
                motivos[motivo] += 1
                continue
            k = clave(fila["instruction"])
            if k in excluir:
                motivos["ya en el bloque 07"] += 1
                continue
            if k in vistas or len(fila["instruction"]) > MAX_CHARS_ENUNCIADO:
                motivos["duplicada o demasiado larga"] += 1
                continue
            vistas.add(k)
            problemas.append(
                problema_matematicas("omr", fila["instruction"], extraer_respuesta(fila["output"]), fuente["repo"])
            )
    return problemas, dict(motivos.most_common())


def problemas_acereason(preparar, sin_descarga: bool) -> tuple[list[dict], dict]:
    motivos: collections.Counter = collections.Counter()
    problemas: list[dict] = []
    vistas: set[str] = set()
    for ruta in preparar.descargar(ACEREASON, sin_descarga):
        with open(ruta, encoding="utf-8") as archivo:
            for linea in archivo:
                if not linea.strip():
                    continue
                bruta = json.loads(linea)
                enunciado = (bruta.get("problem") or "").strip()
                respuesta = respuesta_sencilla(str(bruta.get("answer") or ""))
                if not enunciado or preparar.RE_FIGURA.search(enunciado):
                    motivos["enunciado vacío o con figura"] += 1
                    continue
                if respuesta is None:
                    motivos["respuesta no numérica"] += 1
                    continue
                k = clave(enunciado)
                if k in vistas or len(enunciado) > MAX_CHARS_ENUNCIADO:
                    motivos["duplicada o demasiado larga"] += 1
                    continue
                vistas.add(k)
                problemas.append(problema_matematicas("ace", enunciado, respuesta, ACEREASON["repo"]))
    return problemas, dict(motivos.most_common())


def problemas_opencodeinstruct(
    preparar, sin_descarga: bool, excluir: set[str], incrustados: list[str] = ()
) -> tuple[list[dict], dict]:
    """`incrustados`: primeros turnos de filas (las reparaciones) que llevan el enunciado dentro de una plantilla."""
    fuente = preparar.FUENTES["codigo"]
    motivos: collections.Counter = collections.Counter()
    problemas: list[dict] = []
    vistas: set[str] = set()
    for ruta in preparar.descargar(fuente, sin_descarga):
        for bruta in preparar.leer_parquet(ruta, fuente["columnas"]):
            fila, motivo = preparar.fila_codigo(bruta)
            if fila is None:
                motivos[motivo] += 1
                continue
            enunciado = fila["messages"][0]["content"]
            k = clave(enunciado)
            if k in excluir or any(k in texto for texto in incrustados):
                motivos["ya en el bloque 07"] += 1
                continue
            if k in vistas or len(enunciado) > MAX_CHARS_ENUNCIADO:
                motivos["duplicada o demasiado larga"] += 1
                continue
            tests = [t.strip() for t in json.loads(bruta["unit_tests"]) if t.strip()]
            codigo = extraer_codigo(fila["messages"][1]["content"]) or ""
            if analizar(codigo + "\n" + "\n".join(tests)) is not None:
                motivos["solución o tests con módulos prohibidos por el ejecutor"] += 1
                continue
            vistas.add(k)
            problemas.append(
                {
                    "id": identificador("oci", enunciado),
                    "enunciado": enunciado,
                    "tipo": "codigo",
                    "tests": tests,
                    "preambulo": "",
                    "origen": fuente["repo"],
                }
            )
    return problemas, dict(motivos.most_common())


def problemas_propios() -> tuple[list[dict], dict]:
    problemas: list[dict] = []
    recuento: dict[str, int] = {}
    for relativa in PROPIOS:
        ruta = RAIZ / relativa
        with open(ruta, encoding="utf-8") as archivo:
            filas = [json.loads(linea) for linea in archivo if linea.strip()]
        for fila in filas[: len(filas) - FILAS_EVALUACION]:
            respuesta = extraer_respuesta(fila["output"])
            if respuesta:
                problemas.append(problema_matematicas("propio", fila["instruction"], respuesta, relativa))
        recuento[relativa] = len(filas) - FILAS_EVALUACION
    return problemas, recuento


def seleccionar(problemas: list[dict], objetivo: int, sal: str) -> list[dict]:
    elegidos = list(problemas)
    random.Random(f"{SEMILLA}:{sal}").shuffle(elegidos)
    return elegidos[:objetivo]


def escribir(problemas: list[dict], destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".jsonl.tmp")
    with open(temporal, "w", encoding="utf-8", newline="\n") as salida:
        for problema in problemas:
            salida.write(json.dumps(problema, ensure_ascii=False) + "\n")
    temporal.replace(destino)


def main(argv: list[str]) -> int:
    analizador = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analizador.add_argument("--sin-descarga", action="store_true", help="falla si falta algún archivo en la caché")
    analizador.add_argument("--objetivo", type=int, default=OBJETIVO, help="problemas por fuente abierta")
    opciones = analizador.parse_args(argv)
    inicio = time.time()
    preparar = cargar_preparar()
    excluir_mates = claves_usadas(
        [RAIZ / "07_datos_abiertos" / f["salida"] for n, f in preparar.FUENTES.items() if "mates" in n]
    )
    excluir_codigo = claves_usadas([RAIZ / "07_datos_abiertos" / preparar.FUENTES["codigo"]["salida"]])
    reparaciones = textos_de_usuario(RAIZ / "07_datos_abiertos" / "03_reparacion_opencodeinstruct.jsonl")
    informe: dict = {"semilla": SEMILLA, "fuentes": {}}
    bancos = {
        "matematicas_openmathreasoning": (
            problemas_openmathreasoning(preparar, opciones.sin_descarga, excluir_mates),
            True,
        ),
        "matematicas_acereason": (problemas_acereason(preparar, opciones.sin_descarga), True),
        "codigo_opencodeinstruct": (
            problemas_opencodeinstruct(preparar, opciones.sin_descarga, excluir_codigo, reparaciones),
            True,
        ),
        "matematicas_propias": (problemas_propios(), False),
    }
    for nombre, ((problemas, descartes), muestrear) in bancos.items():
        elegidos = seleccionar(problemas, opciones.objetivo, nombre) if muestrear else problemas
        destino = CARPETA_SALIDA / f"{nombre}.jsonl"
        escribir(elegidos, destino)
        informe["fuentes"][nombre] = {
            "archivo": destino.relative_to(RAIZ).as_posix(),
            "candidatos": len(problemas),
            "problemas": len(elegidos),
            "descartes": descartes,
        }
        print(f"[OK] {destino.relative_to(RAIZ).as_posix()}: {len(elegidos)} problemas de {len(problemas)} candidatos")
    informe["acereason"] = ACEREASON
    MANIFIESTO.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"manifiesto en {MANIFIESTO.relative_to(RAIZ).as_posix()} · {time.time() - inicio:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
