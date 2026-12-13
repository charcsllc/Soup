"""Fusión del adaptador LoRA en el checkpoint base sin cargar el modelo: parcheo en sitio de safetensors.

Se copia cada archivo del modelo base tal cual y, en los safetensors, se sobrescriben solo los
bytes de los tensores afectados con W' = W + (alpha/r)·B·A (mismo dtype, misma forma, misma
cabecera). El resultado es un checkpoint de Hugging Face idéntico al original salvo esos pesos,
con la licencia y un aviso de origen añadidos.
"""

from __future__ import annotations

import json
import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path

import torch

PREFIJO_PEFT = "base_model.model."
SUFIJO_A = ".lora_A.weight"
SUFIJO_B = ".lora_B.weight"
DTYPES_SAFETENSORS = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32}
CARPETAS_EXCLUIDAS = (".cache",)
AVISO_DE_ORIGEN = """# Aviso de origen

Este checkpoint es un derivado de `{repo_id}` (NVIDIA Nemotron 3.5 Bolt E4B, arquitectura
gemma4), publicado bajo la licencia OpenMDW-1.1, cuyo texto se conserva junto a este archivo.
Según la ficha del modelo original, NVIDIA lo post-entrenó a partir de Gemma-4-E4B-it (Apache-2.0).

Modificación: ajuste fino con LoRA (r={r}, alpha={alpha}) sobre las proyecciones de atención y
MLP de las {capas} capas del decodificador de texto, fusionado en los pesos originales en bf16.
Se modificaron {tensores} tensores; el resto del checkpoint (embeddings, torres de visión y audio,
tokenizador y configuración) es idéntico al original.

Si redistribuyes este modelo, conserva este aviso y el archivo de licencia.
"""


@dataclass
class InformeDeFusion:
    tensores_parcheados: int = 0
    archivos_copiados: int = 0
    claves_sin_destino: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Parche:
    a: torch.Tensor
    b: torch.Tensor
    escala: float

    def aplicar(self, peso: torch.Tensor) -> torch.Tensor:
        delta = (self.b.float() @ self.a.float()) * self.escala
        if delta.shape != peso.shape:
            raise ValueError(f"forma del delta {tuple(delta.shape)} distinta de la del peso {tuple(peso.shape)}")
        return (peso.float() + delta).to(peso.dtype)


def leer_cabecera(ruta: Path) -> tuple[dict, int]:
    """Devuelve la cabecera JSON del safetensors y el desplazamiento del primer byte de datos."""
    with open(ruta, "rb") as archivo:
        (longitud,) = struct.unpack("<Q", archivo.read(8))
        cabecera = json.loads(archivo.read(longitud).decode("utf-8"))
    return cabecera, 8 + longitud


def cargar_parches(carpeta_adaptador: Path) -> tuple[dict[str, Parche], dict]:
    from safetensors.torch import load_file

    config = json.loads((carpeta_adaptador / "adapter_config.json").read_text(encoding="utf-8"))
    if config.get("use_rslora"):
        escala = float(config["lora_alpha"]) / (float(config["r"]) ** 0.5)
    else:
        escala = float(config["lora_alpha"]) / float(config["r"])
    pesos = load_file(str(carpeta_adaptador / "adapter_model.safetensors"))
    parches: dict[str, Parche] = {}
    for clave, tensor in pesos.items():
        if not clave.endswith(SUFIJO_A):
            continue
        modulo = clave[: -len(SUFIJO_A)]
        clave_b = modulo + SUFIJO_B
        if clave_b not in pesos:
            raise ValueError(f"el adaptador tiene {clave} pero no {clave_b}")
        if modulo.startswith(PREFIJO_PEFT):
            modulo = modulo[len(PREFIJO_PEFT) :]
        parches[modulo + ".weight"] = Parche(a=tensor, b=pesos[clave_b], escala=escala)
    if not parches:
        raise ValueError(f"no se encontraron pares lora_A/lora_B en {carpeta_adaptador}")
    return parches, config


def _bytes_de(tensor: torch.Tensor) -> bytes:
    return tensor.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()


