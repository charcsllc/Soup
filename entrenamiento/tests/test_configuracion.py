from pathlib import Path

import pytest

from motor.configuracion import RUTA_POR_DEFECTO, ConfiguracionInvalida, cargar_configuracion, desde_diccionario


def test_el_toml_del_repositorio_es_valido():
    cfg = cargar_configuracion(RUTA_POR_DEFECTO)
    assert cfg.modelo.repo_id == "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"
    assert cfg.datos.longitudes_candidatas[0] > cfg.datos.longitudes_candidatas[-1]
    assert cfg.salida == RUTA_POR_DEFECTO.parent / "salida"
    assert cfg.carpeta_fusionado == cfg.salida / "fusionado"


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
