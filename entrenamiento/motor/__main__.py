"""Punto de entrada: `python -m motor <orden>`. Orquesta; la lógica vive en los módulos."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .configuracion import RUTA_POR_DEFECTO, ConfiguracionInvalida, cargar_configuracion
from .registro import Registro


def construir_analizador() -> argparse.ArgumentParser:
    analizador = argparse.ArgumentParser(
        prog="python -m motor", description="Ajuste fino LoRA de Nemotron 3.5 Bolt E4B en 8 GB de VRAM."
    )
    analizador.add_argument("--config", type=Path, default=RUTA_POR_DEFECTO, help="ruta de entrenamiento.toml")
    ordenes = analizador.add_subparsers(dest="orden", required=True)
    todo = ordenes.add_parser(
        "todo", help="flujo completo e idempotente: autotest → descarga → datos → entrenar → evaluar → fusionar → gguf"
    )
    todo.add_argument("--saltar-autotest", action="store_true")
    ordenes.add_parser("diagnostico", help="GPU, versiones y disponibilidad de bitsandbytes")
    ordenes.add_parser("autotest", help="prueba de extremo a extremo con un modelo diminuto (CPU, < 1 min)")
    descargar = ordenes.add_parser("descargar", help="descarga el modelo base (reanudable)")
    descargar.add_argument("--solo-tokenizador", action="store_true")
    datos = ordenes.add_parser("validar-datos", help="valida los JSONL y mide tokens reales")
    datos.add_argument("--max-longitud", type=int, default=None)
    ordenes.add_parser("entrenar", help="entrena (o reanuda) el adaptador LoRA")
    evaluar = ordenes.add_parser("evaluar", help="pérdida de validación y evaluación verificable con un adaptador")
    evaluar.add_argument("--adaptador", type=Path, default=None, help="carpeta del adaptador (por defecto el mejor)")
    evaluar.add_argument("--etiqueta", default="despues")
    ordenes.add_parser("fusionar", help="fusiona el mejor adaptador en una copia del modelo base")
    ordenes.add_parser("gguf", help="exporta el modelo fusionado a GGUF (opcional, no verificado)")
    charlar = ordenes.add_parser("charlar", help="chat por consola con el modelo fusionado (o base + adaptador)")
    charlar.add_argument("--base", action="store_true", help="usar el modelo base sin adaptador")
    charlar.add_argument("--max-nuevos", type=int, default=1024)
    charlar.add_argument("--pensar", action="store_true", help="activar el modo de razonamiento nativo del modelo")
    banco = ordenes.add_parser(
        "banco", help="bancos externos (HumanEval, MBPP, GSM8K, MATH-500) corregidos ejecutando tests o comparando"
    )
    _opciones_de_pesos(banco)
    banco.add_argument("--bancos", default="humaneval,mbpp,gsm8k,math500", help="lista separada por comas")
    banco.add_argument("--limite", type=int, default=None, help="problemas por banco (por defecto todos)")
    banco.add_argument("--intentos", type=int, default=1, help="correcciones con los tests en código (1 = sin bucle)")
    banco.add_argument("--muestras", type=int, default=1, help="votos por problema de matemáticas (1 = sin votación)")
    banco.add_argument("--etiqueta", default=None, help="nombre del informe: salida/banco_<etiqueta>.json")
    ordenes.add_parser(
        "descontaminar", help="busca filas de entrenamiento que compartan 8-gramas con los bancos y las excluye"
    )
    rechazo = ordenes.add_parser(
        "rechazo", help="bucle de rechazo: muestrea soluciones, verifica y guarda las correctas en 08_autogenerado/"
    )
    _opciones_de_pesos(rechazo)
    rechazo.add_argument("--ronda", type=int, required=True, help="número de ronda (nombra los archivos de salida)")
    rechazo.add_argument("--muestras", type=int, default=None, help="soluciones por problema ([rechazo].muestras)")
    rechazo.add_argument("--limite", type=int, default=None, help="problemas a muestrear ([rechazo].limite_problemas)")
    resolver = ordenes.add_parser("resolver", help="resuelve un enunciado con tests ejecutados o votación por mayoría")
    _opciones_de_pesos(resolver)
    resolver.add_argument("enunciado", help="texto del problema (o @ruta para leerlo de un archivo)")
    resolver.add_argument("--tests", type=Path, default=None, help="archivo con un `assert` por línea: modo código")
    resolver.add_argument("--muestras", type=int, default=5, help="votos en modo matemáticas")
    resolver.add_argument("--intentos", type=int, default=None, help="reintentos en modo código")
    return analizador


def _opciones_de_pesos(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument("--base", action="store_true", help="usar el modelo base sin adaptador")
    subparser.add_argument("--adaptador", type=Path, default=None, help="carpeta del adaptador (por defecto el mejor)")
    subparser.add_argument("--pensar", action="store_true", help="activar el modo de razonamiento nativo del modelo")


def main(argv: list[str] | None = None) -> int:
    argumentos = construir_analizador().parse_args(argv)
    try:
        cfg = cargar_configuracion(argumentos.config)
    except ConfiguracionInvalida as exc:
        print(f"ERROR de configuración: {exc}", file=sys.stderr)
        return 2
    registro = Registro(ruta=cfg.registro)
    from . import flujo

    try:
        if argumentos.orden == "todo":
            flujo.ejecutar_todo(cfg, registro, saltar=("autotest",) if argumentos.saltar_autotest else ())
        elif argumentos.orden == "diagnostico":
            flujo.diagnostico(registro)
        elif argumentos.orden == "autotest":
            flujo.etapa_autotest(cfg, registro)
        elif argumentos.orden == "descargar":
            if argumentos.solo_tokenizador:
                registro.decir(f"tokenizador en {flujo.carpeta_tokenizador(cfg)}", "descargar")
            else:
                flujo.etapa_descargar(cfg, registro)
        elif argumentos.orden == "validar-datos":
            return 1 if flujo.validar_datos(cfg, registro, argumentos.max_longitud) else 0
        elif argumentos.orden == "entrenar":
            flujo.etapa_entrenar(cfg, registro)
        elif argumentos.orden == "evaluar":
            flujo.etapa_evaluar(cfg, registro, argumentos.adaptador, argumentos.etiqueta)
        elif argumentos.orden == "fusionar":
            flujo.etapa_fusionar(cfg, registro)
        elif argumentos.orden == "gguf":
            flujo.etapa_gguf(cfg, registro)
        elif argumentos.orden == "charlar":
            _charlar(cfg, argumentos.base, argumentos.max_nuevos, argumentos.pensar)
        elif argumentos.orden == "banco":
            flujo.etapa_banco(
                cfg,
                registro,
                bancos=tuple(b.strip() for b in argumentos.bancos.split(",") if b.strip()),
                limite=argumentos.limite,
                intentos=argumentos.intentos,
                muestras=argumentos.muestras,
                usar_base=argumentos.base,
                adaptador=argumentos.adaptador,
                pensar=argumentos.pensar,
                etiqueta=argumentos.etiqueta,
            )
        elif argumentos.orden == "descontaminar":
            flujo.descontaminar_datos(cfg, registro)
        elif argumentos.orden == "rechazo":
            flujo.etapa_rechazo(
                cfg,
                registro,
                ronda=argumentos.ronda,
                muestras=argumentos.muestras,
                limite=argumentos.limite,
                usar_base=argumentos.base,
                adaptador=argumentos.adaptador,
                pensar=argumentos.pensar,
            )
        elif argumentos.orden == "resolver":
            flujo.resolver_en_consola(
                cfg,
                registro,
                enunciado=argumentos.enunciado,
                tests=argumentos.tests,
                muestras=argumentos.muestras,
                intentos=argumentos.intentos,
                usar_base=argumentos.base,
                adaptador=argumentos.adaptador,
                pensar=argumentos.pensar,
            )
    except KeyboardInterrupt:
        registro.decir("interrumpido; vuelve a ejecutar el mismo comando para continuar donde se quedó")
        return 130
    except Exception as exc:  # noqa: BLE001 - el borde del programa traduce cualquier fallo en un mensaje y código de salida
        registro.error(f"{type(exc).__name__}: {exc}")
        return 1
    return 0


def _charlar(cfg, usar_base: bool, max_nuevos: int, pensar: bool) -> None:
    from . import flujo
    from .charlar import bucle

    modelo, tokenizador, descripcion = flujo.cargar_para_generar(cfg, usar_base, None)
    print(f"pesos: {descripcion} · {modelo.colocacion.describir()}")
    bucle(modelo, tokenizador, max_nuevos, pensar=pensar)


if __name__ == "__main__":
    sys.exit(main())
