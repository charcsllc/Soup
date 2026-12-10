from pathlib import Path

import pytest

from motor.evaluar import ResultadoEvaluacion, Veredicto, extraer_respuesta, respuestas_coinciden


def test_extraer_respuesta_toma_la_ultima_linea_marcada():
    assert extraer_respuesta("paso 1\n#### 12\nrevisión\n#### 30 €\n") == "30 €"
    assert extraer_respuesta("sin marca") == ""


@pytest.mark.parametrize(
    "esperada, obtenida, resultado",
    [
        ("30", "30", True),
        ("30", "30,0", True),
        ("30 €", "30.00", True),
        ("3,5", "3.5", True),
        ("30", "31", False),
        ("30", "", False),
        ("Sí", "sí", True),
        ("x = 2", "x=2", False),
    ],
)
def test_respuestas_coinciden(esperada: str, obtenida: str, resultado: bool):
    assert respuestas_coinciden(esperada, obtenida) is resultado


def test_resultado_se_guarda_en_json(tmp_path: Path):
    resultado = ResultadoEvaluacion(
        1, 2, [Veredicto("p", "1", "1", True, "…#### 1"), Veredicto("q", "2", "3", False, "#### 3")]
    )
    ruta = tmp_path / "sub" / "e.json"
    resultado.guardar(ruta)
    assert ruta.is_file() and resultado.exactitud == 0.5
    assert '"aciertos": 1' in ruta.read_text(encoding="utf-8")
