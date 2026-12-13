"""Generación por lotes con el modelo (base, base + adaptador o fusionado) detrás de una interfaz pequeña.

`Generador` es lo único que conocen los bancos, el bucle de rechazo y el resolutor: recibe conversaciones y
devuelve respuestas. `GeneradorHF` lo implementa con `generate` de transformers; los tests usan dobles.
La parte sin torch (construcción de prompts, separación del canal de pensamiento) es pura.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .datos import ID_FIN_DE_TURNO, INDICACION_VERIFICABLE

INDICACION_CODIGO = (
    "\n\nResponde con la solución completa y ejecutable en un único bloque ```python```; "
    "incluye los imports que necesite."
)
MARCA_INICIO_PENSAMIENTO = "<|channel>thought\n"
MARCA_FIN_PENSAMIENTO = "<channel|>"
MARCAS_FINALES = ("<turn|>", "<eos>")


@dataclass(frozen=True)
class Respuesta:
    contenido: str  # lo que el usuario vería
    razonamiento: str | None = None  # el canal de pensamiento, si el modelo lo abrió


@dataclass(frozen=True)
class ParametrosGeneracion:
    max_nuevos: int = 1536
    temperatura: float = 0.7
    top_p: float = 0.95
    lote: int = 4  # conversaciones por llamada a generate (× muestras)
    pensar: bool = False  # activa el modo de razonamiento nativo en el prompt


class Generador(Protocol):
    def generar(self, conversaciones: Sequence[list[dict]], muestras: int = 1) -> list[list[Respuesta]]: ...


def mensajes_matematicas(enunciado: str, sistema: str | None = None) -> list[dict]:
    mensajes = [{"role": "system", "content": sistema}] if sistema else []
    return mensajes + [{"role": "user", "content": enunciado.rstrip() + INDICACION_VERIFICABLE}]


def mensajes_codigo(enunciado: str, sistema: str | None = None) -> list[dict]:
    mensajes = [{"role": "system", "content": sistema}] if sistema else []
    return mensajes + [{"role": "user", "content": enunciado.rstrip() + INDICACION_CODIGO}]


def separar_pensamiento(texto: str) -> Respuesta:
    """Separa el canal de pensamiento de la respuesta visible y quita las marcas de fin de turno."""
    limpio = texto
    for marca in MARCAS_FINALES:
        limpio = limpio.replace(marca, "")
    razonamiento = None
    if MARCA_INICIO_PENSAMIENTO in limpio:
        antes, resto = limpio.split(MARCA_INICIO_PENSAMIENTO, 1)
        if MARCA_FIN_PENSAMIENTO in resto:
            pensamiento, visible = resto.split(MARCA_FIN_PENSAMIENTO, 1)
            razonamiento = pensamiento.strip() or None
            limpio = antes + visible
        else:  # el modelo se quedó pensando sin responder: la respuesta visible está vacía
            razonamiento = resto.strip() or None
            limpio = antes
    return Respuesta(limpio.strip(), razonamiento)


def _ids_de(tokenizador: Any, mensajes: list[dict], pensar: bool) -> list[int]:
    salida = tokenizador.apply_chat_template(
        mensajes, tokenize=True, add_generation_prompt=True, enable_thinking=pensar
    )
    if hasattr(salida, "keys"):
        salida = salida["input_ids"]
    return [int(x) for x in salida]


def rellenar_a_la_izquierda(
    secuencias: Sequence[Sequence[int]], relleno: int
) -> tuple[list[list[int]], list[list[int]]]:
    """Alinea las secuencias por la derecha (lo que exige la generación causal) y devuelve ids y máscara."""
    largo = max(len(s) for s in secuencias)
    ids = [[relleno] * (largo - len(s)) + list(s) for s in secuencias]
    mascara = [[0] * (largo - len(s)) + [1] * len(s) for s in secuencias]
    return ids, mascara


class GeneradorHF:
    """Adaptador de `Modelo` + tokenizador de transformers a la interfaz `Generador`."""

    def __init__(self, modelo: Any, tokenizador: Any, parametros: ParametrosGeneracion = ParametrosGeneracion()):
        self.modelo = modelo
        self.tokenizador = tokenizador
        self.parametros = parametros

    def generar(self, conversaciones: Sequence[list[dict]], muestras: int = 1) -> list[list[Respuesta]]:
        import torch

        if muestras < 1:
            raise ValueError("muestras debe ser al menos 1")
        p = self.parametros
        if p.temperatura <= 0 and muestras > 1:
            raise ValueError("con temperatura 0 (voraz) solo tiene sentido una muestra por conversación")
        estaba_entrenando = self.modelo.completo.training
        self.modelo.completo.eval()
        resultado: list[list[Respuesta]] = []
        dispositivo = self.modelo.colocacion.dispositivo
        relleno = self.tokenizador.pad_token_id if self.tokenizador.pad_token_id is not None else 0
        for inicio in range(0, len(conversaciones), max(1, p.lote)):
            grupo = conversaciones[inicio : inicio + max(1, p.lote)]
            ids, mascara = rellenar_a_la_izquierda([_ids_de(self.tokenizador, c, p.pensar) for c in grupo], relleno)
            entrada = torch.tensor(ids, dtype=torch.long, device=dispositivo)
            atencion = torch.tensor(mascara, dtype=torch.long, device=dispositivo)
            muestreo = {"do_sample": True, "temperature": p.temperatura, "top_p": p.top_p} if p.temperatura > 0 else {}
            with torch.no_grad():
                salida = self.modelo.completo.generate(
                    input_ids=entrada,
                    attention_mask=atencion,
                    max_new_tokens=p.max_nuevos,
                    num_return_sequences=muestras,
                    pad_token_id=relleno,
                    eos_token_id=sorted({int(self.tokenizador.eos_token_id), ID_FIN_DE_TURNO}),
                    **muestreo,
                )
            nuevos = salida[:, entrada.shape[1] :]
            textos = self.tokenizador.batch_decode(nuevos, skip_special_tokens=False)
            for indice in range(len(grupo)):
                propias = textos[indice * muestras : (indice + 1) * muestras]
                resultado.append([separar_pensamiento(_sin_relleno(t, self.tokenizador.pad_token)) for t in propias])
        if estaba_entrenando:
            self.modelo.completo.train()
        return resultado


def _sin_relleno(texto: str, pad: str | None) -> str:
    return texto.replace(pad, "") if pad else texto