def parchear_safetensors(origen: Path, destino: Path, parches: dict[str, Parche]) -> int:
    """Copia `origen` en `destino` y sobrescribe en sitio los tensores que tienen parche. Devuelve cuántos."""
    from safetensors import safe_open

    shutil.copyfile(origen, destino)
    cabecera, base = leer_cabecera(origen)
    afectadas = [clave for clave in cabecera if clave in parches]
    if not afectadas:
        return 0
    with safe_open(str(origen), framework="pt", device="cpu") as lector, open(destino, "r+b") as escritor:
        for clave in afectadas:
            info = cabecera[clave]
            dtype = DTYPES_SAFETENSORS.get(info["dtype"])
            if dtype is None:
                raise ValueError(f"{clave}: dtype {info['dtype']} no soportado para la fusión")
            peso = lector.get_tensor(clave)
            nuevo = parches[clave].aplicar(peso)
            datos = _bytes_de(nuevo)
            inicio, fin = info["data_offsets"]
            if len(datos) != fin - inicio:
                raise ValueError(f"{clave}: {len(datos)} bytes nuevos frente a {fin - inicio} en el archivo")
            escritor.seek(base + inicio)
            escritor.write(datos)
    return len(afectadas)


def _archivos_a_copiar(carpeta_base: Path) -> list[Path]:
    return sorted(
        p
        for p in carpeta_base.iterdir()
        if p.is_file() and not p.name.startswith(".") and not p.name.endswith((".tmp", ".lock"))
    )


def fusion_de_referencia(carpeta_base: Path, carpeta_adaptador: Path) -> torch.nn.Module:
    """Base+adaptador fusionados por PEFT en f32 y redondeados a bf16 solo en los parámetros: la referencia
    exacta con la que comparar el checkpoint de `fusionar`.

    Comparar contra la suma sin redondear hace que un modelo diminuto aleatorio amplifique el redondeo bf16
    hasta décimas en los logits; redondear el modelo entero con `.to(bfloat16)` degradaría los buffers f32
    de RoPE y haría la diferencia depender de la longitud de la secuencia.
    """
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    base = AutoModelForCausalLM.from_pretrained(str(carpeta_base), dtype=torch.float32)
    referencia = PeftModel.from_pretrained(base, str(carpeta_adaptador)).merge_and_unload()
    with torch.no_grad():
        for parametro in referencia.parameters():
            parametro.copy_(parametro.to(torch.bfloat16).float())
    return referencia


def fusionar(carpeta_base: Path, carpeta_adaptador: Path, destino: Path, repo_id: str = "") -> InformeDeFusion:
    """Crea en `destino` el checkpoint fusionado. Falla si alguna clave del adaptador no existe en el base."""
    parches, config = cargar_parches(carpeta_adaptador)
    destino.mkdir(parents=True, exist_ok=True)
    informe = InformeDeFusion()
    claves_vistas: set[str] = set()
    for archivo in _archivos_a_copiar(carpeta_base):
        salida = destino / archivo.name
        if archivo.suffix == ".safetensors":
            cabecera, _ = leer_cabecera(archivo)
            claves_vistas.update(k for k in cabecera if k in parches)
            informe.tensores_parcheados += parchear_safetensors(archivo, salida, parches)
        else:
            shutil.copyfile(archivo, salida)
        informe.archivos_copiados += 1
    informe.claves_sin_destino = sorted(set(parches) - claves_vistas)
    if informe.claves_sin_destino:
        muestra = ", ".join(informe.claves_sin_destino[:5])
        raise ValueError(
            f"{len(informe.claves_sin_destino)} tensores del adaptador no existen en el modelo base: {muestra}"
        )
    capas = len({clave.split(".layers.")[1].split(".")[0] for clave in parches if ".layers." in clave})
    (destino / "AVISO_DE_ORIGEN.md").write_text(
        AVISO_DE_ORIGEN.format(
            repo_id=repo_id or carpeta_base.name,
            r=config["r"],
            alpha=config["lora_alpha"],
            capas=capas,
            tensores=informe.tensores_parcheados,
        ),
        encoding="utf-8",
    )
    return informe
