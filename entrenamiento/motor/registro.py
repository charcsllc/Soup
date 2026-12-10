"""Mensajes por consola y registro JSONL de los pasos. Solo biblioteca estándar."""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def formatear_duracion(segundos: float) -> str:
    segundos = max(0, int(segundos))
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}h{minutos:02d}m"
    if minutos:
        return f"{minutos}m{seg:02d}s"
    return f"{seg}s"


def formatear_bytes(cantidad: float) -> str:
    return f"{cantidad / 1024**3:.2f} GB"


@dataclass
class Registro:
    """Imprime con prefijo y hora relativa, y añade cada evento a un JSONL si se le da ruta."""

    ruta: Path | None = None
    inicio: float = field(default_factory=time.monotonic)

    def decir(self, mensaje: str, etapa: str = "motor") -> None:
        transcurrido = formatear_duracion(time.monotonic() - self.inicio)
        print(f"[{etapa} +{transcurrido}] {mensaje}", flush=True)

    def error(self, mensaje: str, etapa: str = "motor") -> None:
        print(f"[{etapa}] ERROR: {mensaje}", file=sys.stderr, flush=True)

    def anotar(self, **datos: Any) -> None:
        if self.ruta is None:
            return
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        datos.setdefault("hora", time.time())
        with open(self.ruta, "a", encoding="utf-8") as archivo:
            archivo.write(json.dumps(datos, ensure_ascii=False) + "\n")
