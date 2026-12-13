"""Ejercicios de depuración verificados a partir de `nvidia/OpenCodeInstruct` (CC-BY-4.0).

Para cada solución que supera sus tests se introduce una mutación mecánica de un token (`_mutaciones.py`),
se ejecutan los tests contra el código mutado en el ejecutor aislado y, si fallan, la fila queda así: el
usuario trae el código roto, los tests y el fallo real; el asistente señala la línea, el cambio exacto y
devuelve el código original, que vuelve a pasar los tests. Nada lo escribe un modelo: el enunciado y la
solución son del dataset, la mutación y el fallo los produce código. Enseña a depurar a partir de un
traceback, la mitad de "programar sin errores".

Uso, desde `entrenamiento/` y con el venv del motor:

    .venv/bin/python -I _fuentes/07_datos_abiertos/_reparaciones.py [--sin-descarga] [--objetivo N] [--trabajos N]

Determinista: cada candidata lleva su propio generador aleatorio derivado de la semilla y de su posición, así
que el resultado no depende de cuántos trabajos en paralelo ejecuten los tests.
"""

import argparse
import collections
import importlib.util
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]  # entrenamiento/
sys.path.insert(0, str(RAIZ))
from motor.ejecutor import analizar, ejecutar  # noqa: E402
from motor.verificadores import extraer_codigo  # noqa: E402

AQUI = Path(__file__).resolve().parent
CARPETA_SALIDA = RAIZ / "07_datos_abiertos"
SALIDA = "03_reparacion_opencodeinstruct.jsonl"
MANIFIESTO = AQUI / "manifiesto.json"
SEMILLA = 20261213
OBJETIVO = 1500
MAX_TOKENS_FILA = 1400
MAX_TESTS_MOSTRADOS = 8
INTENTOS_DE_MUTACION = 4
FRACCION_INGLES = 0.15
LOTE = 64

PLANTILLAS_USUARIO = {
    "es": (
        "Este código debería resolver el problema de abajo, pero uno de los tests falla. Encuentra el error y "
        "devuelve el código corregido.\n\nProblema:\n{enunciado}\n\nCódigo:\n```python\n{codigo}\n```\n\n"
        "Tests:\n```python\n{tests}\n```\n\nResultado al ejecutarlos:\n```\n{fallo}\n```",
        "Me falla un test con esta solución y no veo por qué.\n\nEnunciado:\n{enunciado}\n\n"
        "```python\n{codigo}\n```\n\nTests:\n```python\n{tests}\n```\n\nSalida:\n```\n{fallo}\n```\n\n"
        "¿Dónde está el fallo? Dame el código arreglado.",
        "Revisa esta implementación: pasa casi todos los tests pero no todos.\n\nProblema:\n{enunciado}\n\n"
        "Implementación:\n```python\n{codigo}\n```\n\nTests:\n```python\n{tests}\n```\n\nFallo:\n```\n{fallo}\n```\n\n"
        "Localiza el error, explícalo en una línea y devuelve la versión corregida completa.",
    ),
    "en": (
        "This code should solve the problem below, but one test fails. Find the bug and return the fixed code.\n\n"
        "Problem:\n{enunciado}\n\nCode:\n```python\n{codigo}\n```\n\nTests:\n```python\n{tests}\n```\n\n"
        "Result:\n```\n{fallo}\n```",
    ),
}
PLANTILLAS_ASISTENTE = {
    "es": (
        "El error está en la línea {linea}: `{mutado}` debería ser `{original}`. El test `{test}` lo detecta "
        "({excepcion}). Con ese único cambio los {n_tests} tests pasan.\n\n```python\n{codigo}\n```",
        "Línea {linea}: el código usa `{mutado}` donde el algoritmo necesita `{original}`; por eso `{test}` termina "
        "en {excepcion}. Corregido (los {n_tests} tests pasan):\n\n```python\n{codigo}\n```",
    ),
    "en": (
        "The bug is on line {linea}: `{mutado}` should be `{original}`. The test `{test}` catches it ({excepcion}). "
        "With that single change all {n_tests} tests pass.\n\n```python\n{codigo}\n```",
    ),
}


