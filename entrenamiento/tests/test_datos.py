import json
from pathlib import Path

import pytest

from motor.datos import (
    IGNORAR,
    INDICACION_VERIFICABLE,
    Ejemplo,
    Fila,
    ajustar_longitud,
    alpaca_a_mensajes,
    filas_que_caben,
    leer_carpetas,
    orden_de_epoca,
    preparar_ejemplos,
    repartir,
    tokenizar,
)

RAIZ = Path(__file__).resolve().parent.parent


def _escribir(ruta: Path, filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8")


def _chat(i: int) -> dict:
    return {
        "messages": [{"role": "user", "content": f"pregunta {i}"}, {"role": "assistant", "content": f"respuesta {i}"}]
    }


def _alpaca(i: int) -> dict:
    return {"instruction": f"problema {i}", "input": "", "output": f"solución\n\n#### {i}"}


def test_alpaca_se_convierte_en_dos_turnos_con_la_indicacion():
    mensajes = alpaca_a_mensajes({"instruction": "¿Cuánto es 2+2?", "input": "pista", "output": "4\n\n#### 4"})
    assert [m["role"] for m in mensajes] == ["user", "assistant"]
    assert mensajes[0]["content"] == "¿Cuánto es 2+2?\n\npista" + INDICACION_VERIFICABLE
    assert mensajes[1]["content"].endswith("#### 4")


def test_repartir_estratifica_por_archivo_y_reserva_el_grpo(tmp_path: Path):
    _escribir(tmp_path / "01_a" / "x.jsonl", [_chat(i) for i in range(20)])
    _escribir(tmp_path / "03_r" / "05_grpo_verificable.jsonl", [_alpaca(i) for i in range(40)])
    archivos = leer_carpetas(tmp_path, ["01_a", "03_r", "99_no_existe"], 10)
    particion = repartir(archivos, tmp_path, 0.1, 7, 10)
    assert len(particion.evaluacion_verificable) == 10
    assert [f["instruction"] for f in particion.evaluacion_verificable] == [f"problema {i}" for i in range(30, 40)]
    assert len(particion.validacion) == 2 + 3  # 10 % de 20 y de 30
    assert len(particion.entrenamiento) == 18 + 27
    origenes = {f.origen for f in particion.entrenamiento}
    assert origenes == {"01_a/x.jsonl", "03_r/05_grpo_verificable.jsonl"}
    assert all(
        f.mensajes[0]["content"].endswith(INDICACION_VERIFICABLE) for f in particion.entrenamiento if "grpo" in f.origen
    )


def test_repartir_es_determinista(tmp_path: Path):
    _escribir(tmp_path / "01_a" / "x.jsonl", [_chat(i) for i in range(30)])
    archivos = leer_carpetas(tmp_path, ["01_a"], 0)
    a = repartir(archivos, tmp_path, 0.1, 1, 0)
    b = repartir(archivos, tmp_path, 0.1, 1, 0)
    c = repartir(archivos, tmp_path, 0.1, 2, 0)
    assert [f.mensajes for f in a.entrenamiento] == [f.mensajes for f in b.entrenamiento]
    assert [f.mensajes for f in a.entrenamiento] != [f.mensajes for f in c.entrenamiento]


def test_repartir_recorta_la_validacion_y_devuelve_las_sobrantes_al_entrenamiento(tmp_path: Path):
    _escribir(tmp_path / "01_a" / "x.jsonl", [_chat(i) for i in range(100)])
    _escribir(tmp_path / "02_b" / "y.jsonl", [_chat(1000 + i) for i in range(100)])
    archivos = leer_carpetas(tmp_path, ["01_a", "02_b"], 0)
    sin_tope = repartir(archivos, tmp_path, 0.5, 3, 0)
    con_tope = repartir(archivos, tmp_path, 0.5, 3, 0, max_validacion=30)
    assert len(sin_tope.validacion) == 100 and len(sin_tope.entrenamiento) == 100
    assert len(con_tope.validacion) == 30 and len(con_tope.entrenamiento) == 170

    def preguntas(filas: list[Fila]) -> list[str]:
        return [f.mensajes[0]["content"] for f in filas]

    assert set(preguntas(con_tope.validacion)) <= set(preguntas(sin_tope.validacion))
    assert len(set(preguntas(con_tope.validacion + con_tope.entrenamiento))) == 200  # nada se pierde ni se repite
    otra_vez = repartir(archivos, tmp_path, 0.5, 3, 0, max_validacion=30)
    assert preguntas(otra_vez.validacion) == preguntas(con_tope.validacion)


def test_excluir_filas_quita_las_senaladas_por_origen_e_indice(tmp_path: Path):
    from motor.datos import excluir_filas

    _escribir(tmp_path / "01_a" / "x.jsonl", [_chat(i) for i in range(5)])
    _escribir(tmp_path / "02_b" / "y.jsonl", [_chat(10 + i) for i in range(2)])
    archivos = leer_carpetas(tmp_path, ["01_a", "02_b"], 0)
    limpios = excluir_filas(
        archivos, tmp_path, {("01_a/x.jsonl", 1), ("01_a/x.jsonl", 3), ("02_b/y.jsonl", 0), ("02_b/y.jsonl", 1)}
    )
    assert [(r.name, len(f)) for r, f in limpios] == [("x.jsonl", 3)]
    assert [f["messages"][0]["content"] for f in limpios[0][1]] == ["pregunta 0", "pregunta 2", "pregunta 4"]
    assert excluir_filas(archivos, tmp_path, set()) is archivos


def test_sin_jsonl_falla(tmp_path: Path):
    with pytest.raises(ValueError, match="ningún JSONL"):
        leer_carpetas(tmp_path, ["01_a"], 0)


def test_orden_de_epoca_es_permutacion_distinta_por_epoca():
    a, b = orden_de_epoca(50, 0, 3), orden_de_epoca(50, 1, 3)
    assert sorted(a) == list(range(50)) and sorted(b) == list(range(50))
    assert a != b
    assert orden_de_epoca(50, 0, 3) == a


def test_ajustar_longitud():
    ejemplo = Ejemplo((1, 2, 3, 4, 5, 6), (IGNORAR, IGNORAR, IGNORAR, 4, 5, 6), "x")
    assert ajustar_longitud(ejemplo, 6, "truncar") is ejemplo
    assert ajustar_longitud(ejemplo, 4, "descartar") is None
    truncado = ajustar_longitud(ejemplo, 4, "truncar")
    assert truncado is not None and truncado.input_ids == (1, 2, 3, 4) and truncado.tokens_asistente == 1
    assert ajustar_longitud(ejemplo, 3, "truncar") is None  # se quedaría sin tokens de asistente


def test_ajustar_longitud_nunca_corta_dentro_del_canal_de_pensamiento():
    # ids: usuario(1,2) · <|channel>=100 · pensamiento(7,8,9) · <channel|>=101 · respuesta(5) · <turn|>=106
    ids = (1, 2, 100, 7, 8, 9, 101, 5, 106)
    etiquetas = (IGNORAR, IGNORAR) + ids[2:]
    ejemplo = Ejemplo(ids, etiquetas, "r")
    assert ajustar_longitud(ejemplo, 5, "truncar") is None  # cortaría con el canal abierto
    recortado = ajustar_longitud(ejemplo, 8, "truncar")
    assert recortado is not None and recortado.input_ids[-1] == 5  # canal cerrado: se trunca como siempre


def test_alpaca_con_razonamiento_lo_lleva_al_turno_del_asistente():
    con = alpaca_a_mensajes({"instruction": "p", "input": "", "output": "#### 1", "reasoning": "pienso"})
    sin = alpaca_a_mensajes({"instruction": "p", "input": "", "output": "#### 1"})
    assert con[1]["reasoning"] == "pienso" and "reasoning" not in sin[1]


def test_tokenizar_con_razonamiento_activa_el_modo_de_pensamiento_y_lo_etiqueta(tokenizador):
    fila = Fila(
        (
            {"role": "user", "content": "¿Cuánto es 2 + 2?"},
            {"role": "assistant", "content": "Son 4.", "reasoning": "Sumo dos y dos y obtengo cuatro."},
        ),
        "r",
    )
    ejemplo = tokenizar(tokenizador, fila)
    assert 98 in ejemplo.input_ids  # <|think|> en el turno de sistema que añade la plantilla
    etiquetados = [ejemplo.etiquetas[i] for i in range(len(ejemplo.etiquetas)) if ejemplo.etiquetas[i] != IGNORAR]
    assert etiquetados[0] == 100 and 101 in etiquetados and etiquetados[-1] == 106
    texto = tokenizador.decode(etiquetados)
    assert texto.startswith("<|channel>thought\nSumo dos y dos") and texto.endswith("<channel|>Son 4.<turn|>")
    fila_sin = Fila((fila.mensajes[0], {"role": "assistant", "content": "Son 4."}), "s")
    sin_razonamiento = tokenizar(tokenizador, fila_sin)
    assert 98 not in sin_razonamiento.input_ids and 100 not in sin_razonamiento.input_ids


def test_tokenizar_marca_solo_al_asistente_y_su_cierre(tokenizador):
    fila = Fila(
        (
            {"role": "system", "content": "Eres breve."},
            {"role": "user", "content": "Hola"},
            {"role": "assistant", "content": "Buenas, ¿qué tal?"},
            {"role": "user", "content": "Bien"},
            {"role": "assistant", "content": "Me alegro."},
        ),
        "x",
    )
    ejemplo = tokenizar(tokenizador, fila)
    assert len(ejemplo.input_ids) == len(ejemplo.etiquetas)
    assert ejemplo.input_ids[0] == tokenizador.bos_token_id
    etiquetados = [i for i, e in enumerate(ejemplo.etiquetas) if e != IGNORAR]
    texto = tokenizador.decode([ejemplo.etiquetas[i] for i in etiquetados])
    assert texto == "Buenas, ¿qué tal?<turn|>Me alegro.<turn|>"
    # Los tokens etiquetados coinciden con los de entrada (sin desplazar: el desplazamiento lo hace la pérdida).
    assert all(ejemplo.etiquetas[i] == ejemplo.input_ids[i] for i in etiquetados)
    # Nada de la plantilla ni del usuario se aprende.
    decodificado_resto = tokenizador.decode(
        [ejemplo.input_ids[i] for i in range(len(ejemplo.input_ids)) if i not in etiquetados]
    )
    assert "Hola" in decodificado_resto and "Bien" in decodificado_resto and "Buenas" not in decodificado_resto


def test_filas_que_caben_salta_las_filas_cuyo_prompt_ya_desborda(tokenizador):
    larga = Fila(({"role": "user", "content": "palabra " * 400}, {"role": "assistant", "content": "sí"}), "larga")
    corta = Fila(({"role": "user", "content": "¿Cuánto es 2 + 2?"}, {"role": "assistant", "content": "4"}), "corta")
    assert filas_que_caben(tokenizador, [larga, corta, larga, corta, corta], 64, 2) == [corta, corta]
    with pytest.raises(ValueError, match="caben"):
        filas_que_caben(tokenizador, [larga, corta], 64, 2)


def test_preparar_ejemplos_sobre_los_datos_reales_mantiene_la_propiedad_de_prefijo(tokenizador):
    """Las filas reales del repositorio deben tokenizarse sin violar la propiedad de prefijo."""
    archivos = leer_carpetas(RAIZ, ["01_espanol", "03_razonamiento"], 10)
    particion = repartir(archivos, RAIZ, 0.0, 1, 10)
    ejemplos, resumen = preparar_ejemplos(tokenizador, particion.entrenamiento[:40], 4096, "descartar")
    assert resumen.ejemplos == 40 and resumen.descartados == 0
    assert all(e.tokens_asistente > 0 for e in ejemplos)
    assert all(e.etiquetas[-1] == IGNORAR for e in ejemplos)  # el salto de línea final de la plantilla no se aprende
    assert all(e.etiquetas[-2] == 106 for e in ejemplos)  # pero sí el <turn|> de cierre
