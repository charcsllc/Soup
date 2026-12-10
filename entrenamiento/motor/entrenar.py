"""Bucle de entrenamiento LoRA: sonda de VRAM, acumulación, checkpoints reanudables, validación y ETA."""

from __future__ import annotations

import json
import math
import os
import shutil
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import torch

from .configuracion import Configuracion
from .datos import Ejemplo, orden_de_epoca
from .modelo import Modelo
from .perdida import perdida_causal
from .registro import Registro, formatear_bytes, formatear_duracion

MARGEN_VRAM = 300 * 1024**2  # bytes que deben quedar libres además del estado del optimizador
BYTES_ESTADO_ADAMW_POR_PARAMETRO = 8  # dos momentos en fp32
NOMBRE_ESTADO = "estado.pt"
NOMBRE_RESUMEN = "estado.json"


class NoCabe(RuntimeError):
    """Ninguna longitud candidata cabe en la memoria del dispositivo."""


@dataclass
class Estado:
    epoca: int = 0
    posicion: int = 0  # ejemplos ya consumidos dentro de la época actual
    paso: int = 0  # pasos del optimizador completados
    mejor_validacion: float = math.inf
    max_longitud: int = 0
    tokens_vistos: int = 0


@dataclass(frozen=True)
class ResultadoSonda:
    max_longitud: int
    pico_bytes: int
    segundos_por_token: float


def _lote(ejemplo: Ejemplo, dispositivo: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    ids = torch.tensor([ejemplo.input_ids], dtype=torch.long, device=dispositivo)
    etiquetas = torch.tensor([ejemplo.etiquetas], dtype=torch.long, device=dispositivo)
    return ids, etiquetas


def _paso_sintetico(modelo: Modelo, longitud: int, trozo: int, vocab: int) -> None:
    ids = torch.randint(3, vocab, (1, longitud), device=modelo.colocacion.dispositivo)
    ocultos = modelo.ocultos(ids)
    perdida = perdida_causal(ocultos, modelo.cabeza.weight, ids, modelo.softcap, trozo)
    perdida.backward()
    for parametro in modelo.parametros_entrenables():
        parametro.grad = None


def sondear_longitud(modelo: Modelo, candidatas: Sequence[int], trozo: int, registro: Registro) -> ResultadoSonda:
    """Prueba un forward+backward real con cada longitud (de mayor a menor) y elige la primera que cabe.

    Además del pico medido exige sitio para el estado del optimizador (que aún no existe) y un margen.
    En Windows el driver puede desbordar a RAM en vez de fallar, así que también se rechaza un pico
    que roce el total de la tarjeta.
    """
    dispositivo = modelo.colocacion.dispositivo
    if dispositivo.type != "cuda":
        return ResultadoSonda(max_longitud=candidatas[0], pico_bytes=0, segundos_por_token=0.0)
    vocab = modelo.cabeza.weight.shape[0]
    reserva = sum(p.numel() for p in modelo.parametros_entrenables()) * BYTES_ESTADO_ADAMW_POR_PARAMETRO + MARGEN_VRAM
    total = torch.cuda.get_device_properties(dispositivo).total_memory
    modelo.completo.train()
    for longitud in candidatas:
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(dispositivo)
        try:
            _paso_sintetico(modelo, longitud, trozo, vocab)  # calentamiento (kernels, cachés)
            torch.cuda.synchronize(dispositivo)
            inicio = time.perf_counter()
            _paso_sintetico(modelo, longitud, trozo, vocab)
            torch.cuda.synchronize(dispositivo)
            duracion = time.perf_counter() - inicio
        except torch.OutOfMemoryError:
            for parametro in modelo.parametros_entrenables():
                parametro.grad = None
            torch.cuda.empty_cache()
            registro.decir(f"{longitud} tokens: no cabe (OOM)", "sonda")
            continue
        pico = torch.cuda.max_memory_allocated(dispositivo)
        if pico + reserva > total:
            registro.decir(
                f"{longitud} tokens: pico {formatear_bytes(pico)} + reserva {formatear_bytes(reserva)} "
                f"supera {formatear_bytes(total)}",
                "sonda",
            )
            continue
        registro.decir(
            f"{longitud} tokens: cabe · pico {formatear_bytes(pico)} de {formatear_bytes(total)} · "
            f"{longitud / duracion:.0f} tokens/s",
            "sonda",
        )
        return ResultadoSonda(max_longitud=longitud, pico_bytes=pico, segundos_por_token=duracion / longitud)
    raise NoCabe(
        "ninguna longitud candidata cabe en la GPU; baja [datos].longitudes_candidatas o [lora].r, "
        "o cierra otros programas que usen la tarjeta"
    )


def crear_optimizador(modelo: Modelo, cfg: Configuracion) -> torch.optim.Optimizer:
    extra = {"fused": True} if modelo.colocacion.dispositivo.type == "cuda" else {}
    return torch.optim.AdamW(
        modelo.parametros_entrenables(),
        lr=cfg.entrenamiento.tasa_aprendizaje,
        weight_decay=cfg.entrenamiento.decaimiento_pesos,
        betas=(0.9, 0.999),
        eps=1e-8,
        **extra,
    )


def crear_planificador(
    optimizador: torch.optim.Optimizer, pasos_totales: int, calentamiento: float
) -> torch.optim.lr_scheduler.LambdaLR:
    pasos_calentamiento = max(1, int(round(pasos_totales * calentamiento)))

    def factor(paso: int) -> float:
        if paso < pasos_calentamiento:
            return (paso + 1) / pasos_calentamiento
        progreso = (paso - pasos_calentamiento) / max(1, pasos_totales - pasos_calentamiento)
        return 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, progreso)))

    return torch.optim.lr_scheduler.LambdaLR(optimizador, factor)


