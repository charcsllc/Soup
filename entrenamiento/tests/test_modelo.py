from pathlib import Path

import pytest
import torch

from motor.configuracion import ConfigLora, ConfigModelo
from motor.datos import Fila, tokenizar
from motor.modelo import (
    ErrorDeCarga,
    IncrustacionEnCPU,
    bitsandbytes_disponible,
    cargar_modelo,
    cargar_tokenizador,
    patron_lora,
    resolver_colocacion,
)
from motor.perdida import perdida_causal, perdida_de_referencia

CPU = torch.device("cpu")


def _ids(tokenizador) -> torch.Tensor:
    fila = Fila(
        ({"role": "user", "content": "Hola, ¿qué tal?"}, {"role": "assistant", "content": "Bien, gracias."}), "x"
    )
    ejemplo = tokenizar(tokenizador, fila)
    return torch.tensor([ejemplo.input_ids]), torch.tensor([ejemplo.etiquetas])


def test_resolver_colocacion_en_cpu_usa_fp32_y_no_sube_la_ple():
    colocacion = resolver_colocacion(ConfigModelo(cuantizar_4bit=False, ple_en_gpu=True), CPU)
    assert colocacion.dtype == torch.float32 and colocacion.ple_en_gpu is False and colocacion.cuantizar is False
    assert "cpu" in colocacion.describir()


def test_cuantizar_explicito_sin_bitsandbytes_falla(monkeypatch):
    import motor.modelo as modulo

    monkeypatch.setattr(modulo, "bitsandbytes_disponible", lambda: False)
    with pytest.raises(ErrorDeCarga, match="bitsandbytes"):
        resolver_colocacion(ConfigModelo(cuantizar_4bit=True), CPU)


def test_patron_lora_solo_alcanza_las_capas_del_decodificador_de_texto():
    import re

    patron = re.compile(patron_lora(("q_proj", "down_proj")))
    assert patron.fullmatch("base_model.model.model.language_model.layers.0.self_attn.q_proj")
    assert patron.fullmatch("model.language_model.layers.41.mlp.down_proj")
    assert not patron.fullmatch("model.language_model.layers.3.mlp.up_proj")
    assert not patron.fullmatch("model.vision_tower.encoder.layers.0.self_attn.q_proj")
    assert not patron.fullmatch("model.audio_tower.layers.0.self_attn.q_proj")
    assert not patron.fullmatch("model.language_model.per_layer_model_projection")


def test_carga_en_streaming_reproduce_los_logits_del_wrapper_de_transformers(modelo_diminuto: Path):
    from transformers import AutoModelForCausalLM

    modelo = cargar_modelo(modelo_diminuto, ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=False), None, CPU)
    tokenizador = cargar_tokenizador(modelo_diminuto)
    ids, _ = _ids(tokenizador)
    referencia = AutoModelForCausalLM.from_pretrained(str(modelo_diminuto), dtype=torch.float32)
    with torch.no_grad():
        esperado = referencia(input_ids=ids).logits
        obtenido = torch.tanh(modelo.cabeza(modelo.ocultos(ids)) / modelo.softcap) * modelo.softcap
    assert modelo.informe.tensores_cargados > 200 and modelo.informe.tensores_ignorados == 0
    assert torch.allclose(esperado, obtenido, atol=1e-5)
    assert modelo.cabeza.weight is modelo.decodificador.embed_tokens.weight  # atado tras la carga
    assert all(t.device.type != "meta" for t in list(modelo.completo.parameters()) + list(modelo.completo.buffers()))
    assert not any(p.requires_grad for p in modelo.completo.parameters())


def test_un_checkpoint_que_no_es_gemma4_se_rechaza(tmp_path: Path):
    (tmp_path / "config.json").write_text(
        '{"model_type": "llama", "architectures": ["LlamaForCausalLM"]}', encoding="utf-8"
    )
    with pytest.raises(ErrorDeCarga, match="gemma4"):
        cargar_modelo(tmp_path, ConfigModelo(carpeta=tmp_path, cuantizar_4bit=False), None, CPU)


