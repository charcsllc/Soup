"""GRPO verificable generado por código: problemas de ingeniería con una única respuesta comprobable.

Las filas no están escritas a mano: `_generador_ingenieria.py` (en esta misma carpeta) construye cada
enunciado, su solución paso a paso y la respuesta final a partir de una semilla fija, con 89 familias
repartidas por turnos. Entre otras: cambios de base, bits, desbordamientos y orden de bytes; trazas de
programas, bucles, recursión, ensamblador, ordenación, montículos, pilas, programación dinámica y
precedencia de operadores; structs, registros de hardware, punto fijo, mapas de memoria, paginación y
cachés; fechas, calendario, zonas horarias, tiempo Unix y cron; permisos Unix, tuberías de shell, CIDR,
IPv6, TCP/HTTP/DNS, rendimiento de red y cachés HTTP; SQL (cardinalidad y consultas ejecutadas en SQLite),
índices B+, JSON, regex y cadenas; capacidad, Amdahl, tiempo de CPU, E/S, RAID, teoría de colas,
limitadores de tasa, reintentos, quórums, hashing consistente, relojes lógicos, colas de mensajes,
presupuestos de error (SLO), recursos de Kubernetes, filtros de Bloom y costes de nube; grafos de commits
de git, sistemas de construcción y CI, cobertura de ramas; combinatoria, conjuntos, probabilidad,
estadística, aritmética modular, matrices, grafos (MST, ciclos, órdenes topológicos), autómatas finitos,
IEEE 754, entropía, compresión y códigos de error; electrónica, baterías, microcontroladores, lógica
digital, planificación de tiempo real, multimedia, métricas de clasificación y tamaño de redes neuronales y
de modelos de lenguaje; y una metafamilia (`detectar_error`) que presenta una solución ajena con un paso
alterado y pide localizarlo. Cada respuesta se verifica por un segundo camino dentro del generador y otra
vez en `tests/test_generador_ingenieria.py`.

Formato alpaca, como `05_grpo_verificable.py`; las últimas `filas_grpo_evaluacion` filas del JSONL se
reservan para la evaluación verificable. Cambiar N_FILAS o SEMILLA cambia el dataset entero.

Regenerar:
    python3 -I entrenamiento/_fuentes/generar.py entrenamiento/_fuentes/03_razonamiento/06_grpo_ingenieria_generado.py
"""

import importlib.util
from pathlib import Path

N_FILAS = 6000
SEMILLA = 20261212


def _cargar_generador():
    ruta = Path(__file__).with_name("_generador_ingenieria.py")
    spec = importlib.util.spec_from_file_location("_generador_ingenieria", ruta)
    if spec is None or spec.loader is None:
        raise ImportError(f"no se pudo cargar {ruta}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ROWS = _cargar_generador().generar_filas(N_FILAS, SEMILLA)
