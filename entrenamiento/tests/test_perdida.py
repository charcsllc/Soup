import pytest
import torch

from motor.datos import IGNORAR
from motor.perdida import perdida_causal, perdida_de_referencia


def _caso(t: int = 37, h: int = 16, vocab: int = 500, semilla: int = 0):
    torch.manual_seed(semilla)
    ocultos = torch.randn(1, t, h, dtype=torch.float32, requires_grad=True)
    peso = torch.randn(vocab, h, dtype=torch.float32)
    etiquetas = torch.randint(0, vocab, (1, t))
    etiquetas[0, :10] = IGNORAR
    etiquetas[0, 20:23] = IGNORAR
    return ocultos, peso, etiquetas


@pytest.mark.parametrize("trozo", [1, 5, 8, 64])
@pytest.mark.parametrize("softcap", [0.0, 30.0])
def test_la_perdida_troceada_coincide_con_la_referencia_en_valor_y_gradiente(trozo: int, softcap: float):
    ocultos, peso, etiquetas = _caso()
    perdida = perdida_causal(ocultos, peso, etiquetas, softcap, trozo)
    perdida.backward()
    grad = ocultos.grad.clone()

    ocultos.grad = None
    referencia = perdida_de_referencia(ocultos, peso, etiquetas, softcap)
    referencia.backward()
    assert torch.allclose(perdida, referencia, atol=1e-6, rtol=1e-6)
    assert torch.allclose(grad, ocultos.grad, atol=1e-6, rtol=1e-5)
    assert grad[0, -1].abs().sum() == 0  # la última posición no predice nada


def test_escala_del_gradiente_de_salida():
    ocultos, peso, etiquetas = _caso()
    (3.0 * perdida_causal(ocultos, peso, etiquetas, 30.0, 8)).backward()
    triple = ocultos.grad.clone()
    ocultos.grad = None
    perdida_causal(ocultos, peso, etiquetas, 30.0, 8).backward()
    assert torch.allclose(triple, 3.0 * ocultos.grad, atol=1e-6)


def test_todo_ignorado_da_cero_sin_nan():
    ocultos, peso, etiquetas = _caso()
    etiquetas[:] = IGNORAR
    perdida = perdida_causal(ocultos, peso, etiquetas, 30.0, 8)
    perdida.backward()
    assert perdida.item() == 0.0 and torch.isfinite(ocultos.grad).all() and ocultos.grad.abs().sum() == 0


def test_rechaza_cabeza_entrenable_y_lotes_de_mas_de_una_secuencia():
    ocultos, peso, etiquetas = _caso()
    with pytest.raises(ValueError, match="congelada"):
        perdida_causal(ocultos, peso.requires_grad_(True), etiquetas, 30.0, 8)
    with pytest.raises(ValueError, match="una sola secuencia"):
        perdida_causal(
            torch.cat([ocultos, ocultos]).detach(), peso.detach(), torch.cat([etiquetas, etiquetas]), 30.0, 8
        )


def test_acepta_ocultos_en_bf16_con_cabeza_bf16():
    ocultos, peso, etiquetas = _caso()
    o16 = ocultos.detach().to(torch.bfloat16).requires_grad_(True)
    perdida = perdida_causal(o16, peso.to(torch.bfloat16), etiquetas, 30.0, 8)
    perdida.backward()
    assert perdida.dtype == torch.float32 and o16.grad.dtype == torch.bfloat16 and torch.isfinite(perdida)
