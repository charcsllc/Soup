"""Tests del generador de problemas verificables (`_fuentes/03_razonamiento/_generador_ingenieria.py`).

Además de las propiedades generales (determinismo, formato, validador), varias familias se comprueban
con un cálculo independiente del generador: ejecutar el código del enunciado, `ipaddress`, `struct`,
`re.findall`, `datetime`, `sqlite3`, `json`, la shell real (si hay una disponible), una simulación de
caché con `OrderedDict` o el algoritmo de Luhn.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import ipaddress
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
from collections import Counter, OrderedDict
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CARPETA = RAIZ / "_fuentes" / "03_razonamiento"
FUENTE_06 = CARPETA / "06_grpo_ingenieria_generado.py"
N_PRUEBA = int(re.search(r"^N_FILAS = (\d+)$", FUENTE_06.read_text(encoding="utf-8"), re.M).group(1))
SEMILLA = 20261212
RE_BLOQUE = re.compile(r"```(?:python|c)?\n(.*?)\n```", re.S)
ORDENES_SHELL = ("bash", "grep", "awk", "sort", "uniq", "cut", "wc", "head")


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


def test_sql_coincide_con_sqlite(problemas):
    for problema in _de_familia(problemas, "sql_ejecutado"):
        script, consulta = re.findall(r"```sql\n(.*?)\n```", problema.instruccion, re.S)
        conexion = sqlite3.connect(":memory:")
        conexion.executescript(script)
        filas_sql = conexion.execute(consulta).fetchall()
        conexion.close()
        if "RANK()" in consulta:
            objetivo = int(re.search(r"id = (\d+)", problema.instruccion).group(1))
            valor = next(r for i, r in filas_sql if i == objetivo)
        elif "GROUP BY" in consulta:
            valor = len(filas_sql)
        else:
            valor = filas_sql[0][0]
        if isinstance(valor, float):
            assert abs(valor - float(problema.respuesta)) < 0.006
        else:
            assert str(valor) == problema.respuesta


def test_json_coincide_con_json_loads(problemas):
    for problema in _de_familia(problemas, "json_datos"):
        documento = re.search(r"```json\n(.*?)\n```", problema.instruccion, re.S).group(1)
        expresion = re.search(r"`([^`\n]+)`(?: return)?\?$", problema.instruccion.strip()).group(1)
        assert str(eval(expresion, {"datos": json.loads(documento)})) == problema.respuesta


@pytest.mark.skipif(not all(shutil.which(orden) for orden in ORDENES_SHELL), reason="hace falta una shell POSIX")
def test_shell_coincide_con_la_shell_real(problemas, tmp_path):
    for indice, problema in enumerate(_de_familia(problemas, "shell_pipeline")):
        contenido = re.search(r"```text\n(.*?)\n```", problema.instruccion, re.S).group(1)
        orden = re.search(r"```bash\n(.*?)\n```", problema.instruccion, re.S).group(1)
        archivo = re.search(r"`([a-z]+\.[a-z]+)`", problema.instruccion).group(1)
        carpeta = tmp_path / str(indice)
        carpeta.mkdir()
        (carpeta / archivo).write_text(contenido + "\n", encoding="utf-8")
        entorno = {"PATH": os.environ["PATH"], "LC_ALL": "C"}
        resultado = subprocess.run(["bash", "-c", orden], cwd=carpeta, capture_output=True, text=True, env=entorno)
        salida = resultado.stdout.strip()
        if "uniq -c" in orden:
            assert salida.split()[-1] == problema.respuesta, (orden, salida)
        else:
            assert salida == problema.respuesta, (orden, salida)


def test_endianness_coincide_con_struct(problemas):
    for problema in _de_familia(problemas, "endianness"):
        texto = problema.instruccion
        little = "little" in texto
        if "bswap32" in texto:
            valor = int(re.search(r"bswap32\(0x([0-9a-f]{8})\)", texto).group(1), 16)
            assert problema.respuesta == format(struct.unpack("<I", struct.pack(">I", valor))[0], "08x")
        elif "int16" in texto:
            octetos = bytes.fromhex("".join(re.search(r"(?:son|are) ([0-9a-f]{2}) ([0-9a-f]{2})", texto).groups()))
            assert problema.respuesta == str(struct.unpack("<h", octetos)[0])
        elif "crecientes" in texto or "increasing" in texto:
            octetos = bytes.fromhex("".join(re.search(r": ((?:[0-9a-f]{2} ){3}[0-9a-f]{2})\.", texto).group(1).split()))
            assert problema.respuesta == str(struct.unpack("<I" if little else ">I", octetos)[0])
        else:
            valor = int(re.search(r"(?:valor|value) 0x([0-9a-f]{8})", texto).group(1), 16)
            base, destino = (int(x, 16) for x in re.findall(r"(?:dirección|address) 0x([0-9a-f]{8})", texto)[:2])
            assert problema.respuesta == format(struct.pack("<I" if little else ">I", valor)[destino - base], "02x")


def test_ipv6_coincide_con_ipaddress(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "ipv6"):
        texto = problema.instruccion
        if "/64" in texto and ("subredes" in texto or "subnets" in texto):
            prefijo = int(re.search(r"/(\d+)[ ?]", texto.replace("/64", "")).group(1))
            assert int(problema.respuesta) == 2 ** (64 - prefijo)
        elif "EUI-64" in texto:
            mac = bytearray.fromhex(re.search(r"((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\.", texto).group(1).replace(":", ""))
            eui = bytes([mac[0] ^ 0x02]) + bytes(mac[1:3]) + b"\xff\xfe" + bytes(mac[3:])
            assert problema.respuesta == ":".join(eui.hex()[i : i + 4] for i in range(0, 16, 4))
        elif "/" in texto:
            red = re.search(r"([0-9a-f:]+)/(\d+)", texto).group(0)
            assert problema.respuesta == ipaddress.IPv6Network(red, strict=False).network_address.compressed
        elif "Expande" in texto or "Expand" in texto:
            direccion = re.search(r"IPv6 (?:address )?([0-9a-f:]+) (?:a su|to its)", texto).group(1)
            assert problema.respuesta == ipaddress.IPv6Address(direccion).exploded
        else:
            direccion = re.search(r"[0-9a-f]{4}(?::[0-9a-f]{4}){7}", texto).group(0)
            assert problema.respuesta == ipaddress.IPv6Address(direccion).compressed
        comprobados += 1
    assert comprobados >= 5


def test_tiempo_unix_coincide_con_datetime(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "zonas_horarias"):
        marcas = [int(m) for m in re.findall(r"\b(1\d{9})\b", problema.instruccion)]
        if len(marcas) == 1:
            momento = dt.datetime.fromtimestamp(marcas[0], tz=dt.timezone.utc)
            pide_hora = "HH:MM:SS" in problema.instruccion
            assert problema.respuesta == (momento.strftime("%H:%M:%S") if pide_hora else momento.date().isoformat())
            comprobados += 1
        elif len(marcas) == 2:
            assert float(problema.respuesta) == (marcas[1] - marcas[0]) / 3600
            comprobados += 1
    assert comprobados >= 3


def test_cron_coincide_con_casos_conocidos(generador):
    semana = generador._ejecuciones_semana  # noqa: SLF001 - el test ejercita el ayudante del propio módulo
    assert [len(v) for v in semana("*/15 * * * *").values()] == [96] * 7
    assert [len(v) for v in semana("0 */6 * * *").values()] == [4] * 7
    assert [len(v) for v in semana("30 9 * * 1-5").values()] == [1, 1, 1, 1, 1, 0, 0]
    assert semana("30 9 * * 1-5")[0] == [(9, 30)]
    assert [len(v) for v in semana("0 12 * * 0").values()] == [0, 0, 0, 0, 0, 0, 1]
    assert semana("0 12 * * 7") == semana("0 12 * * 0")
    assert [len(v) for v in semana("0,30 8-10 * * 1,3,5").values()] == [6, 0, 6, 0, 6, 0, 0]


def test_la_fuente_06_reproduce_el_generador(validador, filas):
    rows = validador.cargar_fuente(FUENTE_06)
    assert len(rows) == N_PRUEBA
    assert rows == filas
    assert validador.validar_filas(rows, es_grpo=True) == []
