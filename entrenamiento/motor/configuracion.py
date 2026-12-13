"""Lectura y validación de `entrenamiento.toml`. Solo biblioteca estándar."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent  # entrenamiento/
RUTA_POR_DEFECTO = RAIZ / "entrenamiento.toml"
OPCIONES_AUTO = ("auto", True, False)
MODOS_FILAS_LARGAS = ("truncar", "descartar")


class ConfiguracionInvalida(ValueError):
    """Un valor de entrenamiento.toml está fuera de rango o mal escrito."""


@dataclass(frozen=True)
class ConfigModelo:
    repo_id: str = "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"
    carpeta: Path = RAIZ / "modelos" / "base"
    cuantizar_4bit: str | bool = "auto"
    ple_en_gpu: str | bool = "auto"


@dataclass(frozen=True)
class ConfigDatos:
    carpetas: tuple[str, ...] = (
        "01_espanol",
        "02_programacion",
        "03_razonamiento",
        "04_frameworks",
        "05_sistemas",
        "07_datos_abiertos",
    )
    fraccion_validacion: float = 0.10
    max_filas_validacion: int = 400
    semilla: int = 1234
    filas_grpo_evaluacion: int = 10
    longitudes_candidatas: tuple[int, ...] = (2816, 2560, 2304, 2048, 1792, 1536, 1280, 1024)
    filas_largas: str = "truncar"


@dataclass(frozen=True)
class ConfigLora:
    r: int = 16
    alpha: int = 32
    dropout: float = 0.05
    modulos: tuple[str, ...] = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


@dataclass(frozen=True)
class ConfigEntrenamiento:
    epocas: int = 3
    tasa_aprendizaje: float = 1.5e-4
    calentamiento: float = 0.05
    acumulacion: int = 8
    decaimiento_pesos: float = 0.0
    norma_max_gradiente: float = 1.0
    guardar_cada: int = 50
    trozo_cabeza: int = 256
    semilla: int = 1234


@dataclass(frozen=True)
class ConfigGguf:
    activado: bool = False
    etiqueta_llama_cpp: str = "b11459"
    tipo: str = "bf16"


@dataclass(frozen=True)
class Configuracion:
    modelo: ConfigModelo = field(default_factory=ConfigModelo)
    datos: ConfigDatos = field(default_factory=ConfigDatos)
    lora: ConfigLora = field(default_factory=ConfigLora)
    entrenamiento: ConfigEntrenamiento = field(default_factory=ConfigEntrenamiento)
    salida: Path = RAIZ / "salida"
    gguf: ConfigGguf = field(default_factory=ConfigGguf)
    raiz: Path = RAIZ

    @property
    def carpeta_checkpoints(self) -> Path:
        return self.salida / "checkpoints"

    @property
    def carpeta_adaptador(self) -> Path:
        return self.salida / "adaptador"

    @property
    def carpeta_fusionado(self) -> Path:
        return self.salida / "fusionado"

    @property
    def registro(self) -> Path:
        return self.salida / "registro.jsonl"


def _exigir(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise ConfiguracionInvalida(mensaje)


def _ruta(raiz: Path, valor: str) -> Path:
    ruta = Path(valor)
    return ruta if ruta.is_absolute() else raiz / ruta


def _seccion(bruto: dict[str, Any], nombre: str) -> dict[str, Any]:
    seccion = bruto.get(nombre, {})
    _exigir(isinstance(seccion, dict), f"[{nombre}] debe ser una tabla")
    return seccion


def _modelo(seccion: dict[str, Any], raiz: Path) -> ConfigModelo:
    cfg = ConfigModelo(
        repo_id=seccion.get("repo_id", ConfigModelo.repo_id),
        carpeta=_ruta(raiz, seccion.get("carpeta", "modelos/base")),
        cuantizar_4bit=seccion.get("cuantizar_4bit", "auto"),
        ple_en_gpu=seccion.get("ple_en_gpu", "auto"),
    )
    _exigir("/" in cfg.repo_id, "[modelo].repo_id debe tener la forma organizacion/nombre")
    _exigir(cfg.cuantizar_4bit in OPCIONES_AUTO, '[modelo].cuantizar_4bit debe ser "auto", true o false')
    _exigir(cfg.ple_en_gpu in OPCIONES_AUTO, '[modelo].ple_en_gpu debe ser "auto", true o false')
    return cfg


def _datos(seccion: dict[str, Any]) -> ConfigDatos:
    cfg = ConfigDatos(
        carpetas=tuple(seccion.get("carpetas", ConfigDatos.carpetas)),
        fraccion_validacion=float(seccion.get("fraccion_validacion", ConfigDatos.fraccion_validacion)),
        max_filas_validacion=int(seccion.get("max_filas_validacion", ConfigDatos.max_filas_validacion)),
        semilla=int(seccion.get("semilla", ConfigDatos.semilla)),
        filas_grpo_evaluacion=int(seccion.get("filas_grpo_evaluacion", ConfigDatos.filas_grpo_evaluacion)),
        longitudes_candidatas=tuple(
            int(x) for x in seccion.get("longitudes_candidatas", ConfigDatos.longitudes_candidatas)
        ),
        filas_largas=seccion.get("filas_largas", ConfigDatos.filas_largas),
    )
    _exigir(len(cfg.carpetas) > 0, "[datos].carpetas no puede estar vacío")
    _exigir(0.0 <= cfg.fraccion_validacion < 0.5, "[datos].fraccion_validacion debe estar en [0, 0.5)")
    _exigir(cfg.max_filas_validacion >= 1, "[datos].max_filas_validacion debe ser al menos 1")
    _exigir(cfg.filas_grpo_evaluacion >= 0, "[datos].filas_grpo_evaluacion no puede ser negativo")
    _exigir(len(cfg.longitudes_candidatas) > 0, "[datos].longitudes_candidatas no puede estar vacío")
    _exigir(all(x >= 64 for x in cfg.longitudes_candidatas), "[datos].longitudes_candidatas: mínimo 64 tokens")
    _exigir(
        list(cfg.longitudes_candidatas) == sorted(cfg.longitudes_candidatas, reverse=True),
        "[datos].longitudes_candidatas debe ir de mayor a menor",
    )
    _exigir(cfg.filas_largas in MODOS_FILAS_LARGAS, f"[datos].filas_largas debe ser uno de {MODOS_FILAS_LARGAS}")
    return cfg


def _lora(seccion: dict[str, Any]) -> ConfigLora:
    cfg = ConfigLora(
        r=int(seccion.get("r", ConfigLora.r)),
        alpha=int(seccion.get("alpha", ConfigLora.alpha)),
        dropout=float(seccion.get("dropout", ConfigLora.dropout)),
        modulos=tuple(seccion.get("modulos", ConfigLora.modulos)),
    )
    _exigir(1 <= cfg.r <= 256, "[lora].r debe estar entre 1 y 256")
    _exigir(cfg.alpha >= 1, "[lora].alpha debe ser >= 1")
    _exigir(0.0 <= cfg.dropout < 1.0, "[lora].dropout debe estar en [0, 1)")
    _exigir(len(cfg.modulos) > 0, "[lora].modulos no puede estar vacío")
    return cfg


def _entrenamiento(seccion: dict[str, Any]) -> ConfigEntrenamiento:
    base = ConfigEntrenamiento()
    cfg = ConfigEntrenamiento(
        epocas=int(seccion.get("epocas", base.epocas)),
        tasa_aprendizaje=float(seccion.get("tasa_aprendizaje", base.tasa_aprendizaje)),
        calentamiento=float(seccion.get("calentamiento", base.calentamiento)),
        acumulacion=int(seccion.get("acumulacion", base.acumulacion)),
        decaimiento_pesos=float(seccion.get("decaimiento_pesos", base.decaimiento_pesos)),
        norma_max_gradiente=float(seccion.get("norma_max_gradiente", base.norma_max_gradiente)),
        guardar_cada=int(seccion.get("guardar_cada", base.guardar_cada)),
        trozo_cabeza=int(seccion.get("trozo_cabeza", base.trozo_cabeza)),
        semilla=int(seccion.get("semilla", base.semilla)),
    )
    _exigir(cfg.epocas >= 1, "[entrenamiento].epocas debe ser >= 1")
    _exigir(0.0 < cfg.tasa_aprendizaje < 0.1, "[entrenamiento].tasa_aprendizaje fuera de rango (0, 0.1)")
    _exigir(0.0 <= cfg.calentamiento < 1.0, "[entrenamiento].calentamiento debe estar en [0, 1)")
    _exigir(cfg.acumulacion >= 1, "[entrenamiento].acumulacion debe ser >= 1")
    _exigir(cfg.decaimiento_pesos >= 0.0, "[entrenamiento].decaimiento_pesos no puede ser negativo")
    _exigir(cfg.norma_max_gradiente > 0.0, "[entrenamiento].norma_max_gradiente debe ser > 0")
    _exigir(cfg.guardar_cada >= 1, "[entrenamiento].guardar_cada debe ser >= 1")
    _exigir(16 <= cfg.trozo_cabeza <= 4096, "[entrenamiento].trozo_cabeza debe estar entre 16 y 4096")
    return cfg


def _gguf(seccion: dict[str, Any]) -> ConfigGguf:
    cfg = ConfigGguf(
        activado=bool(seccion.get("activado", False)),
        etiqueta_llama_cpp=str(seccion.get("etiqueta_llama_cpp", ConfigGguf.etiqueta_llama_cpp)),
        tipo=str(seccion.get("tipo", ConfigGguf.tipo)),
    )
    _exigir(cfg.tipo in ("bf16", "f16", "f32", "q8_0"), '[gguf].tipo debe ser "bf16", "f16", "f32" o "q8_0"')
    return cfg


def desde_diccionario(bruto: dict[str, Any], raiz: Path = RAIZ) -> Configuracion:
    """Construye la configuración validada a partir del TOML ya analizado."""
    salida = _seccion(bruto, "salida")
    return Configuracion(
        modelo=_modelo(_seccion(bruto, "modelo"), raiz),
        datos=_datos(_seccion(bruto, "datos")),
        lora=_lora(_seccion(bruto, "lora")),
        entrenamiento=_entrenamiento(_seccion(bruto, "entrenamiento")),
        salida=_ruta(raiz, salida.get("carpeta", "salida")),
        gguf=_gguf(_seccion(bruto, "gguf")),
        raiz=raiz,
    )


def cargar_configuracion(ruta: Path = RUTA_POR_DEFECTO) -> Configuracion:
    """Lee `entrenamiento.toml` y falla pronto con un mensaje accionable si algo está mal."""
    if not ruta.is_file():
        raise ConfiguracionInvalida(f"no existe {ruta}")
    try:
        with open(ruta, "rb") as archivo:
            bruto = tomllib.load(archivo)
    except tomllib.TOMLDecodeError as exc:
        raise ConfiguracionInvalida(f"{ruta}: TOML inválido: {exc}") from exc
    return desde_diccionario(bruto, raiz=ruta.resolve().parent)
