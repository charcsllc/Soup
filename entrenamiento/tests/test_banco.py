import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from motor.banco import (
    BANCOS,
    Problema,
    cargar_banco,
    evaluar_problemas,
    problemas_gsm8k,
    problemas_humaneval,
    problemas_math500,
    problemas_mbpp,
    ruta_local,
)
from motor.descontaminar import contaminaciones, huellas
from motor.generacion import Respuesta

RAIZ = Path(__file__).resolve().parent.parent
BANCOS_LOCALES = RAIZ / ".herramientas" / "bancos"


class GeneradorFijo:
    def __init__(self, texto_por_palabra: dict[str, str]):
        self.texto_por_palabra = texto_por_palabra

    def generar(self, conversaciones: Sequence[list[dict]], muestras: int = 1) -> list[list[Respuesta]]:
        salida = []
        for conversacion in conversaciones:
            pregunta = conversacion[0]["content"]
            texto = next(t for palabra, t in self.texto_por_palabra.items() if palabra in pregunta)
            salida.append([Respuesta(texto)] * muestras)
        return salida


def test_los_conversores_producen_problemas_con_verificador():
    (he,) = problemas_humaneval(
        [
            {
                "task_id": "HE/0",
                "prompt": 'from typing import List\n\ndef f(xs: List[int]) -> int:\n    """doc"""\n',
                "test": "def check(candidate):\n    assert candidate([1]) == 1\n",
                "entry_point": "f",
            }
        ]
    )
    assert he.tipo == "codigo" and he.preambulo == "from typing import List" and he.tests[0].endswith("check(f)")
    (mb,) = problemas_mbpp(
        [
            {
                "task_id": 3,
                "prompt": "Write f.",
                "test_imports": "[]",
                "test_list": '["assert f(1)==1", "assert f(2)==2"]',
            }
        ]
    )
    assert mb.tests == ("assert f(1)==1", "assert f(2)==2") and "assert f(1)==1" in mb.enunciado
    (g,) = problemas_gsm8k([{"question": "¿Cuánto?", "answer": "a = <<1+1=2>>2\n#### 1,200"}])
    assert g.respuesta == "1200" and g.tipo == "matematicas"
    m = problemas_math500(
        [
            {"problem": "p", "answer": "\\frac{1}{2}", "unique_id": "a"},
            {"problem": "q", "answer": "(1, 2)", "unique_id": "b"},
        ]
    )
    assert [p.id for p in m] == ["a"] and m[0].respuesta == "1/2"


def test_evaluar_problemas_corrige_codigo_y_matematicas():
    problemas = [
        Problema("mbpp", "1", "Write suma", "codigo", tests=("assert suma(1, 2) == 3",)),
        Problema("gsm8k", "2", "How much is 2 + 2?", "matematicas", respuesta="4"),
        Problema("gsm8k", "3", "How much is 3 + 3?", "matematicas", respuesta="6"),
    ]
    generador = GeneradorFijo(
        {"suma": "```python\ndef suma(a, b):\n    return a + b\n```", "2 + 2": "It is 4.\n\n#### 4", "3 + 3": "#### 7"}
    )
    resultado = evaluar_problemas(problemas, generador, intentos=1, muestras=1)
    assert resultado.aciertos == 2 and resultado.total == 3
    assert resultado.por_banco() == {"mbpp": (1, 1), "gsm8k": (1, 2)}
    assert "gsm8k 1/2" in resultado.describir()


def test_el_resultado_se_guarda_con_metadatos(tmp_path: Path):
    resultado = evaluar_problemas([], GeneradorFijo({}))
    resultado.guardar(tmp_path / "b.json", adaptador="x")
    datos = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert datos["adaptador"] == "x" and datos["total"] == 0


def test_huellas_y_contaminaciones():
    enunciado = "Janet's ducks lay 16 eggs per day. She eats three for breakfast every morning."
    assert len(huellas(enunciado)) > 1 and len(huellas("corto", 8)) == 1
    archivos = [
        (
            "01/a.jsonl",
            [
                {
                    "messages": [
                        {"role": "user", "content": "Otra cosa distinta sin relación alguna con patos"},
                        {"role": "assistant", "content": "x"},
                    ]
                },
                {"messages": [{"role": "user", "content": "Oye: " + enunciado}, {"role": "assistant", "content": "y"}]},
            ],
        ),
        ("03/g.jsonl", [{"instruction": enunciado.lower(), "input": "", "output": "#### 1"}]),
    ]
    encontradas = contaminaciones(archivos, [("gsm8k", "0", enunciado)])
    assert [(c.origen, c.indice, c.banco) for c in encontradas] == [
        ("01/a.jsonl", 1, "gsm8k"),
        ("03/g.jsonl", 0, "gsm8k"),
    ]


@pytest.mark.skipif(
    not all(ruta_local(n, BANCOS_LOCALES).is_file() for n in BANCOS),
    reason="bancos no descargados en .herramientas/bancos",
)
def test_los_bancos_descargados_se_cargan_con_los_tamanos_esperados():
    tamanos = {n: len(cargar_banco(n, BANCOS_LOCALES)) for n in BANCOS}
    assert tamanos["humaneval"] == 164 and tamanos["mbpp"] == 257 and tamanos["gsm8k"] == 1319
    assert 250 <= tamanos["math500"] <= 500
    assert len(cargar_banco("gsm8k", BANCOS_LOCALES, limite=5)) == 5
    with pytest.raises(ValueError, match="desconocido"):
        cargar_banco("otro", BANCOS_LOCALES)
