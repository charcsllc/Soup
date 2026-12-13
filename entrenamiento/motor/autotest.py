"""Autotest de extremo a extremo con el modelo diminuto: carga, entrenamiento, reanudación, evaluación y fusión.

Se ejecuta en CPU en menos de un minuto y usa unas pocas filas reales del dataset. Falla con una
excepción clara si cualquier pieza del motor deja de encajar con las versiones instaladas.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import torch

from .configuracion import ConfigDatos, ConfigEntrenamiento, ConfigLora, ConfigModelo, Configuracion
from .datos import Particion, Tokenizador, filas_que_caben, leer_carpetas, preparar_ejemplos, repartir
from .diminuto import crear_modelo_diminuto
from .entrenar import entrenar, perdida_de_validacion
from .evaluar import evaluar_verificable
from .fusionar import fusion_de_referencia, fusionar
from .modelo import bitsandbytes_disponible, cargar_modelo, cargar_tokenizador
from .registro import Registro

FILAS_ENTRENAMIENTO = 6
FILAS_VALIDACION = 2
MAX_LONGITUD = 256
TOKENS_COMPARADOS = 48
TOLERANCIA_LOGITS = 1e-3  # la referencia se redondea a bf16 igual que el checkpoint fusionado
EFECTO_MINIMO_ADAPTADOR = 1e-2  # y el adaptador fusionado tiene que notarse frente al base


class AutotestFallido(RuntimeError):
    pass


def _exigir(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise AutotestFallido(mensaje)


def _configuracion(carpeta: Path, base: Path, cuantizar: bool) -> Configuracion:
    return Configuracion(
        modelo=ConfigModelo(carpeta=base, cuantizar_4bit=cuantizar, ple_en_gpu=False),
        datos=ConfigDatos(longitudes_candidatas=(MAX_LONGITUD,), filas_largas="truncar", filas_grpo_evaluacion=2),
        lora=ConfigLora(r=4, alpha=8, dropout=0.0),
        entrenamiento=ConfigEntrenamiento(
            epocas=2, acumulacion=2, guardar_cada=2, trozo_cabeza=64, tasa_aprendizaje=1e-3, calentamiento=0.1
        ),
        salida=carpeta / "salida",
        raiz=carpeta,
    )


def particion_del_autotest(raiz_datos: Path, cfg: Configuracion, tokenizador: Tokenizador) -> Particion:
    """Pocas filas reales que caben en MAX_LONGITUD sin truncar, elegidas de la mezcla determinista.

    Filtrar por longitud real evita que el autotest dependa de qué filas largas caen al principio
    cuando el dataset crece o cambia.
    """
    archivos = leer_carpetas(raiz_datos, ("03_razonamiento", "01_espanol"), cfg.datos.filas_grpo_evaluacion)
    particion = repartir(archivos, raiz_datos, 0.0, cfg.datos.semilla, cfg.datos.filas_grpo_evaluacion)
    filas = filas_que_caben(tokenizador, particion.entrenamiento, MAX_LONGITUD, FILAS_ENTRENAMIENTO + FILAS_VALIDACION)
    return Particion(filas[:FILAS_ENTRENAMIENTO], filas[FILAS_ENTRENAMIENTO:], particion.evaluacion_verificable[:2])


def _logits(modelo_hf: torch.nn.Module, ids: torch.Tensor) -> torch.Tensor:
    with torch.no_grad():
        return modelo_hf(input_ids=ids).logits.float()


def ejecutar(
    carpeta_trabajo: Path,
    carpeta_tokenizador: Path,
    raiz_datos: Path,
    registro: Registro,
    dispositivo: torch.device | None = None,
) -> None:
    from transformers import AutoModelForCausalLM

    if carpeta_trabajo.exists():
        shutil.rmtree(carpeta_trabajo)
    carpeta_trabajo.mkdir(parents=True)
    base = crear_modelo_diminuto(carpeta_trabajo / "base", carpeta_tokenizador)
    cuantizar = bitsandbytes_disponible()
    cfg = _configuracion(carpeta_trabajo, base, cuantizar)
    registro.decir(
        f"modelo diminuto creado en {base} · NF4={'sí' if cuantizar else 'no (sin bitsandbytes)'}", "autotest"
    )

    tokenizador = cargar_tokenizador(base)
    particion = particion_del_autotest(raiz_datos, cfg, tokenizador)
    ejemplos, resumen = preparar_ejemplos(tokenizador, particion.entrenamiento, MAX_LONGITUD, "truncar")
    validacion, _ = preparar_ejemplos(tokenizador, particion.validacion, MAX_LONGITUD, "truncar")
    _exigir(
        len(ejemplos) == FILAS_ENTRENAMIENTO
        and resumen.truncados == 0
        and resumen.descartados == 0
        and all(e.tokens_asistente > 0 for e in ejemplos),
        f"datos mal preparados: {resumen}",
    )
    registro.decir(f"datos: {resumen}", "autotest")

    modelo = cargar_modelo(base, cfg.modelo, cfg.lora, dispositivo)
    registro.decir(f"carga: {modelo.informe} · {modelo.colocacion.describir()}", "autotest")
    antes = perdida_de_validacion(modelo, validacion, cfg.entrenamiento.trozo_cabeza)

    entrenar(cfg, modelo, ejemplos, validacion, MAX_LONGITUD, registro)
    despues = perdida_de_validacion(modelo, validacion, cfg.entrenamiento.trozo_cabeza)
    _exigir((cfg.carpeta_checkpoints / "ultimo" / "estado.pt").is_file(), "no se guardó el checkpoint reanudable")
    _exigir((cfg.carpeta_adaptador / "adapter_model.safetensors").is_file(), "no se guardó el adaptador final")
    registro.decir(
        f"pérdida de validación: {antes:.3f} → {despues:.3f} (modelo aleatorio: solo se exige que entrene)", "autotest"
    )

    # Reanudación: una época más desde el checkpoint, sin repetir los pasos ya hechos.
    cfg_mas = replace(cfg, entrenamiento=replace(cfg.entrenamiento, epocas=3))
    entrenar(cfg_mas, modelo, ejemplos, validacion, MAX_LONGITUD, registro)
    estado = json.loads((cfg.carpeta_checkpoints / "ultimo" / "estado.json").read_text(encoding="utf-8"))
    _exigir(
        estado["epoca"] == 3 and estado["posicion"] == 0 and estado["paso"] == 9,
        f"la reanudación no continuó donde debía: {estado}",
    )

    resultado = evaluar_verificable(modelo, tokenizador, particion.evaluacion_verificable, max_nuevos=8)
    _exigir(resultado.total == 2, "la evaluación verificable no procesó las filas reservadas")
    registro.decir(f"evaluación verificable ejecutada ({resultado.total} filas, generación real)", "autotest")

    informe = fusionar(base, cfg.carpeta_adaptador, cfg.carpeta_fusionado, repo_id="autotest/diminuto")
    _exigir(informe.tensores_parcheados > 0, "la fusión no parcheó ningún tensor")
    fusionado = AutoModelForCausalLM.from_pretrained(str(cfg.carpeta_fusionado), dtype=torch.float32)
    sin_adaptador = AutoModelForCausalLM.from_pretrained(str(base), dtype=torch.float32)
    referencia = fusion_de_referencia(base, cfg.carpeta_adaptador)
    ids = torch.tensor([ejemplos[0].input_ids[:TOKENS_COMPARADOS]])
    logits_fusionado = _logits(fusionado, ids)
    diferencia = (logits_fusionado - _logits(referencia, ids)).abs().max().item()
    efecto = (logits_fusionado - _logits(sin_adaptador, ids)).abs().max().item()
    _exigir(
        diferencia < TOLERANCIA_LOGITS, f"los logits del modelo fusionado difieren {diferencia:.4f} de base+adaptador"
    )
    _exigir(
        efecto > EFECTO_MINIMO_ADAPTADOR, f"el adaptador fusionado apenas cambia los logits del base ({efecto:.4f})"
    )
    registro.decir(
        f"fusión: {informe.tensores_parcheados} tensores parcheados · diferencia máxima de logits {diferencia:.4f} "
        f"frente a base+adaptador · {efecto:.3f} frente al base",
        "autotest",
    )
    registro.decir("autotest superado", "autotest")
