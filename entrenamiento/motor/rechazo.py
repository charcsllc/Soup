"""Bucle de rechazo con verificador: el modelo propone soluciones, un verificador las comprueba y solo las
correctas vuelven al dataset (`08_autogenerado/`) para la siguiente ronda de entrenamiento.

Es la aproximación al aprendizaje por refuerzo con recompensa verificable que cabe en una GPU de 8 GB:
muestreo y entrenamiento van por separado. Los problemas vienen de `_fuentes/08_autogenerado/problemas/`
(JSONL con enunciado y verificador: respuesta numérica o tests). Se guardan las soluciones de los
problemas que el modelo resuelve a veces pero no siempre (los que enseñan), hasta `max_por_problema`
distintas por problema. La lógica recibe el generador, la ejecución y el validador inyectados.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .ejecutor import ejecutar
from .generacion import Generador, Respuesta, mensajes_codigo, mensajes_matematicas
from .resolver import Ejecutar, TareaCodigo, probar_respuesta
from .verificadores import extraer_respuesta, respuesta_final, verificar_respuesta

TIPOS = ("matematicas", "codigo")
MIN_FILAS = {"matematicas": 30, "codigo": 20}  # los mínimos del validador para GRPO y conversación


@dataclass(frozen=True)
class ProblemaRechazo:
    id: str
    enunciado: str
    tipo: str
    respuesta: str = ""
    tests: tuple[str, ...] = ()
    preambulo: str = ""
    origen: str = ""


@dataclass
class Muestra:
    contenido: str
    razonamiento: str | None
    correcta: bool
    detalle: str


@dataclass
class RegistroProblema:
    id: str
    tipo: str
    enunciado: str
    respuesta: str
    muestras: list[Muestra] = field(default_factory=list)

    @property
    def tasa(self) -> float:
        return sum(m.correcta for m in self.muestras) / len(self.muestras) if self.muestras else 0.0

    def a_dict(self) -> dict:
        return {**asdict(self), "tasa": self.tasa}

    @staticmethod
    def desde_dict(datos: dict) -> RegistroProblema:
        muestras = [Muestra(**m) for m in datos.get("muestras", [])]
        return RegistroProblema(datos["id"], datos["tipo"], datos["enunciado"], datos.get("respuesta", ""), muestras)


def leer_problemas(carpeta: Path) -> list[ProblemaRechazo]:
    """Todos los `*.jsonl` de la carpeta de problemas, en orden de archivo y de línea."""
    problemas: list[ProblemaRechazo] = []
    for ruta in sorted(carpeta.glob("*.jsonl")) if carpeta.is_dir() else []:
        with open(ruta, encoding="utf-8") as archivo:
            for numero, linea in enumerate(archivo, start=1):
                if not linea.strip():
                    continue
                datos = json.loads(linea)
                if datos.get("tipo") not in TIPOS:
                    raise ValueError(f"{ruta}:{numero}: tipo desconocido {datos.get('tipo')!r}")
                problemas.append(
                    ProblemaRechazo(
                        id=str(datos["id"]),
                        enunciado=datos["enunciado"],
                        tipo=datos["tipo"],
                        respuesta=str(datos.get("respuesta", "")),
                        tests=tuple(datos.get("tests", ())),
                        preambulo=datos.get("preambulo", ""),
                        origen=ruta.name,
                    )
                )
    if not problemas:
        raise ValueError(
            f"no hay problemas en {carpeta}; genera los bancos con _fuentes/08_autogenerado/_preparar_problemas.py"
        )
    return problemas


def _mensajes(problema: ProblemaRechazo) -> list[dict]:
    return (
        mensajes_codigo(problema.enunciado) if problema.tipo == "codigo" else mensajes_matematicas(problema.enunciado)
    )


def verificar(problema: ProblemaRechazo, respuesta: Respuesta, ejecutar_tests: Ejecutar = ejecutar) -> tuple[bool, str]:
    if problema.tipo == "codigo":
        resultado = probar_respuesta(
            TareaCodigo(_mensajes(problema), problema.tests, problema.preambulo), respuesta, ejecutar_tests
        )
        return resultado.ok, resultado.detalle
    obtenida = respuesta_final(respuesta.contenido)
    correcta = verificar_respuesta(respuesta.contenido, problema.respuesta)
    return correcta, f"esperado {problema.respuesta!r}, obtenido {obtenida!r}"


def muestrear(
    problemas: Sequence[ProblemaRechazo],
    generador: Generador,
    muestras: int,
    anotar: Callable[[RegistroProblema], None],
    ejecutar_tests: Ejecutar = ejecutar,
    lote: int = 16,
) -> list[RegistroProblema]:
    """Genera `muestras` soluciones por problema, las verifica y entrega cada registro a `anotar` al terminar."""
    registros: list[RegistroProblema] = []
    for inicio in range(0, len(problemas), lote):
        grupo = problemas[inicio : inicio + lote]
        respuestas = generador.generar([_mensajes(p) for p in grupo], muestras)
        for problema, propias in zip(grupo, respuestas):
            registro = RegistroProblema(problema.id, problema.tipo, problema.enunciado, problema.respuesta)
            for respuesta in propias:
                correcta, detalle = verificar(problema, respuesta, ejecutar_tests)
                registro.muestras.append(Muestra(respuesta.contenido, respuesta.razonamiento, correcta, detalle))
            anotar(registro)
            registros.append(registro)
    return registros


def _fila_matematicas(registro: RegistroProblema, muestra: Muestra) -> dict:
    salida = muestra.contenido.rstrip()
    if not extraer_respuesta(salida):  # verificada por `\boxed{}`: se añade la línea del formato GRPO
        salida += f"\n\n#### {registro.respuesta}"
    fila = {"instruction": registro.enunciado, "input": "", "output": salida}
    if muestra.razonamiento:
        fila["reasoning"] = muestra.razonamiento
    return fila


def _fila_codigo(registro: RegistroProblema, muestra: Muestra) -> dict:
    asistente: dict = {"role": "assistant", "content": muestra.contenido.rstrip()}
    if muestra.razonamiento:
        asistente["reasoning"] = muestra.razonamiento
    return {"messages": [{"role": "user", "content": registro.enunciado.rstrip()}, asistente]}


@dataclass
class Seleccion:
    filas: dict[str, list[dict]]  # tipo → filas listas para el JSONL
    problemas_totales: int = 0
    sin_resolver: int = 0
    dominados: int = 0
    aprendibles: int = 0
    quitadas_por_el_validador: int = 0

    def describir(self) -> str:
        return (
            f"{self.problemas_totales} problemas · {self.aprendibles} aprendibles · {self.dominados} dominados · "
            f"{self.sin_resolver} sin resolver · filas: "
            + ", ".join(f"{tipo} {len(filas)}" for tipo, filas in self.filas.items())
            + f" · {self.quitadas_por_el_validador} quitadas por el validador"
        )


def seleccionar(
    registros: Iterable[RegistroProblema],
    max_por_problema: int,
    validar: Callable[[list[dict], bool], list[str]],
    incluir_dominados: bool = False,
) -> Seleccion:
    """Convierte las muestras correctas de los problemas aprendibles en filas y las pasa por el validador."""
    seleccion = Seleccion({tipo: [] for tipo in TIPOS})
    for registro in registros:
        seleccion.problemas_totales += 1
        if registro.tasa == 0.0:
            seleccion.sin_resolver += 1
            continue
        if registro.tasa == 1.0:
            seleccion.dominados += 1
            if not incluir_dominados:
                continue
        else:
            seleccion.aprendibles += 1
        vistas: set[str] = set()
        convertir = _fila_matematicas if registro.tipo == "matematicas" else _fila_codigo
        for muestra in registro.muestras:
            clave = " ".join(muestra.contenido.split())
            if not muestra.correcta or clave in vistas:
                continue
            vistas.add(clave)
            seleccion.filas[registro.tipo].append(convertir(registro, muestra))
            if len(vistas) >= max_por_problema:
                break
    for tipo, filas in seleccion.filas.items():
        limpias, quitadas = _filtrar_con_validador(validar, filas, tipo == "matematicas")
        seleccion.filas[tipo] = limpias
        seleccion.quitadas_por_el_validador += quitadas
    return seleccion


def _filtrar_con_validador(validar, filas: list[dict], es_grpo: bool) -> tuple[list[dict], int]:
    quitadas = 0
    while True:
        errores = [e for e in validar(filas, es_grpo) if e.startswith("fila ")]
        if not errores:
            return filas, quitadas
        malas = {int(e.split()[1].rstrip(":")) - 1 for e in errores}
        filas = [f for i, f in enumerate(filas) if i not in malas]
        quitadas += len(malas)


def nombre_de_salida(tipo: str, ronda: int) -> str:
    return (
        f"{ronda:02d}_grpo_rechazo_ronda{ronda}.jsonl"
        if tipo == "matematicas"
        else f"{ronda:02d}_codigo_rechazo_ronda{ronda}.jsonl"
    )


def leer_registros(ruta: Path) -> list[RegistroProblema]:
    if not ruta.is_file():
        return []
    with open(ruta, encoding="utf-8") as archivo:
        return [RegistroProblema.desde_dict(json.loads(linea)) for linea in archivo if linea.strip()]