@torch.no_grad()
def perdida_de_validacion(modelo: Modelo, ejemplos: Sequence[Ejemplo], trozo: int) -> float:
    """Pérdida media por token de asistente sobre todos los ejemplos (ponderada por tokens)."""
    if not ejemplos:
        return math.nan
    estaba_entrenando = modelo.completo.training
    modelo.completo.eval()
    suma = 0.0
    tokens = 0
    for ejemplo in ejemplos:
        ids, etiquetas = _lote(ejemplo, modelo.colocacion.dispositivo)
        n = ejemplo.tokens_asistente
        if n == 0:
            continue
        perdida = perdida_causal(modelo.ocultos(ids), modelo.cabeza.weight, etiquetas, modelo.softcap, trozo)
        suma += float(perdida.item()) * n
        tokens += n
    if estaba_entrenando:
        modelo.completo.train()
    return suma / max(1, tokens)


def guardar_adaptador(modelo: Modelo, destino: Path) -> None:
    destino.mkdir(parents=True, exist_ok=True)
    modelo.completo.save_pretrained(str(destino), safe_serialization=True)


def cargar_adaptador(modelo: Modelo, origen: Path) -> None:
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file

    pesos = load_file(str(origen / "adapter_model.safetensors"), device=str(modelo.colocacion.dispositivo))
    resultado = set_peft_model_state_dict(modelo.completo, pesos)
    inesperadas = getattr(resultado, "unexpected_keys", [])
    if inesperadas:
        raise RuntimeError(f"el adaptador de {origen} tiene claves que no encajan: {sorted(inesperadas)[:5]}")


def _reemplazar_carpeta(temporal: Path, destino: Path) -> None:
    """Sustitución atómica de carpetas compatible con Windows (no se puede renombrar sobre una existente)."""
    anterior = destino.with_name(destino.name + ".anterior")
    if anterior.exists():
        shutil.rmtree(anterior)
    if destino.exists():
        os.replace(destino, anterior)
    os.replace(temporal, destino)
    if anterior.exists():
        shutil.rmtree(anterior)


