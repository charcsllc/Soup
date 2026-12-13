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


def ruta_contaminacion(cfg: Configuracion) -> Path:
    return cfg.salida / "contaminacion.json"


def filas_contaminadas(cfg: Configuracion) -> set[tuple[str, int]]:
    """Las filas que `descontaminar` dejó anotadas; vacío si nunca se ejecutó."""
    ruta = ruta_contaminacion(cfg)
    if not ruta.is_file():
        return set()
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return {(c["origen"], int(c["indice"])) for c in datos.get("contaminaciones", [])}


def _particion(cfg: Configuracion, registro: Registro | None = None):
    from .datos import excluir_filas, leer_carpetas, repartir

    archivos = leer_carpetas(cfg.raiz, cfg.datos.carpetas, cfg.datos.filas_grpo_evaluacion)
    excluidas = filas_contaminadas(cfg)
    if excluidas:
        archivos = excluir_filas(archivos, cfg.raiz, excluidas)
        if registro is not None:
            registro.decir(
                f"{len(excluidas)} filas excluidas por coincidir con los bancos ({ruta_contaminacion(cfg)})", "datos"
            )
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
    particion = _particion(cfg, registro)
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


def cargar_para_generar(cfg: Configuracion, usar_base: bool, adaptador: Path | None) -> tuple[Any, Any, str]:
    """Modelo y tokenizador para generar: base, base + adaptador (el dado o el mejor) o el fusionado si existe."""
    from .charlar import carpeta_de_pesos
    from .modelo import cargar_con_adaptador, cargar_modelo, cargar_tokenizador

    if usar_base:
        return cargar_modelo(cfg.modelo.carpeta, cfg.modelo, None), cargar_tokenizador(cfg.modelo.carpeta), "base"
    if adaptador is None and carpeta_de_pesos(cfg.carpeta_fusionado, cfg.modelo.carpeta) == cfg.carpeta_fusionado:
        tokenizador = cargar_tokenizador(cfg.carpeta_fusionado)
        return cargar_modelo(cfg.carpeta_fusionado, cfg.modelo, None), tokenizador, "fusionado"
    adaptador = adaptador or mejor_adaptador(cfg)
    if not (adaptador / "adapter_config.json").is_file():
        raise FileNotFoundError(f"no hay adaptador en {adaptador}; entrena primero o usa --base")
    modelo = cargar_con_adaptador(cfg.modelo.carpeta, cfg.modelo, adaptador)
    return modelo, cargar_tokenizador(cfg.modelo.carpeta), f"base + {adaptador.name}"


def _generador(cfg: Configuracion, modelo: Any, tokenizador: Any, pensar: bool):
    from .generacion import GeneradorHF, ParametrosGeneracion

    g = cfg.generacion
    parametros = ParametrosGeneracion(g.max_nuevos, g.temperatura, g.top_p, g.lote, pensar or g.pensar)
    return GeneradorHF(modelo, tokenizador, parametros)


def _ejecucion_con_limite(cfg: Configuracion):
    from .ejecutor import ejecutar

    def ejecutar_tests(codigo: str, tests: Sequence[str]):
        return ejecutar(codigo, tests, tiempo_maximo=cfg.generacion.tiempo_maximo_tests)

    return ejecutar_tests


def etapa_banco(
    cfg: Configuracion,
    registro: Registro,
    bancos: Sequence[str],
    limite: int | None,
    intentos: int,
    muestras: int,
    usar_base: bool,
    adaptador: Path | None,
    pensar: bool,
    etiqueta: str | None,
) -> None:
    """Mide el modelo en bancos externos y guarda el informe en salida/banco_<etiqueta>.json."""
    from .banco import cargar_banco, evaluar_problemas

    problemas = []
    for nombre in bancos:
        cargados = cargar_banco(nombre, cfg.carpeta_bancos, limite)
        registro.decir(f"{nombre}: {len(cargados)} problemas", "banco")
        problemas += cargados
    modelo, tokenizador, descripcion = cargar_para_generar(cfg, usar_base, adaptador)
    registro.decir(
        f"pesos: {descripcion} · {modelo.colocacion.describir()} · intentos {intentos} · muestras {muestras}", "banco"
    )
    generador = _generador(cfg, modelo, tokenizador, pensar)
    resultado = evaluar_problemas(problemas, generador, intentos, muestras, _ejecucion_con_limite(cfg))
    etiqueta = etiqueta or descripcion.replace(" ", "").replace("+", "_")
    ruta = cfg.salida / f"banco_{etiqueta}.json"
    resultado.guardar(ruta, pesos=descripcion, intentos=intentos, muestras=muestras, pensar=pensar, bancos=list(bancos))
    registro.decir(f"{resultado.describir()} → {ruta}", "banco")
    registro.anotar(evento="banco", pesos=descripcion, aciertos=resultado.aciertos, total=resultado.total)


