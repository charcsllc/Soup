import pytest

from motor.verificadores import (
    extraer_codigo,
    extraer_respuesta,
    respuesta_final,
    respuesta_sencilla,
    respuestas_coinciden,
    respuestas_equivalentes,
    ultimo_boxed,
    verificar_respuesta,
)


def test_extraer_respuesta_toma_la_ultima_linea_marcada():
    assert extraer_respuesta("paso 1\n#### 12\nrevisión\n#### 30 €\n") == "30 €"
    assert extraer_respuesta("sin marca") == ""


@pytest.mark.parametrize(
    "esperada, obtenida, resultado",
    [("30", "30,0", True), ("30 €", "30.00", True), ("30", "31", False), ("30", "", False), ("Sí", "sí", True)],
)
def test_respuestas_coinciden(esperada: str, obtenida: str, resultado: bool):
    assert respuestas_coinciden(esperada, obtenida) is resultado


@pytest.mark.parametrize(
    "bruta, esperada",
    [
        ("24", "24"),
        (" \\( -3.5 \\) ", "-3.5"),
        ("\\(\\frac{25}{24}\\)", "25/24"),
        ("-\\dfrac{7}{2}", "-7/2"),
        ("$7/4$", "7/4"),
        ("+12.", "12"),
        ("\\( 1 + \\sqrt{2} \\)", None),
        ("(0, 3)", None),
        ("\\frac{1}{0}", None),
        ("3/0", None),
        ("x > 2", None),
    ],
)
def test_respuesta_sencilla(bruta: str, esperada: str | None):
    assert respuesta_sencilla(bruta) == esperada


def test_ultimo_boxed_respeta_llaves_anidadas():
    assert ultimo_boxed("a \\boxed{1} y \\boxed{\\frac{3}{4}}.") == "\\frac{3}{4}"
    assert ultimo_boxed("sin caja") is None
    assert ultimo_boxed("\\boxed{abierta") is None


@pytest.mark.parametrize(
    "esperada, obtenida, resultado",
    [
        ("7/4", "\\frac{7}{4}", True),
        ("1.75", "7/4", True),
        ("-\\frac{1}{2}", "-0.5", True),
        ("7/4", "7/5", False),
        ("1,000", "1000", False),  # la coma se lee como decimal, igual que en el resto del motor
        ("abc", "ABC", True),
    ],
)
def test_respuestas_equivalentes_entiende_fracciones(esperada: str, obtenida: str, resultado: bool):
    assert respuestas_equivalentes(esperada, obtenida) is resultado


def test_respuesta_final_prefiere_la_linea_marcada_y_recurre_a_boxed():
    assert respuesta_final("… \\boxed{5}\n\n#### 6") == "6"
    assert respuesta_final("Therefore \\boxed{\\frac{1}{3}}.") == "\\frac{1}{3}"
    assert respuesta_final("nada") == ""
    assert verificar_respuesta("so the answer is \\boxed{0.5}", "1/2")
    assert not verificar_respuesta("so the answer is 0.5", "1/2")


def test_extraer_codigo_toma_el_ultimo_bloque_python():
    texto = "Primero:\n```python\nx = 1\n```\nLuego:\n```py\ndef f():\n    return 2\n```\nFin."
    assert extraer_codigo(texto) == "def f():\n    return 2"
    assert extraer_codigo("```bash\nls\n```") is None
    assert extraer_codigo("def g():\n    return 1\n") == "def g():\n    return 1"
    assert extraer_codigo("esto no es código: ¿verdad?") is None
    assert extraer_codigo("```python\n```") is None
