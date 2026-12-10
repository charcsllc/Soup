"""Checkpoint gemma4 diminuto con el tokenizador real, para autotests y tests unitarios en CPU.

Reproduce la estructura del modelo grande (multimodal, PLE, KV compartido, softcapping, pesos
atados) con dimensiones mínimas, de modo que todo el flujo (carga en streaming, NF4, LoRA,
pérdida troceada, checkpoints, fusión, generación) se puede ejecutar en segundos sin GPU.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ARCHIVOS_TOKENIZADOR = ("tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "special_tokens_map.json")
VOCABULARIO_REAL = 262144


def configuracion_diminuta(vocab: int = VOCABULARIO_REAL, capas: int = 6, oculto: int = 64) -> dict:
    """Config multimodal mínima (texto + visión + audio) con el vocabulario del tokenizador real."""
    tipos = ["sliding_attention" if (i + 1) % 3 else "full_attention" for i in range(capas)]
    return {
        "architectures": ["Gemma4ForConditionalGeneration"],
        "model_type": "gemma4",
        "dtype": "bfloat16",
        "tie_word_embeddings": True,
        "eos_token_id": [1, 106],
        "image_token_id": 262145 if vocab > 262145 else vocab - 3,
        "audio_token_id": vocab - 4,
        "video_token_id": vocab - 5,
        "boi_token_id": vocab - 6,
        "eoi_token_id": vocab - 7,
        "boa_token_id": vocab - 8,
        "eoa_token_id": vocab - 9,
        "eoa_token_index": vocab - 10,
        "vision_soft_tokens_per_image": 4,
        "text_config": {
            "model_type": "gemma4_text",
            "vocab_size": vocab,
            "vocab_size_per_layer_input": vocab,
            "hidden_size": oculto,
            "intermediate_size": oculto * 2,
            "num_hidden_layers": capas,
            "num_attention_heads": 4,
            "num_key_value_heads": 2,
            "head_dim": 16,
            "num_kv_shared_layers": 2,
            "hidden_size_per_layer_input": 8,
            "layer_types": tipos,
            "per_layer_config": {str(i): {"head_dim": 32} for i, t in enumerate(tipos) if t == "full_attention"},
            "sliding_window": 8,
            "max_position_embeddings": 512,
            "final_logit_softcapping": 30.0,
            "rms_norm_eps": 1e-6,
            "hidden_activation": "gelu_pytorch_tanh",
            "attention_bias": False,
            "bos_token_id": 2,
            "eos_token_id": 1,
            "pad_token_id": 0,
            "rope_parameters": {
                "full_attention": {"partial_rotary_factor": 0.25, "rope_theta": 1000000.0, "rope_type": "proportional"},
                "sliding_attention": {"rope_theta": 10000.0, "rope_type": "default"},
            },
            "use_cache": True,
        },
        "vision_config": {
            "model_type": "gemma4_vision",
            "hidden_size": 32,
            "intermediate_size": 64,
            "num_hidden_layers": 1,
            "num_attention_heads": 2,
            "num_key_value_heads": 2,
            "head_dim": 16,
            "global_head_dim": 16,
            "patch_size": 16,
            "pooling_kernel_size": 3,
            "position_embedding_size": 64,
            "default_output_length": 4,
            "rms_norm_eps": 1e-6,
            "hidden_activation": "gelu_pytorch_tanh",
            "rope_parameters": {"rope_theta": 100.0, "rope_type": "axial"},
            "use_clipped_linears": True,
        },
        "audio_config": {
            "model_type": "gemma4_audio",
            "hidden_size": 32,
            "num_hidden_layers": 1,
            "num_attention_heads": 2,
            "output_proj_dims": 32,
            "conv_kernel_size": 5,
            "subsampling_conv_channels": [8, 4],
            "attention_chunk_size": 12,
            "attention_context_left": 13,
            "attention_context_right": 0,
            "attention_logit_cap": 50.0,
            "rms_norm_eps": 1e-6,
            "residual_weight": 0.5,
            "hidden_act": "silu",
            "use_clipped_linears": True,
        },
    }


def copiar_tokenizador(origen: Path, destino: Path) -> None:
    for nombre in ARCHIVOS_TOKENIZADOR:
        if (origen / nombre).is_file():
            shutil.copy2(origen / nombre, destino / nombre)
    if not (destino / "tokenizer.json").is_file():
        raise FileNotFoundError(f"no hay tokenizer.json en {origen}")


def crear_modelo_diminuto(destino: Path, tokenizador: Path, semilla: int = 0) -> Path:
    """Escribe en `destino` un checkpoint HF completo (config, safetensors, tokenizador) y lo devuelve."""
    import torch
    from transformers import AutoConfig, AutoModelForCausalLM

    destino.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(semilla)
    config = AutoConfig.for_model(**configuracion_diminuta())
    modelo = AutoModelForCausalLM.from_config(config, dtype=torch.bfloat16)
    modelo.save_pretrained(str(destino), safe_serialization=True)
    copiar_tokenizador(tokenizador, destino)
    return destino
