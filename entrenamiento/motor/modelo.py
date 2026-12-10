"""Carga del modelo gemma4 en una GPU de 8 GB y preparación para LoRA.

Estrategia («opción M»):

1. Se construye el modelo en el dispositivo `meta` (sin memoria) y se leen los safetensors
   tensor a tensor, colocando cada uno donde le toca sin pasar por una copia completa en RAM:
   - `nn.Linear` grandes de las capas del decodificador → `bnb.nn.Linear4bit` (NF4) en la GPU;
   - embeddings principales, normas, proyecciones y `lm_head` (atado) → GPU en bf16;
   - tabla de embeddings por capa (PLE, 2,8 B parámetros) → RAM detrás de un wrapper que hace la
     búsqueda en CPU y devuelve el resultado en el dispositivo de los ids (o GPU si sobra VRAM);
   - torres de visión y audio → CPU, congeladas (no intervienen en texto).
2. Se recrean los buffers no persistentes (rotatorios, escalas de embedding).
3. Se congela todo y se aplica LoRA con PEFT solo a las proyecciones de las capas.

Trampa evitada: `Gemma4ForCausalLM.from_pretrained` sobre el checkpoint multimodal no da error
pero deja todos los pesos aleatorios. Aquí siempre se usa la clase multimodal y se entrena
`model.language_model` + `lm_head` directamente.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
from torch import nn

from .configuracion import ConfigLora, ConfigModelo

MARGEN_VRAM_PARA_PLE = 3.5 * 1024**3  # bytes libres que deben quedar tras subir la PLE
PROYECCIONES_CUANTIZABLES = re.compile(r"^model\.language_model\.layers\.\d+\.(self_attn|mlp)\.\w+_proj$")
PREFIJO_PLE = "model.language_model.embed_tokens_per_layer"
PREFIJOS_EN_CPU = ("model.vision_tower", "model.audio_tower", "model.embed_vision", "model.embed_audio")


class ErrorDeCarga(RuntimeError):
    """El checkpoint no encaja con la arquitectura esperada o no cabe donde debe."""


@dataclass(frozen=True)
class Colocacion:
    dispositivo: torch.device
    cuantizar: bool
    ple_en_gpu: bool
    dtype: torch.dtype = torch.bfloat16

    def describir(self) -> str:
        return (
            f"dispositivo={self.dispositivo} · "
            f"capas={'NF4' if self.cuantizar else str(self.dtype).replace('torch.', '')} · "
            f"PLE={'GPU' if self.ple_en_gpu else 'CPU'}"
        )


@dataclass
class InformeDeCarga:
    tensores_cargados: int = 0
    tensores_ignorados: int = 0
    modulos_cuantizados: int = 0
    bytes_en_dispositivo: int = 0
    bytes_en_cpu: int = 0

    def __str__(self) -> str:
        return (
            f"{self.tensores_cargados} tensores cargados · {self.tensores_ignorados} ignorados (KV compartido) · "
            f"{self.modulos_cuantizados} módulos en NF4 · "
            f"{self.bytes_en_dispositivo / 1024**3:.2f} GB en el dispositivo · "
            f"{self.bytes_en_cpu / 1024**3:.2f} GB en CPU"
        )


class IncrustacionEnCPU(nn.Module):
    """Envuelve un `nn.Embedding` que vive en CPU: busca allí y devuelve en el dispositivo de los ids."""

    def __init__(self, interno: nn.Module) -> None:
        super().__init__()
        self.interno = interno

    @property
    def weight(self) -> torch.Tensor:
        return self.interno.weight

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        return self.interno(ids.to("cpu")).to(ids.device, non_blocking=True)


@dataclass
class Modelo:
    completo: nn.Module  # Gemma4ForConditionalGeneration, envuelto por PEFT si hay LoRA
    decodificador: nn.Module  # model.language_model
    cabeza: nn.Linear  # lm_head (atado a embed_tokens)
    softcap: float
    colocacion: Colocacion
    informe: InformeDeCarga

    def ocultos(self, input_ids: torch.Tensor) -> torch.Tensor:
        """Estados ocultos finales [1, T, H] del decodificador, sin logits."""
        salida = self.decodificador(input_ids=input_ids.to(self.colocacion.dispositivo), use_cache=False)
        return salida.last_hidden_state

    def parametros_entrenables(self) -> list[nn.Parameter]:
        return [p for p in self.completo.parameters() if p.requires_grad]


def bitsandbytes_disponible() -> bool:
    try:
        import bitsandbytes  # noqa: F401
    except Exception:  # noqa: BLE001 - cualquier fallo de importación significa «no disponible»
        return False
    return True


def resolver_colocacion(cfg: ConfigModelo, dispositivo: torch.device | None = None) -> Colocacion:
    """Decide dispositivo, cuantización y sitio provisional de la PLE a partir de la config y el hardware."""
    if dispositivo is None:
        dispositivo = torch.device("cuda:0") if torch.cuda.is_available() else torch.device("cpu")
    hay_bnb = bitsandbytes_disponible()
    if cfg.cuantizar_4bit == "auto":
        cuantizar = dispositivo.type == "cuda" and hay_bnb
    else:
        cuantizar = bool(cfg.cuantizar_4bit)
        if cuantizar and not hay_bnb:
            raise ErrorDeCarga("cuantizar_4bit=true pero bitsandbytes no está instalado o no importa en esta máquina")
    if dispositivo.type != "cuda":
        ple_en_gpu = False
    elif cfg.ple_en_gpu == "auto":
        ple_en_gpu = False  # se decide de verdad tras colocar el resto; ver `_decidir_ple`
    else:
        ple_en_gpu = bool(cfg.ple_en_gpu)
    # En CPU (autotest, tests) bf16 va por software y es ~25× más lento que fp32; en GPU bf16 es nativo.
    dtype = torch.bfloat16 if dispositivo.type == "cuda" else torch.float32
    return Colocacion(dispositivo=dispositivo, cuantizar=cuantizar, ple_en_gpu=ple_en_gpu, dtype=dtype)


def cargar_tokenizador(carpeta: Path) -> Any:
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(str(carpeta))


def _construir_en_meta(carpeta: Path, dtype: torch.dtype) -> nn.Module:
    from transformers import AutoConfig, AutoModelForCausalLM

    config = AutoConfig.from_pretrained(str(carpeta))
    if getattr(config, "model_type", None) != "gemma4":
        raise ErrorDeCarga(f"se esperaba un checkpoint gemma4 y config.json dice model_type={config.model_type!r}")
    with torch.device("meta"):
        modelo = AutoModelForCausalLM.from_config(config, dtype=dtype)
    if not hasattr(modelo, "model") or not hasattr(modelo.model, "language_model"):
        raise ErrorDeCarga(
            f"la clase {type(modelo).__name__} no expone model.language_model; se esperaba la multimodal"
        )
    return modelo


def _materializar_torres(modelo: nn.Module, dtype: torch.dtype) -> None:
    """Crea de verdad (en CPU) los submódulos multimodales, para que sus buffers no persistentes sean válidos."""
    nucleo = modelo.model
    for nombre in ("vision_tower", "audio_tower"):
        torre = getattr(nucleo, nombre, None)
        if torre is None:
            continue
        with torch.device("cpu"):
            nueva = type(torre)(torre.config)
        setattr(nucleo, nombre, nueva.to(dtype))
    for nombre in ("embed_vision", "embed_audio"):
        modulo = getattr(nucleo, nombre, None)
        if modulo is not None:
            modulo.to_empty(device="cpu")


def _rutas_de_tensores(carpeta: Path) -> dict[str, Path]:
    indice = carpeta / "model.safetensors.index.json"
    if indice.is_file():
        mapa = json.loads(indice.read_text(encoding="utf-8"))["weight_map"]
        return {clave: carpeta / archivo for clave, archivo in mapa.items()}
    unico = carpeta / "model.safetensors"
    if not unico.is_file():
        raise ErrorDeCarga(f"no hay model.safetensors ni model.safetensors.index.json en {carpeta}")
    from safetensors import safe_open

    with safe_open(str(unico), framework="pt", device="cpu") as archivo:
        return {clave: unico for clave in archivo.keys()}


def _destino(clave: str, colocacion: Colocacion) -> torch.device:
    if clave.startswith(PREFIJOS_EN_CPU):
        return torch.device("cpu")
    if clave.startswith(PREFIJO_PLE) and not colocacion.ple_en_gpu:
        return torch.device("cpu")
    return colocacion.dispositivo


def _reemplazar_por_4bit(
    padre: nn.Module, nombre: str, lineal: nn.Linear, peso: torch.Tensor, colocacion: Colocacion
) -> int:
    import bitsandbytes as bnb

    nuevo = bnb.nn.Linear4bit(
        lineal.in_features,
        lineal.out_features,
        bias=lineal.bias is not None,
        compute_dtype=colocacion.dtype,
        compress_statistics=True,
        quant_type="nf4",
        device="meta",
    )
    parametro = bnb.nn.Params4bit(
        peso.to(colocacion.dtype), requires_grad=False, compress_statistics=True, quant_type="nf4", module=nuevo
    )
    nuevo.weight = parametro.to(colocacion.dispositivo)  # aquí se cuantiza
    setattr(padre, nombre, nuevo)
    return nuevo.weight.numel() * nuevo.weight.element_size()


def _asignar(modulo: nn.Module, atributo: str, tensor: torch.Tensor, destino: torch.device, dtype: torch.dtype) -> int:
    if atributo in modulo._parameters:
        valor = tensor.to(device=destino, dtype=dtype if tensor.is_floating_point() else None)
        modulo._parameters[atributo] = nn.Parameter(valor, requires_grad=False)
    elif atributo in modulo._buffers:
        actual = modulo._buffers[atributo]
        dtype_buffer = actual.dtype if actual is not None and tensor.is_floating_point() else None
        modulo._buffers[atributo] = tensor.to(device=destino, dtype=dtype_buffer)
    else:
        return -1
    return tensor.numel() * (torch.finfo(dtype).bits // 8 if tensor.is_floating_point() else tensor.element_size())


def _cargar_clave(
    modelo: nn.Module, clave: str, tensor: torch.Tensor, colocacion: Colocacion, informe: InformeDeCarga
) -> None:
    ruta_modulo, atributo = clave.rsplit(".", 1)
    try:
        modulo = modelo.get_submodule(ruta_modulo)
    except AttributeError:
        informe.tensores_ignorados += 1
        return
    destino = _destino(clave, colocacion)
    if (
        colocacion.cuantizar
        and atributo == "weight"
        and isinstance(modulo, nn.Linear)
        and PROYECCIONES_CUANTIZABLES.match(ruta_modulo)
    ):
        ruta_padre, nombre = ruta_modulo.rsplit(".", 1)
        bytes_ = _reemplazar_por_4bit(modelo.get_submodule(ruta_padre), nombre, modulo, tensor, colocacion)
        informe.modulos_cuantizados += 1
    else:
        bytes_ = _asignar(modulo, atributo, tensor, destino, colocacion.dtype)
        if bytes_ < 0:
            informe.tensores_ignorados += 1
            return
    informe.tensores_cargados += 1
    if destino.type == "cpu":
        informe.bytes_en_cpu += bytes_
    else:
        informe.bytes_en_dispositivo += bytes_


def _decidir_ple(modelo: nn.Module, cfg: ConfigModelo, colocacion: Colocacion) -> Colocacion:
    """Con ple_en_gpu="auto" y CUDA: sube la PLE solo si deja margen para las activaciones."""
    if cfg.ple_en_gpu != "auto" or colocacion.dispositivo.type != "cuda":
        return colocacion
    ple = modelo.model.language_model.embed_tokens_per_layer.weight
    necesario = ple.numel() * torch.finfo(colocacion.dtype).bits // 8
    libre, _ = torch.cuda.mem_get_info(colocacion.dispositivo)
    cabe = libre - necesario > MARGEN_VRAM_PARA_PLE
    return Colocacion(colocacion.dispositivo, colocacion.cuantizar, ple_en_gpu=cabe, dtype=colocacion.dtype)


def _recrear_buffers_del_texto(modelo: nn.Module, colocacion: Colocacion) -> None:
    lm = modelo.model.language_model
    with torch.device(colocacion.dispositivo):
        lm.rotary_emb = type(lm.rotary_emb)(lm.config)
    for nombre in ("embed_tokens", "embed_tokens_per_layer"):
        emb = getattr(lm, nombre, None)
        if emb is None:
            continue
        emb.embed_scale = nn.Buffer(torch.tensor(emb.scalar_embed_scale, device=emb.weight.device), persistent=False)


def _exigir_sin_meta(modelo: nn.Module) -> None:
    en_meta = [n for n, t in list(modelo.named_parameters()) + list(modelo.named_buffers()) if t.device.type == "meta"]
    if en_meta:
        muestra = ", ".join(en_meta[:6]) + (" …" if len(en_meta) > 6 else "")
        raise ErrorDeCarga(f"{len(en_meta)} tensores no recibieron pesos del checkpoint: {muestra}")


def cargar_base(
    carpeta: Path, cfg: ConfigModelo, colocacion: Colocacion
) -> tuple[nn.Module, Colocacion, InformeDeCarga]:
    """Construye el modelo y carga los pesos en streaming según `colocacion`. Devuelve también la colocación final."""
    from safetensors import safe_open

    modelo = _construir_en_meta(carpeta, colocacion.dtype)
    _materializar_torres(modelo, colocacion.dtype)
    informe = InformeDeCarga()
    rutas = _rutas_de_tensores(carpeta)
    claves_ple = sorted(c for c in rutas if c.startswith(PREFIJO_PLE))
    por_archivo: dict[Path, list[str]] = {}
    for clave, ruta in rutas.items():
        if clave not in claves_ple:
            por_archivo.setdefault(ruta, []).append(clave)
    for ruta, claves in por_archivo.items():
        with safe_open(str(ruta), framework="pt", device="cpu") as archivo:
            for clave in claves:
                _cargar_clave(modelo, clave, archivo.get_tensor(clave), colocacion, informe)
    colocacion = _decidir_ple(modelo, cfg, colocacion)
    for clave in claves_ple:
        with safe_open(str(rutas[clave]), framework="pt", device="cpu") as archivo:
            _cargar_clave(modelo, clave, archivo.get_tensor(clave), colocacion, informe)
    lm = modelo.model.language_model
    modelo.lm_head.weight = lm.embed_tokens.weight  # vuelve a atar tras sustituir el parámetro
    _recrear_buffers_del_texto(modelo, colocacion)
    if not colocacion.ple_en_gpu and colocacion.dispositivo.type != "cpu":
        lm.embed_tokens_per_layer = IncrustacionEnCPU(lm.embed_tokens_per_layer)
    _exigir_sin_meta(modelo)
    for parametro in modelo.parameters():
        parametro.requires_grad_(False)
    modelo.is_loaded_in_4bit = colocacion.cuantizar  # PEFT lo consulta para elegir la capa LoRA de 4 bits
    return modelo, colocacion, informe


def patron_lora(modulos: tuple[str, ...]) -> str:
    """Regex de PEFT que solo alcanza las proyecciones de las capas del decodificador de texto."""
    alternativas = "|".join(re.escape(m) for m in modulos)
    return rf".*language_model\.layers\.\d+\.(self_attn|mlp)\.({alternativas})"


def aplicar_lora(modelo: nn.Module, cfg: ConfigLora) -> nn.Module:
    from peft import LoraConfig, get_peft_model

    config = LoraConfig(
        r=cfg.r,
        lora_alpha=cfg.alpha,
        lora_dropout=cfg.dropout,
        bias="none",
        target_modules=patron_lora(cfg.modulos),
        task_type=None,
    )
    envuelto = get_peft_model(modelo, config)
    return envuelto


def activar_checkpointing(modelo: nn.Module) -> None:
    base = modelo.get_base_model() if hasattr(modelo, "get_base_model") else modelo
    base.activation_checkpointing_enable({"use_reentrant": False})
    if hasattr(base, "enable_input_require_grads"):
        pass  # no hace falta con use_reentrant=False: los gradientes fluyen aunque la entrada esté congelada


def cargar_modelo(
    carpeta: Path, cfg_modelo: ConfigModelo, cfg_lora: ConfigLora | None, dispositivo: torch.device | None = None
) -> Modelo:
    """Carga el modelo listo para entrenar (con LoRA) o para inferencia (cfg_lora=None)."""
    colocacion = resolver_colocacion(cfg_modelo, dispositivo)
    base, colocacion, informe = cargar_base(carpeta, cfg_modelo, colocacion)
    softcap = float(base.config.get_text_config().final_logit_softcapping or 0.0)
    completo = base
    if cfg_lora is not None:
        completo = aplicar_lora(base, cfg_lora)
        activar_checkpointing(completo)
    return Modelo(
        completo=completo,
        decodificador=base.model.language_model,
        cabeza=base.lm_head,
        softcap=softcap,
        colocacion=colocacion,
        informe=informe,
    )


def cargar_con_adaptador(
    carpeta: Path, cfg_modelo: ConfigModelo, carpeta_adaptador: Path, dispositivo: torch.device | None = None
) -> Modelo:
    """Carga el modelo base y le aplica un adaptador LoRA guardado (para evaluar o charlar)."""
    from peft import PeftModel

    modelo = cargar_modelo(carpeta, cfg_modelo, None, dispositivo)
    modelo.completo = PeftModel.from_pretrained(modelo.completo, str(carpeta_adaptador), is_trainable=False)
    modelo.completo.eval()
    return modelo


def resumen_parametros(modelo: nn.Module) -> str:
    entrenables = sum(p.numel() for p in modelo.parameters() if p.requires_grad)
    total = sum(p.numel() for p in modelo.parameters())
    return f"{entrenables:,} parámetros entrenables de {total:,} contados en memoria"
