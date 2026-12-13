"""Etapas del flujo completo y su encadenado idempotente (`python -m motor todo`)."""

from __future__ import annotations

import importlib.util
import json
import platform
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import VERSION
from .configuracion import Configuracion
from .registro import Registro, formatear_bytes

CARPETA_TOKENIZADOR_LOCAL = Path(".herramientas") / "tokenizador"
ORDEN_ETAPAS = ("diagnostico", "autotest", "descargar", "validar_datos", "entrenar", "evaluar", "fusionar", "gguf")


def _marcadores(cfg: Configuracion) -> Path:
    return cfg.salida / "etapas.json"


def leer_marcadores(cfg: Configuracion) -> dict[str, Any]:
    ruta = _marcadores(cfg)
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.is_file() else {}


def marcar(cfg: Configuracion, etapa: str, **datos: Any) -> None:
    marcadores = leer_marcadores(cfg)
    marcadores[etapa] = {"version_motor": VERSION, **datos}
    _marcadores(cfg).parent.mkdir(parents=True, exist_ok=True)
    _marcadores(cfg).write_text(json.dumps(marcadores, indent=2, ensure_ascii=False), encoding="utf-8")


def diagnostico(registro: Registro) -> dict[str, Any]:
    import torch

    from .modelo import bitsandbytes_disponible

    datos: dict[str, Any] = {
        "python": platform.python_version(),
        "sistema": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "torch": torch.__version__,
        "cuda": torch.cuda.is_available(),
        "bitsandbytes": bitsandbytes_disponible(),
    }
    if torch.cuda.is_available():
        propiedades = torch.cuda.get_device_properties(0)
        datos["gpu"] = propiedades.name
        datos["vram_total"] = propiedades.total_memory
        registro.decir(
            f"GPU: {propiedades.name} · {formatear_bytes(propiedades.total_memory)} de VRAM · "
            f"CUDA {torch.version.cuda}",
            "diagnóstico",
        )
    else:
        registro.decir(
            "sin GPU CUDA: el motor funcionará en CPU (solo útil para el autotest y los tests)", "diagnóstico"
        )
    registro.decir(
        f"Python {datos['python']} · torch {datos['torch']} · "
        f"bitsandbytes {'disponible' if datos['bitsandbytes'] else 'no disponible'}",
        "diagnóstico",
    )
    return datos


def carpeta_tokenizador(cfg: Configuracion) -> Path:
    """El tokenizador real: el del modelo descargado o la copia ligera que se descarga primero."""
    if (cfg.modelo.carpeta / "tokenizer.json").is_file():
        return cfg.modelo.carpeta
    local = cfg.raiz / CARPETA_TOKENIZADOR_LOCAL
    if not (local / "tokenizer.json").is_file():
        from .descargar import descargar

        descargar(cfg.modelo.repo_id, local, solo_tokenizador=True)
    return local


def etapa_autotest(cfg: Configuracion, registro: Registro) -> None:
    from .autotest import ejecutar

    ejecutar(cfg.salida / "autotest", carpeta_tokenizador(cfg), cfg.raiz, registro)
    marcar(cfg, "autotest", ok=True)


def etapa_descargar(cfg: Configuracion, registro: Registro) -> None:
    from .descargar import descarga_completa, descargar

    if descarga_completa(cfg.modelo.carpeta):
        registro.decir(f"modelo ya descargado en {cfg.modelo.carpeta}", "descargar")
        return
    registro.decir(
        f"descargando {cfg.modelo.repo_id} (≈16 GB) en {cfg.modelo.carpeta}; se puede interrumpir y reanudar",
        "descargar",
    )
    descargar(cfg.modelo.repo_id, cfg.modelo.carpeta)
    registro.decir("descarga completa", "descargar")


def _cargar_generar(raiz: Path) -> Any:
    ruta = raiz / "_fuentes" / "generar.py"
    spec = importlib.util.spec_from_file_location("generar_datasets", ruta)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {ruta}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def validar_datos(cfg: Configuracion, registro: Registro, max_longitud: int | None = None) -> int:
    """Valida los JSONL con las reglas de generar.py y mide tokens reales. Devuelve el número de errores."""
    from .datos import Fila, leer_carpetas, tokenizar
    from .modelo import cargar_tokenizador

    generar = _cargar_generar(cfg.raiz)
    tokenizador = cargar_tokenizador(carpeta_tokenizador(cfg))
    archivos = leer_carpetas(cfg.raiz, cfg.datos.carpetas, cfg.datos.filas_grpo_evaluacion)
    limite = max_longitud or cfg.datos.longitudes_candidatas[-1]
    errores = 0
    longitudes_totales: list[int] = []
    registro.decir(f"{'archivo':52s} {'filas':>5s} {'mediana':>7s} {'máx':>5s} {'>' + str(limite):>6s}", "datos")
    for ruta, filas in archivos:
        problemas = generar.validar_filas(filas, generar_es_grpo(ruta))
        if problemas:
            errores += len(problemas)
            registro.error(
                f"{ruta.relative_to(cfg.raiz)}: {len(problemas)} problema(s); el primero: {problemas[0]}", "datos"
            )
            continue
        longitudes = [len(tokenizar(tokenizador, Fila(tuple(_mensajes(f)), ruta.name)).input_ids) for f in filas]
        longitudes_totales += longitudes
        exceden = sum(n > limite for n in longitudes)
        registro.decir(
            f"{str(ruta.relative_to(cfg.raiz)):52s} {len(filas):5d} {int(statistics.median(longitudes)):7d} "
            f"{max(longitudes):5d} {exceden:6d}",
            "datos",
        )
    if longitudes_totales:
        registro.decir(
            f"total {len(longitudes_totales)} filas · {sum(longitudes_totales)} tokens · "
            f"mediana {int(statistics.median(longitudes_totales))} · máx {max(longitudes_totales)}",
            "datos",
        )
    return errores


