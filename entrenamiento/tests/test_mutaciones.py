"""Mutaciones de un token para los ejercicios de depuración del bloque 07."""

import ast
import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar():
    ruta = RAIZ / "_fuentes" / "07_datos_abiertos" / "_mutaciones.py"
    spec = importlib.util.spec_from_file_location("mutaciones", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


mutaciones = _cargar()

CODIGO = '''def mayor(xs, limite=10):
    """Devuelve el máximo menor o igual que el límite; -1 si no hay."""
    mejor = -1
    for x in xs:
        if x <= limite and x > mejor:  # comentario con <= que no debe tocarse
            mejor = x
        if mejor == limite:
            break
    return max(mejor, -1) + 0
'''


def test_cada_mutacion_cambia_un_solo_token_y_deja_codigo_valido():
    candidatas = mutaciones.mutaciones_posibles(CODIGO)
    assert candidatas, "debería haber mutaciones"
    for m in candidatas:
        mutado = mutaciones.aplicar(CODIGO, m)
        assert mutado != CODIGO
        ast.parse(mutado)
        assert mutaciones.linea_de(mutado, m.linea) != mutaciones.linea_de(CODIGO, m.linea)
        assert mutado.count("# comentario con <= que no debe tocarse") == 1
        # Solo cambia esa línea.
        distintas = [i for i, (a, b) in enumerate(zip(CODIGO.splitlines(), mutado.splitlines())) if a != b]
        assert distintas == [m.linea - 1]


def test_se_detectan_las_clases_esperadas():
    clases = {(m.clase, m.original, m.mutado) for m in mutaciones.mutaciones_posibles(CODIGO)}
    assert ("comparacion", "<=", "<") in clases
    assert ("comparacion", ">", ">=") in clases
    assert ("comparacion", "==", "!=") in clases
    assert ("logica", "and", "or") in clases
    assert ("constante", "10", "11") in clases
    assert ("constante", "1", "2") in clases  # el 1 de -1 (el signo es un operador unario)
    assert ("salto", "break", "continue") in clases
    assert ("nombre", "max", "min") in clases
    assert ("aritmetica", "+", "-") in clases


def test_no_toca_cadenas_formateadas_ni_constantes_raras():
    codigo = 'def f(n):\n    return f"{n + 1} ok" + str(0x10) + str(1_000)\n'
    clases = [(m.clase, m.original) for m in mutaciones.mutaciones_posibles(codigo)]
    assert ("constante", "1") not in clases  # el 1 está dentro de la f-string
    assert ("constante", "0x10") not in clases and ("constante", "1_000") not in clases
    assert ("aritmetica", "+") in clases  # el + que concatena las cadenas sí


def test_respeta_caracteres_de_varios_bytes():
    codigo = "def f(s):\n    return s == 'ñandú' and len(s) < 6\n"
    for m in mutaciones.mutaciones_posibles(codigo):
        mutado = mutaciones.aplicar(codigo, m)
        assert "ñandú" in mutado
        ast.parse(mutado)
    assert any(m.original == "<" and m.mutado == "<=" for m in mutaciones.mutaciones_posibles(codigo))


def test_codigo_invalido_no_tiene_mutaciones():
    assert mutaciones.mutaciones_posibles("def (:") == []
