"""Pérdida de entropía cruzada sobre una cabeza enorme sin materializar los logits completos.

Los logits de 2048 tokens × 262.144 clases ocupan 1 GB en bf16 y varias veces eso con la
entropía cruzada en fp32. `PerdidaTroceada` calcula la pérdida por trozos de tokens en el
forward y, en el backward, recalcula cada trozo con autograd para obtener el gradiente exacto
respecto a los estados ocultos. El peso de la cabeza se trata como constante (en este modelo
está atado a los embeddings y congelado).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

from .datos import IGNORAR


def _logits_trozo(ocultos: torch.Tensor, peso: torch.Tensor, softcap: float) -> torch.Tensor:
    logits = F.linear(ocultos, peso).float()
    if softcap:
        logits = torch.tanh(logits / softcap) * softcap
    return logits


class PerdidaTroceada(torch.autograd.Function):
    @staticmethod
    def forward(  # type: ignore[override]
        ctx, ocultos: torch.Tensor, peso: torch.Tensor, etiquetas: torch.Tensor, softcap: float, tam_trozo: int
    ) -> torch.Tensor:
        if peso.requires_grad:
            raise ValueError("PerdidaTroceada supone la cabeza congelada (peso.requires_grad debe ser False)")
        validos = int((etiquetas != IGNORAR).sum().item())
        suma = torch.zeros((), dtype=torch.float32, device=ocultos.device)
        for inicio in range(0, ocultos.shape[0], tam_trozo):
            trozo = _logits_trozo(ocultos[inicio : inicio + tam_trozo], peso, softcap)
            suma += F.cross_entropy(
                trozo, etiquetas[inicio : inicio + tam_trozo], ignore_index=IGNORAR, reduction="sum"
            )
        ctx.save_for_backward(ocultos, peso, etiquetas)
        ctx.softcap, ctx.tam_trozo, ctx.validos = softcap, tam_trozo, validos
        return suma / max(validos, 1)

    @staticmethod
    def backward(ctx, grad_salida: torch.Tensor):  # type: ignore[override]
        ocultos, peso, etiquetas = ctx.saved_tensors
        grad_ocultos = torch.zeros_like(ocultos)
        escala = grad_salida / max(ctx.validos, 1)
        for inicio in range(0, ocultos.shape[0], ctx.tam_trozo):
            corte = slice(inicio, inicio + ctx.tam_trozo)
            with torch.enable_grad():
                hoja = ocultos[corte].detach().requires_grad_(True)
                trozo = _logits_trozo(hoja, peso, ctx.softcap)
                suma = F.cross_entropy(trozo, etiquetas[corte], ignore_index=IGNORAR, reduction="sum")
                (grad_hoja,) = torch.autograd.grad(suma, hoja, grad_outputs=escala.to(suma.dtype))
            grad_ocultos[corte] = grad_hoja.to(grad_ocultos.dtype)
        return grad_ocultos, None, None, None, None


def perdida_causal(
    ocultos: torch.Tensor, peso: torch.Tensor, etiquetas: torch.Tensor, softcap: float, tam_trozo: int
) -> torch.Tensor:
    """Pérdida media por token etiquetado, con el desplazamiento causal (posición t predice t+1).

    `ocultos`: [1, T, H] del decodificador; `etiquetas`: [1, T] con IGNORAR donde no se aprende.
    """
    if ocultos.dim() != 3 or ocultos.shape[0] != 1:
        raise ValueError("perdida_causal espera un lote de una sola secuencia [1, T, H]")
    desplazados = ocultos[0, :-1]
    objetivo = etiquetas[0, 1:].to(desplazados.device)
    return PerdidaTroceada.apply(desplazados, peso, objetivo, softcap, tam_trozo)


def perdida_de_referencia(
    ocultos: torch.Tensor, peso: torch.Tensor, etiquetas: torch.Tensor, softcap: float
) -> torch.Tensor:
    """Implementación directa (logits completos) para comprobar `perdida_causal` en los tests."""
    logits = _logits_trozo(ocultos[0, :-1], peso, softcap)
    return F.cross_entropy(logits, etiquetas[0, 1:].to(logits.device), ignore_index=IGNORAR)