def guardar_checkpoint(
    modelo: Modelo,
    optimizador: torch.optim.Optimizer,
    planificador: torch.optim.lr_scheduler.LRScheduler,
    estado: Estado,
    carpeta: Path,
) -> None:
    temporal = carpeta.with_name(carpeta.name + ".tmp")
    if temporal.exists():
        shutil.rmtree(temporal)
    guardar_adaptador(modelo, temporal)
    rng = {"cpu": torch.get_rng_state()}
    if torch.cuda.is_available():
        rng["cuda"] = torch.cuda.get_rng_state_all()
    torch.save(
        {
            "optimizador": optimizador.state_dict(),
            "planificador": planificador.state_dict(),
            "estado": asdict(estado),
            "rng": rng,
        },
        temporal / NOMBRE_ESTADO,
    )
    (temporal / NOMBRE_RESUMEN).write_text(json.dumps(asdict(estado), indent=2), encoding="utf-8")
    _reemplazar_carpeta(temporal, carpeta)


def cargar_checkpoint(
    modelo: Modelo,
    optimizador: torch.optim.Optimizer,
    planificador: torch.optim.lr_scheduler.LRScheduler,
    carpeta: Path,
) -> Estado:
    cargar_adaptador(modelo, carpeta)
    datos = torch.load(carpeta / NOMBRE_ESTADO, map_location="cpu", weights_only=False)
    optimizador.load_state_dict(datos["optimizador"])
    planificador.load_state_dict(datos["planificador"])
    torch.set_rng_state(datos["rng"]["cpu"])
    if torch.cuda.is_available() and "cuda" in datos["rng"]:
        torch.cuda.set_rng_state_all(datos["rng"]["cuda"])
    return Estado(**datos["estado"])


def pasos_totales(n_ejemplos: int, acumulacion: int, epocas: int) -> int:
    return math.ceil(n_ejemplos / acumulacion) * epocas


