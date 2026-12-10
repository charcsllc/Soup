"""Evaluación verificable: genera respuestas a problemas con solución exacta y compara la línea `#### <respuesta>`."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch

from .datos import INDICACION_VERIFICABLE
from .modelo import Modelo

RE_RESPUESTA = re.compile(r"^####\s*(.+?)\s*$", re.MULTILINE)
RE_NUMERO = re.compile(r"-?\d+(?:[.,]\d+)?")
TOLERANCIA = 1e-6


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


def extraer_respuesta(texto: str) -> str:
    coincidencias = RE_RESPUESTA.findall(texto)
    return coincidencias[-1].strip() if coincidencias else ""


def _normalizar(valor: str) -> str:
    return " ".join(valor.lower().replace("€", "").replace("$", "").split())


def respuestas_coinciden(esperada: str, obtenida: str) -> bool:
    """Compara numéricamente si ambas son números (acepta coma decimal); si no, texto normalizado."""
    a, b = _normalizar(esperada), _normalizar(obtenida)
    if not b:
        return False
    numero_a, numero_b = RE_NUMERO.fullmatch(a.replace(" ", "")), RE_NUMERO.fullmatch(b.replace(" ", ""))
    if numero_a and numero_b:
        return abs(float(numero_a.group().replace(",", ".")) - float(numero_b.group().replace(",", "."))) < TOLERANCIA
    return a == b


def _ids_de_prompt(tokenizador: Any, pregunta: str) -> list[int]:
    mensajes = [{"role": "user", "content": pregunta.rstrip() + INDICACION_VERIFICABLE}]
    salida = tokenizador.apply_chat_template(mensajes, tokenize=True, add_generation_prompt=True)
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
    modelo: Modelo, tokenizador: Any, filas: Sequence[dict], max_nuevos: int = 512
) -> ResultadoEvaluacion:
    veredictos: list[Veredicto] = []
    for fila in filas:
        esperado = extraer_respuesta(fila["output"])
        texto = generar(modelo, tokenizador, _ids_de_prompt(tokenizador, fila["instruction"]), max_nuevos)
        obtenido = extraer_respuesta(texto)
        veredictos.append(
            Veredicto(fila["instruction"], esperado, obtenido, respuestas_coinciden(esperado, obtenido), texto)
        )
    return ResultadoEvaluacion(sum(v.correcto for v in veredictos), len(veredictos), veredictos)
