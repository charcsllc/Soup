"""Evaluación verificable: genera respuestas a problemas con solución exacta y compara la línea `#### <respuesta>`."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch

from .datos import INDICACION_VERIFICABLE
from .modelo import Modelo
from .verificadores import extraer_respuesta, respuestas_coinciden

__all__ = ["ResultadoEvaluacion", "Veredicto", "evaluar_verificable", "extraer_respuesta", "respuestas_coinciden"]


@dataclass
class Veredicto:
    pregunta: str
    esperado: str
    obtenido: str
    correcto: bool
    respuesta_completa: str


@dataclass
class ResultadoEvaluacion:
    aciertos: int
    total: int
    veredictos: list[Veredicto]

    @property
    def exactitud(self) -> float:
        return self.aciertos / self.total if self.total else 0.0

    def guardar(self, ruta: Path) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        datos = {
            "aciertos": self.aciertos,
            "total": self.total,
            "exactitud": self.exactitud,
            "veredictos": [asdict(v) for v in self.veredictos],
        }
        ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def _ids_de_prompt(tokenizador: Any, pregunta: str, pensar: bool = False) -> list[int]:
    mensajes = [{"role": "user", "content": pregunta.rstrip() + INDICACION_VERIFICABLE}]
    salida = tokenizador.apply_chat_template(
        mensajes, tokenize=True, add_generation_prompt=True, enable_thinking=pensar
    )
    if hasattr(salida, "keys"):
        salida = salida["input_ids"]
    return [int(x) for x in salida]


@torch.no_grad()
def generar(modelo: Modelo, tokenizador: Any, ids_prompt: Sequence[int], max_nuevos: int) -> str:
    estaba_entrenando = modelo.completo.training
    modelo.completo.eval()
    ids = torch.tensor([list(ids_prompt)], dtype=torch.long, device=modelo.colocacion.dispositivo)
    salida = modelo.completo.generate(
        input_ids=ids,
        attention_mask=torch.ones_like(ids),
        max_new_tokens=max_nuevos,
        do_sample=False,
        pad_token_id=tokenizador.pad_token_id,
    )
    if estaba_entrenando:
        modelo.completo.train()
    return tokenizador.decode(salida[0, ids.shape[1] :], skip_special_tokens=True)


def evaluar_verificable(
    modelo: Modelo, tokenizador: Any, filas: Sequence[dict], max_nuevos: int = 512, pensar: bool = False
) -> ResultadoEvaluacion:
    """Con `pensar`, el prompt activa el modo de razonamiento nativo del modelo (canal de pensamiento)."""
    veredictos: list[Veredicto] = []
    for fila in filas:
        esperado = extraer_respuesta(fila["output"])
        texto = generar(modelo, tokenizador, _ids_de_prompt(tokenizador, fila["instruction"], pensar), max_nuevos)
        obtenido = extraer_respuesta(texto)
        veredictos.append(
            Veredicto(fila["instruction"], esperado, obtenido, respuestas_coinciden(esperado, obtenido), texto)
        )
    return ResultadoEvaluacion(sum(v.correcto for v in veredictos), len(veredictos), veredictos)
