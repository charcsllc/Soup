"""GRPO verificable generado por código: problemas de ingeniería con una única respuesta comprobable.

Las filas no están escritas a mano: `_generador_ingenieria.py` (en esta misma carpeta) construye cada
enunciado, su solución paso a paso y la respuesta final a partir de una semilla fija, con 33 familias:
cambios de base, bits y desbordamientos, trazas de programas, structs y alineación, fechas, permisos
Unix, CIDR, capacidad y rendimiento, ley de Amdahl, combinatoria de pruebas, cardinalidad SQL, regex,
semántica de la división, semver, cachés LRU/FIFO, planificación de CPU, grafos, árboles binarios,
checksums, memoria paginada, electrónica, microcontroladores, UTF-8/Base64, lógica booleana, tablas
hash, recursión, rendimiento de red y disponibilidad. Cada respuesta se verifica por un segundo camino
dentro del generador y otra vez en `tests/test_generador_ingenieria.py`.

Formato alpaca, como `05_grpo_verificable.py`; las últimas `filas_grpo_evaluacion` filas del JSONL se
reservan para la evaluación verificable. Cambiar N_FILAS o SEMILLA cambia el dataset entero.

Regenerar:
    python3 -I entrenamiento/_fuentes/generar.py entrenamiento/_fuentes/03_razonamiento/06_grpo_ingenieria_generado.py
"""

import importlib.util
from pathlib import Path

N_FILAS = 480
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
