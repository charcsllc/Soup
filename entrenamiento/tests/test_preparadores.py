"""Partes puras de `_reparaciones.py` (ejercicios de depuración) y `_preparar_problemas.py` (bancos del bucle)."""

import collections
import importlib.util
import json
import random
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _cargar(ruta: Path):
    spec = importlib.util.spec_from_file_location(ruta.stem.lstrip("_"), ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


reparaciones = _cargar(RAIZ / "_fuentes" / "07_datos_abiertos" / "_reparaciones.py")
mutaciones = _cargar(RAIZ / "_fuentes" / "07_datos_abiertos" / "_mutaciones.py")
problemas = _cargar(RAIZ / "_fuentes" / "08_autogenerado" / "_preparar_problemas.py")
generar = _cargar(RAIZ / "_fuentes" / "generar.py")

CODIGO = "def mayor(xs):\n    mejor = xs[0]\n    for x in xs:\n        if x > mejor:\n            mejor = x\n    return mejor\n"  # noqa: E501
TESTS = ["assert mayor([1, 3, 2]) == 3", "assert mayor([5]) == 5", "assert mayor([-1, -2]) == -1"]


def test_describir_fallo_separa_aserto_y_excepcion():
    aserto, excepcion = reparaciones.describir_fallo("test 2 (assert mayor([5]) == 5) -> AssertionError")
    assert aserto == "assert mayor([5]) == 5" and excepcion == "AssertionError"
    assert reparaciones.describir_fallo("raro") == ("raro", "AssertionError")


def test_intentar_reparacion_produce_una_fila_verificada():
    motivos: collections.Counter = collections.Counter()
    fila = reparaciones.intentar_reparacion(
        "Return the largest element.", CODIGO, TESTS, mutaciones, random.Random(3), motivos
    )
    assert fila is not None and not motivos
    usuario, asistente = fila["messages"][0]["content"], fila["messages"][1]["content"]
    assert "```python" in usuario and "assert mayor" in usuario
    assert asistente.rstrip().endswith("```") and CODIGO.rstrip() in asistente
    assert "línea" in asistente.lower() or "line" in asistente.lower()
    assert not [e for e in generar.validar_filas([fila] * 20, False) if "duplicado" not in e]


def test_intentar_reparacion_descarta_lo_que_no_sirve():
    motivos: collections.Counter = collections.Counter()
    assert (
        reparaciones.intentar_reparacion("p", "import os\n", ["assert True"], mutaciones, random.Random(0), motivos)
        is None
    )
    assert (
        reparaciones.intentar_reparacion(
            "p", "def f():\n    return 1\n", ["assert f() == 2"], mutaciones, random.Random(0), motivos
        )
        is None
    )
    assert (
        reparaciones.intentar_reparacion(
            "p", "x = 'hola'\n", ["assert x == 'hola'"], mutaciones, random.Random(0), motivos
        )
        is None
    )
    assert set(motivos) == {
        "módulos prohibidos por el ejecutor",
        "el original no pasa sus tests aquí",
        "sin mutaciones posibles",
    }


def test_claves_usadas_lee_alpaca_y_chat(tmp_path: Path):
    a = tmp_path / "a.jsonl"
    a.write_text(
        json.dumps({"instruction": "  Hola   mundo ", "input": "", "output": "#### 1"})
        + "\n"
        + json.dumps({"messages": [{"role": "user", "content": "Otra"}, {"role": "assistant", "content": "x"}]})
        + "\n",
        encoding="utf-8",
    )
    assert problemas.claves_usadas([a, tmp_path / "no_existe.jsonl"]) == {"hola mundo", "otra"}


def test_textos_de_usuario_normaliza_el_primer_turno(tmp_path: Path):
    a = tmp_path / "a.jsonl"
    a.write_text(
        json.dumps({"messages": [{"role": "user", "content": "Problema:\n  Suma   dos\n```python\nx\n```"}]}) + "\n",
        encoding="utf-8",
    )
    assert problemas.textos_de_usuario(a) == ["problema: suma dos ```python x ```"]
    assert problemas.textos_de_usuario(tmp_path / "no_existe.jsonl") == []


def test_problemas_propios_excluye_las_filas_de_evaluacion():
    lista, recuento = problemas.problemas_propios()
    assert set(recuento) == set(problemas.PROPIOS)
    assert len(lista) == sum(recuento.values())
    assert all(p["tipo"] == "matematicas" and p["respuesta"] and p["id"].startswith("propio-") for p in lista)
    assert len({p["id"] for p in lista}) == len(lista)


def test_seleccionar_es_determinista():
    datos = [{"id": str(i)} for i in range(50)]
    assert problemas.seleccionar(datos, 5, "x") == problemas.seleccionar(datos, 5, "x")
    assert problemas.seleccionar(datos, 5, "x") != problemas.seleccionar(datos, 5, "y")


CARPETA_PROBLEMAS = RAIZ / "_fuentes" / "08_autogenerado" / "problemas"


@pytest.mark.skipif(not (CARPETA_PROBLEMAS / "manifiesto.json").is_file(), reason="bancos de problemas no generados")
def test_los_bancos_de_problemas_generados_son_coherentes():
    from motor.rechazo import leer_problemas

    lista = leer_problemas(CARPETA_PROBLEMAS)
    manifiesto = json.loads((CARPETA_PROBLEMAS / "manifiesto.json").read_text(encoding="utf-8"))
    assert len(lista) == sum(f["problemas"] for f in manifiesto["fuentes"].values())
    assert len({p.id for p in lista}) == len(lista)
    assert all(p.tests for p in lista if p.tipo == "codigo") and all(
        p.respuesta for p in lista if p.tipo == "matematicas"
    )
