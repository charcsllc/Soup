"""Tests del generador de problemas verificables (`_fuentes/03_razonamiento/_generador_ingenieria.py`).

Además de las propiedades generales (determinismo, formato, validador), varias familias se comprueban
con un cálculo independiente del generador: ejecutar el código del enunciado, `ipaddress`, `struct`,
`re.findall`, `datetime`, `sqlite3`, `json`, la shell real (si hay una disponible), una simulación de
caché con `OrderedDict` o el algoritmo de Luhn.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import functools
import importlib.util
import io
import ipaddress
import itertools
import json
import os
import re
import shlex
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


def test_detectar_error_senala_el_paso_alterado(problemas):
    for problema in _de_familia(problemas, "detectar_error"):
        separador = r"\n\n(?:Un compañero propone|A colleague proposes)"
        enunciado_base, propuesta = re.split(separador, problema.instruccion, 1)
        pasos_propuesta = re.findall(r"^(\d+)\. (.*)$", propuesta, re.M)
        numeros = [int(n) for n, _ in pasos_propuesta]
        assert numeros == list(range(1, len(numeros) + 1)) and len(numeros) >= 3
        k = int(problema.respuesta)
        assert 1 <= k <= len(numeros)
        alteracion = re.search(
            r"(?:escribe|it writes) (\d+) (?:donde el cálculo da|where the computation gives) (\d+)", problema.pasos
        )
        assert alteracion, problema.pasos
        nuevo, original = alteracion.groups()
        assert re.search(rf"(?<![\w.:\-/^]){nuevo}(?![\w.:\-/^])", pasos_propuesta[k - 1][1])
        assert nuevo != original
        correcto = re.search(r"(?:termina en|ends in) (\S+);", problema.pasos).group(1)
        bloque = RE_BLOQUE.search(enunciado_base)
        pide_salida = "imprime" in enunciado_base or "print" in enunciado_base
        if bloque and bloque.group(0).startswith("```python") and pide_salida:
            assert _ejecutar(bloque.group(1)) == correcto


def test_calendario_coincide_con_datetime(problemas):
    dias = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    modos = Counter()
    for problema in _de_familia(problemas, "calendario"):
        texto = problema.instruccion
        fechas = [dt.date.fromisoformat(f) for f in re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", texto)]
        if "bisiestos" in texto or "leap years" in texto:
            inicio, fin = (int(x) for x in re.search(r"(\d{4}) (?:y|and) (\d{4})", texto).groups())
            esperado = sum(1 for a in range(inicio, fin + 1) if a % 4 == 0 and (a % 100 != 0 or a % 400 == 0))
            assert int(problema.respuesta) == esperado
            modos["bisiestos"] += 1
        elif "semana ISO" in texto and not fechas or "ISO week" in texto and not fechas:
            patron = r"(?:el|the) (\w+) (?:de la semana ISO|of ISO week) (\d+) (?:del año|of) (\d{4})"
            nombre, semana, ano = re.search(patron, texto).groups()
            dia = (dias.index(nombre) if nombre in dias else days.index(nombre)) + 1
            assert problema.respuesta == dt.date.fromisocalendar(int(ano), int(semana), dia).isoformat()
            modos["semana_a_fecha"] += 1
        elif "ISO" in texto:
            assert int(problema.respuesta) == fechas[0].isocalendar()[1]
            modos["iso_semana"] += 1
        elif "día del año" in texto or "day of the year" in texto:
            assert int(problema.respuesta) == fechas[0].timetuple().tm_yday
            modos["dia_del_ano"] += 1
        else:
            assert problema.respuesta in (dias[fechas[0].weekday()], days[fechas[0].weekday()])
            modos["dia_semana"] += 1
    assert len(modos) == 5, modos


def test_teoria_colas_cumple_las_formulas_mm1(problemas):
    from fractions import Fraction

    for problema in _de_familia(problemas, "teoria_colas"):
        texto = problema.instruccion
        tasas = re.findall(r"(\d+) (?:peticiones por segundo|requests per second|por segundo|per second)", texto)
        llegadas, servicio = (int(x) for x in tasas[:2])
        rho = Fraction(llegadas, servicio)
        respuesta = Fraction(problema.respuesta)
        if "utilización" in texto or "utilization" in texto:
            esperado = rho * 100
        elif "en el sistema en promedio" in texto or "in the system (queued" in texto:
            esperado = rho / (1 - rho)
        elif "tiempo medio de respuesta" in texto or "mean response time" in texto:
            esperado = Fraction(1000, servicio - llegadas)
        elif "espera en cola" in texto or "wait in the queue" in texto:
            esperado = rho * 1000 / (servicio - llegadas)
        elif "vacío" in texto or "empty" in texto:
            esperado = 1 - rho
        else:
            n = int(re.search(r"(?:más de|more than) (\d+)", texto).group(1))
            esperado = rho ** (n + 1)
        decimales = len(problema.respuesta.split(".")[1]) if "." in problema.respuesta else 0
        assert abs(respuesta - esperado) <= Fraction(1, 2 * 10**decimales), (texto, problema.respuesta)


def test_btree_fanout_y_hojas(problemas):
    comprobados = 0
    for problema in _de_familia(problemas, "indices_btree"):
        texto = problema.instruccion
        pagina, cabecera, clave, puntero = (int(x) for x in re.findall(r"\b(\d+)(?:-byte| bytes)", texto)[:4])
        fanout = (pagina - cabecera) // (clave + puntero)
        if "fan-out" in texto:
            assert int(problema.respuesta) == fanout
            comprobados += 1
        elif "páginas hoja" in texto or "leaf pages" in texto:
            filas = int(re.search(r"(\d+) (?:filas|rows)", texto).group(1))
            factor = int(re.search(r"(\d+) %", texto).group(1))
            assert int(problema.respuesta) == -(-filas // (fanout * factor // 100))
            comprobados += 1
    assert comprobados >= 3


def test_tiempo_real_hiperperiodo_utilizacion_y_respuesta(problemas):
    import math
    from fractions import Fraction

    for problema in _de_familia(problemas, "planificacion_tiempo_real"):
        texto = problema.instruccion
        patron = r"(?:periodo|period) (\d+), (?:cómputo|execution time) (\d+)"
        tareas = [(int(p), int(c)) for p, c in re.findall(patron, texto)]
        periodos = [p for p, _ in tareas]
        costes = [c for _, c in tareas]
        if "hiperperiodo (en ms)" in texto or "hyperperiod (in ms)" in texto:
            assert int(problema.respuesta) == math.lcm(*periodos)
        elif "trabajos" in texto or "jobs" in texto:
            assert int(problema.respuesta) == sum(math.lcm(*periodos) // p for p in periodos)
        elif "utilización total" in texto or "total processor utilization" in texto:
            utilizacion = sum(Fraction(c, p) for p, c in tareas) * 100
            assert abs(Fraction(problema.respuesta) - utilizacion) <= Fraction(1, 20)
        elif "tiempo de respuesta" in texto or "response time" in texto:
            indice = int(re.search(r"τ(\d)", texto.split("\n\n")[-1]).group(1)) - 1
            r = costes[indice]
            while True:
                siguiente = costes[indice] + sum(-(-r // periodos[j]) * costes[j] for j in range(indice))
                if siguiente == r:
                    break
                r = siguiente
            assert int(problema.respuesta) == r


def test_grafos_avanzados_con_un_segundo_algoritmo(problemas):
    modos = Counter()
    for problema in _de_familia(problemas, "grafos_avanzados"):
        texto = problema.instruccion
        if "→" in texto:
            aristas = re.findall(r"([A-I]) → ([A-I])", texto)
            declarados = re.search(r"\(([A-I, ]+)\)", texto).group(1).split(", ")
            nodos = sorted({x for a in aristas for x in a} | set(declarados))
            validos = sum(1 for p in itertools.permutations(nodos) if all(p.index(u) < p.index(v) for u, v in aristas))
            assert int(problema.respuesta) == validos
            modos["topologico"] += 1
            continue
        pesadas = re.findall(r"([A-I])-([A-I]) \((\d+)\)", texto)
        if pesadas:
            # Prim con búsqueda lineal, distinto de Kruskal y del Prim con montículo del generador.
            nodos = {x for u, v, _ in pesadas for x in (u, v)}
            dentro = {next(iter(sorted(nodos)))}
            peso = 0
            while len(dentro) < len(nodos):
                u, v, w = min((a for a in pesadas if (a[0] in dentro) != (a[1] in dentro)), key=lambda a: int(a[2]))
                dentro |= {u, v}
                peso += int(w)
            assert int(problema.respuesta) == peso
            modos["mst"] += 1
            continue
        aristas = re.findall(r"\b([A-I])-([A-I])\b", texto)
        grados = Counter(x for a in aristas for x in a)
        if "grado" in texto or "degree" in texto:
            assert problema.respuesta == max(grados, key=lambda n: (grados[n], n)).lower()
            modos["grado"] += 1
        else:
            nodos = int(re.search(r"(\d+) (?:nodos|nodes)", texto).group(1))
            assert int(problema.respuesta) == len(aristas) - nodos + 1
            modos["ciclos"] += 1
    assert len(modos) == 4, modos


def test_slo_presupuesto_con_aritmetica_exacta(problemas):
    from fractions import Fraction

    modos = Counter()
    for problema in _de_familia(problemas, "slo_presupuesto"):
        texto = problema.instruccion
        slo = Fraction(re.search(r"(\d+(?:\.\d+)?) %", texto).group(1)) / 100
        dias = int(re.search(r"(\d+) (?:días|days)", texto).group(1))
        presupuesto = (1 - slo) * dias * 24 * 60
        respuesta = Fraction(problema.respuesta)
        if "pueden fallar" in texto or "may fail" in texto:
            peticiones = int(re.search(r"(\d+) (?:peticiones|requests)", texto).group(1))
            assert int(problema.respuesta) == peticiones - -(-peticiones * slo.numerator // slo.denominator)
            modos["fallos"] += 1
        elif "incidentes" in texto or "incidents" in texto:
            lista = re.search(r"(?:incidentes de|incidents of) ([\d, ]+) (?:minutos|minutes)", texto).group(1)
            consumido = sum(int(x) for x in lista.split(","))
            assert abs(respuesta - (presupuesto - consumido)) <= Fraction(1, 200)
            modos["restante"] += 1
        elif "quema" in texto or "falla el" in texto or "are failing" in texto:
            tasa = Fraction(re.search(r"(\d+(?:\.\d+)?) % (?:de las peticiones|of requests)", texto).group(1)) / 100
            horas = Fraction(dias * 24) / (tasa / (1 - slo))
            assert abs(respuesta - horas) <= Fraction(1, 200)
            modos["quemado"] += 1
        else:
            assert abs(respuesta - presupuesto) <= Fraction(1, 200)
            modos["presupuesto"] += 1
    assert len(modos) == 4, modos


def test_kubernetes_recursos_con_un_calculo_directo(problemas):
    import math

    modos = Counter()
    for problema in _de_familia(problemas, "kubernetes_recursos"):
        texto = problema.instruccion
        if "HorizontalPodAutoscaler" in texto:
            objetivo = int(re.search(r"(\d+) %", texto).group(1))
            limites = re.search(r"minReplicas = (\d+) (?:y|and) maxReplicas = (\d+)", texto)
            minimo, maximo = (int(x) for x in limites.groups())
            actuales = int(re.search(r"(?:tiene|has) (\d+) (?:réplicas|replicas)", texto).group(1))
            uso = int(re.search(r"(?:actual es del|utilization is) (\d+) %", texto).group(1))
            assert int(problema.respuesta) == max(minimo, min(maximo, math.ceil(actuales * uso / objetivo)))
            modos["hpa"] += 1
        elif "RollingUpdate" in texto:
            replicas = int(re.search(r"(\d+) (?:réplicas|replicas)", texto).group(1))
            estrategia = re.search(r"maxSurge = (\d+) % (?:y|and) maxUnavailable = (\d+) %", texto)
            surge, indisponibles = (int(x) for x in estrategia.groups())
            if "máximo" in texto or "maximum" in texto:
                esperado = replicas + math.ceil(replicas * surge / 100)
            else:
                esperado = replicas - replicas * indisponibles // 100
            assert int(problema.respuesta) == esperado
            modos["rolling"] += 1
        elif "PodDisruptionBudget" in texto:
            replicas = int(re.search(r"(\d+) (?:réplicas|replicas)", texto).group(1))
            porcentaje = re.search(r"minAvailable = (\d+) %", texto)
            if porcentaje:
                minimo = math.ceil(replicas * int(porcentaje.group(1)) / 100)
            else:
                minimo = int(re.search(r"minAvailable = (\d+)", texto).group(1))
            assert int(problema.respuesta) == replicas - minimo
            modos["pdb"] += 1
        elif "núcleos" in texto or "cores" in texto:
            lista = re.search(r"(?:CPU de|CPU requests of) ([\dm, ]+),", texto).group(1).replace("m", "")
            contenedores = [int(x) for x in lista.split(",")]
            replicas = int(re.search(r"(?:tiene|has) (\d+) (?:réplicas|replicas)", texto).group(1))
            assert float(problema.respuesta) == replicas * sum(contenedores) / 1000
            modos["cpu"] += 1
        else:
            cpu_nodo, mem_nodo, cpu_pod, mem_pod = (int(x) for x in re.findall(r"(\d+)(?:m| Mi)", texto)[:4])
            assert int(problema.respuesta) == min(cpu_nodo // cpu_pod, mem_nodo // mem_pod)
            modos["nodo"] += 1
    assert len(modos) == 5, modos


def test_vector_dinamico_con_una_simulacion_independiente(problemas):
    for problema in _de_familia(problemas, "vector_dinamico"):
        texto = problema.instruccion
        inicial = int(re.search(r"(?:capacidad|capacity) (\d+)", texto).group(1))
        n = int(re.search(r"(\d+) (?:elementos uno a uno|elements are appended)", texto).group(1))
        doble = "doble" in texto or "double" in texto
        capacidad, copias, realocaciones = inicial, 0, 0
        for tamano in range(n):
            if tamano == capacidad:
                copias += tamano
                capacidad = capacidad * 2 if doble else capacidad + capacidad // 2
                realocaciones += 1
        if "Cuántas realocaciones" in texto or "How many reallocations" in texto:
            assert int(problema.respuesta) == realocaciones
        elif "sin usar" in texto or "unused" in texto:
            assert int(problema.respuesta) == capacidad - n
        elif "capacidad reservada" in texto or "reserved capacity" in texto:
            assert int(problema.respuesta) == capacidad
        elif "media" in texto or "average" in texto:
            assert abs(float(problema.respuesta) - copias / n) < 0.0006
        else:
            assert int(problema.respuesta) == copias


def _ejecutar_asm_de_prueba(programa: list[str]) -> tuple[dict[str, int], int]:
    """Intérprete independiente del generador para la ISA de juguete (misma semántica del enunciado)."""
    etiquetas = {linea[:-1]: i for i, linea in enumerate(programa) if linea.endswith(":")}
    reg = {f"r{i}": 0 for i in range(4)}
    pc = saltos = 0
    mayor = False
    while True:
        linea = programa[pc]
        if linea.endswith(":"):
            pc += 1
            continue
        partes = linea.replace(",", "").split()
        op = partes[0]
        if op == "halt":
            return reg, saltos
        val = 0
        if op in ("mov", "add", "sub", "cmp"):
            val = reg[partes[2]] if partes[2] in reg else int(partes[2])
        if op == "mov":
            reg[partes[1]] = val
        elif op == "add":
            reg[partes[1]] += val
        elif op == "sub":
            reg[partes[1]] -= val
        elif op == "shr":
            reg[partes[1]] >>= 1
        elif op == "cmp":
            mayor = reg[partes[1]] > val
        elif op == "jnz" and reg[partes[1]] != 0:
            saltos += 1
            pc = etiquetas[partes[2]]
            continue
        elif op == "jg" and mayor:
            saltos += 1
            pc = etiquetas[partes[1]]
            continue
        pc += 1


def test_ensamblador_coincide_con_un_interprete_independiente(problemas):
    for problema in _de_familia(problemas, "ensamblador"):
        codigo = re.search(r"```asm\n(.*?)\n```", problema.instruccion, re.S).group(1)
        programa = [linea.strip() for linea in codigo.split("\n") if linea.strip()]
        registros, saltos = _ejecutar_asm_de_prueba(programa)
        if "salto" in problema.instruccion.split("```")[-1] or "jump" in problema.instruccion.split("```")[-1]:
            assert int(problema.respuesta) == saltos
        else:
            registro = re.search(r"(r\d)", problema.instruccion.split("```")[-1]).group(1)
            assert int(problema.respuesta) == registros[registro]


def test_codigos_error_hamming(problemas):
    def sindrome(palabra: str) -> int:
        b = [0] + [int(x) for x in palabra]
        return (b[1] ^ b[3] ^ b[5] ^ b[7]) + 2 * (b[2] ^ b[3] ^ b[6] ^ b[7]) + 4 * (b[4] ^ b[5] ^ b[6] ^ b[7])

    modos = Counter()
    for problema in _de_familia(problemas, "codigos_error"):
        texto = problema.instruccion
        if "distancia de Hamming" in texto or "Hamming distance" in texto:
            a, b = re.findall(r"\b[01]{8,12}\b", texto)[:2]
            assert int(problema.respuesta) == sum(x != y for x, y in zip(a, b))
            modos["distancia"] += 1
        elif "Codifica" in texto or "Encode" in texto:
            datos = re.search(r"\b([01]{4})\b", texto).group(1)
            assert sindrome(problema.respuesta) == 0
            assert problema.respuesta[2] + problema.respuesta[4:] == datos
            modos["codificar"] += 1
        elif "Hamming(7,4)" in texto:
            recibida = re.search(r"\b([01]{7})\b", texto).group(1)
            assert int(problema.respuesta) == sindrome(recibida)
            modos["corregir"] += 1
        elif "paridad" in texto or "parity" in texto:
            byte = re.search(r"\b([01]{8})\b", texto).group(1)
            par = "paridad par" in texto or "even parity" in texto
            assert (byte.count("1") + int(problema.respuesta)) % 2 == (0 if par else 1)
            modos["paridad"] += 1
        else:
            d = int(re.search(r"(?:distancia mínima|minimum distance) (\d+)", texto).group(1))
            esperado = (d - 1) // 2 if ("corregir" in texto or "correct" in texto) else d - 1
            assert int(problema.respuesta) == esperado
            modos["capacidad"] += 1
    assert len(modos) == 5, modos


def test_colas_mensajes_con_calculo_directo(problemas):
    from fractions import Fraction

    for problema in _de_familia(problemas, "colas_mensajes"):
        texto = problema.instruccion
        if "lag" in texto:
            lag, produccion, consumo = (int(x) for x in re.findall(r"(\d+) (?:mensajes|messages)", texto)[:3])
            assert abs(Fraction(problema.respuesta) - Fraction(lag, (consumo - produccion) * 60)) <= Fraction(1, 200)
        elif "GB" in texto:
            mensajes, tamano = (int(x) for x in re.findall(r"(\d+) (?:mensajes/s|messages/s|bytes)", texto)[:2])
            dias = int(re.search(r"(\d+) (?:día|day)", texto).group(1))
            esperado = Fraction(mensajes * tamano * 86400 * dias, 10**9)
            assert abs(Fraction(problema.respuesta) - esperado) <= Fraction(1, 200)
        elif "ociosas" in texto or "idle" in texto:
            cuentas = re.findall(r"(\d+) (?:particiones|partitions|instancias|instances)", texto)
            particiones, consumidores = (int(x) for x in cuentas[:2])
            assert int(problema.respuesta) == consumidores - particiones
        elif "absorber" in texto or "absorb" in texto:
            objetivo, por_particion = (int(x) for x in re.findall(r"(\d+) (?:mensajes/s|messages/s)", texto)[:2])
            replicas = int(re.search(r"(?:réplica|factor) (\d)", texto).group(1))
            particiones = -(-objetivo // por_particion)
            pide_total = "líderes" in texto or "leaders" in texto
            assert int(problema.respuesta) == (particiones * replicas if pide_total else particiones)
        else:
            cuentas = re.findall(r"(\d+) (?:particiones|partitions|miembros|members)", texto)
            particiones, consumidores = (int(x) for x in cuentas[:2])
            maximo, minimo = -(-particiones // consumidores), particiones // consumidores
            extra = particiones % consumidores
            if "más cargado" in texto or "busiest" in texto:
                assert int(problema.respuesta) == maximo
            elif "menos cargado" in texto or "least loaded" in texto:
                assert int(problema.respuesta) == minimo
            else:
                assert int(problema.respuesta) == extra


def test_precedencia_coincide_con_python(problemas):
    for problema in _de_familia(problemas, "precedencia_operadores"):
        expresion = re.search(r"`([^`]+)`", problema.instruccion).group(1)
        assert int(problema.respuesta) == eval(expresion.replace("/", "//"), {"__builtins__": {}})  # noqa: S307


def _dfa_del_enunciado(texto: str) -> tuple[dict[tuple[str, str], str], set[str]]:
    transiciones = {(q, s): destino for q, s, destino in re.findall(r"(q\d) —([ab])→ (q\d)", texto)}
    aceptacion = set(re.search(r"(?:aceptación|accepting states) \{([^}]+)\}", texto).group(1).split(", "))
    return transiciones, aceptacion


def test_automatas_por_simulacion_directa(problemas):
    modos = Counter()
    for problema in _de_familia(problemas, "automatas"):
        texto = problema.instruccion
        transiciones, aceptacion = _dfa_del_enunciado(texto)

        def final(cadena: str, transiciones=transiciones) -> str:
            estado = "q0"
            for simbolo in cadena:
                estado = transiciones[(estado, simbolo)]
            return estado

        if "alcanzables" in texto or "reachable" in texto:
            vistos = {"q0"}
            cambio = True
            while cambio:
                cambio = False
                for (q, _), destino in transiciones.items():
                    if q in vistos and destino not in vistos:
                        vistos.add(destino)
                        cambio = True
            assert int(problema.respuesta) == len(vistos)
            modos["alcanzables"] += 1
        elif "más corta" in texto or "shortest" in texto:
            def acepta_alguna(k: int) -> bool:
                return any(final("".join(c)) in aceptacion for c in itertools.product("ab", repeat=k))

            longitud = next(k for k in range(1, 9) if acepta_alguna(k))
            assert int(problema.respuesta) == longitud
            modos["mas_corta"] += 1
        elif "longitud exactamente" in texto or "length exactly" in texto:
            n = int(re.search(r"(?:exactamente|exactly) (\d+)", texto).group(1))
            aceptadas = sum(1 for c in itertools.product("ab", repeat=n) if final("".join(c)) in aceptacion)
            assert int(problema.respuesta) == aceptadas
            modos["cuantas"] += 1
        else:
            cadena = re.search(r"(?:cadena|string) ([ab]+)\?", texto).group(1)
            assert problema.respuesta == final(cadena)
            modos["estado_final"] += 1
    assert len(modos) == 4, modos


def test_filtro_bloom_con_las_formulas(problemas):
    import math

    for problema in _de_familia(problemas, "filtro_bloom"):
        texto = problema.instruccion
        if "minimizan" in texto or "minimize" in texto:
            m, n = (int(re.search(rf"\b{letra} = (\d+)", texto).group(1)) for letra in "mn")
            assert int(problema.respuesta) == round(m / n * math.log(2))
        elif "KiB" in texto:
            n = int(re.search(r"\bn = (\d+)", texto).group(1))
            p = float(re.search(r"(\d+(?:\.\d+)?) %", texto).group(1)) / 100
            assert abs(float(problema.respuesta) - (-n * math.log(p) / math.log(2) ** 2) / 8192) < 0.06
        elif re.search(r"\bn = (\d+)", texto):
            m, n, k = (int(re.search(rf"\b{letra} = (\d+)", texto).group(1)) for letra in "mnk")
            assert abs(float(problema.respuesta) - 100 * (1 - math.exp(-k * n / m)) ** k) < 0.006
        else:
            m, k = (int(re.search(rf"\b{letra} = (\d+)", texto).group(1)) for letra in "mk")
            p = float(re.search(r"(\d+(?:\.\d+)?) %", texto).group(1)) / 100
            n = int(problema.respuesta)
            assert (1 - math.exp(-k * n / m)) ** k <= p < (1 - math.exp(-k * (n + 1) / m)) ** k


def test_cobertura_ramas_evaluando_las_condiciones(problemas):
    for problema in _de_familia(problemas, "cobertura_ramas"):
        texto = problema.instruccion
        a = int(re.search(r"if x > (\d+):", texto).group(1))
        b, c = (int(x) for x in re.search(r"if y % (\d+) == 0 and x < (\d+):", texto).groups())
        d = int(re.search(r"elif y > (\d+):", texto).group(1))
        casos = [(int(x), int(y)) for x, y in re.findall(r"\((\d+), (\d+)\)", texto.split("```")[0])]
        por_caso = []
        for x, y in casos:
            ramas = {0 if x > a else 1}
            ramas.add(2 if (y % b == 0 and x < c) else 3 if y > d else 4)
            por_caso.append(ramas)
        cubiertas = set().union(*por_caso)
        if "menor número" in texto or "smallest number" in texto:
            def cubre_todo(k: int) -> bool:
                combinaciones = itertools.combinations(range(len(casos)), k)
                return any(set().union(*(por_caso[i] for i in comb)) == set(range(5)) for comb in combinaciones)

            minimo = next(k for k in range(1, len(casos) + 1) if cubre_todo(k))
            assert int(problema.respuesta) == minimo
        elif "sin cubrir" in texto or "uncovered" in texto:
            assert int(problema.respuesta) == 5 - len(cubiertas)
        else:
            assert int(problema.respuesta) == len(cubiertas)


GIT_MINIMO = (2, 28)  # `git init -b` (2.28) y rebase que conserva los commits vacíos por defecto (2.26)


def _version_git() -> tuple[int, ...]:
    if shutil.which("git") is None:
        return (0,)
    salida = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    encontrada = re.search(r"(\d+)\.(\d+)", salida)
    return tuple(int(x) for x in encontrada.groups()) if encontrada else (0,)


def _git(carpeta, entorno: dict, argumentos: list[str]) -> str:
    resultado = subprocess.run(argumentos, cwd=carpeta, env=entorno, capture_output=True, text=True, check=True)
    return resultado.stdout.strip()


@pytest.mark.skipif(_version_git() < GIT_MINIMO, reason="hace falta git >= 2.28")
def test_git_coincide_con_git_real(problemas, tmp_path):
    """Reejecuta las órdenes de `git_estado` en un repositorio temporal y compara la consulta final con git real."""
    configuracion = tmp_path / "gitconfig"
    configuracion.write_text("", encoding="utf-8")
    entorno = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Soup",
        "GIT_AUTHOR_EMAIL": "soup@example.invalid",
        "GIT_COMMITTER_NAME": "Soup",
        "GIT_COMMITTER_EMAIL": "soup@example.invalid",
        "GIT_CONFIG_GLOBAL": str(configuracion),
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
        "LC_ALL": "C",
    }
    for indice, problema in enumerate(_de_familia(problemas, "git_estado")):
        carpeta = tmp_path / f"repo{indice}"
        carpeta.mkdir()
        bloque = re.search(r"```bash\n(.*?)\n```", problema.instruccion, re.S).group(1)
        for orden in bloque.splitlines():
            _git(carpeta, entorno, shlex.split(orden))
        consulta = re.findall(r"`(git [^`\n]+)`", problema.instruccion.rsplit("```", 1)[1])[-1]
        salida = _git(carpeta, entorno, shlex.split(consulta))
        if "merge-base" in consulta:
            salida = _git(carpeta, entorno, ["git", "log", "-1", "--format=%s", salida])
        elif "%p" in consulta:
            salida = str(len(salida.split()))
        assert salida == problema.respuesta, (bloque, consulta, salida)


@pytest.mark.skipif(shutil.which("make") is None, reason="hace falta GNU make")
def test_make_coincide_con_make_n(problemas, tmp_path):
    comprobados = 0
    for indice, problema in enumerate(_de_familia(problemas, "sistema_construccion")):
        if "Makefile" not in problema.instruccion:
            continue
        carpeta = tmp_path / f"make{indice}"
        carpeta.mkdir()
        makefile = re.search(r"```makefile\n(.*?)\n```", problema.instruccion, re.S).group(1)
        (carpeta / "Makefile").write_text(makefile + "\n", encoding="utf-8")
        horas = re.search(r"```text\n(.*?)\n```", problema.instruccion, re.S).group(1)
        for nombre, hora in re.findall(r"^(\S+)\s+(\d\d:\d\d)$", horas, re.M):
            h, m = (int(x) for x in hora.split(":"))
            ruta = carpeta / nombre
            ruta.write_text("", encoding="utf-8")
            instante = 1_700_000_000 + h * 3600 + m * 60
            os.utime(ruta, (instante, instante))
        salida = subprocess.run(["make", "-n", "app"], cwd=carpeta, capture_output=True, text=True, check=True).stdout
        recetas = [linea for linea in salida.splitlines() if linea.strip() and not linea.startswith("make")]
        assert str(len(recetas)) == problema.respuesta, (makefile, horas, salida)
        comprobados += 1
    assert comprobados >= 3


def test_sistema_construccion_ci_docker_y_dependencias(problemas):
    modos = Counter()
    for problema in _de_familia(problemas, "sistema_construccion"):
        texto = problema.instruccion
        pregunta = texto.rsplit("```", 1)[1]
        if "```yaml" in texto:
            bloque = re.search(r"```yaml\n(.*?)\n```", texto, re.S).group(1)
            duracion = {j: int(m) for j, m in re.findall(r"^  (\w+):  # (\d+) min$", bloque, re.M)}
            necesita = {j: [] for j in duracion}
            for j, lista in re.findall(r"^  (\w+):  # \d+ min\n    needs: \[(.*?)\]", bloque, re.M):
                necesita[j] = lista.split(", ")
            en_minutos = "minutos" in pregunta or "minutes" in pregunta

            @functools.cache
            def fin(job, duracion=duracion, necesita=necesita, en_minutos=en_minutos):
                peso = duracion[job] if en_minutos else 1
                return peso + max((fin(n) for n in necesita[job]), default=0)

            assert int(problema.respuesta) == max(fin(j) for j in duracion)
            modos["ci"] += 1
        elif "registro privado" in texto or "private registry" in texto:
            bloque = re.search(r"```text\n(.*?)\n```", texto, re.S).group(1)
            declaradas = re.findall(r"^(\w+): (.*)$", bloque, re.M)
            deps = {n: ([] if "(" in lista else lista.split(", ")) for n, lista in declaradas}
            objetivo = re.search(r"`(?:instalar|install) (\w+)`", texto).group(1)

            def cierre(raiz, visto=None, deps=deps):
                visto = set() if visto is None else visto
                if raiz not in visto:
                    visto.add(raiz)
                    for d in deps[raiz]:
                        cierre(d, visto)
                return visto

            instalado = re.search(r"(?:instalado|`)\s*`?(\w+)` (?:con|is already)", texto)
            ya = cierre(instalado.group(1)) if instalado else set()
            assert int(problema.respuesta) == len(cierre(objetivo) - ya)
            modos["deps"] += 1
        elif "```dockerfile" in texto:
            pasos = re.search(r"```dockerfile\n(.*?)\n```", texto, re.S).group(1).splitlines()[1:]
            archivo = re.search(r"(?:contenido de|contents of) `([^`]+)`", texto).group(1)
            ignore = re.search(r"dockerignore` (?:contiene|contains):\n\n```text\n(.*?)\n```", texto, re.S)
            patrones = ignore.group(1).splitlines() if ignore else []
            ignorado = any(fnmatch.fnmatch(archivo, x + "*" if x.endswith("/") else x) for x in patrones)
            primero = len(pasos)
            for i, paso in enumerate(pasos):
                fuentes = paso.split()[1:-1] if paso.startswith("COPY") else []
                afecta = any(f == "." or fnmatch.fnmatch(archivo, f + "*" if f.endswith("/") else f) for f in fuentes)
                if not ignorado and afecta:
                    primero = i
                    break
            rehechos = len(pasos) - primero
            pide_rehechos = "reconstruyen" in texto or "rebuilt?" in texto
            assert int(problema.respuesta) == (rehechos if pide_rehechos else primero)
            modos["docker"] += 1
        else:
            assert "Makefile" in texto
            modos["make"] += 1
    assert len(modos) == 4, modos


def test_hashing_consistente_recorriendo_el_anillo(problemas):
    for problema in _de_familia(problemas, "hashing_consistente"):
        texto = problema.instruccion
        tamano = int(re.search(r"(?:posiciones 0 a|positions 0 to) (\d+)", texto).group(1)) + 1
        virtuales = re.findall(r"(n\d) → ([\d, ]+)[;.]", texto)
        if virtuales:
            nodos = [(int(x), n) for n, lista in virtuales for x in lista.split(", ")]
        else:
            nodos = [(int(x), n) for n, x in re.findall(r"\b(n\d) (?:en|at) (\d+)", texto)]
        claves = {k: int(x) for k, x in re.findall(r"\b(k\d+) (?:en|at) (\d+)", texto)}

        def dueno(posiciones, punto, tamano=tamano):
            ocupadas = dict(posiciones)
            posiciones_recorridas = ((punto + paso) % tamano for paso in range(tamano))
            return next(ocupadas[p] for p in posiciones_recorridas if p in ocupadas)

        anadido = re.search(r"(?:Se añade un nodo|A node) (n\d) (?:en la posición|is added at position) (\d+)", texto)
        retirado = re.search(r"(?:Se retira el nodo|Node) (n\d)(?: is removed)?", texto)
        clave = re.search(r"(?:la clave|serves key) (k\d+)", texto)
        if anadido:
            despues = nodos + [(int(anadido.group(2)), anadido.group(1))]
            esperado = str(sum(dueno(nodos, x) != dueno(despues, x) for x in claves.values()))
        elif retirado:
            despues = [par for par in nodos if par[1] != retirado.group(1)]
            esperado = str(sum(dueno(nodos, x) != dueno(despues, x) for x in claves.values()))
        elif clave:
            esperado = dueno(nodos, claves[clave.group(1)])
        else:
            nodo = re.search(r"(?:claves sirve|keys does) (n\d)", texto).group(1)
            esperado = str(sum(dueno(nodos, x) == nodo for x in claves.values()))
        assert problema.respuesta == esperado, texto


def test_relojes_logicos_por_punto_fijo(problemas):
    for problema in _de_familia(problemas, "relojes_logicos"):
        texto = problema.instruccion
        bloque = re.search(r"```text\n(.*?)\n```", texto, re.S).group(1)
        envio, recibe, previo, proceso_de = {}, {}, {}, {}
        for linea in bloque.splitlines():
            numero, eventos = re.match(r"P(\d): (.*)", linea).groups()
            anterior = None
            for descripcion in eventos.split("; "):
                nombre = descripcion.split()[0]
                proceso_de[nombre], previo[nombre] = int(numero) - 1, anterior
                anterior = nombre
                enviado = re.search(r"(?:envía|sends) (m\d+)", descripcion)
                recibido = re.search(r"(?:recibe|receives) (m\d+)", descripcion)
                if enviado:
                    envio[enviado.group(1)] = nombre
                if recibido:
                    recibe[nombre] = recibido.group(1)
        lamport = {e: 0 for e in proceso_de}
        vector = {e: [0, 0, 0] for e in proceso_de}
        cambio = True
        while cambio:  # punto fijo: no depende de ningún orden de simulación
            cambio = False
            for e in proceso_de:
                base_l, base_v = (lamport[previo[e]], list(vector[previo[e]])) if previo[e] else (0, [0, 0, 0])
                if e in recibe:
                    origen = envio[recibe[e]]
                    base_l = max(base_l, lamport[origen])
                    base_v = [max(a, b) for a, b in zip(base_v, vector[origen])]
                base_v[proceso_de[e]] += 1
                if (base_l + 1, base_v) != (lamport[e], vector[e]):
                    lamport[e], vector[e], cambio = base_l + 1, base_v, True
        objetivo = re.findall(r"\b([abc]\d+)\b", texto.rsplit("```", 1)[1])[-1]
        componente = re.search(r"(?:componente de|the) P(\d) component", texto)
        componente = componente or re.search(r"componente de P(\d)", texto)
        if "posición" in texto or "position" in texto:
            orden = sorted(proceso_de, key=lambda e: (lamport[e], proceso_de[e]))
            esperado = orden.index(objetivo) + 1
        elif "concurrentes" in texto or "concurrent with" in texto:

            def menor_o_igual(a, b):
                return all(x <= y for x, y in zip(a, b))

            esperado = sum(
                not menor_o_igual(vector[e], vector[objetivo]) and not menor_o_igual(vector[objetivo], vector[e])
                for e in proceso_de
            )
        elif componente:
            esperado = vector[objetivo][int(componente.group(1)) - 1]
        elif "suman" in texto or "sum of the three" in texto:
            esperado = sum(vector[objetivo])
        else:
            esperado = lamport[objetivo]
        assert int(problema.respuesta) == esperado, texto


def test_tcp_http_con_calculo_directo(problemas):
    modos = Counter()
    for problema in _de_familia(problemas, "tcp_http"):
        texto = problema.instruccion
        if "```http" in texto:
            lineas = re.search(r"```http\n(.*?)\n```", texto, re.S).group(1).split("\n")
            cuerpo = "".join(linea + "\r\n" for linea in lineas[lineas.index("") + 1 :]).encode("ascii")
            if "decodific" in texto or "once decoded" in texto:
                datos, resto = b"", cuerpo
                while True:
                    cabeza, resto = resto.split(b"\r\n", 1)
                    n = int(cabeza, 16)
                    if n == 0:
                        break
                    datos, resto = datos + resto[:n], resto[n + 2 :]
                esperado = str(len(datos))
            else:
                esperado = str(len(cuerpo))
            modos["chunked"] += 1
        elif "ISN = " in texto:
            isn = int(re.search(r"ISN = (\d+)", texto).group(1))
            envio = re.search(r"(\d+) (?:segmentos|segments) (?:de|of) (\d+)", texto)
            segmentos, tamano = (int(x) for x in envio.groups())
            if "ACK" in texto:
                esperado = str((isn + 1 + segmentos * tamano + ("FIN" in texto)) % 2**32)
            else:
                esperado = str((isn + 1 + (segmentos - 1) * tamano) % 2**32)
            modos["seq"] += 1
        elif "cwnd" in texto:
            patron = r"cwnd = (\d+) \w+ (?:y|and) ssthresh = (\d+).*?(\d+) (?:RTT sin|loss-free RTTs pass)"
            cwnd, umbral, rtts = (int(x) for x in re.search(patron, texto, re.S).groups())

            def avanzar(cwnd, umbral, vueltas):
                for _ in range(vueltas):
                    cwnd = cwnd * 2 if cwnd * 2 <= umbral else (umbral if cwnd < umbral else cwnd + 1)
                return cwnd

            cwnd = avanzar(cwnd, umbral, rtts)
            tras_perdida = re.search(r"(?:pasan|and) (\d+) (?:RTT más|more loss-free)", texto)
            if tras_perdida:
                umbral = max(cwnd // 2, 2)
                cwnd = avanzar(umbral if "Reno" in texto else 1, umbral, int(tras_perdida.group(1)))
            esperado = str(cwnd)
            modos["slow_start"] += 1
        elif "SYN" in texto:
            peticiones = re.search(r"(?:hace|makes) (\d+)", texto)
            n = int(peticiones.group(1)) if peticiones else 1
            rtt = int((re.search(r"RTT de (\d+) ms", texto) or re.search(r"(\d+) ms RTT", texto)).group(1))
            version = re.search(r"TLS (1\.[23])", texto)
            tls = {"1.2": 2, "1.3": 1}[version.group(1)] if version else 0
            total = (1 + tls + n) if "(keep-alive)" in texto else n * (2 + tls)
            esperado = str(total * rtt if ("milisegundos" in texto or "milliseconds" in texto) else total)
            modos["rtts"] += 1
        else:
            horas = [dt.datetime.strptime(h, "%H:%M:%S") for h in re.findall(r"\b(\d\d:\d\d:\d\d)\b", texto)]
            ttls = [int(x) for x in re.findall(r"\. (\d+) IN ", texto)]
            if len(ttls) > 1:
                transcurrido = int(re.search(r"(?:Han pasado|\n\n)\s*(\d+) s", texto).group(1))
                esperado = str(min(ttls) - transcurrido)
            elif len(horas) == 2:
                esperado = str(ttls[0] - int((horas[1] - horas[0]).total_seconds()))
            else:
                esperado = (horas[0] + dt.timedelta(seconds=ttls[0])).strftime("%H:%M:%S")
            modos["dns"] += 1
        assert problema.respuesta == esperado, texto
    assert len(modos) == 5, modos


def test_la_fuente_06_reproduce_el_generador(validador, filas):
    rows = validador.cargar_fuente(FUENTE_06)
    assert len(rows) == N_PRUEBA
    assert rows == filas
    assert validador.validar_filas(rows, es_grpo=True) == []