def entrenar(
    cfg: Configuracion,
    modelo: Modelo,
    ejemplos: Sequence[Ejemplo],
    validacion: Sequence[Ejemplo],
    max_longitud: int,
    registro: Registro,
    segundos_por_token: float = 0.0,
) -> Path:
    """Entrena el adaptador LoRA y devuelve la carpeta del adaptador final. Reanuda si hay checkpoint."""
    ent = cfg.entrenamiento
    if not ejemplos:
        raise ValueError("no hay ejemplos de entrenamiento")
    dispositivo = modelo.colocacion.dispositivo
    n = len(ejemplos)
    total_pasos = pasos_totales(n, ent.acumulacion, ent.epocas)
    optimizador = crear_optimizador(modelo, cfg)
    planificador = crear_planificador(optimizador, total_pasos, ent.calentamiento)
    carpeta_ultimo = cfg.carpeta_checkpoints / "ultimo"
    estado = Estado(max_longitud=max_longitud)
    if (carpeta_ultimo / NOMBRE_ESTADO).is_file():
        estado = cargar_checkpoint(modelo, optimizador, planificador, carpeta_ultimo)
        if estado.max_longitud != max_longitud:
            registro.decir(
                f"aviso: el checkpoint se entrenó con max_longitud={estado.max_longitud}; ahora es {max_longitud}",
                "entrenar",
            )
            estado.max_longitud = max_longitud
        registro.decir(
            f"reanudando desde el paso {estado.paso} (época {estado.epoca + 1}, posición {estado.posicion})", "entrenar"
        )
    tokens_totales = sum(len(e.input_ids) for e in ejemplos) * ent.epocas
    if segundos_por_token:
        registro.decir(
            f"ETA estimada para {ent.epocas} épocas: ~{formatear_duracion(tokens_totales * segundos_por_token * 1.15)}",
            "entrenar",
        )
    registro.decir(
        f"{n} ejemplos · {total_pasos} pasos de optimizador · acumulación {ent.acumulacion} · "
        f"lr {ent.tasa_aprendizaje}",
        "entrenar",
    )

    modelo.completo.train()
    torch.manual_seed(ent.semilla + estado.paso)
    media_movil: float | None = None
    inicio = time.monotonic()
    tokens_desde_inicio = 0
    paso_inicial_sesion = estado.paso  # para que la ETA solo cuente el ritmo medido en esta sesión
    for epoca in range(estado.epoca, ent.epocas):
        orden = orden_de_epoca(n, epoca, ent.semilla)
        posicion = estado.posicion
        while posicion < n:
            grupo = orden[posicion : posicion + ent.acumulacion]
            perdida_grupo = 0.0
            tokens_grupo = 0
            for indice in grupo:
                ejemplo = ejemplos[indice]
                ids, etiquetas = _lote(ejemplo, dispositivo)
                perdida = perdida_causal(
                    modelo.ocultos(ids), modelo.cabeza.weight, etiquetas, modelo.softcap, ent.trozo_cabeza
                )
                (perdida / len(grupo)).backward()
                perdida_grupo += float(perdida.item()) / len(grupo)
                tokens_grupo += len(ejemplo.input_ids)
            torch.nn.utils.clip_grad_norm_(modelo.parametros_entrenables(), ent.norma_max_gradiente)
            optimizador.step()
            planificador.step()
            optimizador.zero_grad(set_to_none=True)
            posicion += len(grupo)
            estado.paso += 1
            estado.posicion = posicion
            estado.epoca = epoca
            estado.tokens_vistos += tokens_grupo
            tokens_desde_inicio += tokens_grupo
            media_movil = perdida_grupo if media_movil is None else 0.9 * media_movil + 0.1 * perdida_grupo
            transcurrido = time.monotonic() - inicio
            velocidad = tokens_desde_inicio / max(transcurrido, 1e-6)
            restantes = total_pasos - estado.paso
            eta = restantes * transcurrido / max(1, estado.paso - paso_inicial_sesion)
            registro.decir(
                f"paso {estado.paso}/{total_pasos} · época {epoca + 1}/{ent.epocas} · "
                f"pérdida {perdida_grupo:.4f} (media {media_movil:.4f}) · "
                f"lr {planificador.get_last_lr()[0]:.2e} · {velocidad:.0f} tok/s · ETA {formatear_duracion(eta)}",
                "entrenar",
            )
            registro.anotar(
                evento="paso",
                paso=estado.paso,
                epoca=epoca + 1,
                perdida=perdida_grupo,
                media=media_movil,
                lr=planificador.get_last_lr()[0],
                tokens_por_segundo=velocidad,
            )
            fin_de_epoca = posicion >= n
            if estado.paso % ent.guardar_cada == 0 or fin_de_epoca:
                _validar_y_guardar(
                    cfg, modelo, optimizador, planificador, estado, validacion, carpeta_ultimo, registro, fin_de_epoca
                )
        estado.posicion = 0
        estado.epoca = max(estado.epoca, epoca + 1)
    guardar_adaptador(modelo, cfg.carpeta_adaptador)
    registro.decir(f"adaptador final guardado en {cfg.carpeta_adaptador}", "entrenar")
    return cfg.carpeta_adaptador


def _validar_y_guardar(
    cfg: Configuracion,
    modelo: Modelo,
    optimizador: torch.optim.Optimizer,
    planificador: torch.optim.lr_scheduler.LRScheduler,
    estado: Estado,
    validacion: Sequence[Ejemplo],
    carpeta_ultimo: Path,
    registro: Registro,
    fin_de_epoca: bool,
) -> None:
    perdida_val = perdida_de_validacion(modelo, validacion, cfg.entrenamiento.trozo_cabeza)
    mejora = perdida_val < estado.mejor_validacion
    if mejora:
        estado.mejor_validacion = perdida_val
    if fin_de_epoca:  # el checkpoint apunta al principio de la época siguiente
        estado.epoca += 1
        estado.posicion = 0
    guardar_checkpoint(modelo, optimizador, planificador, estado, carpeta_ultimo)
    if mejora:
        guardar_adaptador(modelo, cfg.salida / "adaptador_mejor")
    etiqueta = "fin de época" if fin_de_epoca else "checkpoint"
    registro.decir(
        f"{etiqueta}: pérdida de validación {perdida_val:.4f}{' (mejor hasta ahora)' if mejora else ''} · "
        f"guardado en {carpeta_ultimo}",
        "entrenar",
    )
    registro.anotar(
        evento="validacion",
        paso=estado.paso,
        epoca=estado.epoca + 1,
        perdida_validacion=perdida_val,
        mejor=estado.mejor_validacion,
    )
