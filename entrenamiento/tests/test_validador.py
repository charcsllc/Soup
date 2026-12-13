"""Reglas de `_fuentes/generar.py` sobre el razonamiento nativo (campo `reasoning`)."""

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar_generar():
    ruta = RAIZ / "_fuentes" / "generar.py"
    spec = importlib.util.spec_from_file_location("generar_validador", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


generar = _cargar_generar()


def _chat(i: int, **ultimo: object) -> dict:
    asistente = {"role": "assistant", "content": f"respuesta {i}", **ultimo}
    return {"messages": [{"role": "user", "content": f"pregunta {i}"}, asistente]}


def _alpaca(i: int, **extra: object) -> dict:
    return {"instruction": f"problema {i}", "input": "", "output": f"solución\n\n#### {i}", **extra}


def _errores_de(fila: dict, es_grpo: bool = False) -> list[str]:
    relleno = [_alpaca(i) if es_grpo else _chat(i) for i in range(100, 140)]
    return [e for e in generar.validar_filas([fila] + relleno, es_grpo) if e.startswith("fila 1:")]


def test_el_razonamiento_en_el_ultimo_turno_es_valido():
    assert _errores_de(_chat(1, reasoning="Pienso: 1 + 1 = 2.")) == []
    assert _errores_de(_alpaca(1, reasoning="Primero sumo."), es_grpo=True) == []


def test_el_razonamiento_vacio_o_no_textual_se_rechaza():
    assert any("vacío" in e for e in _errores_de(_chat(1, reasoning="  ")))
    assert any("vacío" in e for e in _errores_de(_chat(1, reasoning=["a"])))


def test_el_razonamiento_fuera_del_ultimo_turno_se_rechaza():
    fila = {
        "messages": [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b", "reasoning": "pensé b"},
            {"role": "user", "content": "c"},
            {"role": "assistant", "content": "d", "reasoning": "pensé d"},
        ]
    }
    errores = _errores_de(fila)
    assert len(errores) == 1 and "sin ser el último turno" in errores[0]
    usuario_con_razonamiento = {"role": "user", "content": "a", "reasoning": "x"}
    fila_usuario = {"messages": [usuario_con_razonamiento, {"role": "assistant", "content": "b"}]}
    assert any("no puede llevar" in e for e in _errores_de(fila_usuario))


def test_el_razonamiento_no_admite_think_ni_tokens_de_control():
    assert any("<think>" in e for e in _errores_de(_chat(1, reasoning="<think>hola</think>")))
    assert any("tokens de control" in e for e in _errores_de(_chat(1, reasoning="abro <|channel>thought")))
    assert any("tokens de control" in e for e in _errores_de(_alpaca(1, reasoning="<turn|>"), es_grpo=True))
    assert any("TODO" in e for e in _errores_de(_chat(1, reasoning="TODO: terminar")))


def test_la_salida_alpaca_tampoco_admite_think():
    fila = _alpaca(1)
    fila["output"] = "<think>x</think>\n\n#### 1"
    assert any("<think>" in e for e in _errores_de(fila, es_grpo=True))


def test_las_estadisticas_cuentan_el_razonamiento_nativo():
    texto = generar._estadisticas([_chat(1, reasoning="r"), _chat(2), _alpaca(3, reasoning="r")])
    assert "2 con razonamiento nativo" in texto
