"""Bancos de evaluación externos con corrección automática: HumanEval, MBPP, GSM8K y MATH-500.

Los problemas se descargan una vez (revisión fijada) a `.herramientas/bancos/` y se corrigen ejecutando
los tests (código) o comparando la respuesta final (matemáticas). Es la medida externa que dice si el
entrenamiento ayuda: se pasa con el modelo base y con cada adaptador y se comparan los resultados.
La carga y la corrección no dependen de torch; la generación llega como un `Generador`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from .ejecutor import ResultadoEjecucion, ejecutar
from .generacion import Generador, mensajes_codigo, mensajes_matematicas
from .resolver import Ejecutar, TareaCodigo, resolver_codigo, resolver_matematicas
from .verificadores import respuesta_final, respuesta_sencilla, respuestas_equivalentes

BANCOS: dict[str, dict] = {
    "humaneval": {
        "repo": "openai/openai_humaneval",
        "revision": "7dce6050a7d6d172f3cc5c32aa97f52fa1a2e544",
        "archivo": "openai_humaneval/test-00000-of-00001.parquet",
        "licencia": "MIT",
        "tipo": "codigo",
    },
    "mbpp": {
        "repo": "google-research-datasets/mbpp",
        "revision": "4bb6404fdc6cacfda99d4ac4205087b89d32030c",
        "archivo": "sanitized/test-00000-of-00001.parquet",
        "licencia": "CC-BY-4.0",
        "tipo": "codigo",
    },
    "gsm8k": {
        "repo": "openai/gsm8k",
        "revision": "740312add88f781978c0658806c59bc2815b9866",
        "archivo": "main/test-00000-of-00001.parquet",
        "licencia": "MIT",
        "tipo": "matematicas",
    },
    "math500": {
        "repo": "HuggingFaceH4/MATH-500",
        "revision": "6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be",
        "archivo": "test.jsonl",
        "licencia": "MIT (subconjunto de MATH / PRM800K)",
        "tipo": "matematicas",
    },
}
RE_IMPORT = re.compile(r"^(?:from\s+\S+\s+import\s+.+|import\s+.+)$", re.MULTILINE)
RE_MILES = re.compile(r"(?<=\d),(?=\d{3}\b)")


@dataclass(frozen=True)
class Problema:
    banco: str
    id: str
    enunciado: str
    tipo: str  # codigo | matematicas
    respuesta: str = ""
    tests: tuple[str, ...] = ()
    preambulo: str = ""


@dataclass
class VeredictoBanco:
    banco: str
    id: str
    correcto: bool
    intentos: int
    detalle: str
    respuesta: str


@dataclass
class ResultadoBanco:
    veredictos: list[VeredictoBanco]

    @property
    def aciertos(self) -> int:
        return sum(v.correcto for v in self.veredictos)

    @property
    def total(self) -> int:
        return len(self.veredictos)

    def por_banco(self) -> dict[str, tuple[int, int]]:
        resumen: dict[str, tuple[int, int]] = {}
        for v in self.veredictos:
            aciertos, total = resumen.get(v.banco, (0, 0))
            resumen[v.banco] = (aciertos + int(v.correcto), total + 1)
        return resumen

    def describir(self) -> str:
        partes = [f"{nombre} {a}/{t} ({100 * a / t:.1f} %)" for nombre, (a, t) in sorted(self.por_banco().items())]
        return " · ".join(partes) if partes else "sin problemas"

    def guardar(self, ruta: Path, **metadatos: object) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        datos = {
            **metadatos,
            "aciertos": self.aciertos,
            "total": self.total,
            "por_banco": {k: {"aciertos": a, "total": t} for k, (a, t) in self.por_banco().items()},
            "veredictos": [asdict(v) for v in self.veredictos],
        }
        ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def ruta_local(nombre: str, carpeta: Path) -> Path:
    banco = BANCOS[nombre]
    return carpeta / banco["repo"].replace("/", "__") / banco["archivo"]


def descargar_banco(nombre: str, carpeta: Path) -> Path:
    """Descarga el archivo del banco (revisión fijada) si no está ya en la caché y devuelve su ruta."""
    local = ruta_local(nombre, carpeta)
    if not local.is_file():
        from huggingface_hub import hf_hub_download

        banco = BANCOS[nombre]
        hf_hub_download(
            repo_id=banco["repo"],
            filename=banco["archivo"],
            repo_type="dataset",
            revision=banco["revision"],
            local_dir=carpeta / banco["repo"].replace("/", "__"),
        )
    return local


def _leer_parquet(ruta: Path) -> list[dict]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError("falta pyarrow para leer los bancos: `uv pip install pyarrow` en el venv") from exc
    return pq.read_table(ruta).to_pylist()


def _leer_jsonl(ruta: Path) -> list[dict]:
    with open(ruta, encoding="utf-8") as archivo:
        return [json.loads(linea) for linea in archivo if linea.strip()]


def _lista(valor: object) -> list[str]:
    if isinstance(valor, str):
        valor = json.loads(valor) if valor.strip() else []
    return [str(x) for x in (valor or [])]


def problemas_humaneval(filas: Sequence[dict]) -> list[Problema]:
    problemas = []
    for fila in filas:
        enunciado = (
            "Implement the following Python function so that it does what its docstring says. Return the complete "
            f"function, including its signature.\n\n```python\n{fila['prompt'].rstrip()}\n```"
        )
        test = f"{fila['test']}\n\ncheck({fila['entry_point']})"
        preambulo = "\n".join(RE_IMPORT.findall(fila["prompt"]))
        problemas.append(Problema("humaneval", fila["task_id"], enunciado, "codigo", "", (test,), preambulo))
    return problemas


def problemas_mbpp(filas: Sequence[dict]) -> list[Problema]:
    problemas = []
    for fila in filas:
        tests = tuple(_lista(fila["test_list"]))
        if not tests:
            continue
        enunciado = f"{fila['prompt'].strip()}\n\nYour code should pass this test:\n```python\n{tests[0]}\n```"
        preambulo = "\n".join(_lista(fila.get("test_imports")))
        problemas.append(Problema("mbpp", str(fila["task_id"]), enunciado, "codigo", "", tests, preambulo))
    return problemas


def problemas_gsm8k(filas: Sequence[dict]) -> list[Problema]:
    problemas = []
    for indice, fila in enumerate(filas):
        respuesta = RE_MILES.sub("", fila["answer"].rsplit("####", 1)[-1].strip())
        problemas.append(Problema("gsm8k", str(indice), fila["question"].strip(), "matematicas", respuesta))
    return problemas


def problemas_math500(filas: Sequence[dict]) -> list[Problema]:
    """Solo los problemas con respuesta numérica o fraccionaria: son los que se corrigen sin ambigüedad."""
    problemas = []
    for fila in filas:
        canonica = respuesta_sencilla(fila["answer"])
        if canonica is None:
            continue
        problemas.append(Problema("math500", fila["unique_id"], fila["problem"].strip(), "matematicas", canonica))
    return problemas


LECTORES = {
    "humaneval": (_leer_parquet, problemas_humaneval),
    "mbpp": (_leer_parquet, problemas_mbpp),
    "gsm8k": (_leer_parquet, problemas_gsm8k),
    "math500": (_leer_jsonl, problemas_math500),
}


def cargar_banco(nombre: str, carpeta: Path, limite: int | None = None) -> list[Problema]:
    if nombre not in BANCOS:
        raise ValueError(f"banco desconocido {nombre!r}; los conocidos son {sorted(BANCOS)}")
    leer, convertir = LECTORES[nombre]
    problemas = convertir(leer(descargar_banco(nombre, carpeta)))
    return problemas[:limite] if limite else problemas


def _mensajes(problema: Problema) -> list[dict]:
    if problema.tipo == "codigo":
        return mensajes_codigo(problema.enunciado)
    return mensajes_matematicas(problema.enunciado)


def evaluar_problemas(
    problemas: Sequence[Problema],
    generador: Generador,
    intentos: int = 1,
    muestras: int = 1,
    ejecutar_tests: Ejecutar = ejecutar,
) -> ResultadoBanco:
    """Resuelve todos los problemas (código con hasta `intentos` correcciones; matemáticas con `muestras` votos)."""
    veredictos: list[VeredictoBanco] = []
    de_codigo = [p for p in problemas if p.tipo == "codigo"]
    de_mates = [p for p in problemas if p.tipo == "matematicas"]
    if de_codigo:
        tareas = [TareaCodigo(_mensajes(p), p.tests, p.preambulo) for p in de_codigo]
        for problema, resolucion in zip(de_codigo, resolver_codigo(generador, tareas, intentos, ejecutar_tests)):
            veredictos.append(
                VeredictoBanco(
                    problema.banco,
                    problema.id,
                    resolucion.correcto,
                    resolucion.intentos,
                    resolucion.detalle,
                    resolucion.respuesta,
                )
            )
    if de_mates:
        resoluciones = resolver_matematicas(generador, [_mensajes(p) for p in de_mates], muestras)
        for problema, resolucion in zip(de_mates, resoluciones):
            obtenida = respuesta_final(resolucion.respuesta)
            correcto = respuestas_equivalentes(problema.respuesta, obtenida)
            detalle = f"esperado {problema.respuesta!r}, obtenido {obtenida!r}; {resolucion.detalle}"
            veredictos.append(
                VeredictoBanco(
                    problema.banco, problema.id, correcto, resolucion.intentos, detalle, resolucion.respuesta
                )
            )
    return ResultadoBanco(veredictos)


__all__ = [
    "BANCOS",
    "Problema",
    "ResultadoBanco",
    "ResultadoEjecucion",
    "VeredictoBanco",
    "cargar_banco",
    "descargar_banco",
    "evaluar_problemas",
]