def cargar(nombre: str):
    spec = importlib.util.spec_from_file_location(nombre.lstrip("_"), AQUI / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def describir_fallo(detalle: str) -> tuple[str, str]:
    """Del detalle del ejecutor (`test N (assert …) -> Excepción`) saca el aserto y la excepción."""
    if " -> " not in detalle:
        return detalle, "AssertionError"
    cabecera, excepcion = detalle.rsplit(" -> ", 1)
    aserto = cabecera.split("(", 1)[1].rsplit(")", 1)[0] if "(" in cabecera else cabecera
    return aserto.strip(), excepcion.strip()


def construir_fila(
    enunciado: str, codigo: str, mutado: str, tests: list[str], detalle: str, mutacion, rng: random.Random
) -> dict:
    idioma = "en" if rng.random() < FRACCION_INGLES else "es"
    aserto, excepcion = describir_fallo(detalle)
    mostrados = tests[:MAX_TESTS_MOSTRADOS]
    fallo = f"{aserto}\n{excepcion}" if excepcion else aserto
    usuario = rng.choice(PLANTILLAS_USUARIO[idioma]).format(
        enunciado=enunciado.strip(), codigo=mutado.rstrip(), tests="\n".join(mostrados), fallo=fallo
    )
    asistente = rng.choice(PLANTILLAS_ASISTENTE[idioma]).format(
        linea=mutacion.linea,
        mutado=mutacion.mutado,
        original=mutacion.original,
        test=aserto,
        excepcion=excepcion.split(":")[0] if excepcion else "AssertionError",
        n_tests=len(tests),
        codigo=codigo.rstrip(),
    )
    return {"messages": [{"role": "user", "content": usuario}, {"role": "assistant", "content": asistente}]}


def intentar_reparacion(
    enunciado: str, codigo: str, tests: list[str], mutaciones, rng: random.Random, motivos
) -> dict | None:
    """Comprueba que el original pasa, busca una mutación que haga fallar los tests y construye la fila."""
    if analizar(codigo + "\n" + "\n".join(tests)) is not None:
        motivos["módulos prohibidos por el ejecutor"] += 1
        return None
    if not ejecutar(codigo, tests).ok:
        motivos["el original no pasa sus tests aquí"] += 1
        return None
    candidatas = mutaciones.mutaciones_posibles(codigo)
    if not candidatas:
        motivos["sin mutaciones posibles"] += 1
        return None
    for mutacion in rng.sample(candidatas, min(INTENTOS_DE_MUTACION, len(candidatas))):
        mutado = mutaciones.aplicar(codigo, mutacion)
        resultado = ejecutar(mutado, tests)
        if resultado.estado == "falla":
            return construir_fila(enunciado, codigo, mutado, tests, resultado.detalle, mutacion, rng)
    motivos["ninguna mutación hizo fallar los tests"] += 1
    return None


def candidatas_de(preparar, sin_descarga: bool) -> list[tuple[str, str, list[str]]]:
    fuente = preparar.FUENTES["codigo"]
    candidatas: list[tuple[str, str, list[str]]] = []
    vistas: set[str] = set()
    for ruta in preparar.descargar(fuente, sin_descarga):
        for bruta in preparar.leer_parquet(ruta, fuente["columnas"]):
            fila, _ = preparar.fila_codigo(bruta)
            if fila is None:
                continue
            codigo = extraer_codigo(fila["messages"][1]["content"])
            clave = preparar.clave_de_duplicado(fila)
            if codigo is None or clave in vistas:
                continue
            vistas.add(clave)
            tests = [t.strip() for t in json.loads(bruta["unit_tests"]) if t.strip()]
            candidatas.append((fila["messages"][0]["content"], codigo, tests))
    random.Random(f"{SEMILLA}:reparaciones").shuffle(candidatas)
    return candidatas


def producir(
    candidatas, objetivo: int, trabajos: int, mutaciones, contar, inicio: float
) -> tuple[list[dict], int, dict]:
    """Recorre las candidatas por lotes en paralelo (orden determinista) hasta reunir `objetivo` filas."""
    filas: list[dict] = []
    motivos: collections.Counter = collections.Counter()
    examinadas = 0

    def tratar(indice_y_candidata):
        indice, (enunciado, codigo, tests) = indice_y_candidata
        propios: collections.Counter = collections.Counter()
        fila = intentar_reparacion(enunciado, codigo, tests, mutaciones, random.Random(f"{SEMILLA}:{indice}"), propios)
        if fila is not None and contar(fila) > MAX_TOKENS_FILA:
            propios[f"más de {MAX_TOKENS_FILA} tokens"] += 1
            fila = None
        return fila, propios

    with ThreadPoolExecutor(max_workers=trabajos) as grupo:
        for inicio_lote in range(0, len(candidatas), LOTE):
            if len(filas) >= objetivo:
                break
            lote = list(enumerate(candidatas))[inicio_lote : inicio_lote + LOTE]
            for fila, propios in grupo.map(tratar, lote):
                examinadas += 1
                motivos.update(propios)
                if fila is not None and len(filas) < objetivo:
                    filas.append(fila)
            print(
                f"  {len(filas)} filas · {examinadas} candidatas examinadas · {time.time() - inicio:.0f} s", flush=True
            )
    return filas, examinadas, dict(motivos.most_common())


def main(argv: list[str]) -> int:
    analizador = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    analizador.add_argument("--sin-descarga", action="store_true", help="falla si falta algún parquet en la caché")
    analizador.add_argument("--objetivo", type=int, default=OBJETIVO, help="filas de reparación a producir")
    analizador.add_argument(
        "--trabajos", type=int, default=os.cpu_count() or 2, help="ejecuciones de tests en paralelo"
    )
    opciones = analizador.parse_args(argv)
    inicio = time.time()
    preparar = cargar("_preparar")
    mutaciones = cargar("_mutaciones")
    generar = preparar.cargar_generar()
    tokenizador = preparar.cargar_tokenizador()
    candidatas = candidatas_de(preparar, opciones.sin_descarga)
    print(f"{len(candidatas)} candidatas · {opciones.trabajos} trabajos", flush=True)
    filas, examinadas, descartes = producir(
        candidatas,
        opciones.objetivo,
        opciones.trabajos,
        mutaciones,
        lambda fila: preparar.contar_tokens(tokenizador, preparar.texto_de(fila)),
        inicio,
    )
    filas, quitadas = preparar.filtrar_con_validador(generar, filas, False)
    destino = CARPETA_SALIDA / SALIDA
    generar.escribir_jsonl(filas, destino)
    tokens = [preparar.contar_tokens(tokenizador, preparar.texto_de(f)) for f in filas]
    fuente = preparar.FUENTES["codigo"]
    entrada = {
        "repo": fuente["repo"],
        "revision": fuente["revision"],
        "licencia": fuente["licencia"],
        "archivos": list(fuente["archivos"]),
        "salida": destino.relative_to(RAIZ).as_posix(),
        "max_tokens_fila": MAX_TOKENS_FILA,
        "candidatas": len(candidatas),
        "examinadas": examinadas,
        "descartes": descartes,
        "quitadas_por_el_validador": quitadas,
        "filas": len(filas),
        "tokens": sum(tokens),
        "tokens_mediana": sorted(tokens)[len(tokens) // 2] if tokens else 0,
        "tokens_max": max(tokens) if tokens else 0,
        "fraccion_ingles": FRACCION_INGLES,
    }
    manifiesto = json.loads(MANIFIESTO.read_text(encoding="utf-8")) if MANIFIESTO.is_file() else {"fuentes": {}}
    manifiesto.setdefault("fuentes", {})["reparaciones"] = entrada
    MANIFIESTO.write_text(json.dumps(manifiesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[OK] {entrada['salida']}: {entrada['filas']} filas · {entrada['tokens']} tokens · mediana "
        f"{entrada['tokens_mediana']} · máx {entrada['tokens_max']} · {examinadas} examinadas"
    )
    print(f"descartes {descartes}")
    print(f"manifiesto en {MANIFIESTO.relative_to(RAIZ).as_posix()} · {time.time() - inicio:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