def descontaminar_datos(cfg: Configuracion, registro: Registro) -> int:
    """Anota en salida/contaminacion.json las filas que comparten 8-gramas con los bancos; entrenar las excluye."""
    from .banco import BANCOS, cargar_banco
    from .datos import leer_carpetas
    from .descontaminar import contaminaciones

    problemas = []
    for nombre in BANCOS:
        problemas += [(p.banco, p.id, p.enunciado) for p in cargar_banco(nombre, cfg.carpeta_bancos)]
    archivos = leer_carpetas(cfg.raiz, cfg.datos.carpetas, cfg.datos.filas_grpo_evaluacion)
    relativos = [(ruta.relative_to(cfg.raiz).as_posix(), filas) for ruta, filas in archivos]
    encontradas = contaminaciones(relativos, problemas)
    ruta = ruta_contaminacion(cfg)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        json.dumps(
            {"bancos": sorted(BANCOS), "contaminaciones": [c.__dict__ for c in encontradas]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    por_archivo: dict[str, int] = {}
    for c in encontradas:
        por_archivo[c.origen] = por_archivo.get(c.origen, 0) + 1
    for origen, n in sorted(por_archivo.items()):
        registro.decir(f"{origen}: {n} fila(s) coinciden con los bancos", "descontaminar")
    registro.decir(f"{len(encontradas)} filas anotadas en {ruta}; el entrenamiento las excluirá", "descontaminar")
    return len(encontradas)


def etapa_rechazo(
    cfg: Configuracion,
    registro: Registro,
    ronda: int,
    muestras: int | None,
    limite: int | None,
    usar_base: bool,
    adaptador: Path | None,
    pensar: bool,
) -> None:
    """Una ronda del bucle de rechazo: muestrea, verifica y escribe los JSONL de 08_autogenerado/. Reanudable."""
    from .rechazo import (
        leer_problemas,
        leer_registros,
        muestrear,
        nombre_de_salida,
        seleccionar,
    )

    muestras = muestras or cfg.rechazo.muestras
    limite = limite or cfg.rechazo.limite_problemas
    problemas = leer_problemas(cfg.carpeta_problemas)
    import random

    random.Random(f"{cfg.datos.semilla}:rechazo:{ronda}").shuffle(problemas)
    problemas = problemas[:limite]
    carpeta = cfg.salida / "rechazo" / f"ronda_{ronda}"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta_muestras = carpeta / "muestras.jsonl"
    hechos = leer_registros(ruta_muestras)
    ids_hechos = {r.id for r in hechos}
    pendientes = [p for p in problemas if p.id not in ids_hechos]
    registro.decir(
        f"ronda {ronda}: {len(problemas)} problemas · {len(hechos)} ya muestreados · {len(pendientes)} pendientes · "
        f"{muestras} muestras por problema",
        "rechazo",
    )
    if pendientes:
        modelo, tokenizador, descripcion = cargar_para_generar(cfg, usar_base, adaptador)
        registro.decir(f"pesos: {descripcion} · {modelo.colocacion.describir()}", "rechazo")
        generador = _generador(cfg, modelo, tokenizador, pensar)
        contador = {"n": len(hechos), "correctas": sum(sum(m.correcta for m in r.muestras) for r in hechos)}

        def anotar(r) -> None:
            with open(ruta_muestras, "a", encoding="utf-8") as archivo:
                archivo.write(json.dumps(r.a_dict(), ensure_ascii=False) + "\n")
            contador["n"] += 1
            contador["correctas"] += sum(m.correcta for m in r.muestras)
            if contador["n"] % 10 == 0:
                registro.decir(
                    f"{contador['n']}/{len(problemas)} problemas · {contador['correctas']} muestras correctas",
                    "rechazo",
                )

        muestrear(pendientes, generador, muestras, anotar, _ejecucion_con_limite(cfg), lote=cfg.generacion.lote * 4)
    registros = leer_registros(ruta_muestras)
    generar = _cargar_generar(cfg.raiz)
    seleccion = seleccionar(
        registros, cfg.rechazo.max_por_problema, generar.validar_filas, cfg.rechazo.incluir_dominados
    )
    cfg.carpeta_autogenerado.mkdir(parents=True, exist_ok=True)
    escritos = {}
    for tipo, filas in seleccion.filas.items():
        minimo = 30 if tipo == "matematicas" else 20
        destino = cfg.carpeta_autogenerado / nombre_de_salida(tipo, ronda)
        if len(filas) < minimo:
            registro.decir(
                f"{tipo}: solo {len(filas)} filas (mínimo {minimo}); no se escribe {destino.name}", "rechazo"
            )
            continue
        generar.escribir_jsonl(filas, destino)
        escritos[tipo] = {"archivo": destino.relative_to(cfg.raiz).as_posix(), "filas": len(filas)}
        registro.decir(f"{len(filas)} filas → {destino}", "rechazo")
    (carpeta / "estadisticas.json").write_text(
        json.dumps(
            {
                "ronda": ronda,
                "muestras_por_problema": muestras,
                "problemas": seleccion.problemas_totales,
                "aprendibles": seleccion.aprendibles,
                "dominados": seleccion.dominados,
                "sin_resolver": seleccion.sin_resolver,
                "quitadas_por_el_validador": seleccion.quitadas_por_el_validador,
                "tasa_media": sum(r.tasa for r in registros) / max(1, len(registros)),
                "escritos": escritos,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    registro.decir(seleccion.describir(), "rechazo")
    registro.decir(
        "siguiente paso: borra salida/adaptador/ y salida/checkpoints/ y vuelve a entrenar con los datos nuevos",
        "rechazo",
    )
    marcar(cfg, f"rechazo_{ronda}", ok=True, **escritos)


def resolver_en_consola(
    cfg: Configuracion,
    registro: Registro,
    enunciado: str,
    tests: Path | None,
    muestras: int,
    intentos: int | None,
    usar_base: bool,
    adaptador: Path | None,
    pensar: bool,
) -> None:
    """Resuelve un problema desde la línea de órdenes con el bucle de tests o la votación."""
    from .generacion import mensajes_codigo, mensajes_matematicas
    from .resolver import TareaCodigo, resolver_codigo, resolver_matematicas

    if enunciado.startswith("@"):
        enunciado = Path(enunciado[1:]).read_text(encoding="utf-8")
    modelo, tokenizador, descripcion = cargar_para_generar(cfg, usar_base, adaptador)
    registro.decir(f"pesos: {descripcion} · {modelo.colocacion.describir()}", "resolver")
    generador = _generador(cfg, modelo, tokenizador, pensar)
    if tests is not None:
        asertos = [linea for linea in tests.read_text(encoding="utf-8").splitlines() if linea.strip()]
        tarea = TareaCodigo(mensajes_codigo(enunciado), tuple(asertos))
        (resolucion,) = resolver_codigo(
            generador, [tarea], intentos or cfg.generacion.intentos_reparacion, _ejecucion_con_limite(cfg)
        )
    else:
        (resolucion,) = resolver_matematicas(generador, [mensajes_matematicas(enunciado)], muestras)
    if resolucion.razonamiento:
        print(f"--- razonamiento ---\n{resolucion.razonamiento}\n")
    print(f"--- respuesta ({'correcta' if resolucion.correcto else 'sin verificar'}; {resolucion.detalle}) ---")
    print(resolucion.respuesta)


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
