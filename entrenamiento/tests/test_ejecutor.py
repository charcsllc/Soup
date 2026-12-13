import time

import pytest

from motor.ejecutor import ResultadoEjecucion, analizar, asertos_a_tests, ejecutar

SOLUCION = "def suma(a, b):\n    return a + b\n"


def test_codigo_correcto_supera_todos_los_tests():
    resultado = ejecutar(SOLUCION, ["assert suma(1, 2) == 3", "assert suma(-1, 1) == 0"])
    assert resultado == ResultadoEjecucion("ok", 2, 2, "")
    assert resultado.ok


def test_un_test_que_falla_se_describe_y_corta_la_cuenta():
    resultado = ejecutar(SOLUCION, ["assert suma(1, 2) == 3", "assert suma(2, 2) == 5", "assert suma(0, 0) == 0"])
    assert resultado.estado == "falla" and resultado.tests_superados == 1 and resultado.tests_total == 3
    assert "test 2" in resultado.detalle and "AssertionError" in resultado.detalle


def test_una_excepcion_en_un_test_cuenta_como_fallo_con_su_tipo():
    resultado = ejecutar(SOLUCION, ["assert suma(1, '2') == 3"])
    assert resultado.estado == "falla" and "TypeError" in resultado.detalle


def test_el_codigo_que_no_carga_es_un_error():
    resultado = ejecutar("def suma(a, b):\n    return a + c\n\nsuma(1, 2)\n", ["assert True"])
    assert resultado.estado == "error" and "NameError" in resultado.detalle


def test_el_tiempo_maximo_mata_los_bucles_infinitos():
    inicio = time.monotonic()
    resultado = ejecutar("while True:\n    pass\n", ["assert True"], tiempo_maximo=1.0)
    assert resultado.estado == "timeout" and time.monotonic() - inicio < 10


@pytest.mark.parametrize(
    "codigo, motivo",
    [
        ("import os\nos.system('ls')", "módulo prohibido: os"),
        ("from subprocess import run", "módulo prohibido: subprocess"),
        ("import urllib.request", "módulo prohibido: urllib"),
        ("x = open('a.txt')", "nombre prohibido: open"),
        ("y = eval('1+1')", "nombre prohibido: eval"),
        ("z = ().__class__.__bases__[0].__subclasses__()", "atributo prohibido: __"),
        ("def f(:\n  pass", "sintaxis"),
    ],
)
def test_el_analisis_estatico_rechaza_sin_ejecutar(codigo: str, motivo: str):
    assert (analizar(codigo) or "").startswith(motivo)
    resultado = ejecutar(codigo, ["assert True"])
    assert resultado.estado == "rechazado" and resultado.detalle.startswith(motivo)


def test_el_analisis_acepta_la_biblioteca_estandar_inofensiva():
    codigo = (
        "import math, re\nfrom collections import Counter\nfrom typing import List\n\n"
        "def f(xs: List[int]) -> int:\n    return sum(xs) + len(Counter(xs))\n"
    )
    assert analizar(codigo) is None
    assert ejecutar(codigo, ["assert f([1, 1, 2]) == 6"]).ok


def test_los_tests_tambien_pasan_por_el_analisis():
    resultado = ejecutar(SOLUCION, ["import os; assert suma(1, 1) == 2"])
    assert resultado.estado == "rechazado"


def test_la_salida_estandar_del_codigo_no_molesta():
    resultado = ejecutar("print('hola' * 1000)\n" + SOLUCION, ["print('x'); assert suma(1, 1) == 2"])
    assert resultado.ok


def test_sin_entrada_estandar_el_input_no_bloquea():
    resultado = ejecutar("x = 1\n", ["import sys; assert sys.stdin.read() == ''"])
    assert resultado.ok


def test_asertos_a_tests_antepone_el_preambulo():
    assert asertos_a_tests(["assert f(1) == 1\n", " ", "assert f(2) == 4"], "import math") == [
        "import math\nassert f(1) == 1",
        "import math\nassert f(2) == 4",
    ]
