"""Tests del generador de problemas verificables (`_fuentes/03_razonamiento/_generador_ingenieria.py`).

Además de las propiedades generales (determinismo, formato, validador), varias familias se comprueban
con un cálculo independiente del generador: ejecutar el código del enunciado, `ipaddress`, `struct`,
`re.findall`, `datetime`, una simulación de caché con `OrderedDict` o el algoritmo de Luhn.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import ipaddress
import re
import struct
from collections import Counter, OrderedDict
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CARPETA = RAIZ / "_fuentes" / "03_razonamiento"
N_PRUEBA = 480
SEMILLA = 20261212
RE_BLOQUE = re.compile(r"```(?:python|c)?\n(.*?)\n```", re.S)


def _cargar(ruta: Path):
    spec = importlib.util.spec_from_file_location(ruta.stem.lstrip("_"), ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def generador():
    return _cargar(CARPETA / "_generador_ingenieria.py")


@pytest.fixture(scope="module")
def validador():
    return _cargar(RAIZ / "_fuentes" / "generar.py")


@pytest.fixture(scope="module")
def problemas(generador):
    return generador.generar_problemas(N_PRUEBA, SEMILLA)


@pytest.fixture(scope="module")
def filas(generador):
    return generador.generar_filas(N_PRUEBA, SEMILLA)


def _de_familia(problemas, *familias):
    seleccion = [p for p in problemas if p.familia in familias]
    assert seleccion, f"no hay problemas de {familias}"
    return seleccion


def _ejecutar(codigo: str) -> str:
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        exec(codigo, {})
    return salida.getvalue().strip()


def test_es_determinista_y_depende_de_la_semilla(generador):
    assert generador.generar_filas(40, 1) == generador.generar_filas(40, 1)
    assert generador.generar_filas(40, 1) != generador.generar_filas(40, 2)


def test_todas_las_familias_aportan_filas(generador, problemas):
    cuenta = Counter(p.familia for p in problemas)
    assert set(cuenta) == set(generador.FAMILIAS)
    assert min(cuenta.values()) >= 10
    assert len({p.familia for p in problemas[-10:]}) >= 5  # las filas reservadas para evaluar son variadas


def test_pasan_el_validador_de_generar_py(validador, filas):
    assert validador.validar_filas(filas, es_grpo=True) == []


def test_sin_enunciados_repetidos(filas):
    claves = [" ".join(f["instruction"].split()).lower() for f in filas]
    assert len(set(claves)) == len(claves)


def test_fraccion_de_ingles_razonable(problemas):
    en_ingles = sum(1 for p in problemas if "?" in p.instruccion and "¿" not in p.instruccion)
    assert 0.06 * len(problemas) <= en_ingles <= 0.2 * len(problemas)


def test_respuestas_compatibles_con_el_evaluador(problemas, filas):
    from motor.evaluar import extraer_respuesta, respuestas_coinciden

    for problema, fila in zip(problemas, filas):
        assert extraer_respuesta(fila["output"]) == problema.respuesta
        assert respuestas_coinciden(problema.respuesta, problema.respuesta)
        assert re.fullmatch(r"[0-9a-z.:\-]+", problema.respuesta), problema.respuesta
        assert fila["output"].endswith(f"#### {problema.respuesta}")
        assert "None" not in fila["output"] and "None" not in fila["instruction"]


def test_los_programas_del_enunciado_imprimen_la_respuesta(problemas):
    for problema in _de_familia(problemas, "traza_codigo", "iteraciones_bucle", "recursion"):
        bloque = RE_BLOQUE.search(problema.instruccion)
        assert bloque, problema.instruccion
        assert _ejecutar(bloque.group(1)) == problema.respuesta


def test_cidr_coincide_con_ipaddress(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "cidr"):
        interfaz = re.search(r"(\d+\.\d+\.\d+\.\d+)/(\d+)", problema.instruccion)
        if interfaz:
            red = ipaddress.ip_network(interfaz.group(0), strict=False)
            es_difusion = "difusión" in problema.instruccion or "broadcast" in problema.instruccion
            assert problema.respuesta == str(red.broadcast_address if es_difusion else red.network_address)
            comprobados += 1
        elif "utilizables" in problema.instruccion or "usable" in problema.instruccion:
            prefijo = int(re.search(r"/(\d+)", problema.instruccion).group(1))
            assert int(problema.respuesta) == ipaddress.ip_network(f"10.0.0.0/{prefijo}").num_addresses - 2
            comprobados += 1
    assert comprobados >= 3


def test_cache_coincide_con_una_simulacion_independiente(problemas):
    for problema in _de_familia(problemas, "cache_fallos"):
        capacidad = int(re.search(r"(\d+) (?:marcos|frames)", problema.instruccion).group(1))
        politica = "LRU" if "LRU" in problema.instruccion else "FIFO"
        lista = re.search(r"(?:páginas|accesses): ([\d, ]+)\.", problema.instruccion).group(1)
        secuencia = [int(x) for x in lista.split(",")]
        cache: OrderedDict[int, None] = OrderedDict()
        fallos = 0
        for pagina in secuencia:
            if pagina in cache:
                if politica == "LRU":
                    cache.move_to_end(pagina)
            else:
                fallos += 1
                if len(cache) == capacidad:
                    cache.popitem(last=False)
                cache[pagina] = None
        pide_fallos = "fallos" in problema.instruccion or "misses" in problema.instruccion
        assert int(problema.respuesta) == (fallos if pide_fallos else len(secuencia) - fallos)


def test_regex_coincide_con_findall(problemas):
    for problema in _de_familia(problemas, "regex_coincidencias"):
        patron = re.search(r'`r"(.+?)"`', problema.instruccion).group(1)
        texto = RE_BLOQUE.search(problema.instruccion).group(1)
        assert int(problema.respuesta) == len(re.findall(patron, texto))


@pytest.mark.skipif(struct.calcsize("@cq") != 16, reason="la plataforma no alinea de forma natural")
def test_struct_coincide_con_calcsize(problemas):
    codigos = {"char": "c", "short": "h", "int": "i", "float": "f", "double": "d", "long long": "q", "char *": "P"}
    for problema in _de_familia(problemas, "relleno_struct"):
        cuerpo = RE_BLOQUE.search(problema.instruccion).group(1)
        campos = re.findall(r"^\s+(char \*|long long|char|short|int|float|double)\s*(\w+);", cuerpo, re.M)
        formato = "".join(codigos[tipo] for tipo, _ in campos)
        mayor = max(campos, key=lambda c: struct.calcsize("@" + codigos[c[0]]))
        if "sizeof" in problema.instruccion:
            assert int(problema.respuesta) == struct.calcsize("@" + formato + "0" + codigos[mayor[0]])
        else:
            nombre = re.search(r"offsetof\(struct S, (\w+)\)", problema.instruccion).group(1)
            indice = [n for _, n in campos].index(nombre)
            prefijo = "".join(codigos[tipo] for tipo, _ in campos[: indice + 1])
            tamano_campo = struct.calcsize("@" + codigos[campos[indice][0]])
            assert int(problema.respuesta) == struct.calcsize("@" + prefijo) - tamano_campo


def test_division_en_python_coincide_con_eval(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "semantica_division"):
        if "Python" not in problema.instruccion:
            continue
        expresion = re.search(r"`(?:print\()?([^`]+?)\)?`", problema.instruccion).group(1)
        assert str(eval(expresion)) == problema.respuesta
        comprobados += 1
    assert comprobados >= 3


def test_fechas_coinciden_con_datetime(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "fechas"):
        fechas = re.findall(r"\d{4}-\d{2}-\d{2}", problema.instruccion)
        if len(fechas) == 1:
            dias = int(re.search(r"(\d+) (?:días|days)", problema.instruccion).group(1))
            assert problema.respuesta == (dt.date.fromisoformat(fechas[0]) + dt.timedelta(days=dias)).isoformat()
            comprobados += 1
        elif len(fechas) == 2:
            assert int(problema.respuesta) == (dt.date.fromisoformat(fechas[1]) - dt.date.fromisoformat(fechas[0])).days
            comprobados += 1
    assert comprobados >= 2


def test_luhn_e_isbn_validan_con_el_digito_calculado(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "checksums"):
        if "Luhn" in problema.instruccion:
            cuerpo = re.search(r"(?:identificador|identifier) (\d+)", problema.instruccion).group(1)
            numero = cuerpo + problema.respuesta
            total = 0
            for posicion, caracter in enumerate(reversed(numero)):
                d = int(caracter) * (2 if posicion % 2 else 1)
                total += d - 9 if d > 9 else d
            assert total % 10 == 0
            comprobados += 1
        elif "ISBN" in problema.instruccion:
            digitos = re.search(r"(?:dígitos|digits) (\d{9})", problema.instruccion).group(1)
            control = 10 if problema.respuesta == "x" else int(problema.respuesta)
            assert (sum(int(d) * (10 - i) for i, d in enumerate(digitos)) + control) % 11 == 0
            comprobados += 1
    assert comprobados >= 2


def test_permisos_octal_y_rwx_son_inversos(problemas):
    for problema in _de_familia(problemas, "permisos_unix"):
        texto = re.search(r"`([rwx-]{9})`", problema.instruccion)
        octal = re.search(r"`chmod (\d{3})`", problema.instruccion)
        if texto:
            bits = "".join("0" if c == "-" else "1" for c in texto.group(1))
            assert problema.respuesta == format(int(bits, 2), "03o")
        elif octal:
            letras = (("r", 4), ("w", 2), ("x", 1))
            esperado = "".join(letra if int(d) & bit else "-" for d in octal.group(1) for letra, bit in letras)
            assert problema.respuesta == esperado


def test_la_fuente_06_reproduce_el_generador(validador, filas):
    fuente = CARPETA / "06_grpo_ingenieria_generado.py"
    rows = validador.cargar_fuente(fuente)
    assert len(rows) == N_PRUEBA
    assert rows == filas
    assert validador.validar_filas(rows, es_grpo=True) == []
