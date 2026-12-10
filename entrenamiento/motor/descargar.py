"""Descarga del checkpoint base desde Hugging Face a una carpeta local, con marcador de descarga completa."""

from __future__ import annotations

import json
from pathlib import Path

MARCADOR = "descarga_completa.json"
PATRONES_TOKENIZADOR = (
    "tokenizer*",
    "chat_template*",
    "special_tokens_map.json",
    "config.json",
    "generation_config.json",
)


def descarga_completa(carpeta: Path) -> bool:
    return (carpeta / MARCADOR).is_file() and (carpeta / "config.json").is_file()


def _hay_pesos(carpeta: Path) -> bool:
    return bool(list(carpeta.glob("*.safetensors")))


def descargar(repo_id: str, carpeta: Path, solo_tokenizador: bool = False) -> Path:
    """Descarga (o completa) el repo en `carpeta`. Es reanudable: huggingface_hub salta lo ya bajado."""
    from huggingface_hub import snapshot_download

    if not solo_tokenizador and descarga_completa(carpeta) and _hay_pesos(carpeta):
        return carpeta
    carpeta.mkdir(parents=True, exist_ok=True)
    patrones = list(PATRONES_TOKENIZADOR) if solo_tokenizador else None
    snapshot_download(repo_id=repo_id, local_dir=str(carpeta), allow_patterns=patrones)
    if not solo_tokenizador:
        if not _hay_pesos(carpeta):
            raise RuntimeError(f"la descarga de {repo_id} terminó sin archivos .safetensors en {carpeta}")
        (carpeta / MARCADOR).write_text(json.dumps({"repo_id": repo_id}, indent=2), encoding="utf-8")
    return carpeta