def generar_es_grpo(ruta: Path) -> bool:
    return "grpo" in ruta.stem


def _mensajes(fila: dict) -> list[dict]:
    from .datos import alpaca_a_mensajes

    return fila["messages"] if "messages" in fila else alpaca_a_mensajes(fila)


def etapa_validar_datos(cfg: Configuracion, registro: Registro) -> None:
    errores = validar_datos(cfg, registro)
    if errores:
        raise RuntimeError(
            f"los datos tienen {errores} problema(s); corrígelos en _fuentes/ y regenera con generar.py --todo"
        )
    marcar(cfg, "validar_datos", ok=True)


def _particion(cfg: Configuracion):
    from .datos import leer_carpetas, repartir

    archivos = leer_carpetas(cfg.raiz, cfg.datos.carpetas, cfg.datos.filas_grpo_evaluacion)
    return repartir(
        archivos,
        cfg.raiz,
        cfg.datos.fraccion_validacion,
        cfg.datos.semilla,
        cfg.datos.filas_grpo_evaluacion,
        cfg.datos.max_filas_validacion,
    )


def etapa_entrenar(cfg: Configuracion, registro: Registro) -> None:
    import torch

    from .datos import preparar_ejemplos
    from .entrenar import entrenar, perdida_de_validacion, sondear_longitud
    from .evaluar import evaluar_verificable
    from .modelo import cargar_modelo, cargar_tokenizador, resumen_parametros

    if (cfg.carpeta_adaptador / "adapter_config.json").is_file():
        registro.decir(
            f"ya existe el adaptador final en {cfg.carpeta_adaptador}; borra esa carpeta para reentrenar", "entrenar"
        )
        return
    tokenizador = cargar_tokenizador(cfg.modelo.carpeta)
    particion = _particion(cfg)
    registro.decir(
        f"{len(particion.entrenamiento)} filas de entrenamiento · {len(particion.validacion)} de validación · "
        f"{len(particion.evaluacion_verificable)} verificables reservadas",
        "datos",
    )
    modelo = cargar_modelo(cfg.modelo.carpeta, cfg.modelo, cfg.lora)
    registro.decir(
        f"{modelo.informe} · {modelo.colocacion.describir()} · {resumen_parametros(modelo.completo)}", "modelo"
    )
    sonda = sondear_longitud(modelo, cfg.datos.longitudes_candidatas, cfg.entrenamiento.trozo_cabeza, registro)
    ejemplos, resumen = preparar_ejemplos(
        tokenizador, particion.entrenamiento, sonda.max_longitud, cfg.datos.filas_largas
    )
    validacion, resumen_val = preparar_ejemplos(
        tokenizador, particion.validacion, sonda.max_longitud, cfg.datos.filas_largas
    )
    registro.decir(f"max_longitud={sonda.max_longitud} · entrenamiento: {resumen} · validación: {resumen_val}", "datos")
    ruta_antes = cfg.salida / "evaluacion_antes.json"
    if not ruta_antes.is_file() and not (cfg.carpeta_checkpoints / "ultimo" / "estado.pt").is_file():
        perdida = perdida_de_validacion(modelo, validacion, cfg.entrenamiento.trozo_cabeza)
        resultado = evaluar_verificable(modelo, tokenizador, particion.evaluacion_verificable)
        resultado.guardar(ruta_antes)
        registro.decir(
            f"antes de entrenar: pérdida de validación {perdida:.4f} · "
            f"verificables {resultado.aciertos}/{resultado.total}",
            "evaluar",
        )
        registro.anotar(
            evento="evaluacion_antes", perdida_validacion=perdida, aciertos=resultado.aciertos, total=resultado.total
        )
    entrenar(cfg, modelo, ejemplos, validacion, sonda.max_longitud, registro, sonda.segundos_por_token)
    marcar(cfg, "entrenar", ok=True, max_longitud=sonda.max_longitud)
    del modelo
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def mejor_adaptador(cfg: Configuracion) -> Path:
    mejor = cfg.salida / "adaptador_mejor"
    return mejor if (mejor / "adapter_config.json").is_file() else cfg.carpeta_adaptador


