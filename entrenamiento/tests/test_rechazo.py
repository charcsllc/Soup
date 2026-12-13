import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from motor.generacion import Respuesta
from motor.rechazo import (
    Muestra,
    ProblemaRechazo,
    RegistroProblema,
    leer_problemas,
    leer_registros,
    muestrear,
    nombre_de_salida,
    seleccionar,
    verificar,
)

RAIZ = Path(__file__).resolve().parent.parent


def _validar_filas():
    spec = importlib.util.spec_from_file_location("generar_rechazo", RAIZ / "_fuentes" / "generar.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.validar_filas


validar_filas = _validar_filas()


class GeneradorFijo:
    def __init__(self, respuestas: dict[str, list[str]]):
        self.respuestas = respuestas

    def generar(self, conversaciones: Sequence[list[dict]], muestras: int = 1) -> list[list[Respuesta]]:
        salida = []
        for conversacion in conversaciones:
            clave = conversacion[0]["content"].split("\n")[0]
            textos = self.respuestas[clave]
            salida.append([Respuesta(textos[i % len(textos)]) for i in range(muestras)])
        return salida


def test_leer_problemas_exige_tipo_conocido_y_lee_todos_los_archivos(tmp_path: Path):
    (tmp_path / "a.jsonl").write_text(
        json.dumps({"id": "m1", "enunciado": "¿2+2?", "tipo": "matematicas", "respuesta": "4"}) + "\n", encoding="utf-8"
    )
    (tmp_path / "b.jsonl").write_text(
        json.dumps({"id": "c1", "enunciado": "Suma", "tipo": "codigo", "tests": ["assert suma(1, 1) == 2"]}) + "\n",
        encoding="utf-8",
    )
    problemas = leer_problemas(tmp_path)
    assert [p.id for p in problemas] == ["m1", "c1"] and problemas[1].tests == ("assert suma(1, 1) == 2",)
    (tmp_path / "c.jsonl").write_text(
        json.dumps({"id": "x", "enunciado": "e", "tipo": "otro"}) + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="tipo desconocido"):
        leer_problemas(tmp_path)
    with pytest.raises(ValueError, match="no hay problemas"):
        leer_problemas(tmp_path / "vacia")


def test_verificar_matematicas_y_codigo():
    mates = ProblemaRechazo("m", "¿2+2?", "matematicas", respuesta="4")
    assert verificar(mates, Respuesta("Son cuatro.\n\n#### 4"))[0]
    assert not verificar(mates, Respuesta("#### 5"))[0]
    codigo = ProblemaRechazo("c", "Suma", "codigo", tests=("assert suma(1, 1) == 2",))
    assert verificar(codigo, Respuesta("```python\ndef suma(a, b):\n    return a + b\n```"))[0]
    correcta, detalle = verificar(codigo, Respuesta("```python\ndef suma(a, b):\n    return 0\n```"))
    assert not correcta and "AssertionError" in detalle


def test_muestrear_anota_cada_problema_con_su_tasa():
    problemas = [
        ProblemaRechazo("m1", "¿2+2?", "matematicas", respuesta="4"),
        ProblemaRechazo("m2", "¿3+3?", "matematicas", respuesta="6"),
    ]
    generador = GeneradorFijo({"¿2+2?": ["#### 4", "#### 5"], "¿3+3?": ["#### 1"]})
    anotados: list[RegistroProblema] = []
    registros = muestrear(problemas, generador, muestras=4, anotar=anotados.append, lote=1)
    assert [r.tasa for r in registros] == [0.5, 0.0] and anotados == registros
    assert registros[0].muestras[0].correcta and not registros[0].muestras[1].correcta


def _registro(
    identificador: str, tipo: str, enunciado: str, respuesta: str, textos: list[tuple[str, bool]]
) -> RegistroProblema:
    return RegistroProblema(identificador, tipo, enunciado, respuesta, [Muestra(t, None, ok, "") for t, ok in textos])


def test_seleccionar_guarda_solo_los_aprendibles_sin_repetir_y_valida():
    registros = []
    for i in range(40):
        textos = [(f"Paso a paso.\n\n#### {i}", True), (f"Paso a paso.\n\n#### {i}", True), ("#### 0", False)]
        registros.append(_registro(f"m{i}", "matematicas", f"Problema {i}", str(i), textos))
    registros.append(_registro("dominado", "matematicas", "Fácil", "1", [("#### 1", True), ("#### 1", True)]))
    registros.append(_registro("imposible", "matematicas", "Difícil", "9", [("#### 1", False)]))
    registros.append(
        _registro("caja", "matematicas", "Con caja", "3", [("Así que \\boxed{3}.", True), ("#### 0", False)])
    )
    codigo = "```python\ndef f():\n    return 1\n```"
    for i in range(25):
        registros.append(
            _registro(f"c{i}", "codigo", f"Tarea {i}", "", [(codigo, True), (codigo + "\n", True), ("x", False)])
        )
    seleccion = seleccionar(registros, max_por_problema=2, validar=validar_filas)
    assert seleccion.problemas_totales == 68 and seleccion.dominados == 1 and seleccion.sin_resolver == 1
    assert seleccion.aprendibles == 66
    mates = seleccion.filas["matematicas"]
    assert len(mates) == 41  # 40 problemas con una solución distinta + la de la caja
    assert all(
        fila["output"].endswith(f"#### {fila['instruction'].split()[-1]}")
        for fila in mates
        if fila["instruction"] != "Con caja"
    )
    con_caja = next(f for f in mates if f["instruction"] == "Con caja")
    assert con_caja["output"].endswith("\\boxed{3}.\n\n#### 3")
    assert len(seleccion.filas["codigo"]) == 25  # las dos muestras correctas son el mismo texto normalizado
    assert seleccion.quitadas_por_el_validador == 0
    con_dominados = seleccionar(registros, 2, validar_filas, incluir_dominados=True)
    assert len(con_dominados.filas["matematicas"]) == 42


def test_seleccionar_pasa_por_el_validador_y_conserva_el_razonamiento():
    registros = [
        RegistroProblema(f"m{i}", "matematicas", f"P {i}", str(i), [Muestra(f"#### {i}", "pensé", True, "")])
        for i in range(35)
    ]
    registros.append(
        RegistroProblema("malo", "matematicas", "P 0", "0", [Muestra("<think>x</think>\n#### 0", None, True, "")])
    )
    for r in registros:
        r.muestras.append(Muestra("#### -1", None, False, ""))
    seleccion = seleccionar(registros, 1, validar_filas)
    assert seleccion.quitadas_por_el_validador >= 1
    assert all(f["reasoning"] == "pensé" for f in seleccion.filas["matematicas"])


def test_registros_van_y_vienen_de_jsonl(tmp_path: Path):
    registro = _registro("m1", "matematicas", "¿2+2?", "4", [("#### 4", True)])
    ruta = tmp_path / "muestras.jsonl"
    ruta.write_text(json.dumps(registro.a_dict()) + "\n", encoding="utf-8")
    leidos = leer_registros(ruta)
    assert leidos == [registro] and leer_registros(tmp_path / "no.jsonl") == []
    assert nombre_de_salida("matematicas", 1) == "01_grpo_rechazo_ronda1.jsonl"
    assert nombre_de_salida("codigo", 2) == "02_codigo_rechazo_ronda2.jsonl"
