from collections.abc import Sequence

from motor.ejecutor import ResultadoEjecucion, ejecutar
from motor.generacion import Respuesta, mensajes_codigo, mensajes_matematicas
from motor.resolver import MENSAJE_FALLO, TareaCodigo, resolver_codigo, resolver_matematicas, votar


class GeneradorGuionizado:
    """Devuelve respuestas preparadas por conversación, en orden, y recuerda lo que se le pidió."""

    def __init__(self, guion: dict[str, list[str]]):
        self.guion = {k: list(v) for k, v in guion.items()}
        self.peticiones: list[list[list[dict]]] = []

    def generar(self, conversaciones: Sequence[list[dict]], muestras: int = 1) -> list[list[Respuesta]]:
        self.peticiones.append([list(c) for c in conversaciones])
        salida = []
        for conversacion in conversaciones:
            clave = conversacion[0]["content"].split("\n")[0]
            salida.append([Respuesta(self.guion[clave].pop(0)) for _ in range(muestras)])
        return salida


def _tarea(enunciado: str) -> TareaCodigo:
    return TareaCodigo(mensajes_codigo(enunciado), ("assert suma(1, 2) == 3", "assert suma(-1, 1) == 0"))


def test_resolver_codigo_reintenta_con_el_fallo_y_para_al_acertar():
    generador = GeneradorGuionizado(
        {
            "Suma": [
                "```python\ndef suma(a, b):\n    return a - b\n```",
                "```python\ndef suma(a, b):\n    return a + b\n```",
            ],
            "Resta": ["```python\ndef suma(a, b):\n    return a + b\n```"],
        }
    )
    resultados = resolver_codigo(generador, [_tarea("Suma"), _tarea("Resta")], intentos=3, ejecutar_tests=ejecutar)
    assert [r.correcto for r in resultados] == [True, True]
    assert [r.intentos for r in resultados] == [2, 1]
    segunda_peticion = generador.peticiones[1]
    assert len(segunda_peticion) == 1  # solo la tarea fallida vuelve al modelo
    assert segunda_peticion[0][-1]["role"] == "user" and segunda_peticion[0][-1]["content"].startswith(
        MENSAJE_FALLO[:20]
    )
    assert "AssertionError" in segunda_peticion[0][-1]["content"]


def test_resolver_codigo_agota_los_intentos_y_reporta_el_ultimo_fallo():
    generador = GeneradorGuionizado({"Suma": ["sin código", "```python\ndef suma(a, b):\n    return 0\n```"]})
    (resultado,) = resolver_codigo(generador, [_tarea("Suma")], intentos=2)
    assert not resultado.correcto and resultado.intentos == 2 and "test 1" in resultado.detalle
    assert [m["role"] for m in resultado.conversacion] == ["user", "assistant", "user", "assistant"]


def test_resolver_codigo_acepta_una_ejecucion_inyectada():
    def siempre_ok(codigo: str, tests: Sequence[str]) -> ResultadoEjecucion:
        return ResultadoEjecucion("ok", len(tests), len(tests), "")

    generador = GeneradorGuionizado({"Suma": ["```python\nx = 1\n```"]})
    (resultado,) = resolver_codigo(generador, [_tarea("Suma")], intentos=1, ejecutar_tests=siempre_ok)
    assert resultado.correcto


def test_votar_elige_la_respuesta_mas_frecuente_en_forma_canonica():
    respuestas = [Respuesta("…\n#### 7/4"), Respuesta("\\boxed{\\frac{7}{4}}"), Respuesta("#### 2"), Respuesta("nada")]
    assert votar(respuestas) == ("7/4", 2)
    assert votar([Respuesta("nada")]) == ("", 0)


def test_resolver_matematicas_devuelve_la_muestra_que_coincide_con_el_voto():
    generador = GeneradorGuionizado({"¿Cuánto es 2 + 2?": ["#### 5", "Es 4.\n\n#### 4", "#### 4"]})
    (resultado,) = resolver_matematicas(generador, [mensajes_matematicas("¿Cuánto es 2 + 2?")], muestras=3)
    assert resultado.correcto and resultado.respuesta == "Es 4.\n\n#### 4" and resultado.intentos == 3
    assert "2/3" in resultado.detalle
