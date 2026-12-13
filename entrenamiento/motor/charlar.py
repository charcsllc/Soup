"""Chat interactivo por consola con el modelo (base, base + adaptador o fusionado)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import torch

from .modelo import Modelo

SISTEMA_POR_DEFECTO = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el idioma del usuario "
    "(español por defecto), con precisión y sin relleno, y verificas tu trabajo antes de responder."
)


def _ids(tokenizador: Any, mensajes: list[dict], pensar: bool = False) -> list[int]:
    salida = tokenizador.apply_chat_template(
        mensajes, tokenize=True, add_generation_prompt=True, enable_thinking=pensar
    )
    if hasattr(salida, "keys"):
        salida = salida["input_ids"]
    return [int(x) for x in salida]


@torch.no_grad()
def responder(
    modelo: Modelo,
    tokenizador: Any,
    mensajes: list[dict],
    max_nuevos: int,
    en_pantalla: bool = True,
    pensar: bool = False,
) -> str:
    """Con `pensar`, el prompt abre el canal de razonamiento del modelo; lo pensado se imprime antes de la respuesta."""
    from transformers import TextStreamer

    modelo.completo.eval()
    ids = torch.tensor([_ids(tokenizador, mensajes, pensar)], dtype=torch.long, device=modelo.colocacion.dispositivo)
    streamer = TextStreamer(tokenizador, skip_prompt=True, skip_special_tokens=True) if en_pantalla else None
    salida = modelo.completo.generate(
        input_ids=ids,
        attention_mask=torch.ones_like(ids),
        max_new_tokens=max_nuevos,
        do_sample=True,
        temperature=0.7,
        top_p=0.95,
        pad_token_id=tokenizador.pad_token_id,
        streamer=streamer,
    )
    return tokenizador.decode(salida[0, ids.shape[1] :], skip_special_tokens=True)


def bucle(
    modelo: Modelo, tokenizador: Any, max_nuevos: int = 1024, sistema: str = SISTEMA_POR_DEFECTO, pensar: bool = False
) -> None:
    modo = " Modo de razonamiento activado." if pensar else ""
    print(f"Chat listo.{modo} Escribe tu mensaje; `/nuevo` reinicia la conversación y `/salir` termina.\n")
    mensajes: list[dict] = [{"role": "system", "content": sistema}]
    while True:
        try:
            texto = input("tú> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not texto:
            continue
        if texto == "/salir":
            return
        if texto == "/nuevo":
            mensajes = [{"role": "system", "content": sistema}]
            print("(conversación reiniciada)")
            continue
        mensajes.append({"role": "user", "content": texto})
        print("modelo> ", end="", flush=True)
        respuesta = responder(modelo, tokenizador, mensajes, max_nuevos, pensar=pensar)
        print()
        mensajes.append({"role": "assistant", "content": respuesta})


def carpeta_de_pesos(fusionado: Path, base: Path) -> Path:
    """Prefiere el modelo fusionado si existe; si no, el base (con el adaptador cargado aparte)."""
    return fusionado if (fusionado / "config.json").is_file() else base
