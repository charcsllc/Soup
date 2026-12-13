from pathlib import Path

import pytest
import torch

from motor.configuracion import ConfigModelo
from motor.generacion import (
    GeneradorHF,
    ParametrosGeneracion,
    Respuesta,
    mensajes_codigo,
    mensajes_matematicas,
    rellenar_a_la_izquierda,
    separar_pensamiento,
)
from motor.modelo import cargar_modelo, cargar_tokenizador

CPU = torch.device("cpu")


def test_separar_pensamiento_devuelve_canal_y_respuesta():
    texto = "<|channel>thought\nPienso un poco.\n<channel|>La respuesta es 4.<turn|>\n"
    assert separar_pensamiento(texto) == Respuesta("La respuesta es 4.", "Pienso un poco.")
    assert separar_pensamiento("Solo respuesta<turn|>") == Respuesta("Solo respuesta", None)
    assert separar_pensamiento("<|channel>thought\nsin cerrar") == Respuesta("", "sin cerrar")


def test_mensajes_de_prompt_llevan_la_indicacion_y_el_sistema_opcional():
    assert mensajes_matematicas("¿2+2?")[-1]["content"].endswith("`#### <respuesta>`.")
    assert mensajes_codigo("Suma dos números", sistema="S")[0] == {"role": "system", "content": "S"}
    assert "```python```" in mensajes_codigo("Suma dos números")[-1]["content"]


def test_rellenar_a_la_izquierda_alinea_por_la_derecha():
    ids, mascara = rellenar_a_la_izquierda([[1, 2, 3], [7]], 0)
    assert ids == [[1, 2, 3], [0, 0, 7]] and mascara == [[1, 1, 1], [0, 0, 1]]


def test_generador_hf_devuelve_muestras_por_conversacion(modelo_diminuto: Path):
    modelo = cargar_modelo(modelo_diminuto, ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=False), None, CPU)
    tokenizador = cargar_tokenizador(modelo_diminuto)
    generador = GeneradorHF(modelo, tokenizador, ParametrosGeneracion(max_nuevos=6, temperatura=0.9, lote=2))
    conversaciones = [
        mensajes_matematicas("¿Cuánto es 1 + 1?"),
        mensajes_codigo("Suma dos enteros"),
        mensajes_matematicas("x"),
    ]
    salida = generador.generar(conversaciones, muestras=2)
    assert len(salida) == 3 and all(len(s) == 2 for s in salida)
    assert all(isinstance(r, Respuesta) for s in salida for r in s)
    voraz = GeneradorHF(modelo, tokenizador, ParametrosGeneracion(max_nuevos=4, temperatura=0.0))
    assert len(voraz.generar(conversaciones[:1])[0]) == 1
    with pytest.raises(ValueError, match="temperatura 0"):
        voraz.generar(conversaciones[:1], muestras=2)