def etapa_evaluar(
    cfg: Configuracion, registro: Registro, adaptador: Path | None = None, etiqueta: str = "despues"
) -> None:
    from .datos import preparar_ejemplos
    from .entrenar import perdida_de_validacion
    from .evaluar import evaluar_verificable
    from .modelo import cargar_con_adaptador, cargar_tokenizador

    ruta = cfg.salida / f"evaluacion_{etiqueta}.json"
    if ruta.is_file() and adaptador is None:
        registro.decir(f"ya existe {ruta}", "evaluar")
        return
    adaptador = adaptador or mejor_adaptador(cfg)
    tokenizador = cargar_tokenizador(cfg.modelo.carpeta)
    particion = _particion(cfg)
    modelo = cargar_con_adaptador(cfg.modelo.carpeta, cfg.modelo, adaptador)
    max_longitud = leer_marcadores(cfg).get("entrenar", {}).get("max_longitud", cfg.datos.longitudes_candidatas[-1])
    validacion, _ = preparar_ejemplos(tokenizador, particion.validacion, max_longitud, cfg.datos.filas_largas)
    perdida = perdida_de_validacion(modelo, validacion, cfg.entrenamiento.trozo_cabeza)
    resultado = evaluar_verificable(modelo, tokenizador, particion.evaluacion_verificable)
    resultado.guardar(ruta)
    registro.decir(
        f"con {adaptador.name}: pérdida de validación {perdida:.4f} · "
        f"verificables {resultado.aciertos}/{resultado.total} → {ruta}",
        "evaluar",
    )
    registro.anotar(
        evento=f"evaluacion_{etiqueta}",
        adaptador=str(adaptador),
        perdida_validacion=perdida,
        aciertos=resultado.aciertos,
        total=resultado.total,
    )
    marcar(cfg, "evaluar", ok=True, perdida_validacion=perdida, aciertos=resultado.aciertos, total=resultado.total)


def etapa_fusionar(cfg: Configuracion, registro: Registro) -> None:
    from .fusionar import fusionar

    if (cfg.carpeta_fusionado / "config.json").is_file():
        registro.decir(f"ya existe el modelo fusionado en {cfg.carpeta_fusionado}", "fusionar")
        return
    adaptador = mejor_adaptador(cfg)
    registro.decir(f"fusionando {adaptador.name} en una copia de {cfg.modelo.carpeta} (≈16 GB de disco)", "fusionar")
    informe = fusionar(cfg.modelo.carpeta, adaptador, cfg.carpeta_fusionado, cfg.modelo.repo_id)
    registro.decir(
        f"{informe.tensores_parcheados} tensores parcheados · {informe.archivos_copiados} archivos · "
        f"listo en {cfg.carpeta_fusionado}",
        "fusionar",
    )
    marcar(cfg, "fusionar", ok=True, adaptador=str(adaptador))


def etapa_gguf(cfg: Configuracion, registro: Registro) -> None:
    from .gguf import exportar

    if not cfg.gguf.activado:
        registro.decir("exportación GGUF desactivada en entrenamiento.toml ([gguf].activado = false)", "gguf")
        return
    destino = cfg.salida / "gguf" / f"nemotron-3.5-bolt-e4b-afinado-{cfg.gguf.tipo}.gguf"
    if destino.is_file():
        registro.decir(f"ya existe {destino}", "gguf")
        return
    registro.decir("exportando a GGUF con llama.cpp (etapa no verificada en el desarrollo del motor)", "gguf")
    exportar(cfg.carpeta_fusionado, destino, cfg.raiz / "llama.cpp", cfg.gguf.etiqueta_llama_cpp, cfg.gguf.tipo)
    registro.decir(f"GGUF escrito en {destino}", "gguf")
    marcar(cfg, "gguf", ok=True)


def ejecutar_todo(cfg: Configuracion, registro: Registro, saltar: Sequence[str] = ()) -> None:
    marcadores = leer_marcadores(cfg)
    diagnostico(registro)
    if "autotest" not in saltar and marcadores.get("autotest", {}).get("version_motor") != VERSION:
        etapa_autotest(cfg, registro)
    else:
        registro.decir("autotest ya superado con esta versión del motor", "autotest")
    etapa_descargar(cfg, registro)
    etapa_validar_datos(cfg, registro)
    etapa_entrenar(cfg, registro)
    etapa_evaluar(cfg, registro)
    etapa_fusionar(cfg, registro)
    etapa_gguf(cfg, registro)
    registro.decir(f"flujo completo. Modelo fusionado: {cfg.carpeta_fusionado} · chat: python -m motor charlar", "fin")


def salir_con_error(mensaje: str) -> None:
    print(f"ERROR: {mensaje}", file=sys.stderr)
    raise SystemExit(1)
