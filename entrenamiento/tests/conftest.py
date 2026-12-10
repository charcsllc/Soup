"""Fixtures compartidas: un checkpoint gemma4 diminuto con el tokenizador real, creado una vez por sesión."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

CANDIDATOS_TOKENIZADOR = (
    os.environ.get("MOTOR_TOKENIZADOR", ""),
    str(RAIZ / "modelos" / "base"),
    str(RAIZ / ".herramientas" / "tokenizador"),
)


def ruta_tokenizador() -> Path | None:
    for candidato in CANDIDATOS_TOKENIZADOR:
        if candidato and (Path(candidato) / "tokenizer.json").is_file():
            return Path(candidato)
    return None


@pytest.fixture(scope="session")
def carpeta_tokenizador() -> Path:
    ruta = ruta_tokenizador()
    if ruta is None:
        pytest.skip(
            "no hay tokenizador: ejecuta `python -m motor descargar --solo-tokenizador` o define MOTOR_TOKENIZADOR"
        )
    return ruta


@pytest.fixture(scope="session")
def modelo_diminuto(tmp_path_factory: pytest.TempPathFactory, carpeta_tokenizador: Path) -> Path:
    from motor.diminuto import crear_modelo_diminuto

    return crear_modelo_diminuto(tmp_path_factory.mktemp("diminuto"), carpeta_tokenizador)


@pytest.fixture(scope="session")
def tokenizador(carpeta_tokenizador: Path):
    from motor.modelo import cargar_tokenizador

    return cargar_tokenizador(carpeta_tokenizador)
