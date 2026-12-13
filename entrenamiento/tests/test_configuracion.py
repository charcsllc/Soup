from pathlib import Path

import pytest

from motor.configuracion import RUTA_POR_DEFECTO, ConfiguracionInvalida, cargar_configuracion, desde_diccionario


def test_el_toml_del_repositorio_es_valido():
    cfg = cargar_configuracion(RUTA_POR_DEFECTO)
    assert cfg.modelo.repo_id == "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"
    assert cfg.datos.longitudes_candidatas[0] > cfg.datos.longitudes_candidatas[-1]
    assert cfg.salida == RUTA_POR_DEFECTO.parent / "salida"
    assert cfg.carpeta_fusionado == cfg.salida / "fusionado"
    assert "08_autogenerado" in cfg.datos.carpetas and cfg.lora.alpha == 2 * cfg.lora.r
    assert cfg.generacion.lote >= 1 and cfg.rechazo.max_por_problema <= cfg.rechazo.muestras
    assert cfg.carpeta_problemas == cfg.raiz / "_fuentes" / "08_autogenerado" / "problemas"
    assert cfg.carpeta_autogenerado == cfg.raiz / "08_autogenerado"


def test_las_secciones_de_generacion_y_rechazo_tienen_defaults_y_se_leen():
    cfg = desde_diccionario({"generacion": {"temperatura": 0.0, "pensar": True}, "rechazo": {"muestras": 8}})
    assert cfg.generacion.temperatura == 0.0 and cfg.generacion.pensar is True and cfg.generacion.max_nuevos == 1536
    assert cfg.rechazo.muestras == 8 and cfg.rechazo.max_por_problema == 2


def test_las_rutas_relativas_cuelgan_de_la_raiz(tmp_path: Path):
    cfg = desde_diccionario({"modelo": {"carpeta": "pesos"}, "salida": {"carpeta": "res"}}, raiz=tmp_path)
    assert cfg.modelo.carpeta == tmp_path / "pesos"
    assert cfg.salida == tmp_path / "res"


def test_las_rutas_absolutas_se_respetan(tmp_path: Path):
    cfg = desde_diccionario({"modelo": {"carpeta": str(tmp_path / "abs")}}, raiz=Path("/otra"))
    assert cfg.modelo.carpeta == tmp_path / "abs"


@pytest.mark.parametrize(
    "bruto, fragmento",
    [
        ({"datos": {"longitudes_candidatas": [1024, 2048]}}, "mayor a menor"),
        ({"datos": {"fraccion_validacion": 0.9}}, "fraccion_validacion"),
        ({"datos": {"max_filas_validacion": 0}}, "max_filas_validacion"),
        ({"datos": {"filas_largas": "ignorar"}}, "filas_largas"),
        ({"lora": {"r": 0}}, "[lora].r"),
        ({"entrenamiento": {"tasa_aprendizaje": 1.0}}, "tasa_aprendizaje"),
        ({"entrenamiento": {"trozo_cabeza": 8}}, "trozo_cabeza"),
        ({"modelo": {"cuantizar_4bit": "si"}}, "cuantizar_4bit"),
        ({"modelo": {"repo_id": "sin-barra"}}, "repo_id"),
        ({"gguf": {"tipo": "q2"}}, "[gguf].tipo"),
        ({"generacion": {"temperatura": 3.0}}, "[generacion].temperatura"),
        ({"generacion": {"top_p": 0.0}}, "[generacion].top_p"),
        ({"generacion": {"intentos_reparacion": 0}}, "intentos_reparacion"),
        ({"rechazo": {"muestras": 2, "max_por_problema": 3}}, "max_por_problema"),
        ({"rechazo": {"limite_problemas": 0}}, "limite_problemas"),
    ],
)
def test_valores_fuera_de_rango_fallan_con_mensaje_accionable(bruto: dict, fragmento: str):
    with pytest.raises(ConfiguracionInvalida, match=fragmento.replace("[", r"\[").replace("]", r"\]")):
        desde_diccionario(bruto)


def test_toml_invalido_informa_de_la_ruta(tmp_path: Path):
    ruta = tmp_path / "e.toml"
    ruta.write_text("[modelo\n", encoding="utf-8")
    with pytest.raises(ConfiguracionInvalida, match="TOML inválido"):
        cargar_configuracion(ruta)


def test_archivo_inexistente(tmp_path: Path):
    with pytest.raises(ConfiguracionInvalida, match="no existe"):
        cargar_configuracion(tmp_path / "no.toml")