def test_lora_solo_entrena_las_proyecciones_y_el_gradiente_fluye(modelo_diminuto: Path):
    cfg_lora = ConfigLora(r=4, alpha=8, dropout=0.0, modulos=("q_proj", "v_proj"))
    modelo = cargar_modelo(modelo_diminuto, ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=False), cfg_lora, CPU)
    nombres = [n for n, p in modelo.completo.named_parameters() if p.requires_grad]
    assert nombres and all(".self_attn." in n and ("q_proj" in n or "v_proj" in n) and "lora_" in n for n in nombres)
    # 6 capas, pero 2 comparten KV (sin v_proj): 6 q_proj + 4 v_proj, con A y B cada uno.
    assert len(nombres) == (6 + 4) * 2
    tokenizador = cargar_tokenizador(modelo_diminuto)
    ids, etiquetas = _ids(tokenizador)
    modelo.completo.train()
    perdida = perdida_causal(modelo.ocultos(ids), modelo.cabeza.weight, etiquetas, modelo.softcap, 16)
    perdida.backward()
    grads_b = [p.grad for n, p in modelo.completo.named_parameters() if p.requires_grad and "lora_B" in n]
    assert all(g is not None and g.abs().sum() > 0 for g in grads_b)


@pytest.mark.skipif(not bitsandbytes_disponible(), reason="bitsandbytes no disponible")
def test_nf4_sustituye_las_proyecciones_y_mantiene_gradientes_exactos(modelo_diminuto: Path):
    import bitsandbytes as bnb

    modelo = cargar_modelo(
        modelo_diminuto,
        ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=True),
        ConfigLora(r=4, alpha=8, dropout=0.0),
        CPU,
    )
    capas = modelo.decodificador.layers
    assert modelo.informe.modulos_cuantizados == 38  # 6 capas × 7 proyecciones − 2 capas × (k, v) compartidos
    assert isinstance(capas[0].self_attn.q_proj.base_layer, bnb.nn.Linear4bit)
    assert isinstance(capas[0].per_layer_input_gate, torch.nn.Linear)  # las pequeñas se quedan en alta precisión
    assert isinstance(modelo.decodificador.embed_tokens, torch.nn.Embedding)
    tokenizador = cargar_tokenizador(modelo_diminuto)
    ids, etiquetas = _ids(tokenizador)
    modelo.completo.train()
    perdida_causal(modelo.ocultos(ids), modelo.cabeza.weight, etiquetas, modelo.softcap, 16).backward()
    troceado = [p.grad.clone() for p in modelo.parametros_entrenables()]
    for p in modelo.parametros_entrenables():
        p.grad = None
    perdida_de_referencia(modelo.ocultos(ids), modelo.cabeza.weight, etiquetas, modelo.softcap).backward()
    for a, p in zip(troceado, modelo.parametros_entrenables()):
        assert torch.allclose(a, p.grad, atol=1e-6, rtol=1e-4)


def test_incrustacion_en_cpu_devuelve_en_el_dispositivo_de_los_ids():
    interno = torch.nn.Embedding(10, 4)
    envuelta = IncrustacionEnCPU(interno)
    ids = torch.tensor([[1, 2, 3]])
    assert torch.equal(envuelta(ids), interno(ids)) and envuelta.weight is interno.weight


def test_generate_funciona_con_el_modelo_cargado_por_el_motor(modelo_diminuto: Path):
    modelo = cargar_modelo(
        modelo_diminuto, ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=False), ConfigLora(r=2, alpha=4), CPU
    )
    tokenizador = cargar_tokenizador(modelo_diminuto)
    ids, _ = _ids(tokenizador)
    modelo.completo.eval()
    with torch.no_grad():
        salida = modelo.completo.generate(
            input_ids=ids[:, :6], attention_mask=torch.ones_like(ids[:, :6]), max_new_tokens=3, do_sample=False
        )
    assert salida.shape == (1, 9)
