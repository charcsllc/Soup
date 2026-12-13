"""Generador determinista de problemas de ingeniería con una única respuesta verificable.

No es una fuente de datos: `generar.py --todo` lo salta porque su nombre empieza por `_`. Lo
importa `06_grpo_ingenieria_generado.py`, que define `ROWS = generar_filas(...)`.

Cada familia es una función `f(rng, idioma) -> Problema | None` que construye un enunciado, una
solución paso a paso y la respuesta final. Nada de la solución está escrito a mano: los pasos se
calculan con la biblioteca estándar a partir de los parámetros aleatorios, y cuando hay dos
caminos para llegar al resultado (fórmula y simulación, o conversión y su inversa) se comprueban
entre sí; un desacuerdo lanza `GeneracionIncoherente`. Una familia devuelve `None` cuando la
instancia aleatoria no sirve (resultado trivial, redondeo ambiguo) y el orquestador vuelve a
intentarlo.

Formato de la respuesta (lo que `motor/evaluar.py` sabe comparar): números con punto decimal,
sin unidades ni separadores de miles; texto corto en minúsculas (direcciones IP, fechas ISO,
permisos `rwx`, versiones). Solo biblioteca estándar; misma salida para una misma semilla en
cualquier plataforma y versión de Python ≥ 3.11.

Sin `from __future__ import annotations` a propósito: `generar.py` carga las fuentes con
`exec_module` sin registrarlas en `sys.modules`, y un dataclass con anotaciones diferidas no puede
resolverlas en ese caso.
"""

import bisect
import contextlib
import datetime as dt
import heapq
import io
import ipaddress
import itertools
import json
import math
import random
import re
import sqlite3
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

FRACCION_INGLES = 0.12
DIGITOS = "0123456789abcdef"
MESES = {
    "es": (
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ),
    "en": (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
}
PALABRAS = (
    "servidor", "memoria", "proceso", "red", "disco", "paquete", "kernel", "hilo", "cola", "socket",
    "tabla", "registro", "bloque", "puerto", "nodo", "buffer", "token", "clave", "valor", "lista",
    "pila", "grafo", "cadena", "evento", "usuario", "mensaje", "archivo", "carpeta", "ventana", "cursor",
)
PREAMBULOS = {
    "es": (
        "Estoy repasando para una entrevista técnica. ",
        "Me ha surgido esta duda revisando un pull request. ",
        "Ejercicio de clase: ",
        "Necesito comprobar un cálculo rápido. ",
        "Pregunta de sistemas: ",
        "Ayúdame con esto, quiero entender el razonamiento y no solo el resultado. ",
    ),
    "en": (
        "I am preparing for a technical interview. ",
        "This came up while reviewing a pull request. ",
        "Homework problem: ",
        "Quick sanity check: ",
        "Systems question: ",
    ),
}
PROBABILIDAD_PREAMBULO = 0.3


class GeneracionIncoherente(RuntimeError):
    """Dos caminos de cálculo no coinciden: el problema no debe publicarse."""


@dataclass(frozen=True)
class Problema:
    instruccion: str
    pasos: str
    respuesta: str
    familia: str


Generador = Callable[[random.Random, str], "Problema | None"]


# --- Utilidades ------------------------------------------------------------------------------------


def t(idioma: str, es: str, en: str) -> str:
    return es if idioma == "es" else en


def _comprobacion(idioma: str) -> str:
    return t(idioma, "Comprobación", "Check")


def _exigir(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise GeneracionIncoherente(mensaje)


def redondeo_seguro(valor: Fraction | int, decimales: int) -> str | None:
    """Redondeo decimal exacto (medio hacia arriba) sin ceros finales; None si cae justo en un empate.

    Para la respuesta final: un empate (…5 exacto) se redondea distinto según la convención, así que la familia
    descarta esa instancia en vez de arriesgarse a que el evaluador la marque mal.
    """
    valor = Fraction(valor)
    escala = 10**decimales
    escalado = valor * escala
    piso = math.floor(escalado)
    resto = escalado - piso
    if resto == Fraction(1, 2):
        return None
    return _formatear_escalado(piso + 1 if resto > Fraction(1, 2) else piso, decimales)


def redondear(valor: Fraction | int, decimales: int) -> str:
    """Como `redondeo_seguro`, pero en un empate devuelve el valor exacto con una cifra más (para los pasos)."""
    texto = redondeo_seguro(valor, decimales)
    return texto if texto is not None else redondear(valor, decimales + 1)


def _formatear_escalado(entero: int, decimales: int) -> str:
    escala = 10**decimales
    signo = "-" if entero < 0 else ""
    entero = abs(entero)
    if decimales == 0:
        return f"{signo}{entero}"
    fraccion = f"{entero % escala:0{decimales}d}".rstrip("0")
    return f"{signo}{entero // escala}" + (f".{fraccion}" if fraccion else "")


def exacto(valor: Fraction | int) -> str | None:
    """Representación decimal exacta con seis cifras como máximo; None si la expansión es periódica."""
    for decimales in range(7):
        texto = redondear(valor, decimales)
        if texto is not None and Fraction(texto) == Fraction(valor):
            return texto
    return None


def _num(valor: Fraction | int) -> str:
    """Para mostrar en los pasos: el valor exacto si termina en seis cifras, si no redondeado a seis."""
    return exacto(valor) or redondear(valor, 6)


def _redondeado(valor: Fraction | int, respuesta: str) -> str:
    """`exacto ≈ respuesta` para los pasos, o solo el valor cuando el redondeo no cambia nada."""
    texto = _num(valor)
    return texto if texto == respuesta else f"{texto} ≈ {respuesta}"


def _decimal_finito(valor: Fraction | int) -> str | None:
    """Expansión decimal exacta, con todas sus cifras, si es finita (denominador 2^a·5^b); si no, None."""
    valor = Fraction(valor)
    denominador = valor.denominator
    doses = cincos = 0
    while denominador % 2 == 0:
        denominador //= 2
        doses += 1
    while denominador % 5 == 0:
        denominador //= 5
        cincos += 1
    if denominador != 1:
        return None
    cifras = max(doses, cincos)
    return _formatear_escalado(int(valor * 10**cifras), cifras)


def _hex32(valor: int) -> str:
    return f"0x{valor & 0xFFFFFFFF:08x}"


def _binario(n: int, bits: int) -> str:
    return format(n, f"0{bits}b")


def _agrupar(cadena: str, tamano: int = 4) -> str:
    return " ".join(cadena[i : i + tamano] for i in range(0, len(cadena), tamano))


def _suma_potencias(n: int) -> str:
    terminos = [str(1 << i) for i in range(n.bit_length()) if n >> i & 1][::-1]
    return (" + ".join(terminos) if terminos else "0") + f" = {n}"


def _ejecutar(codigo: str) -> str:
    """Ejecuta un fragmento generado por este módulo (nunca texto del usuario) y devuelve lo que imprime."""
    salida = io.StringIO()
    espacio: dict = {}
    with contextlib.redirect_stdout(salida):
        exec(codigo, espacio)
    return salida.getvalue().strip()


def _lista(valores) -> str:
    return "[" + ", ".join(str(v) for v in valores) + "]"


def _enumerar(lineas: list[str]) -> str:
    return "\n".join(f"{i}. {linea}" for i, linea in enumerate(lineas, 1))


def _bloque(codigo: str, lenguaje: str = "python") -> str:
    return f"```{lenguaje}\n{codigo}\n```"


def _mes(fecha: dt.date, idioma: str) -> str:
    return MESES[idioma][fecha.month - 1]


def _dias_del_mes(fecha: dt.date) -> int:
    primero = fecha.replace(day=1)
    siguiente = (primero + dt.timedelta(days=32)).replace(day=1)
    return (siguiente - primero).days


def _mes_siguiente(fecha: dt.date) -> dt.date:
    return (fecha.replace(day=1) + dt.timedelta(days=32)).replace(day=1)


# --- 1. Cambios de base ----------------------------------------------------------------------------


def _nombre_base(base: int, idioma: str) -> str:
    return {2: t(idioma, "binario", "binary"), 8: "octal", 16: "hexadecimal"}[base]


def conversion_base(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("dec_bin", "dec_hex", "dec_oct", "bin_dec", "hex_dec"))
    if modo.startswith("dec"):
        return _decimal_a_base(rng, idioma, {"dec_bin": 2, "dec_hex": 16, "dec_oct": 8}[modo])
    return _base_a_decimal(rng, idioma, 2 if modo == "bin_dec" else 16)


def _decimal_a_base(rng: random.Random, idioma: str, base: int) -> Problema:
    n = rng.randint(37, 511) if base == 2 else rng.randint(37, 4095)
    cociente, digitos, lineas = n, [], []
    while cociente:
        resto = cociente % base
        letra = f" → {DIGITOS[resto]}" if resto > 9 else ""
        lineas.append(f"{cociente} ÷ {base} = {cociente // base}, {t(idioma, 'resto', 'remainder')} {resto}{letra}")
        digitos.append(DIGITOS[resto])
        cociente //= base
    resultado = "".join(reversed(digitos))
    _exigir(int(resultado, base) == n, "cambio de base: la conversión inversa no coincide")
    terminos = " + ".join(f"{DIGITOS.index(d)}·{base}^{i}" for i, d in enumerate(reversed(resultado)) if d != "0")
    minusculas = t(idioma, " y en minúsculas", " and in lowercase") if base == 16 else ""
    nombre = _nombre_base(base, idioma)
    instruccion = t(
        idioma,
        f"Convierte el número decimal {n} a {nombre}. Escribe solo los dígitos, sin prefijo{minusculas}.",
        f"Convert the decimal number {n} to {nombre}. Write only the digits, with no prefix{minusculas}.",
    )
    pasos = t(
        idioma,
        f"Método: divisiones sucesivas entre {base}. Cada resto es un dígito y el resultado se lee del último resto "
        "al primero.",
        f"Method: repeated division by {base}. Each remainder is one digit and the result is read from the last "
        "remainder to the first.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += t(idioma, f"\n\nRestos de abajo arriba: {resultado}.", f"\n\nRemainders bottom-up: {resultado}.")
    pasos += f"\n\n{_comprobacion(idioma)}: {terminos} = {n}."
    return Problema(instruccion, pasos, resultado, "conversion_base")


def _base_a_decimal(rng: random.Random, idioma: str, base: int) -> Problema:
    n = rng.randint(9, 255) if base == 2 else rng.randint(17, 4095)
    texto = format(n, "b" if base == 2 else "x")
    nombre = _nombre_base(base, idioma)
    lineas, valores = [], []
    for posicion, digito in enumerate(reversed(texto)):
        valor = DIGITOS.index(digito)
        if valor:
            aclaracion = f" (= {valor})" if valor > 9 else ""
            lineas.append(f"{digito}{aclaracion} × {base}^{posicion} = {valor * base**posicion}")
            valores.append(valor * base**posicion)
    lineas.reverse()
    valores.reverse()
    _exigir(sum(valores) == n, "cambio de base: la suma posicional no coincide")
    instruccion = t(
        idioma,
        f"¿Qué número decimal representa {texto} escrito en {nombre}?",
        f"What decimal number does {texto} represent when written in {nombre}?",
    )
    pasos = t(
        idioma,
        f"Método: cada dígito vale dígito × {base}^posición, con la posición 0 a la derecha; sumo los dígitos "
        "distintos de cero.",
        f"Method: each digit is worth digit × {base}^position, with position 0 on the right; I add up the "
        "non-zero digits.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{t(idioma, 'Suma', 'Sum')}: " + " + ".join(str(v) for v in valores) + f" = {n}."
    pasos += (
        f"\n\n{_comprobacion(idioma)}: "
        + t(idioma, f"{n} convertido de vuelta a {nombre} es ", f"{n} converted back to {nombre} is ")
        + f"{format(n, 'b' if base == 2 else 'x')}."
    )
    return Problema(instruccion, pasos, str(n), "conversion_base")


# --- 2. Operaciones con bits -----------------------------------------------------------------------


def operacion_bits(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("and", "or", "xor", "shl", "shr", "popcount", "complemento"))
    a, b = rng.randint(1, 255), rng.randint(1, 255)
    if modo in ("and", "or", "xor"):
        simbolo = {"and": "&", "or": "|", "xor": "^"}[modo]
        resultado = {"and": a & b, "or": a | b, "xor": a ^ b}[modo]
        regla = {
            "and": t(idioma, "1 solo si los dos bits son 1", "1 only when both bits are 1"),
            "or": t(idioma, "1 si al menos un bit es 1", "1 when at least one bit is 1"),
            "xor": t(idioma, "1 si los dos bits son distintos", "1 when the two bits differ"),
        }[modo]
        instruccion = t(
            idioma,
            f"Con enteros sin signo de 8 bits, ¿cuánto vale {a} {simbolo} {b}? Responde en decimal.",
            f"With 8-bit unsigned integers, what is {a} {simbolo} {b}? Answer in decimal.",
        )
        pasos = t(
            idioma,
            f"Escribo los dos números en binario de 8 bits y aplico la operación columna a columna ({regla}).",
            f"I write both numbers in 8-bit binary and apply the operation column by column ({regla}).",
        )
        pasos += (
            f"\n\n  {a:>3} = {_agrupar(_binario(a, 8))}\n  {b:>3} = {_agrupar(_binario(b, 8))}\n"
            f"  {simbolo}     ---------\n        {_agrupar(_binario(resultado, 8))} = {resultado}"
        )
        pasos += f"\n\n{_comprobacion(idioma)}: {_suma_potencias(resultado)}."
        return Problema(instruccion, pasos, str(resultado), "operacion_bits")
    if modo in ("shl", "shr"):
        k = rng.randint(1, 4)
        if modo == "shl":
            resultado = (a << k) & 0xFF
            instruccion = t(
                idioma,
                f"En C, con `uint8_t x = {a};`, ¿cuánto vale `(uint8_t)(x << {k})`? Responde en decimal.",
                f"In C, with `uint8_t x = {a};`, what is `(uint8_t)(x << {k})`? Answer in decimal.",
            )
            pasos = t(
                idioma,
                f"Desplazar {k} a la izquierda multiplica por 2^{k} = {1 << k}, pero el resultado se recorta a 8 bits: "
                "los bits que salen por la izquierda se pierden.",
                f"Shifting left by {k} multiplies by 2^{k} = {1 << k}, but the result is truncated to 8 bits: the bits "
                "that fall off the left are lost.",
            )
            completo = _binario(a << k, 8 + k)
            pasos += (
                f"\n\n1. {a} = {_agrupar(_binario(a, 8))}\n"
                f"2. {a} << {k} = {a << k} = {completo[:k]}|{_agrupar(completo[k:])} "
                + t(idioma, "(a la izquierda de la barra, los bits perdidos)", "(left of the bar: the lost bits)")
                + f"\n3. {t(idioma, 'Me quedo con los 8 bits bajos', 'Keep the low 8 bits')}: "
                f"{_agrupar(_binario(resultado, 8))} = {resultado}"
            )
            pasos += f"\n\n{_comprobacion(idioma)}: {a} × {1 << k} = {a << k}; {a << k} mod 256 = {resultado}."
        else:
            resultado = a >> k
            instruccion = t(
                idioma,
                f"Con enteros sin signo, ¿cuánto vale {a} >> {k}? Responde en decimal.",
                f"With unsigned integers, what is {a} >> {k}? Answer in decimal.",
            )
            pasos = t(
                idioma,
                f"Desplazar {k} a la derecha equivale a dividir entre 2^{k} = {1 << k} y quedarse con la parte entera.",
                f"Shifting right by {k} is the same as dividing by 2^{k} = {1 << k} and keeping the integer part.",
            )
            pasos += (
                f"\n\n1. {a} = {_agrupar(_binario(a, 8))}\n"
                f"2. {t(idioma, 'Quito los', 'Drop the')} {k} {t(idioma, 'bits de la derecha', 'rightmost bits')} "
                f"({_binario(a, 8)[-k:]}): {_agrupar(_binario(resultado, 8))} = {resultado}"
            )
            pasos += f"\n\n{_comprobacion(idioma)}: ⌊{a} / {1 << k}⌋ = ⌊{Fraction(a, 1 << k)}⌋ = {resultado}."
        return Problema(instruccion, pasos, str(resultado), "operacion_bits")
    if modo == "popcount":
        resultado = bin(a).count("1")
        posiciones = [i for i in range(8) if a >> i & 1]
        instruccion = t(
            idioma,
            f"¿Cuántos bits a 1 tiene el número {a} en binario (popcount)?",
            f"How many bits are set to 1 in the binary representation of {a} (popcount)?",
        )
        pasos = (
            f"1. {a} = {_agrupar(_binario(a, 8))} ({_suma_potencias(a)}).\n"
            f"2. {t(idioma, 'Bits a 1 en las posiciones', 'Bits set at positions')} "
            f"{', '.join(str(p) for p in posiciones)} ({t(idioma, 'contando desde 0 por la derecha', 'from 0 on the right')})."
            f"\n3. {t(idioma, 'Total', 'Total')}: {resultado}."
        )
        pasos += (
            f"\n\n{_comprobacion(idioma)}: "
            + t(idioma, "la suma de potencias tiene", "the sum of powers has")
            + f" {resultado} {t(idioma, 'términos', 'terms')}."
        )
        return Problema(instruccion, pasos, str(resultado), "operacion_bits")
    m = rng.randint(1, 127)
    resultado = 256 - m
    invertido = (~m) & 0xFF
    instruccion = t(
        idioma,
        f"Representa −{m} en complemento a dos de 8 bits. Responde en hexadecimal con dos dígitos en minúsculas y "
        "sin prefijo.",
        f"Represent −{m} in 8-bit two's complement. Answer in hexadecimal with two lowercase digits and no prefix.",
    )
    pasos = t(
        idioma,
        "Método: complemento a dos = invertir todos los bits del valor positivo y sumar 1 (equivale a 256 − m).",
        "Method: two's complement = invert every bit of the positive value and add 1 (equivalently 256 − m).",
    )
    pasos += (
        f"\n\n1. {m} = {_agrupar(_binario(m, 8))}\n"
        f"2. {t(idioma, 'Invierto los bits', 'Invert the bits')}: {_agrupar(_binario(invertido, 8))} ({invertido})\n"
        f"3. {t(idioma, 'Sumo 1', 'Add 1')}: {_agrupar(_binario(resultado, 8))} = {resultado}\n"
        f"4. {t(idioma, 'En hexadecimal', 'In hexadecimal')}: {format(resultado, '02x')}"
    )
    pasos += f"\n\n{_comprobacion(idioma)}: {m} + {resultado} = 256 ≡ 0 (mod 256), " + t(
        idioma, "así que es el opuesto de", "so it is the negative of"
    ) + f" {m}; 256 − {m} = {resultado}."
    return Problema(instruccion, pasos, format(resultado, "02x"), "operacion_bits")


# --- 3. Desbordamiento de enteros ------------------------------------------------------------------


def desbordamiento_entero(rng: random.Random, idioma: str) -> Problema | None:
    bits = rng.choice((8, 16))
    con_signo = rng.random() < 0.5
    operacion = "+" if con_signo or rng.random() < 0.7 else "*"
    modulo, mitad = 1 << bits, 1 << (bits - 1)
    if operacion == "+":
        tope = mitad if con_signo else modulo
        a, b = rng.randint(tope * 5 // 9, tope - 1), rng.randint(tope * 5 // 9, tope - 1)
        valor_exacto = a + b
    else:
        a, b = rng.randint(17, modulo - 1), rng.randint(2, 40)
        valor_exacto = a * b
        if valor_exacto < modulo:
            return None
    reducido = valor_exacto % modulo
    resultado = reducido - modulo if con_signo and reducido >= mitad else reducido
    if con_signo:
        tipo = "byte" if bits == 8 else "short"
        codigo = f"{tipo} a = {a}, b = {b};\n{tipo} x = ({tipo}) (a {operacion} b);\nSystem.out.println(x);"
        instruccion = t(idioma, "En Java, ¿qué imprime este código?", "In Java, what does this code print?")
        instruccion += "\n\n" + _bloque(codigo, "java")
        rango = f"[−{mitad}, {mitad - 1}]"
    else:
        tipo = f"uint{bits}_t"
        codigo = f"{tipo} a = {a}, b = {b};\n{tipo} x = a {operacion} b;\n" + 'printf("%d\\n", x);'
        instruccion = t(idioma, "En C, ¿qué imprime este código?", "In C, what does this code print?")
        instruccion += "\n\n" + _bloque(codigo, "c")
        rango = f"[0, {modulo - 1}]"
    lineas = [
        t(idioma, f"Resultado exacto: {a} {operacion} {b} = {valor_exacto}.", f"Exact result: {a} {operacion} {b} = {valor_exacto}."),
        t(
            idioma,
            f"Un `{tipo}` tiene {bits} bits y representa {rango}; {valor_exacto} no cabe.",
            f"A `{tipo}` has {bits} bits and represents {rango}; {valor_exacto} does not fit.",
        ),
        t(
            idioma,
            f"La conversión conserva solo los {bits} bits bajos: {valor_exacto} mod {modulo} = {reducido} "
            f"({_agrupar(_binario(reducido, bits))}).",
            f"The conversion keeps only the low {bits} bits: {valor_exacto} mod {modulo} = {reducido} "
            f"({_agrupar(_binario(reducido, bits))}).",
        ),
    ]
    if con_signo:
        lineas.append(
            t(
                idioma,
                f"El bit más alto es 1 ({reducido} ≥ {mitad}), así que en complemento a dos el patrón vale "
                f"{reducido} − {modulo} = {resultado}.",
                f"The top bit is 1 ({reducido} ≥ {mitad}), so in two's complement the pattern means "
                f"{reducido} − {modulo} = {resultado}.",
            )
        )
    else:
        lineas.append(
            t(
                idioma,
                f"Sin signo, ese patrón vale {resultado}: la suma «da la vuelta» (wraparound), que en C está definido "
                "para los tipos sin signo.",
                f"Unsigned, that pattern is {resultado}: the value wraps around, which C defines for unsigned types.",
            )
        )
    vueltas = (valor_exacto - resultado) // modulo
    pasos = _enumerar(lineas) + (
        f"\n\n{_comprobacion(idioma)}: {valor_exacto} − {resultado} = {valor_exacto - resultado} = {vueltas} × {modulo}, "
        + t(idioma, "un múltiplo exacto del módulo.", "an exact multiple of the modulus.")
    )
    _exigir(valor_exacto % modulo == resultado % modulo, "desbordamiento: la congruencia no se cumple")
    return Problema(instruccion, pasos, str(resultado), "desbordamiento_entero")


# --- 4. Cuántas veces se ejecuta un bucle ----------------------------------------------------------

CUERPOS_BUCLE = {
    "triangular": "contador = 0\nfor i in range(n):\n    for j in range(i + 1, n):\n        contador += 1\nprint(contador)",
    "paso_dos": "contador = 0\nfor i in range(n):\n    for j in range(0, n, 2):\n        contador += 1\nprint(contador)",
    "mitades": "contador = 0\nx = n\nwhile x > 1:\n    x //= 2\n    contador += 1\nprint(contador)",
    "divisores": "contador = 0\nfor i in range(1, n + 1):\n    for j in range(i, n + 1, i):\n        contador += 1\nprint(contador)",
    "paridad": (
        "contador = 0\nfor i in range(n):\n    for j in range(n):\n        if (i + j) % 2 == 0:\n"
        "            contador += 1\nprint(contador)"
    ),
}


def _formula_bucle(plantilla: str, n: int, idioma: str) -> tuple[int, str]:
    if plantilla == "triangular":
        valor = n * (n - 1) // 2
        texto = t(
            idioma,
            f"Para cada i, el bucle interno recorre j desde i + 1 hasta n − 1: n − 1 − i vueltas. En total "
            f"(n − 1) + (n − 2) + … + 1 + 0 = n(n − 1)/2 = {n}·{n - 1}/2 = {valor}.",
            f"For each i the inner loop runs j from i + 1 to n − 1: n − 1 − i times. In total "
            f"(n − 1) + (n − 2) + … + 1 + 0 = n(n − 1)/2 = {n}·{n - 1}/2 = {valor}.",
        )
    elif plantilla == "paso_dos":
        interno = (n + 1) // 2
        valor = n * interno
        texto = t(
            idioma,
            f"`range(0, n, 2)` produce ⌈n/2⌉ = {interno} valores, independientemente de i. El bucle externo da "
            f"{n} vueltas, así que {n} × {interno} = {valor}.",
            f"`range(0, n, 2)` yields ⌈n/2⌉ = {interno} values regardless of i. The outer loop runs {n} times, "
            f"so {n} × {interno} = {valor}.",
        )
    elif plantilla == "mitades":
        secuencia, x = [n], n
        while x > 1:
            x //= 2
            secuencia.append(x)
        valor = len(secuencia) - 1
        texto = t(
            idioma,
            f"x se divide entre 2 (división entera) hasta valer 1: {' → '.join(map(str, secuencia))}. Son {valor} "
            f"divisiones, es decir ⌊log₂ {n}⌋ = {valor}.",
            f"x is halved (integer division) until it reaches 1: {' → '.join(map(str, secuencia))}. That is {valor} "
            f"divisions, i.e. ⌊log₂ {n}⌋ = {valor}.",
        )
    elif plantilla == "divisores":
        terminos = [n // i for i in range(1, n + 1)]
        valor = sum(terminos)
        detalle = ", ".join(f"i = {i}: {n // i}" for i in range(1, n + 1))
        texto = t(
            idioma,
            f"Para cada i, `range(i, n + 1, i)` recorre los múltiplos de i hasta n: ⌊n/i⌋ valores. {detalle}. "
            f"Suma: {' + '.join(map(str, terminos))} = {valor}.",
            f"For each i, `range(i, n + 1, i)` visits the multiples of i up to n: ⌊n/i⌋ values. {detalle}. "
            f"Sum: {' + '.join(map(str, terminos))} = {valor}.",
        )
    else:
        pares, impares = (n + 1) // 2, n // 2
        valor = pares * pares + impares * impares
        texto = t(
            idioma,
            f"i + j es par cuando i y j son ambos pares o ambos impares. En range({n}) hay {pares} pares y {impares} "
            f"impares, así que {pares}² + {impares}² = {pares * pares} + {impares * impares} = {valor}.",
            f"i + j is even when i and j are both even or both odd. range({n}) has {pares} even and {impares} odd "
            f"values, so {pares}² + {impares}² = {pares * pares} + {impares * impares} = {valor}.",
        )
    return valor, texto


def iteraciones_bucle(rng: random.Random, idioma: str) -> Problema | None:
    plantilla = rng.choice(tuple(CUERPOS_BUCLE))
    n = {"divisores": rng.randint(6, 12), "mitades": rng.randint(5, 5000)}.get(plantilla, rng.randint(5, 40))
    codigo = f"n = {n}\n" + CUERPOS_BUCLE[plantilla]
    obtenido = int(_ejecutar(codigo))
    valor, explicacion = _formula_bucle(plantilla, n, idioma)
    _exigir(valor == obtenido, f"bucle {plantilla}: fórmula {valor} ≠ ejecución {obtenido}")
    pequeno = 4 if plantilla != "mitades" else 10
    valor_pequeno, _ = _formula_bucle(plantilla, pequeno, idioma)
    _exigir(valor_pequeno == int(_ejecutar(f"n = {pequeno}\n" + CUERPOS_BUCLE[plantilla])), "bucle: caso pequeño")
    instruccion = t(
        idioma,
        "¿Qué imprime este programa? Razona cuántas veces se ejecuta `contador += 1` en vez de contar a mano.",
        "What does this program print? Reason about how many times `contador += 1` runs instead of counting by hand.",
    )
    instruccion += "\n\n" + _bloque(codigo)
    pasos = explicacion + (
        f"\n\n{_comprobacion(idioma)}: "
        + t(
            idioma,
            f"con n = {pequeno} la misma fórmula da {valor_pequeno}, y ejecutar el programa con n = {pequeno} "
            f"también imprime {valor_pequeno}.",
            f"with n = {pequeno} the same formula gives {valor_pequeno}, and running the program with n = {pequeno} "
            f"also prints {valor_pequeno}.",
        )
    )
    return Problema(instruccion, pasos, str(valor), "iteraciones_bucle")


# --- 5. Traza de un programa corto -----------------------------------------------------------------


def _traza_acumulador(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    valores = [rng.randint(1, 30) for _ in range(rng.randint(5, 7))]
    k = rng.randint(2, 5)
    codigo = (
        f"total = 0\nfor x in {_lista(valores)}:\n    if x % {k} == 0:\n        total += x\n    else:\n"
        "        total -= 1\nprint(total)"
    )
    total, lineas = 0, []
    for x in valores:
        if x % k == 0:
            total += x
            lineas.append(f"x = {x}: {x} % {k} = 0 → total = {total - x} + {x} = {total}")
        else:
            total -= 1
            lineas.append(f"x = {x}: {x} % {k} = {x % k} ≠ 0 → total = {total + 1} − 1 = {total}")
    intro = t(
        idioma,
        f"Recorro la lista llevando `total`; cada múltiplo de {k} se suma y cualquier otro valor resta 1.",
        f"I walk the list tracking `total`; every multiple of {k} is added and any other value subtracts 1.",
    )
    return codigo, [intro] + lineas, str(total)


def _traza_vocales(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    palabras = rng.sample(PALABRAS, rng.randint(3, 4))
    texto = " ".join(palabras)
    codigo = f'texto = "{texto}"\nn = 0\nfor c in texto:\n    if c in "aeiou":\n        n += 1\nprint(n)'
    lineas, total = [], 0
    for palabra in palabras:
        vocales = [c for c in palabra if c in "aeiou"]
        total += len(vocales)
        lineas.append(f"«{palabra}»: {len(vocales)} ({', '.join(vocales)}) → {t(idioma, 'acumulado', 'running total')} {total}")
    intro = t(
        idioma,
        "El bucle recorre carácter a carácter y cuenta los que están en \"aeiou\"; los espacios no cuentan. "
        "Cuento por palabras:",
        "The loop visits every character and counts those in \"aeiou\"; spaces do not count. Word by word:",
    )
    return codigo, [intro] + lineas, str(total)


def _traza_euclides(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    a, b = rng.randint(20, 300), rng.randint(6, 200)
    codigo = f"a, b = {a}, {b}\nwhile b:\n    a, b = b, a % b\nprint(a)"
    lineas = []
    x, y = a, b
    while y:
        lineas.append(f"(a, b) = ({x}, {y}) → ({y}, {x} % {y} = {x % y})")
        x, y = y, x % y
    lineas.append(t(idioma, f"b = 0: termina el bucle con a = {x}.", f"b = 0: the loop ends with a = {x}."))
    intro = t(
        idioma,
        "Es el algoritmo de Euclides: en cada vuelta el par (a, b) pasa a (b, a mod b) hasta que b llega a 0.",
        "This is Euclid's algorithm: each iteration turns (a, b) into (b, a mod b) until b reaches 0.",
    )
    return codigo, [intro] + lineas, str(x)


def _traza_conteo(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    distintas = rng.sample(PALABRAS, rng.randint(3, 4))
    palabras = [rng.choice(distintas) for _ in range(rng.randint(7, 9))]
    codigo = (
        f'palabras = "{" ".join(palabras)}".split()\nconteo = {{}}\nfor p in palabras:\n'
        "    conteo[p] = conteo.get(p, 0) + 1\nprint(max(conteo.values()))"
    )
    conteo: dict[str, int] = {}
    for palabra in palabras:
        conteo[palabra] = conteo.get(palabra, 0) + 1
    lineas = [f"«{palabra}»: {veces}" for palabra, veces in conteo.items()]
    maximo = max(conteo.values())
    intro = t(
        idioma,
        f"`split()` separa por espacios ({len(palabras)} palabras) y el diccionario cuenta apariciones; "
        "`max(conteo.values())` devuelve la cuenta más alta, no la palabra.",
        f"`split()` splits on whitespace ({len(palabras)} words) and the dictionary counts occurrences; "
        "`max(conteo.values())` returns the highest count, not the word.",
    )
    lineas.append(t(idioma, f"El valor máximo es {maximo}.", f"The maximum value is {maximo}."))
    return codigo, [intro] + lineas, str(maximo)


def _traza_comprension(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    datos = [rng.randint(1, 40) for _ in range(rng.randint(6, 8))]
    umbral = rng.randint(5, 30)
    codigo = f"datos = {_lista(datos)}\nprint(sum(x * 2 for x in datos if x > {umbral}))"
    filtrados = [x for x in datos if x > umbral]
    dobles = [2 * x for x in filtrados]
    lineas = [
        t(idioma, f"Pasan el filtro x > {umbral}: {_lista(filtrados)}.", f"Values passing x > {umbral}: {_lista(filtrados)}."),
        t(idioma, f"Doblados: {_lista(dobles)}.", f"Doubled: {_lista(dobles)}."),
        f"{t(idioma, 'Suma', 'Sum')}: {' + '.join(map(str, dobles)) if dobles else '0'} = {sum(dobles)}.",
    ]
    intro = t(
        idioma,
        "La expresión generadora filtra primero (`if x > umbral`) y transforma después (`x * 2`); `sum` acumula.",
        "The generator expression filters first (`if x > umbral`) and transforms afterwards (`x * 2`); `sum` adds.",
    )
    return codigo, [intro] + lineas, str(sum(dobles))


def _traza_alias(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    mutar = rng.random() < 0.5
    inicial = [rng.randint(1, 9) for _ in range(rng.randint(2, 4))]
    v1, v2 = rng.randint(10, 99), rng.randint(10, 99)
    cuerpo = "    lista.append(valor)" if mutar else "    lista = lista + [valor]"
    codigo = (
        f"def agregar(lista, valor):\n{cuerpo}\n    return len(lista)\n\nl = {_lista(inicial)}\n"
        f"agregar(l, {v1})\nagregar(l, {v2})\nprint(len(l))"
    )
    if mutar:
        lineas = [
            t(
                idioma,
                "`lista` y `l` son el mismo objeto (Python pasa referencias a objetos); `append` lo modifica en sitio.",
                "`lista` and `l` are the same object (Python passes object references); `append` mutates it in place.",
            ),
            t(idioma, f"Tras agregar(l, {v1}): l = {_lista(inicial + [v1])}.", f"After agregar(l, {v1}): l = {_lista(inicial + [v1])}."),
            t(
                idioma,
                f"Tras agregar(l, {v2}): l = {_lista(inicial + [v1, v2])}, longitud {len(inicial) + 2}.",
                f"After agregar(l, {v2}): l = {_lista(inicial + [v1, v2])}, length {len(inicial) + 2}.",
            ),
        ]
        resultado = len(inicial) + 2
    else:
        lineas = [
            t(
                idioma,
                "`lista + [valor]` crea una lista nueva y el `=` solo reasigna el nombre local `lista`; el objeto al "
                "que apunta `l` no cambia.",
                "`lista + [valor]` builds a new list and `=` only rebinds the local name `lista`; the object `l` "
                "points to is untouched.",
            ),
            t(
                idioma,
                f"Cada llamada devuelve {len(inicial) + 1}, pero ese valor se descarta y `l` sigue siendo {_lista(inicial)}.",
                f"Each call returns {len(inicial) + 1}, but that value is discarded and `l` is still {_lista(inicial)}.",
            ),
            t(idioma, f"len(l) = {len(inicial)}.", f"len(l) = {len(inicial)}."),
        ]
        resultado = len(inicial)
    return codigo, lineas, str(resultado)


def _traza_continue_break(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    n, a, limite = rng.randint(8, 15), rng.randint(2, 4), rng.randint(10, 40)
    codigo = (
        f"s = 0\nfor i in range(1, {n} + 1):\n    if i % {a} == 0:\n        continue\n    if s > {limite}:\n"
        f"        break\n    s += i\nprint(s)"
    )
    s, lineas = 0, []
    for i in range(1, n + 1):
        if i % a == 0:
            lineas.append(f"i = {i}: {t(idioma, 'múltiplo de', 'multiple of')} {a} → continue")
            continue
        if s > limite:
            lineas.append(f"i = {i}: s = {s} > {limite} → break")
            break
        s += i
        lineas.append(f"i = {i}: s = {s - i} ≤ {limite} → s = {s - i} + {i} = {s}")
    else:
        lineas.append(t(idioma, "El bucle agota el rango sin ejecutar break.", "The loop exhausts the range without a break."))
    intro = t(
        idioma,
        "`continue` salta al siguiente i sin tocar s; `break` corta el bucle del todo. La comprobación `s > limite` se "
        "hace antes de sumar, con el valor acumulado hasta ese momento.",
        "`continue` skips to the next i without touching s; `break` ends the loop entirely. The `s > limite` check "
        "runs before adding, with the value accumulated so far.",
    )
    return codigo, [intro] + lineas, str(s)


def _traza_rebanadas(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    datos = [rng.randint(1, 50) for _ in range(rng.randint(6, 8))]
    variante = rng.choice(("pares", "centro", "negativo"))
    if variante == "pares":
        codigo = f"datos = {_lista(datos)}\nprint(sum(datos[::2]) - datos[-1])"
        pares = datos[::2]
        resultado = sum(pares) - datos[-1]
        lineas = [
            t(
                idioma,
                f"`datos[::2]` toma las posiciones 0, 2, 4…: {_lista(pares)}; su suma es {sum(pares)}.",
                f"`datos[::2]` takes positions 0, 2, 4…: {_lista(pares)}; their sum is {sum(pares)}.",
            ),
            t(idioma, f"`datos[-1]` es el último elemento: {datos[-1]}.", f"`datos[-1]` is the last element: {datos[-1]}."),
            f"{sum(pares)} − {datos[-1]} = {resultado}.",
        ]
    elif variante == "centro":
        codigo = f"datos = {_lista(datos)}\nprint(len(datos[1:-1]) * datos[0])"
        centro = datos[1:-1]
        resultado = len(centro) * datos[0]
        lineas = [
            t(
                idioma,
                f"`datos[1:-1]` excluye el primero y el último: {_lista(centro)}, longitud {len(centro)}.",
                f"`datos[1:-1]` drops the first and last items: {_lista(centro)}, length {len(centro)}.",
            ),
            t(idioma, f"`datos[0]` = {datos[0]}.", f"`datos[0]` = {datos[0]}."),
            f"{len(centro)} × {datos[0]} = {resultado}.",
        ]
    else:
        codigo = f"datos = {_lista(datos)}\nprint(datos[-2] + datos[1:4][-1])"
        resultado = datos[-2] + datos[3]
        lineas = [
            t(idioma, f"`datos[-2]` es el penúltimo: {datos[-2]}.", f"`datos[-2]` is the second to last: {datos[-2]}."),
            t(
                idioma,
                f"`datos[1:4]` son las posiciones 1, 2 y 3: {_lista(datos[1:4])}; su último elemento es {datos[3]}.",
                f"`datos[1:4]` covers positions 1, 2 and 3: {_lista(datos[1:4])}; its last element is {datos[3]}.",
            ),
            f"{datos[-2]} + {datos[3]} = {resultado}.",
        ]
    intro = t(
        idioma,
        "Las rebanadas `inicio:fin:paso` excluyen `fin`; los índices negativos cuentan desde el final (−1 es el último).",
        "Slices `start:stop:step` exclude `stop`; negative indexes count from the end (−1 is the last item).",
    )
    return codigo, [intro] + lineas, str(resultado)


def _traza_tipos(rng: random.Random, idioma: str) -> tuple[str, list[str], str]:
    x, y = rng.randint(1, 9), rng.randint(2, 4)
    variante = rng.choice(("repetir", "convertir", "concatenar"))
    if variante == "repetir":
        codigo = f'x = "{x}"\ny = {y}\nprint(x * y)'
        resultado = str(x) * y
        lineas = [
            t(
                idioma,
                f"`x` es la cadena \"{x}\", no el número {x}. Cadena × entero repite la cadena: \"{x}\" × {y} = \"{resultado}\".",
                f"`x` is the string \"{x}\", not the number {x}. String × integer repeats the string: \"{x}\" × {y} = \"{resultado}\".",
            )
        ]
    elif variante == "convertir":
        codigo = f'x = "{x}"\ny = {y}\nprint(int(x) * y)'
        resultado = str(x * y)
        lineas = [
            t(
                idioma,
                f"`int(x)` convierte la cadena \"{x}\" en el entero {x}; {x} × {y} = {resultado}.",
                f"`int(x)` turns the string \"{x}\" into the integer {x}; {x} × {y} = {resultado}.",
            )
        ]
    else:
        codigo = f'x = "{x}"\ny = {y}\nprint(x + str(y))'
        resultado = f"{x}{y}"
        lineas = [
            t(
                idioma,
                f"`str(y)` convierte {y} en \"{y}\" y `+` entre cadenas concatena: \"{x}\" + \"{y}\" = \"{resultado}\".",
                f"`str(y)` turns {y} into \"{y}\" and `+` on strings concatenates: \"{x}\" + \"{y}\" = \"{resultado}\".",
            )
        ]
    lineas.append(
        t(
            idioma,
            f"`print` muestra el valor sin comillas: {resultado}.",
            f"`print` shows the value without quotes: {resultado}.",
        )
    )
    return codigo, lineas, resultado


TRAZAS = (
    _traza_acumulador, _traza_vocales, _traza_euclides, _traza_conteo, _traza_comprension,
    _traza_alias, _traza_continue_break, _traza_rebanadas, _traza_tipos,
)


def traza_codigo(rng: random.Random, idioma: str) -> Problema | None:
    codigo, lineas, esperado = rng.choice(TRAZAS)(rng, idioma)
    obtenido = _ejecutar(codigo)
    _exigir(obtenido == esperado, f"traza: la ejecución imprime {obtenido!r} y la traza esperaba {esperado!r}")
    instruccion = t(idioma, "¿Qué imprime este programa en Python?", "What does this Python program print?")
    instruccion += "\n\n" + _bloque(codigo)
    pasos = lineas[0] + "\n\n" + _enumerar(lineas[1:]) if len(lineas) > 1 else lineas[0]
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"ejecutado tal cual, el programa imprime exactamente {esperado}.",
        f"run as is, the program prints exactly {esperado}.",
    )
    return Problema(instruccion, pasos, esperado, "traza_codigo")


# --- 6. Desplazamiento en una matriz ---------------------------------------------------------------


def offset_matriz(rng: random.Random, idioma: str) -> Problema | None:
    filas, columnas = rng.randint(3, 64), rng.randint(3, 64)
    i, j = rng.randint(0, filas - 1), rng.randint(0, columnas - 1)
    tamano = rng.choice((1, 2, 4, 8))
    por_filas = rng.random() < 0.7
    base = rng.choice((0, 4096, 8192, 65536, 1048576)) if rng.random() < 0.5 else 0
    indice = i * columnas + j if por_filas else j * filas + i
    desplazamiento = indice * tamano
    direccion = base + desplazamiento
    orden = t(idioma, "por filas (row-major, como C)", "row-major (as in C)") if por_filas else t(
        idioma, "por columnas (column-major, como Fortran)", "column-major (as in Fortran)"
    )
    objetivo = t(idioma, "la dirección", "the address") if base else t(idioma, "el desplazamiento en bytes", "the byte offset")
    desde = t(idioma, f" si la matriz empieza en la dirección {base}", f" if the matrix starts at address {base}") if base else ""
    instruccion = t(
        idioma,
        f"Una matriz de {filas} × {columnas} elementos de {tamano} bytes se guarda {orden}, con índices desde 0. ¿Cuál es "
        f"{objetivo} del elemento [{i}][{j}]{desde}?",
        f"A {filas} × {columnas} matrix of {tamano}-byte elements is stored {orden}, with indexes starting at 0. What is "
        f"{objetivo} of element [{i}][{j}]{desde}?",
    )
    if por_filas:
        formula = f"{i} × {columnas} + {j} = {indice}"
        regla = t(
            idioma,
            f"Por filas, antes del elemento hay i filas completas de {columnas} elementos y luego j elementos de su fila: "
            "índice lineal = i × columnas + j.",
            f"Row-major: before the element there are i full rows of {columnas} elements and then j elements of its own "
            "row: linear index = i × columns + j.",
        )
    else:
        formula = f"{j} × {filas} + {i} = {indice}"
        regla = t(
            idioma,
            f"Por columnas, antes del elemento hay j columnas completas de {filas} elementos y luego i elementos de su "
            "columna: índice lineal = j × filas + i.",
            f"Column-major: before the element there are j full columns of {filas} elements and then i elements of its "
            "own column: linear index = j × rows + i.",
        )
    lineas = [
        regla,
        t(idioma, f"Índice lineal: {formula}.", f"Linear index: {formula}."),
        t(idioma, f"Bytes: {indice} × {tamano} = {desplazamiento}.", f"Bytes: {indice} × {tamano} = {desplazamiento}."),
    ]
    if base:
        lineas.append(t(idioma, f"Dirección: {base} + {desplazamiento} = {direccion}.", f"Address: {base} + {desplazamiento} = {direccion}."))
    total = filas * columnas * tamano
    pasos = _enumerar(lineas) + (
        f"\n\n{_comprobacion(idioma)}: "
        + t(
            idioma,
            f"el desplazamiento {desplazamiento} es menor que el tamaño total de la matriz, {filas} × {columnas} × {tamano} "
            f"= {total} bytes, y es múltiplo de {tamano}.",
            f"the offset {desplazamiento} is below the total matrix size, {filas} × {columnas} × {tamano} = {total} bytes, "
            f"and it is a multiple of {tamano}.",
        )
    )
    _exigir(desplazamiento < total, "matriz: desplazamiento fuera de rango")
    return Problema(instruccion, pasos, str(direccion if base else desplazamiento), "offset_matriz")


# --- 7. Relleno y alineación de un struct ----------------------------------------------------------

TIPOS_C = (("char", 1), ("short", 2), ("int", 4), ("float", 4), ("double", 8), ("long long", 8), ("char *", 8))
NOMBRES_CAMPO = ("flag", "id", "count", "value", "ptr", "code", "size", "mode", "ratio", "total")


def relleno_struct(rng: random.Random, idioma: str) -> Problema | None:
    campos = [rng.choice(TIPOS_C) for _ in range(rng.randint(3, 4))]
    if len({tamano for _, tamano in campos}) == 1:
        return None
    nombres = rng.sample(NOMBRES_CAMPO, len(campos))
    desplazamiento, max_alineacion, filas = 0, 1, []
    for (tipo, tamano), nombre in zip(campos, nombres):
        relleno = (-desplazamiento) % tamano
        desplazamiento += relleno
        filas.append((nombre, tipo, tamano, relleno, desplazamiento))
        desplazamiento += tamano
        max_alineacion = max(max_alineacion, tamano)
    relleno_final = (-desplazamiento) % max_alineacion
    total = desplazamiento + relleno_final
    declaraciones = "".join(
        f"    {tipo}{'' if tipo.endswith('*') else ' '}{nombre};\n" for (tipo, _), nombre in zip(campos, nombres)
    )
    codigo = "struct S {\n" + declaraciones + "};"
    reglas = t(
        idioma,
        "Reglas (x86-64, ABI habitual): cada campo se alinea a su propio tamaño (char 1, short 2, int y float 4, "
        "double, long long y punteros 8) y el tamaño total es múltiplo de la alineación mayor.",
        "Rules (x86-64, usual ABI): each field is aligned to its own size (char 1, short 2, int and float 4, double, "
        "long long and pointers 8) and the total size is a multiple of the largest alignment.",
    )
    if rng.random() < 0.4:
        nombre, _, _, _, desplazamiento_campo = filas[rng.randint(1, len(filas) - 1)]
        pregunta = t(
            idioma,
            f"¿Cuánto vale `offsetof(struct S, {nombre})` en bytes?",
            f"What is `offsetof(struct S, {nombre})` in bytes?",
        )
        respuesta = desplazamiento_campo
    else:
        pregunta = t(idioma, "¿Cuánto vale `sizeof(struct S)` en bytes?", "What is `sizeof(struct S)` in bytes?")
        respuesta = total
    instruccion = f"{reglas}\n\n{_bloque(codigo, 'c')}\n\n{pregunta}"
    lineas = []
    for nombre, tipo, tamano, relleno, inicio in filas:
        relleno_txt = (
            t(idioma, f"relleno de {relleno} B para alinear a {tamano}; ", f"{relleno} B of padding to align to {tamano}; ")
            if relleno
            else ""
        )
        lineas.append(
            f"`{nombre}` ({tipo}, {tamano} B): {relleno_txt}"
            + t(idioma, f"offset {inicio}, ocupa hasta el byte {inicio + tamano}.", f"offset {inicio}, ends at byte {inicio + tamano}.")
        )
    lineas.append(
        t(
            idioma,
            f"Los campos terminan en {desplazamiento}; la alineación mayor es {max_alineacion}, así que el tamaño total "
            f"sube hasta el siguiente múltiplo: {total} ({relleno_final} B de relleno final).",
            f"Fields end at {desplazamiento}; the largest alignment is {max_alineacion}, so the total size is rounded "
            f"up to the next multiple: {total} ({relleno_final} B of trailing padding).",
        )
    )
    pasos = t(
        idioma,
        "Recorro los campos en orden llevando el desplazamiento actual; antes de cada campo añado el relleno que haga "
        "falta para que su offset sea múltiplo de su alineación.",
        "I walk the fields in order tracking the current offset; before each field I add whatever padding makes its "
        "offset a multiple of its alignment.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"cada offset es múltiplo del tamaño de su campo y {total} es múltiplo de {max_alineacion}.",
        f"every offset is a multiple of its field size and {total} is a multiple of {max_alineacion}.",
    )
    _exigir(all(inicio % tamano == 0 for _, _, tamano, _, inicio in filas) and total % max_alineacion == 0, "struct")
    return Problema(instruccion, pasos, str(respuesta), "relleno_struct")


# --- 8. Paginación ---------------------------------------------------------------------------------


def paginacion(rng: random.Random, idioma: str) -> Problema | None:
    total = rng.randint(37, 5000)
    por_pagina = rng.choice((10, 20, 25, 50, 100))
    if total % por_pagina == 0 and rng.random() < 0.7:
        return None
    paginas = -(-total // por_pagina)
    if paginas < 2:
        return None
    ultima = total - (paginas - 1) * por_pagina
    modo = rng.choice(("paginas", "ultima", "offset", "pagina_de"))
    contexto = t(
        idioma,
        f"Una API devuelve {total} resultados en páginas de {por_pagina} elementos (la página 1 es la primera).",
        f"An API returns {total} results in pages of {por_pagina} items (page 1 is the first).",
    )
    division = f"{total} = {paginas - 1} × {por_pagina} + {ultima}"
    if modo == "paginas":
        pregunta = t(idioma, "¿Cuántas páginas hay en total?", "How many pages are there in total?")
        lineas = [
            t(idioma, f"División entera: {division}.", f"Integer division: {division}."),
            t(
                idioma,
                f"Hay {paginas - 1} páginas completas y los {ultima} restantes necesitan una más: ⌈{total}/{por_pagina}⌉ = {paginas}.",
                f"There are {paginas - 1} full pages and the remaining {ultima} items need one more: ⌈{total}/{por_pagina}⌉ = {paginas}.",
            ),
        ]
        respuesta = paginas
    elif modo == "ultima":
        pregunta = t(idioma, "¿Cuántos elementos tiene la última página?", "How many items are on the last page?")
        lineas = [
            t(idioma, f"División entera: {division}.", f"Integer division: {division}."),
            t(
                idioma,
                f"El resto {ultima} es lo que queda para la última página (si el resto fuera 0, la última estaría llena).",
                f"The remainder {ultima} is what is left for the last page (a remainder of 0 would mean a full last page).",
            ),
        ]
        respuesta = ultima
    elif modo == "offset":
        k = rng.randint(2, paginas)
        pregunta = t(
            idioma,
            f"¿Qué OFFSET hay que usar en SQL (`LIMIT {por_pagina} OFFSET ?`) para obtener la página {k}?",
            f"Which OFFSET should the SQL query use (`LIMIT {por_pagina} OFFSET ?`) to fetch page {k}?",
        )
        lineas = [
            t(
                idioma,
                f"Antes de la página {k} hay {k - 1} páginas completas: {k - 1} × {por_pagina} = {(k - 1) * por_pagina} filas que saltar.",
                f"Before page {k} there are {k - 1} full pages: {k - 1} × {por_pagina} = {(k - 1) * por_pagina} rows to skip.",
            ),
            t(
                idioma,
                f"La página {k} contiene las filas {(k - 1) * por_pagina + 1} a {min(k * por_pagina, total)}.",
                f"Page {k} holds rows {(k - 1) * por_pagina + 1} to {min(k * por_pagina, total)}.",
            ),
        ]
        respuesta = (k - 1) * por_pagina
    else:
        elemento = rng.randint(1, total)
        pagina = -(-elemento // por_pagina)
        pregunta = t(
            idioma,
            f"¿En qué página aparece el resultado número {elemento} (numerando desde 1)?",
            f"On which page does result number {elemento} appear (counting from 1)?",
        )
        lineas = [
            t(
                idioma,
                f"La página p cubre los resultados {por_pagina}(p − 1) + 1 a {por_pagina}p; busco p = ⌈{elemento}/{por_pagina}⌉.",
                f"Page p covers results {por_pagina}(p − 1) + 1 to {por_pagina}p; I need p = ⌈{elemento}/{por_pagina}⌉.",
            ),
            f"{elemento} = {(elemento - 1) // por_pagina} × {por_pagina} + {elemento - (elemento - 1) // por_pagina * por_pagina} → p = {pagina}.",
            t(
                idioma,
                f"La página {pagina} cubre del {(pagina - 1) * por_pagina + 1} al {pagina * por_pagina}, que incluye el {elemento}.",
                f"Page {pagina} covers {(pagina - 1) * por_pagina + 1} to {pagina * por_pagina}, which includes {elemento}.",
            ),
        ]
        respuesta = pagina
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"{paginas - 1} × {por_pagina} + {ultima} = {total}, y 0 < {ultima} ≤ {por_pagina}.",
        f"{paginas - 1} × {por_pagina} + {ultima} = {total}, and 0 < {ultima} ≤ {por_pagina}.",
    )
    return Problema(f"{contexto} {pregunta}", pasos, str(respuesta), "paginacion")


# --- 9. Fechas y tiempos ---------------------------------------------------------------------------


def _fecha_aleatoria(rng: random.Random) -> dt.date:
    return dt.date(2023, 1, 1) + dt.timedelta(days=rng.randint(0, 5 * 365))


def _avanzar(fecha: dt.date, dias: int, idioma: str) -> tuple[dt.date, list[str]]:
    lineas, actual, restantes = [], fecha, dias
    while True:
        ultimo = _dias_del_mes(actual)
        hasta_fin = ultimo - actual.day
        if restantes <= hasta_fin:
            final = actual + dt.timedelta(days=restantes)
            lineas.append(
                t(
                    idioma,
                    f"Desde el {actual.day} de {_mes(actual, idioma)} sumo los {restantes} días que quedan: {final.isoformat()}.",
                    f"From {_mes(actual, idioma)} {actual.day} I add the remaining {restantes} days: {final.isoformat()}.",
                )
            )
            return final, lineas
        salto = hasta_fin + 1
        restantes -= salto
        siguiente = _mes_siguiente(actual)
        lineas.append(
            t(
                idioma,
                f"Del {actual.day} de {_mes(actual, idioma)} al 1 de {_mes(siguiente, idioma)}: {salto} días "
                f"({_mes(actual, idioma)} de {actual.year} tiene {ultimo}); quedan {restantes}.",
                f"From {_mes(actual, idioma)} {actual.day} to {_mes(siguiente, idioma)} 1: {salto} days "
                f"({_mes(actual, idioma)} {actual.year} has {ultimo}); {restantes} left.",
            )
        )
        actual = siguiente


def _sumar_dias(rng: random.Random, idioma: str) -> Problema:
    fecha = _fecha_aleatoria(rng)
    dias = rng.randint(15, 400)
    final, lineas = _avanzar(fecha, dias, idioma)
    _exigir(final == fecha + dt.timedelta(days=dias), "fechas: la suma por meses no coincide con timedelta")
    instruccion = t(
        idioma,
        f"Un certificado emitido el {fecha.isoformat()} caduca {dias} días después. ¿En qué fecha caduca? Responde en "
        "formato AAAA-MM-DD.",
        f"A certificate issued on {fecha.isoformat()} expires {dias} days later. On which date does it expire? Answer "
        "in YYYY-MM-DD format.",
    )
    pasos = t(
        idioma,
        "Avanzo mes a mes, descontando en cada salto los días hasta el día 1 del mes siguiente, y vigilo los años "
        "bisiestos (febrero de 2024 y 2028 tiene 29 días).",
        "I advance month by month, subtracting at each jump the days up to the 1st of the next month, and I watch for "
        "leap years (February 2024 and 2028 have 29 days).",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"los saltos suman {dias} días y la fecha final cae {(final - fecha).days} días después de la inicial.",
        f"the jumps add up to {dias} days and the final date is {(final - fecha).days} days after the initial one.",
    )
    return Problema(instruccion, pasos, final.isoformat(), "fechas")


def _dias_entre(rng: random.Random, idioma: str) -> Problema | None:
    inicio = _fecha_aleatoria(rng)
    fin = inicio + dt.timedelta(days=rng.randint(10, 600))
    if (inicio.year, inicio.month) == (fin.year, fin.month):
        return None
    lineas, total = [], 0
    hasta_fin = _dias_del_mes(inicio) - inicio.day
    total += hasta_fin
    lineas.append(
        t(
            idioma,
            f"Del {inicio.day} al {_dias_del_mes(inicio)} de {_mes(inicio, idioma)} de {inicio.year}: {hasta_fin} días.",
            f"From {_mes(inicio, idioma)} {inicio.day} to {_mes(inicio, idioma)} {_dias_del_mes(inicio)}, {inicio.year}: {hasta_fin} days.",
        )
    )
    cursor = _mes_siguiente(inicio)
    while (cursor.year, cursor.month) != (fin.year, fin.month):
        dias = _dias_del_mes(cursor)
        total += dias
        lineas.append(
            t(
                idioma,
                f"{_mes(cursor, idioma).capitalize()} de {cursor.year} completo: {dias} días (acumulado {total}).",
                f"All of {_mes(cursor, idioma)} {cursor.year}: {dias} days (running total {total}).",
            )
        )
        cursor = _mes_siguiente(cursor)
    total += fin.day
    lineas.append(
        t(
            idioma,
            f"Del último día del mes anterior al {fin.day} de {_mes(fin, idioma)}: {fin.day} días. Total {total}.",
            f"From the last day of the previous month to {_mes(fin, idioma)} {fin.day}: {fin.day} days. Total {total}.",
        )
    )
    _exigir(total == (fin - inicio).days, "fechas: la suma por meses no coincide con la diferencia")
    instruccion = t(
        idioma,
        f"¿Cuántos días pasan desde el {inicio.isoformat()} hasta el {fin.isoformat()} (sin contar el día inicial y "
        "contando el final)?",
        f"How many days pass from {inicio.isoformat()} to {fin.isoformat()} (excluding the first day and including the "
        "last)?",
    )
    pasos = t(
        idioma,
        "Sumo tres tramos: lo que queda del primer mes, los meses completos intermedios y los días del último mes.",
        "I add three stretches: what is left of the first month, the full months in between and the days of the last month.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"{inicio.isoformat()} más {total} días da exactamente {fin.isoformat()}.",
        f"{inicio.isoformat()} plus {total} days lands exactly on {fin.isoformat()}.",
    )
    return Problema(instruccion, pasos, str(total), "fechas")


def _segundos_entre(rng: random.Random, idioma: str) -> Problema:
    s1 = rng.randint(0, 50000)
    s2 = rng.randint(s1 + 61, 86399)
    h1, h2 = dt.time(s1 // 3600, s1 % 3600 // 60, s1 % 60), dt.time(s2 // 3600, s2 % 3600 // 60, s2 % 60)
    instruccion = t(
        idioma,
        f"Un trabajo empieza a las {h1.strftime('%H:%M:%S')} y termina a las {h2.strftime('%H:%M:%S')} del mismo día. "
        "¿Cuántos segundos dura?",
        f"A job starts at {h1.strftime('%H:%M:%S')} and ends at {h2.strftime('%H:%M:%S')} on the same day. How many "
        "seconds does it last?",
    )
    lineas = [
        f"{h1.strftime('%H:%M:%S')} → {h1.hour} × 3600 + {h1.minute} × 60 + {h1.second} = {s1} s "
        + t(idioma, "desde medianoche.", "since midnight."),
        f"{h2.strftime('%H:%M:%S')} → {h2.hour} × 3600 + {h2.minute} × 60 + {h2.second} = {s2} s.",
        f"{t(idioma, 'Diferencia', 'Difference')}: {s2} − {s1} = {s2 - s1}.",
    ]
    duracion = s2 - s1
    pasos = t(
        idioma,
        "Convierto las dos horas a segundos desde medianoche y resto; así no hay que acarrear minutos ni horas.",
        "I convert both times to seconds since midnight and subtract; no carrying of minutes or hours needed.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: {duracion} s = {duracion // 3600} h {duracion % 3600 // 60} min {duracion % 60} s."
    return Problema(instruccion, pasos, str(duracion), "fechas")


def _hora_de_timestamp(rng: random.Random, idioma: str) -> Problema:
    ts = rng.randint(1_600_000_000, 1_900_000_000)
    segundos = ts % 86400
    hora = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)
    texto = hora.strftime("%H:%M:%S")
    _exigir(segundos == hora.hour * 3600 + hora.minute * 60 + hora.second, "timestamp: módulo y datetime difieren")
    instruccion = t(
        idioma,
        f"¿Qué hora UTC (HH:MM:SS) corresponde al timestamp Unix {ts}? No hace falta la fecha, solo la hora.",
        f"What UTC time (HH:MM:SS) corresponds to Unix timestamp {ts}? The date is not needed, only the time.",
    )
    lineas = [
        t(
            idioma,
            f"Los segundos dentro del día son el resto módulo 86400: {ts} = {ts // 86400} × 86400 + {segundos}.",
            f"The seconds within the day are the remainder modulo 86400: {ts} = {ts // 86400} × 86400 + {segundos}.",
        ),
        f"{t(idioma, 'Horas', 'Hours')}: {segundos} ÷ 3600 = {hora.hour}, {t(idioma, 'resto', 'remainder')} {segundos % 3600}.",
        f"{t(idioma, 'Minutos', 'Minutes')}: {segundos % 3600} ÷ 60 = {hora.minute}, {t(idioma, 'resto', 'remainder')} {hora.second}.",
        f"{t(idioma, 'Hora', 'Time')}: {texto}.",
    ]
    pasos = t(
        idioma,
        "Un timestamp Unix cuenta segundos desde 1970-01-01 00:00:00 UTC; un día tiene 86400 segundos y UTC no tiene "
        "horario de verano, así que basta el resto.",
        "A Unix timestamp counts seconds since 1970-01-01 00:00:00 UTC; a day has 86400 seconds and UTC has no daylight "
        "saving, so the remainder is enough.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: {hora.hour} × 3600 + {hora.minute} × 60 + {hora.second} = {segundos}."
    return Problema(instruccion, pasos, texto, "fechas")


def fechas(rng: random.Random, idioma: str) -> Problema | None:
    return rng.choice((_sumar_dias, _dias_entre, _segundos_entre, _hora_de_timestamp))(rng, idioma)


# --- 10. Permisos Unix -----------------------------------------------------------------------------


def _rwx(digito: int) -> str:
    return ("r" if digito & 4 else "-") + ("w" if digito & 2 else "-") + ("x" if digito & 1 else "-")


def _modo_a_texto(modo: int) -> str:
    return "".join(_rwx(modo >> desplazamiento & 7) for desplazamiento in (6, 3, 0))


def _clases(idioma: str) -> tuple[str, str, str]:
    return (
        t(idioma, "propietario", "owner"),
        t(idioma, "grupo", "group"),
        t(idioma, "otros", "others"),
    )


def permisos_unix(rng: random.Random, idioma: str) -> Problema | None:
    modo_pregunta = rng.choice(("a_octal", "a_rwx", "umask", "chmod"))
    if modo_pregunta == "a_octal":
        modo = rng.randint(1, 511)
        texto = _modo_a_texto(modo)
        instruccion = t(
            idioma,
            f"`ls -l` muestra los permisos `{texto}`. ¿Qué número octal de tres dígitos equivale?",
            f"`ls -l` shows the permissions `{texto}`. Which three-digit octal number is equivalent?",
        )
        lineas = []
        for i, clase in enumerate(_clases(idioma)):
            triada = texto[i * 3 : i * 3 + 3]
            sumandos = [str(v) for c, v in zip(triada, (4, 2, 1)) if c != "-"]
            valor = modo >> (6 - 3 * i) & 7
            detalle = f" = {' + '.join(sumandos)} = {valor}" if len(sumandos) > 1 else f" = {valor}"
            lineas.append(f"{clase}: `{triada}`{detalle}")
        respuesta = format(modo, "03o")
        pasos = t(idioma, "Cada tríada vale r = 4, w = 2, x = 1; sumo por clase.", "Each triad is r = 4, w = 2, x = 1; I add per class.")
        pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {respuesta} → `{_modo_a_texto(int(respuesta, 8))}`."
        return Problema(instruccion, pasos, respuesta, "permisos_unix")
    if modo_pregunta == "a_rwx":
        modo = rng.randint(1, 511)
        octal = format(modo, "03o")
        instruccion = t(
            idioma,
            f"¿Qué cadena de nueve caracteres (como la de `ls -l`, sin el tipo de archivo) corresponde a `chmod {octal}`?",
            f"Which nine-character string (as in `ls -l`, without the file type) corresponds to `chmod {octal}`?",
        )
        lineas = [
            f"{clase}: {digito} = {_binario(int(digito), 3)} → `{_rwx(int(digito))}`" for clase, digito in zip(_clases(idioma), octal)
        ]
        respuesta = _modo_a_texto(modo)
        pasos = t(
            idioma,
            "Cada dígito octal son tres bits en el orden r, w, x (4, 2, 1).",
            "Each octal digit is three bits in the order r, w, x (4, 2, 1).",
        )
        pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: `{respuesta}` " + t(
            idioma, "vuelve a dar", "converts back to"
        ) + f" {octal}."
        return Problema(instruccion, pasos, respuesta, "permisos_unix")
    if modo_pregunta == "umask":
        umask = rng.choice((0o022, 0o027, 0o077, 0o002, 0o007, 0o077, 0o037))
        directorio = rng.random() < 0.4
        base = 0o777 if directorio else 0o666
        resultado = base & ~umask
        objeto = t(idioma, "un directorio", "a directory") if directorio else t(idioma, "un archivo normal", "a regular file")
        instruccion = t(
            idioma,
            f"Con `umask {format(umask, '03o')}`, ¿qué permisos en octal recibe {objeto} nuevo creado con el modo base "
            f"{format(base, '03o')}?",
            f"With `umask {format(umask, '03o')}`, which octal permissions does a new {objeto} get when created with base "
            f"mode {format(base, '03o')}?",
        )
        lineas = [
            f"{clase}: {base >> s & 7} ({_binario(base >> s & 7, 3)}) AND NOT {umask >> s & 7} ({_binario(umask >> s & 7, 3)}) = "
            f"{_binario(resultado >> s & 7, 3)} = {resultado >> s & 7}"
            for clase, s in zip(_clases(idioma), (6, 3, 0))
        ]
        pasos = t(
            idioma,
            "La umask quita bits: permisos = base AND NOT umask, clase por clase (no es una resta aritmética, aunque "
            "coincide cuando los bits de la umask están presentes en la base).",
            "The umask clears bits: permissions = base AND NOT umask, class by class (it is not an arithmetic "
            "subtraction, although both agree when the umask bits are present in the base).",
        )
        pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
            idioma,
            f"ningún bit de {format(umask, '03o')} queda encendido en {format(resultado, '03o')}.",
            f"no bit of {format(umask, '03o')} remains set in {format(resultado, '03o')}.",
        )
        _exigir(resultado & umask == 0, "umask")
        return Problema(instruccion, pasos, format(resultado, "03o"), "permisos_unix")
    modo = rng.choice((0o644, 0o640, 0o600, 0o755, 0o750, 0o700, 0o664, 0o444))
    operaciones = rng.sample(("g+w", "o-r", "u-x", "g-x", "o+x", "a+r", "u+x", "g+r", "o-w", "g-w", "o+r", "a-x"), rng.randint(1, 2))
    actual, lineas = modo, []
    for operacion in operaciones:
        clases, signo, letras = operacion[0], operacion[1], operacion[2:]
        mascara = 0
        for clase in ("u", "g", "o") if clases == "a" else clases:
            desplazamiento = {"u": 6, "g": 3, "o": 0}[clase]
            for letra in letras:
                mascara |= {"r": 4, "w": 2, "x": 1}[letra] << desplazamiento
        nuevo = actual | mascara if signo == "+" else actual & ~mascara
        cambio = t(idioma, "sin cambio", "no change") if nuevo == actual else f"{format(actual, '03o')} → {format(nuevo, '03o')}"
        lineas.append(f"`{operacion}`: `{_modo_a_texto(actual)}` → `{_modo_a_texto(nuevo)}` ({cambio})")
        actual = nuevo
    if actual == modo:
        return None
    instruccion = t(
        idioma,
        f"Un archivo tiene permisos {format(modo, '03o')}. Se ejecuta `chmod {','.join(operaciones)}`. ¿Qué modo octal queda?",
        f"A file has permissions {format(modo, '03o')}. `chmod {','.join(operaciones)}` is run. Which octal mode results?",
    )
    pasos = t(
        idioma,
        "Aplico cada operación simbólica sobre la tríada de su clase (u = propietario, g = grupo, o = otros, a = las "
        "tres); `+` enciende bits y `-` los apaga.",
        "I apply each symbolic operation to its class triad (u = owner, g = group, o = others, a = all three); `+` sets "
        "bits and `-` clears them.",
    )
    pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: `{_modo_a_texto(actual)}` = {format(actual, '03o')}."
    return Problema(instruccion, pasos, format(actual, "03o"), "permisos_unix")


# --- 11. Direccionamiento IP y CIDR ----------------------------------------------------------------


def _ip_aleatoria(rng: random.Random) -> ipaddress.IPv4Address:
    primero = rng.choice((10, 172, 192, 100, 203, 198, 45, 81, 130, 157))
    return ipaddress.IPv4Address(f"{primero}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}")


def cidr(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("hosts", "red", "difusion", "mascara", "subredes", "direcciones"))
    if modo in ("hosts", "direcciones"):
        prefijo = rng.randint(18, 29)
        total = 1 << (32 - prefijo)
        utiles = total - 2
        if modo == "hosts":
            instruccion = t(
                idioma,
                f"¿Cuántas direcciones de host utilizables tiene una red IPv4 /{prefijo}?",
                f"How many usable host addresses does an IPv4 /{prefijo} network have?",
            )
            lineas = [
                t(idioma, f"Bits de host: 32 − {prefijo} = {32 - prefijo}.", f"Host bits: 32 − {prefijo} = {32 - prefijo}."),
                t(idioma, f"Direcciones en el bloque: 2^{32 - prefijo} = {total}.", f"Addresses in the block: 2^{32 - prefijo} = {total}."),
                t(
                    idioma,
                    f"Quito la dirección de red y la de difusión: {total} − 2 = {utiles}.",
                    f"Remove the network and broadcast addresses: {total} − 2 = {utiles}.",
                ),
            ]
            respuesta = utiles
        else:
            instruccion = t(
                idioma,
                f"¿Cuántas direcciones IPv4 en total (incluidas red y difusión) abarca un bloque /{prefijo}?",
                f"How many IPv4 addresses in total (including network and broadcast) does a /{prefijo} block span?",
            )
            lineas = [
                t(idioma, f"Bits de host: 32 − {prefijo} = {32 - prefijo}.", f"Host bits: 32 − {prefijo} = {32 - prefijo}."),
                t(idioma, f"2^{32 - prefijo} = {total}.", f"2^{32 - prefijo} = {total}."),
            ]
            respuesta = total
        pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
            idioma,
            f"una /24 tiene 2^8 = 256 direcciones; cada bit menos de prefijo dobla el bloque, y /{prefijo} está a "
            f"{24 - prefijo} bits de /24: 256 × 2^{24 - prefijo} = {total}.",
            f"a /24 has 2^8 = 256 addresses; each prefix bit fewer doubles the block, and /{prefijo} is {24 - prefijo} bits "
            f"away from /24: 256 × 2^{24 - prefijo} = {total}.",
        )
        _exigir(ipaddress.ip_network(f"10.0.0.0/{prefijo}").num_addresses == total, "cidr: tamaño del bloque")
        return Problema(instruccion, pasos, str(respuesta), "cidr")
    if modo == "subredes":
        grande = rng.randint(16, 24)
        pequena = rng.randint(grande + 1, min(grande + 8, 30))
        cantidad = 1 << (pequena - grande)
        instruccion = t(
            idioma,
            f"¿Cuántas subredes /{pequena} caben exactamente en un bloque /{grande}?",
            f"How many /{pequena} subnets fit exactly in a /{grande} block?",
        )
        lineas = [
            t(
                idioma,
                f"Al pasar de /{grande} a /{pequena} se toman {pequena - grande} "
                + ("bit" if pequena - grande == 1 else "bits")
                + " de host para numerar subredes.",
                f"Going from /{grande} to /{pequena} borrows {pequena - grande} host "
                + ("bit" if pequena - grande == 1 else "bits")
                + " to number subnets.",
            ),
            f"2^{pequena - grande} = {cantidad}.",
        ]
        pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
            idioma,
            f"{cantidad} × 2^{32 - pequena} = {cantidad * (1 << (32 - pequena))} = 2^{32 - grande} direcciones, el tamaño del /{grande}.",
            f"{cantidad} × 2^{32 - pequena} = {cantidad * (1 << (32 - pequena))} = 2^{32 - grande} addresses, the size of the /{grande}.",
        )
        return Problema(instruccion, pasos, str(cantidad), "cidr")
    if modo == "mascara":
        prefijo = rng.randint(9, 30)
        mascara = ipaddress.ip_network(f"0.0.0.0/{prefijo}").netmask
        bits = "1" * prefijo + "0" * (32 - prefijo)
        octetos = [bits[i : i + 8] for i in range(0, 32, 8)]
        instruccion = t(
            idioma,
            f"Escribe la máscara de subred de un prefijo /{prefijo} en notación decimal con puntos.",
            f"Write the subnet mask of a /{prefijo} prefix in dotted-decimal notation.",
        )
        lineas = [f"{t(idioma, 'octeto', 'octet')} {i + 1}: {octeto} = {int(octeto, 2)}" for i, octeto in enumerate(octetos)]
        pasos = t(
            idioma,
            f"La máscara tiene {prefijo} unos seguidos de {32 - prefijo} ceros; la parto en cuatro octetos y convierto cada uno.",
            f"The mask has {prefijo} ones followed by {32 - prefijo} zeros; I split it into four octets and convert each one.",
        )
        pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
            idioma, f"los octetos suman {prefijo} bits a 1.", f"the octets add up to {prefijo} bits set to 1."
        )
        return Problema(instruccion, pasos, str(mascara), "cidr")
    prefijo = rng.randint(17, 28)
    if prefijo % 8 == 0:
        return None
    ip = _ip_aleatoria(rng)
    red = ipaddress.ip_network(f"{ip}/{prefijo}", strict=False)
    indice = prefijo // 8
    bits_octeto = prefijo % 8
    octetos = [int(x) for x in str(ip).split(".")]
    mascara_octeto = (0xFF << (8 - bits_octeto)) & 0xFF
    octeto_red = octetos[indice] & mascara_octeto
    octeto_difusion = octeto_red | (0xFF ^ mascara_octeto)
    if modo == "red":
        respuesta = str(red.network_address)
        resto = "0"
        objetivo = t(idioma, "la dirección de red", "the network address")
        octeto_resultado = octeto_red
    else:
        respuesta = str(red.broadcast_address)
        resto = "255"
        objetivo = t(idioma, "la dirección de difusión (broadcast)", "the broadcast address")
        octeto_resultado = octeto_difusion
    partes = [str(o) for o in octetos[:indice]] + [str(octeto_resultado)] + [resto] * (3 - indice)
    _exigir(".".join(partes) == respuesta, f"cidr: cálculo por octetos {'.'.join(partes)} ≠ ipaddress {respuesta}")
    instruccion = t(
        idioma,
        f"¿Cuál es {objetivo} de la interfaz {ip}/{prefijo}?",
        f"What is {objetivo} of the interface {ip}/{prefijo}?",
    )
    lineas = [
        t(
            idioma,
            f"/{prefijo} = {indice} octetos completos de red + {bits_octeto} bits del octeto {indice + 1}. Los octetos "
            f"anteriores se copian ({'.'.join(str(o) for o in octetos[:indice])}) y los posteriores son de host.",
            f"/{prefijo} = {indice} full network octets + {bits_octeto} bits of octet {indice + 1}. Earlier octets are copied "
            f"({'.'.join(str(o) for o in octetos[:indice])}) and later ones are host bits.",
        ),
        t(
            idioma,
            f"Máscara del octeto {indice + 1}: {bits_octeto} unos y {8 - bits_octeto} ceros = {_binario(mascara_octeto, 8)} = {mascara_octeto}.",
            f"Mask of octet {indice + 1}: {bits_octeto} ones and {8 - bits_octeto} zeros = {_binario(mascara_octeto, 8)} = {mascara_octeto}.",
        ),
        f"{octetos[indice]} = {_binario(octetos[indice], 8)}; AND {_binario(mascara_octeto, 8)} = {_binario(octeto_red, 8)} = {octeto_red}"
        + t(idioma, " (bits de red del octeto).", " (network bits of the octet)."),
    ]
    if modo == "red":
        lineas.append(
            t(
                idioma,
                f"Los bits de host a 0: octeto {indice + 1} = {octeto_red} y el resto 0 → {respuesta}.",
                f"Host bits set to 0: octet {indice + 1} = {octeto_red} and the rest 0 → {respuesta}.",
            )
        )
    else:
        lineas.append(
            t(
                idioma,
                f"Los bits de host a 1: {_binario(octeto_red, 8)} OR {_binario(0xFF ^ mascara_octeto, 8)} = "
                f"{_binario(octeto_difusion, 8)} = {octeto_difusion}, y el resto 255 → {respuesta}.",
                f"Host bits set to 1: {_binario(octeto_red, 8)} OR {_binario(0xFF ^ mascara_octeto, 8)} = "
                f"{_binario(octeto_difusion, 8)} = {octeto_difusion}, and the rest 255 → {respuesta}.",
            )
        )
    tamano_bloque = 1 << (8 - bits_octeto)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"en el octeto {indice + 1} las subredes van de {tamano_bloque} en {tamano_bloque}; {octeto_red} es múltiplo de "
        f"{tamano_bloque} y {octetos[indice]} está entre {octeto_red} y {octeto_difusion}.",
        f"in octet {indice + 1} subnets go in steps of {tamano_bloque}; {octeto_red} is a multiple of {tamano_bloque} and "
        f"{octetos[indice]} lies between {octeto_red} and {octeto_difusion}.",
    )
    return Problema(instruccion, pasos, respuesta, "cidr")


# --- 12. Capacidad: almacenamiento y transferencias ------------------------------------------------


def _transferencia(rng: random.Random, idioma: str) -> Problema:
    ancho = rng.choice((8, 16, 40, 80, 200, 400, 800, 1000))
    segundos = rng.randint(5, 600)
    megabytes = segundos * ancho // 8
    en_minutos = segundos % 60 == 0 and segundos >= 120
    pregunta = t(idioma, "¿Cuántos minutos tarda?", "How many minutes does it take?") if en_minutos else t(
        idioma, "¿Cuántos segundos tarda?", "How many seconds does it take?"
    )
    instruccion = t(
        idioma,
        f"Un archivo de {megabytes} MB (1 MB = 10^6 bytes) se descarga a {ancho} Mbit/s sostenidos. {pregunta}",
        f"A {megabytes} MB file (1 MB = 10^6 bytes) downloads at a sustained {ancho} Mbit/s. {pregunta}",
    )
    lineas = [
        t(
            idioma,
            f"Las unidades no casan: el tamaño va en bytes y el ancho de banda en bits. {megabytes} MB × 8 = {megabytes * 8} Mbit.",
            f"The units differ: size is in bytes, bandwidth in bits. {megabytes} MB × 8 = {megabytes * 8} Mbit.",
        ),
        f"{megabytes * 8} Mbit ÷ {ancho} Mbit/s = {segundos} s.",
    ]
    if en_minutos:
        lineas.append(f"{segundos} s ÷ 60 = {segundos // 60} min.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {ancho} Mbit/s × {segundos} s = {ancho * segundos} Mbit = {megabytes} MB."
    return Problema(instruccion, pasos, str(segundos // 60 if en_minutos else segundos), "capacidad")


def _registros(rng: random.Random, idioma: str) -> Problema | None:
    cantidad = rng.choice((1000, 2000, 5000, 10000, 20000, 25000, 50000, 100000, 125000, 200000, 250000, 400000, 500000, 1000000))
    tamano = rng.choice((40, 64, 80, 100, 125, 128, 160, 200, 250, 256, 320, 400, 500, 512, 640, 800, 1000, 1024, 2048))
    megabytes = exacto(Fraction(cantidad * tamano, 10**6))
    if megabytes is None or len(megabytes.split(".")[-1]) > 2 and "." in megabytes:
        return None
    instruccion = t(
        idioma,
        f"Una tabla guarda {cantidad} registros de {tamano} bytes cada uno (sin índices ni cabeceras). ¿Cuántos MB ocupa, "
        "con 1 MB = 10^6 bytes?",
        f"A table stores {cantidad} records of {tamano} bytes each (no indexes or headers). How many MB does it take, "
        "with 1 MB = 10^6 bytes?",
    )
    lineas = [
        f"{cantidad} × {tamano} = {cantidad * tamano} bytes.",
        f"{cantidad * tamano} ÷ 10^6 = {megabytes} MB.",
    ]
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {megabytes} × 10^6 ÷ {tamano} = {cantidad} " + t(
        idioma, "registros.", "records."
    )
    return Problema(instruccion, pasos, megabytes, "capacidad")


def _gb_gib(rng: random.Random, idioma: str) -> Problema | None:
    gigabytes = rng.choice((120, 250, 480, 500, 1000, 2000, 4000, 8000, 16000))
    gibibytes = redondeo_seguro(Fraction(gigabytes * 10**9, 1 << 30), 1)
    if gibibytes is None:
        return None
    instruccion = t(
        idioma,
        f"Un disco se vende como de {gigabytes} GB (10^9 bytes). El sistema operativo muestra la capacidad en GiB "
        "(2^30 bytes). ¿Cuántos GiB muestra? Redondea a un decimal.",
        f"A drive is sold as {gigabytes} GB (10^9 bytes). The operating system shows capacity in GiB (2^30 bytes). "
        "How many GiB does it show? Round to one decimal.",
    )
    lineas = [
        t(idioma, f"Bytes totales: {gigabytes} × 10^9 = {gigabytes * 10**9}.", f"Total bytes: {gigabytes} × 10^9 = {gigabytes * 10**9}."),
        "1 GiB = 2^30 = 1073741824 bytes.",
        f"{gigabytes * 10**9} ÷ 1073741824 ≈ {gibibytes}.",
    ]
    pasos = t(
        idioma,
        "GB y GiB no son lo mismo: 10^9 frente a 2^30 bytes, una diferencia del 7,4 %. Por eso el disco «parece» más "
        "pequeño.",
        "GB and GiB differ: 10^9 versus 2^30 bytes, a 7.4 % gap. That is why the drive \"looks\" smaller.",
    )
    pasos += "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {gigabytes} × 0.9313 ≈ {_num(Fraction(gigabytes) * Fraction(9313, 10000))}."
    return Problema(instruccion, pasos, gibibytes, "capacidad")


def _raid(rng: random.Random, idioma: str) -> Problema | None:
    nivel = rng.choice((0, 1, 5, 6, 10))
    discos = rng.randint({0: 2, 1: 2, 5: 3, 6: 4, 10: 4}[nivel], 8)
    if nivel == 10 and discos % 2:
        return None
    if nivel == 1:
        discos = 2
    tamano = rng.choice((1, 2, 4, 8, 12, 16))
    util = {0: discos, 1: 1, 5: discos - 1, 6: discos - 2, 10: discos // 2}[nivel] * tamano
    formula = {
        0: t(idioma, "RAID 0 reparte sin redundancia: n × tamaño", "RAID 0 stripes with no redundancy: n × size"),
        1: t(idioma, "RAID 1 es un espejo: la capacidad de un solo disco", "RAID 1 mirrors: the capacity of a single disk"),
        5: t(idioma, "RAID 5 dedica un disco a paridad: (n − 1) × tamaño", "RAID 5 spends one disk on parity: (n − 1) × size"),
        6: t(idioma, "RAID 6 dedica dos discos a paridad doble: (n − 2) × tamaño", "RAID 6 spends two disks on double parity: (n − 2) × size"),
        10: t(idioma, "RAID 10 es un espejo de franjas: la mitad de los discos", "RAID 10 stripes mirrors: half of the disks"),
    }[nivel]
    cuenta = {0: f"{discos} × {tamano}", 1: f"1 × {tamano}", 5: f"({discos} − 1) × {tamano}", 6: f"({discos} − 2) × {tamano}", 10: f"{discos}/2 × {tamano}"}[nivel]
    instruccion = t(
        idioma,
        f"Un servidor tiene {discos} discos de {tamano} TB en RAID {nivel}. ¿Cuántos TB de capacidad útil ofrece?",
        f"A server has {discos} disks of {tamano} TB in RAID {nivel}. How many TB of usable capacity does it offer?",
    )
    lineas = [f"{formula}.", f"{cuenta} = {util} TB."]
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"la capacidad bruta es {discos} × {tamano} = {discos * tamano} TB y la útil nunca la supera; la diferencia, "
        f"{discos * tamano - util} TB, es la redundancia.",
        f"raw capacity is {discos} × {tamano} = {discos * tamano} TB and usable capacity never exceeds it; the "
        f"difference, {discos * tamano - util} TB, is the redundancy.",
    )
    return Problema(instruccion, pasos, str(util), "capacidad")


def _copia(rng: random.Random, idioma: str) -> Problema | None:
    datos = rng.randint(10, 2000)
    velocidad = rng.choice((50, 80, 100, 120, 125, 150, 200, 250, 400, 500, 1000))
    minutos = redondeo_seguro(Fraction(datos * 1000, velocidad * 60), 1)
    if minutos is None:
        return None
    instruccion = t(
        idioma,
        f"Una copia de seguridad de {datos} GB se escribe a {velocidad} MB/s sostenidos (1 GB = 1000 MB). ¿Cuántos minutos "
        "tarda? Redondea a un decimal.",
        f"A {datos} GB backup is written at a sustained {velocidad} MB/s (1 GB = 1000 MB). How many minutes does it take? "
        "Round to one decimal.",
    )
    segundos = Fraction(datos * 1000, velocidad)
    lineas = [
        f"{datos} GB = {datos * 1000} MB.",
        f"{datos * 1000} MB ÷ {velocidad} MB/s = {_num(segundos) or redondear(segundos, 2)} s.",
        f"÷ 60 ≈ {minutos} min.",
    ]
    pasos = _enumerar(lineas) + (
        f"\n\n{_comprobacion(idioma)}: {minutos} min × 60 × {velocidad} MB/s ≈ "
        f"{redondear(Fraction(minutos) * 60 * velocidad, 0)} MB ≈ {datos * 1000} MB."
    )
    return Problema(instruccion, pasos, minutos, "capacidad")


def _logs(rng: random.Random, idioma: str) -> Problema | None:
    lineas_s = rng.choice((50, 100, 200, 500, 1000, 2000))
    bytes_linea = rng.choice((80, 120, 150, 200, 250, 300, 400, 512))
    por_dia = Fraction(lineas_s * bytes_linea * 86400, 10**9)
    gigas = redondeo_seguro(por_dia, 2)
    if gigas is None:
        return None
    instruccion = t(
        idioma,
        f"Un servicio escribe {lineas_s} líneas de log por segundo de {bytes_linea} bytes de media. ¿Cuántos GB (10^9 bytes) "
        "genera al día? Redondea a dos decimales.",
        f"A service writes {lineas_s} log lines per second averaging {bytes_linea} bytes. How many GB (10^9 bytes) does it "
        "generate per day? Round to two decimals.",
    )
    lineas = [
        f"{lineas_s} × {bytes_linea} = {lineas_s * bytes_linea} bytes/s.",
        t(idioma, f"Un día tiene 86400 s: {lineas_s * bytes_linea} × 86400 = {lineas_s * bytes_linea * 86400} bytes.", f"A day has 86400 s: {lineas_s * bytes_linea} × 86400 = {lineas_s * bytes_linea * 86400} bytes."),
        f"÷ 10^9 ≈ {gigas} GB.",
    ]
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"{lineas_s * bytes_linea} bytes/s son {redondear(Fraction(lineas_s * bytes_linea * 3600, 10**6), 1)} MB por hora; "
        f"× 24 ≈ {redondear(Fraction(lineas_s * bytes_linea * 86400, 10**6), 0)} MB.",
        f"{lineas_s * bytes_linea} bytes/s is {redondear(Fraction(lineas_s * bytes_linea * 3600, 10**6), 1)} MB per hour; "
        f"× 24 ≈ {redondear(Fraction(lineas_s * bytes_linea * 86400, 10**6), 0)} MB.",
    )
    return Problema(instruccion, pasos, gigas, "capacidad")


def capacidad(rng: random.Random, idioma: str) -> Problema | None:
    return rng.choice((_transferencia, _registros, _gb_gib, _raid, _copia, _logs))(rng, idioma)


# --- 13. Rendimiento: ley de Little, trabajadores, lotes --------------------------------------------


def rendimiento(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("little", "trabajadores", "caudal", "lote"))
    if modo == "little":
        llegadas = rng.choice((50, 100, 200, 400, 500, 1000, 2000))
        espera_ms = rng.choice((20, 50, 100, 200, 250, 500))
        en_vuelo = Fraction(llegadas * espera_ms, 1000)
        if en_vuelo.denominator != 1:
            return None
        instruccion = t(
            idioma,
            f"Un servicio recibe {llegadas} peticiones por segundo y cada petición pasa {espera_ms} ms dentro del sistema "
            "(cola más servicio). En régimen estable, ¿cuántas peticiones hay en vuelo de media?",
            f"A service receives {llegadas} requests per second and each request spends {espera_ms} ms inside the system "
            "(queue plus service). In steady state, how many requests are in flight on average?",
        )
        lineas = [
            t(
                idioma,
                "Ley de Little: L = λ × W, con λ la tasa de llegada y W el tiempo medio en el sistema, en las mismas unidades.",
                "Little's law: L = λ × W, with λ the arrival rate and W the mean time in the system, in matching units.",
            ),
            f"W = {espera_ms} ms = {_num(Fraction(espera_ms, 1000))} s.",
            f"L = {llegadas} × {_num(Fraction(espera_ms, 1000))} = {en_vuelo}.",
        ]
        respuesta = str(en_vuelo)
        comprobacion = t(
            idioma,
            f"si hay {en_vuelo} peticiones y cada una tarda {espera_ms} ms, el sistema completa {en_vuelo} / {_num(Fraction(espera_ms, 1000))} = {llegadas} por segundo, igual que entran.",
            f"if {en_vuelo} requests are present and each takes {espera_ms} ms, the system completes {en_vuelo} / {_num(Fraction(espera_ms, 1000))} = {llegadas} per second, matching arrivals.",
        )
    elif modo == "trabajadores":
        objetivo = rng.randrange(50, 2001, 50)
        servicio_ms = rng.choice((20, 30, 40, 50, 75, 80, 100, 120, 150, 200, 250, 300))
        por_trabajador = Fraction(1000, servicio_ms)
        necesarios = math.ceil(Fraction(objetivo * servicio_ms, 1000))
        instruccion = t(
            idioma,
            f"Cada trabajador atiende una petición a la vez y tarda {servicio_ms} ms por petición. ¿Cuántos trabajadores "
            f"hacen falta como mínimo para sostener {objetivo} peticiones por segundo?",
            f"Each worker handles one request at a time and takes {servicio_ms} ms per request. How many workers are "
            f"needed at minimum to sustain {objetivo} requests per second?",
        )
        lineas = [
            f"{t(idioma, 'Un trabajador', 'One worker')}: 1000 / {servicio_ms} = {_num(por_trabajador) or redondear(por_trabajador, 2)} "
            + t(idioma, "peticiones/s.", "requests/s."),
            t(
                idioma,
                f"Necesarios: {objetivo} / ({_num(por_trabajador) or redondear(por_trabajador, 2)}) = {objetivo} × {servicio_ms} / 1000 = "
                f"{_num(Fraction(objetivo * servicio_ms, 1000))}.",
                f"Needed: {objetivo} / ({_num(por_trabajador) or redondear(por_trabajador, 2)}) = {objetivo} × {servicio_ms} / 1000 = "
                f"{_num(Fraction(objetivo * servicio_ms, 1000))}.",
            ),
            t(
                idioma,
                f"Los trabajadores son enteros y hay que cubrir la carga: redondeo hacia arriba, {necesarios}.",
                f"Workers come in whole units and the load must be covered: round up, {necesarios}.",
            ),
        ]
        respuesta = str(necesarios)
        comprobacion = t(
            idioma,
            f"{necesarios} trabajadores dan {necesarios} × 1000 / {servicio_ms} = {redondear(Fraction(necesarios * 1000, servicio_ms), 1)} "
            f"peticiones/s ≥ {objetivo}; con {necesarios - 1} serían {redondear(Fraction((necesarios - 1) * 1000, servicio_ms), 1)}, insuficientes.",
            f"{necesarios} workers give {necesarios} × 1000 / {servicio_ms} = {redondear(Fraction(necesarios * 1000, servicio_ms), 1)} "
            f"requests/s ≥ {objetivo}; with {necesarios - 1} it would be {redondear(Fraction((necesarios - 1) * 1000, servicio_ms), 1)}, not enough.",
        )
    elif modo == "caudal":
        trabajadores = rng.randint(2, 64)
        servicio_ms = rng.choice((10, 20, 25, 40, 50, 100, 125, 200, 250, 500))
        caudal = trabajadores * 1000 // servicio_ms
        instruccion = t(
            idioma,
            f"Un pool tiene {trabajadores} trabajadores; cada uno atiende una petición a la vez en {servicio_ms} ms. ¿Cuál es "
            "el máximo de peticiones por segundo que puede completar el pool?",
            f"A pool has {trabajadores} workers; each handles one request at a time in {servicio_ms} ms. What is the "
            "maximum number of requests per second the pool can complete?",
        )
        lineas = [
            f"{t(idioma, 'Un trabajador', 'One worker')}: 1000 / {servicio_ms} = {1000 // servicio_ms} " + t(idioma, "peticiones/s.", "requests/s."),
            f"{trabajadores} × {1000 // servicio_ms} = {caudal}.",
        ]
        respuesta = str(caudal)
        comprobacion = t(
            idioma,
            f"por Little, con {trabajadores} peticiones en servicio y W = {servicio_ms} ms, λ = L / W = {trabajadores} / {_num(Fraction(servicio_ms, 1000))} = {caudal}.",
            f"by Little's law, with {trabajadores} requests in service and W = {servicio_ms} ms, λ = L / W = {trabajadores} / {_num(Fraction(servicio_ms, 1000))} = {caudal}.",
        )
    else:
        elementos = rng.choice((1000, 2500, 5000, 10000, 20000, 50000, 100000, 250000, 1000000))
        ritmo = rng.choice((5, 10, 20, 25, 50, 100, 200))
        trabajadores = rng.choice((1, 2, 4, 8, 16))
        segundos = Fraction(elementos, ritmo * trabajadores)
        minutos = math.ceil(segundos / 60)
        if segundos <= 60:
            return None
        instruccion = t(
            idioma,
            f"Hay que procesar {elementos} elementos. Cada trabajador procesa {ritmo} por segundo y hay {trabajadores} en "
            "paralelo sin cuello de botella compartido. ¿Cuántos minutos completos hay que reservar como mínimo?",
            f"{elementos} items must be processed. Each worker handles {ritmo} per second and there are {trabajadores} "
            "in parallel with no shared bottleneck. How many whole minutes must be reserved at minimum?",
        )
        lineas = [
            f"{t(idioma, 'Ritmo total', 'Total rate')}: {ritmo} × {trabajadores} = {ritmo * trabajadores} " + t(idioma, "elementos/s.", "items/s."),
            f"{elementos} / {ritmo * trabajadores} = {_num(segundos) or redondear(segundos, 1)} s.",
            f"÷ 60 = {_num(segundos / 60) or redondear(segundos / 60, 2)} min → "
            + t(idioma, f"redondeo hacia arriba: {minutos}.", f"round up: {minutos}."),
        ]
        respuesta = str(minutos)
        comprobacion = t(
            idioma,
            f"en {minutos} min se procesan {minutos * 60 * ritmo * trabajadores} ≥ {elementos}; en {minutos - 1} min solo {(minutos - 1) * 60 * ritmo * trabajadores}.",
            f"in {minutos} min {minutos * 60 * ritmo * trabajadores} items get done, ≥ {elementos}; in {minutos - 1} min only {(minutos - 1) * 60 * ritmo * trabajadores}.",
        )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "rendimiento")


# --- 14. Ley de Amdahl -----------------------------------------------------------------------------


def amdahl(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("maximo", "nucleos", "tiempo"))
    p = Fraction(rng.choice(("0.5", "0.6", "0.75", "0.8", "0.9", "0.95", "0.98")))
    serie = 1 - p
    porcentaje = int(p * 100)
    if modo == "maximo":
        maximo = 1 / serie
        texto_max = exacto(maximo) or redondear(maximo, 2)
        instruccion = t(
            idioma,
            f"El {porcentaje} % del tiempo de un programa es paralelizable y el resto es estrictamente secuencial. Según la "
            "ley de Amdahl, ¿cuál es la aceleración (speedup) máxima alcanzable con infinitos núcleos?",
            f"{porcentaje} % of a program's run time is parallelisable and the rest is strictly sequential. According to "
            "Amdahl's law, what is the maximum speedup achievable with infinitely many cores?",
        )
        lineas = [
            t(
                idioma,
                "Amdahl: S(n) = 1 / ((1 − p) + p/n). Con n → ∞ el término p/n desaparece y queda S = 1 / (1 − p).",
                "Amdahl: S(n) = 1 / ((1 − p) + p/n). As n → ∞ the p/n term vanishes and S = 1 / (1 − p).",
            ),
            f"1 − p = 1 − {_num(p)} = {_num(serie)}.",
            f"S = 1 / {_num(serie)} = {texto_max}.",
        ]
        comprobacion = t(
            idioma,
            f"la parte secuencial, {_num(serie)} del tiempo, es el nuevo tiempo total; el original era 1, y 1 / {_num(serie)} = {texto_max}.",
            f"the sequential part, {_num(serie)} of the time, becomes the whole run time; the original was 1, and 1 / {_num(serie)} = {texto_max}.",
        )
        respuesta = texto_max
    elif modo == "nucleos":
        n = rng.choice((2, 4, 8, 16, 32, 64))
        aceleracion = 1 / (serie + p / n)
        respuesta_txt = redondeo_seguro(aceleracion, 2)
        if respuesta_txt is None:
            return None
        instruccion = t(
            idioma,
            f"Un programa tiene un {porcentaje} % de trabajo paralelizable. ¿Qué aceleración da la ley de Amdahl con {n} "
            "núcleos? Redondea a dos decimales.",
            f"A program has {porcentaje} % parallelisable work. What speedup does Amdahl's law predict with {n} cores? "
            "Round to two decimals.",
        )
        lineas = [
            f"S({n}) = 1 / ((1 − p) + p/{n}) = 1 / ({_num(serie)} + {_num(p)}/{n}).",
            f"{_num(p)}/{n} = {_num(p / n) or redondear(p / n, 5)}; " + t(idioma, "suma", "sum") + f": {_num(serie + p / n) or redondear(serie + p / n, 5)}.",
            f"S = 1 / {_num(serie + p / n) or redondear(serie + p / n, 5)} ≈ {respuesta_txt}.",
        ]
        comprobacion = t(
            idioma,
            f"el resultado queda entre 1 y el máximo teórico 1/(1 − p) = {_num(1 / serie) or redondear(1 / serie, 2)}, y por debajo de {n} (nunca se gana más que el número de núcleos).",
            f"the result lies between 1 and the theoretical maximum 1/(1 − p) = {_num(1 / serie) or redondear(1 / serie, 2)}, and below {n} (you never gain more than the core count).",
        )
        respuesta = respuesta_txt
    else:
        n = rng.choice((2, 4, 8, 16, 32))
        total = rng.choice((60, 120, 300, 600, 900, 1800))
        nuevo = total * (serie + p / n)
        respuesta_txt = redondeo_seguro(nuevo, 1)
        if respuesta_txt is None:
            return None
        instruccion = t(
            idioma,
            f"Un trabajo tarda {total} s en un núcleo. El {porcentaje} % de ese tiempo se puede repartir perfectamente entre "
            f"{n} núcleos y el resto no. ¿Cuánto tarda con {n} núcleos? Responde en segundos, redondeando a un decimal.",
            f"A job takes {total} s on one core. {porcentaje} % of that time can be split perfectly across {n} cores and "
            f"the rest cannot. How long does it take with {n} cores? Answer in seconds, rounded to one decimal.",
        )
        secuencial = total * serie
        paralelo = total * p
        lineas = [
            t(idioma, f"Parte secuencial: {total} × {_num(serie)} = {_num(secuencial)} s; no cambia.", f"Sequential part: {total} × {_num(serie)} = {_num(secuencial)} s; unchanged."),
            t(idioma, f"Parte paralela: {total} × {_num(p)} = {_num(paralelo)} s, repartida entre {n}: {_num(paralelo / n) or redondear(paralelo / n, 3)} s.", f"Parallel part: {total} × {_num(p)} = {_num(paralelo)} s, split across {n}: {_num(paralelo / n) or redondear(paralelo / n, 3)} s."),
            f"{_num(secuencial)} + {_num(paralelo / n) or redondear(paralelo / n, 3)} ≈ {respuesta_txt} s.",
        ]
        comprobacion = t(
            idioma,
            f"la aceleración es {total} / {respuesta_txt} ≈ {redondear(Fraction(total) / Fraction(respuesta_txt), 2)}, menor que {n} y que el límite 1/(1 − p) = {_num(1 / serie) or redondear(1 / serie, 2)}.",
            f"the speedup is {total} / {respuesta_txt} ≈ {redondear(Fraction(total) / Fraction(respuesta_txt), 2)}, below {n} and below the limit 1/(1 − p) = {_num(1 / serie) or redondear(1 / serie, 2)}.",
        )
        respuesta = respuesta_txt
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "amdahl")


# --- 15. Combinatoria aplicada a pruebas y configuraciones -----------------------------------------

PARAMETROS = {
    "es": ("navegador", "sistema operativo", "idioma", "resolución", "tema", "tipo de cuenta", "región", "versión de API"),
    "en": ("browser", "operating system", "language", "resolution", "theme", "account type", "region", "API version"),
}


def combinatoria(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("cartesiano", "parejas", "ordenes", "combinaciones", "bits"))
    if modo == "cartesiano":
        cuantos = rng.randint(3, 4)
        nombres = rng.sample(PARAMETROS[idioma], cuantos)
        valores = [rng.randint(2, 6) for _ in range(cuantos)]
        total = math.prod(valores)
        descripcion = ", ".join(f"{n} ({v})" for n, v in zip(nombres, valores))
        instruccion = t(
            idioma,
            f"Una matriz de pruebas combina estos parámetros (entre paréntesis, cuántos valores tiene cada uno): "
            f"{descripcion}. ¿Cuántas combinaciones hay que probar para cubrir el producto cartesiano completo?",
            f"A test matrix combines these parameters (in brackets, how many values each has): {descripcion}. How many "
            "combinations must be run to cover the full cartesian product?",
        )
        lineas = [
            t(
                idioma,
                "Cada elección es independiente, así que se multiplican las cantidades (regla del producto).",
                "Each choice is independent, so the counts multiply (product rule).",
            ),
            " × ".join(map(str, valores)) + f" = {total}.",
        ]
        comprobacion = t(
            idioma,
            f"fijando el primer parámetro ({nombres[0]}) hay {math.prod(valores[1:])} combinaciones de los demás, y eso ocurre {valores[0]} veces: {valores[0]} × {math.prod(valores[1:])} = {total}.",
            f"fixing the first parameter ({nombres[0]}) leaves {math.prod(valores[1:])} combinations of the rest, and that happens {valores[0]} times: {valores[0]} × {math.prod(valores[1:])} = {total}.",
        )
        respuesta = total
    elif modo == "parejas":
        n = rng.randint(5, 40)
        total = math.comb(n, 2)
        instruccion = t(
            idioma,
            f"Hay {n} microservicios y se quiere una prueba de integración por cada par distinto de servicios. ¿Cuántas "
            "pruebas son?",
            f"There are {n} microservices and one integration test is wanted for every distinct pair of services. How "
            "many tests is that?",
        )
        lineas = [
            t(
                idioma,
                f"Pares no ordenados de {n} elementos: C({n}, 2) = {n} × {n - 1} / 2 (cada par se cuenta dos veces si se ordena).",
                f"Unordered pairs of {n} items: C({n}, 2) = {n} × {n - 1} / 2 (each pair is counted twice when ordered).",
            ),
            f"{n} × {n - 1} = {n * (n - 1)}; ÷ 2 = {total}.",
        ]
        comprobacion = t(
            idioma,
            f"cada servicio se empareja con los otros {n - 1}: {n} × {n - 1} = {n * (n - 1)} extremos, que son {total} aristas.",
            f"each service pairs with the other {n - 1}: {n} × {n - 1} = {n * (n - 1)} endpoints, which is {total} edges.",
        )
        respuesta = total
    elif modo == "ordenes":
        n = rng.randint(3, 9)
        total = math.factorial(n)
        instruccion = t(
            idioma,
            f"Hay {n} migraciones de base de datos independientes entre sí. ¿En cuántos órdenes distintos se pueden ejecutar?",
            f"There are {n} mutually independent database migrations. In how many distinct orders can they run?",
        )
        lineas = [
            t(
                idioma,
                f"Permutaciones de {n} elementos: {n} opciones para la primera, {n - 1} para la segunda… = {n}!.",
                f"Permutations of {n} items: {n} choices for the first, {n - 1} for the second… = {n}!.",
            ),
            " × ".join(str(k) for k in range(n, 0, -1)) + f" = {total}.",
        ]
        comprobacion = t(
            idioma,
            f"{n}! = {n} × {n - 1}! = {n} × {math.factorial(n - 1)} = {total}.",
            f"{n}! = {n} × {n - 1}! = {n} × {math.factorial(n - 1)} = {total}.",
        )
        respuesta = total
    elif modo == "combinaciones":
        n = rng.randint(6, 14)
        k = rng.randint(2, n - 2)
        total = math.comb(n, k)
        instruccion = t(
            idioma,
            f"Un clúster tiene {n} nodos y cada dato se replica en {k} de ellos. ¿Cuántos conjuntos distintos de {k} nodos "
            "pueden albergar una réplica?",
            f"A cluster has {n} nodes and each piece of data is replicated on {k} of them. How many distinct sets of {k} "
            "nodes can host a replica?",
        )
        numerador = " × ".join(str(n - i) for i in range(k))
        denominador = " × ".join(str(i) for i in range(k, 0, -1))
        lineas = [
            t(idioma, f"Subconjuntos de tamaño {k} sin orden: C({n}, {k}) = {n}! / ({k}! × {n - k}!).", f"Unordered subsets of size {k}: C({n}, {k}) = {n}! / ({k}! × {n - k}!)."),
            f"= ({numerador}) / ({denominador}) = {math.prod(n - i for i in range(k))} / {math.factorial(k)} = {total}.",
        ]
        comprobacion = t(
            idioma,
            f"por simetría C({n}, {k}) = C({n}, {n - k}) = {math.comb(n, n - k)}.",
            f"by symmetry C({n}, {k}) = C({n}, {n - k}) = {math.comb(n, n - k)}.",
        )
        respuesta = total
    else:
        n = rng.randint(3, 24)
        variante = rng.choice(("valores", "maximo", "signo"))
        if variante == "valores":
            respuesta = 1 << n
            pregunta = t(idioma, f"¿Cuántos valores distintos puede representar un entero sin signo de {n} bits?", f"How many distinct values can an unsigned {n}-bit integer represent?")
            lineas = [t(idioma, f"Cada bit dobla las posibilidades: 2^{n} = {respuesta}.", f"Each bit doubles the possibilities: 2^{n} = {respuesta}.")]
            comprobacion = t(idioma, f"van de 0 a {respuesta - 1}, que son {respuesta} valores.", f"they range from 0 to {respuesta - 1}, which is {respuesta} values.")
        elif variante == "maximo":
            respuesta = (1 << n) - 1
            pregunta = t(idioma, f"¿Cuál es el mayor valor de un entero sin signo de {n} bits?", f"What is the largest value of an unsigned {n}-bit integer?")
            lineas = [t(idioma, f"Todos los bits a 1: 2^{n} − 1 = {1 << n} − 1 = {respuesta}.", f"All bits set: 2^{n} − 1 = {1 << n} − 1 = {respuesta}.")]
            comprobacion = t(idioma, f"{respuesta} + 1 = {1 << n} = 2^{n}, que ya necesita {n + 1} bits.", f"{respuesta} + 1 = {1 << n} = 2^{n}, which already needs {n + 1} bits.")
        else:
            respuesta = (1 << (n - 1)) - 1
            pregunta = t(idioma, f"¿Cuál es el mayor valor positivo de un entero con signo de {n} bits en complemento a dos?", f"What is the largest positive value of a signed {n}-bit two's-complement integer?")
            lineas = [
                t(idioma, f"Un bit es el signo; quedan {n - 1} bits de magnitud: 2^{n - 1} − 1 = {1 << (n - 1)} − 1 = {respuesta}.", f"One bit is the sign; {n - 1} magnitude bits remain: 2^{n - 1} − 1 = {1 << (n - 1)} − 1 = {respuesta}."),
            ]
            comprobacion = t(idioma, f"el rango es [−{1 << (n - 1)}, {respuesta}]: {1 << n} valores en total, 2^{n}.", f"the range is [−{1 << (n - 1)}, {respuesta}]: {1 << n} values in total, 2^{n}.")
        instruccion = pregunta
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "combinatoria")


# --- 16. Cardinalidad de consultas SQL -------------------------------------------------------------


def sql_cardinalidad(rng: random.Random, idioma: str) -> Problema | None:
    clientes = sorted(rng.sample(range(1, 10), rng.randint(4, 6)))
    posibles = clientes + [x for x in range(1, 13) if x not in clientes][: rng.randint(0, 2)]
    pedidos = [(i + 1, rng.choice(posibles)) for i in range(rng.randint(6, 9))]
    conteo = {c: sum(1 for _, cid in pedidos if cid == c) for c in clientes}
    huerfanos = [(pid, cid) for pid, cid in pedidos if cid not in clientes]
    modo = rng.choice(("inner", "left", "sin_pedidos", "huerfanos", "having", "distinct"))
    tabla = (
        f"clientes(id): {', '.join(map(str, clientes))}\n"
        f"pedidos(id, cliente_id): {', '.join(f'({pid}, {cid})' for pid, cid in pedidos)}"
    )
    tally = [
        t(idioma, f"cliente {c}: {n} pedido(s)", f"customer {c}: {n} order(s)")
        + (f" ({', '.join(str(pid) for pid, cid in pedidos if cid == c)})" if n else "")
        for c, n in conteo.items()
    ]
    if huerfanos:
        tally.append(
            t(idioma, "pedidos cuyo cliente_id no existe en clientes: ", "orders whose cliente_id is missing from clientes: ")
            + ", ".join(f"{pid} (cliente_id {cid})" for pid, cid in huerfanos)
        )
    if modo == "inner":
        sql = "SELECT COUNT(*)\nFROM pedidos p\nJOIN clientes c ON c.id = p.cliente_id;"
        respuesta = sum(conteo.values())
        regla = t(
            idioma,
            "Un INNER JOIN conserva solo los pedidos cuyo cliente_id existe en clientes; como id es único, cada pedido "
            "emparejado aparece una vez.",
            "An INNER JOIN keeps only orders whose cliente_id exists in clientes; since id is unique, each matched order "
            "appears once.",
        )
        cuenta = " + ".join(str(n) for n in conteo.values()) + f" = {respuesta}"
        comprobacion = t(
            idioma, f"{len(pedidos)} pedidos − {len(huerfanos)} sin cliente = {respuesta}.", f"{len(pedidos)} orders − {len(huerfanos)} without a customer = {respuesta}."
        )
    elif modo == "left":
        sql = "SELECT COUNT(*)\nFROM clientes c\nLEFT JOIN pedidos p ON p.cliente_id = c.id;"
        respuesta = sum(max(1, n) for n in conteo.values())
        regla = t(
            idioma,
            "Un LEFT JOIN desde clientes devuelve una fila por cada pedido emparejado y, para los clientes sin pedidos, una "
            "fila con las columnas de pedidos a NULL. Los pedidos sin cliente no aparecen.",
            "A LEFT JOIN from clientes returns one row per matched order and, for customers with no orders, one row with "
            "the pedidos columns NULL. Orders without a customer do not appear.",
        )
        cuenta = " + ".join(str(max(1, n)) for n in conteo.values()) + f" = {respuesta}"
        comprobacion = t(
            idioma,
            f"{sum(conteo.values())} filas de pedidos emparejados + {sum(1 for n in conteo.values() if n == 0)} clientes sin pedidos = {respuesta}.",
            f"{sum(conteo.values())} matched order rows + {sum(1 for n in conteo.values() if n == 0)} customers without orders = {respuesta}.",
        )
    elif modo == "sin_pedidos":
        sql = "SELECT COUNT(*)\nFROM clientes c\nLEFT JOIN pedidos p ON p.cliente_id = c.id\nWHERE p.id IS NULL;"
        respuesta = sum(1 for n in conteo.values() if n == 0)
        regla = t(
            idioma,
            "Es un anti-join: el LEFT JOIN deja NULL en las columnas de pedidos cuando el cliente no tiene ninguno, y el "
            "WHERE se queda solo con esas filas.",
            "This is an anti-join: the LEFT JOIN leaves the pedidos columns NULL when a customer has no orders, and the "
            "WHERE keeps only those rows.",
        )
        cuenta = t(idioma, "clientes con 0 pedidos: ", "customers with 0 orders: ") + (
            ", ".join(str(c) for c, n in conteo.items() if n == 0) or t(idioma, "ninguno", "none")
        ) + f" → {respuesta}"
        comprobacion = t(
            idioma,
            f"{len(clientes)} clientes − {sum(1 for n in conteo.values() if n > 0)} con pedidos = {respuesta}.",
            f"{len(clientes)} customers − {sum(1 for n in conteo.values() if n > 0)} with orders = {respuesta}.",
        )
    elif modo == "huerfanos":
        sql = "SELECT COUNT(*)\nFROM pedidos p\nLEFT JOIN clientes c ON c.id = p.cliente_id\nWHERE c.id IS NULL;"
        respuesta = len(huerfanos)
        regla = t(
            idioma,
            "Anti-join en el otro sentido: pedidos cuyo cliente_id no encuentra ningún cliente (integridad referencial rota).",
            "Anti-join the other way round: orders whose cliente_id finds no customer (broken referential integrity).",
        )
        cuenta = t(idioma, "pedidos huérfanos: ", "orphan orders: ") + (
            ", ".join(str(pid) for pid, _ in huerfanos) or t(idioma, "ninguno", "none")
        ) + f" → {respuesta}"
        comprobacion = t(
            idioma,
            f"{len(pedidos)} pedidos − {sum(conteo.values())} emparejados = {respuesta}.",
            f"{len(pedidos)} orders − {sum(conteo.values())} matched = {respuesta}.",
        )
    elif modo == "having":
        sql = "SELECT cliente_id, COUNT(*)\nFROM pedidos\nGROUP BY cliente_id\nHAVING COUNT(*) >= 2;"
        grupos = {}
        for _, cid in pedidos:
            grupos[cid] = grupos.get(cid, 0) + 1
        respuesta = sum(1 for n in grupos.values() if n >= 2)
        regla = t(
            idioma,
            "GROUP BY crea un grupo por cliente_id distinto (también para ids que no están en clientes: la consulta no hace "
            "join) y HAVING filtra grupos, no filas.",
            "GROUP BY makes one group per distinct cliente_id (including ids missing from clientes: the query does no "
            "join) and HAVING filters groups, not rows.",
        )
        cuenta = t(idioma, "grupos con al menos 2: ", "groups with at least 2: ") + (
            ", ".join(f"{cid} ({n})" for cid, n in sorted(grupos.items()) if n >= 2) or t(idioma, "ninguno", "none")
        ) + f" → {respuesta}"
        comprobacion = t(
            idioma,
            f"hay {len(grupos)} grupos en total y {len(grupos) - respuesta} tienen un solo pedido.",
            f"there are {len(grupos)} groups in total and {len(grupos) - respuesta} have a single order.",
        )
    else:
        sql = "SELECT COUNT(DISTINCT cliente_id)\nFROM pedidos;"
        distintos = sorted({cid for _, cid in pedidos})
        respuesta = len(distintos)
        regla = t(
            idioma,
            "COUNT(DISTINCT x) cuenta valores diferentes no nulos de x en pedidos, sin mirar la tabla clientes.",
            "COUNT(DISTINCT x) counts different non-null values of x in pedidos, without looking at clientes.",
        )
        cuenta = t(idioma, "valores distintos: ", "distinct values: ") + ", ".join(map(str, distintos)) + f" → {respuesta}"
        comprobacion = t(
            idioma,
            f"{len(pedidos)} pedidos repartidos en {respuesta} cliente_id distintos; los clientes sin pedidos no cuentan.",
            f"{len(pedidos)} orders spread over {respuesta} distinct cliente_id values; customers without orders do not count.",
        )
    instruccion = t(
        idioma,
        f"Con estas dos tablas (id es clave primaria en ambas):\n\n```\n{tabla}\n```\n\n¿Cuántas filas devuelve esta consulta?\n\n{_bloque(sql, 'sql')}",
        f"Given these two tables (id is the primary key in both):\n\n```\n{tabla}\n```\n\nHow many rows does this query return?\n\n{_bloque(sql, 'sql')}",
    )
    if modo in ("inner", "left", "sin_pedidos", "huerfanos", "distinct"):
        instruccion = instruccion.replace(
            t(idioma, "¿Cuántas filas devuelve esta consulta?", "How many rows does this query return?"),
            t(idioma, "¿Qué número devuelve esta consulta?", "What number does this query return?"),
        )
    pasos = regla + "\n\n" + t(idioma, "Recuento por cliente:", "Tally per customer:") + "\n" + _enumerar(tally)
    pasos += f"\n\n{t(idioma, 'Resultado', 'Result')}: {cuenta}.\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "sql_cardinalidad")


# --- 17. Coincidencias de una expresión regular ----------------------------------------------------

PATRONES_REGEX = (
    (r"\d+", "secuencias de dígitos (una coincidencia por número, por codiciosa)", "runs of digits (one match per number, greedy)"),
    (r"\b\d{3}\b", "números de exactamente tres dígitos (los \\b impiden coger parte de uno más largo)", "numbers of exactly three digits (the \\b stop it from taking part of a longer one)"),
    (r"[A-Z]{2,}", "secuencias de dos o más mayúsculas", "runs of two or more uppercase letters"),
    (r"[a-z]+@[a-z]+\.[a-z]+", "direcciones de correo en minúsculas", "lowercase email addresses"),
    (r"#\w+", "etiquetas que empiezan por #", "tags starting with #"),
    (r"\d+\.\d+", "números con parte decimal", "numbers with a decimal part"),
    (r"\b\d{1,2}:\d{2}\b", "horas hh:mm", "hh:mm times"),
    (r"\b\w{5}\b", "palabras (o números) de exactamente cinco caracteres alfanuméricos", "words (or numbers) of exactly five alphanumeric characters"),
    (r"\b[aeiou]\w*", "palabras que empiezan por vocal minúscula", "words starting with a lowercase vowel"),
)
MAYUSCULAS = ("ERROR", "WARN", "INFO", "DEBUG", "FATAL", "GET", "POST", "OK", "NULL", "HTTP", "TCP", "DNS")
CORREOS = ("ana@example.com", "soporte@example.org", "dev@test.net", "admin@demo.io")
ETIQUETAS = ("#bug", "#infra", "#v2", "#urgente", "#deploy")
HORAS = ("12:30", "09:05", "23:59", "7:45", "00:15")


def regex_coincidencias(rng: random.Random, idioma: str) -> Problema | None:
    patron, descripcion_es, descripcion_en = rng.choice(PATRONES_REGEX)
    fichas = []
    for _ in range(rng.randint(8, 12)):
        categoria = rng.random()
        if categoria < 0.35:
            fichas.append(rng.choice(PALABRAS))
        elif categoria < 0.5:
            fichas.append(rng.choice(MAYUSCULAS))
        elif categoria < 0.68:
            fichas.append(str(rng.randint(0, 9999)))
        elif categoria < 0.78:
            fichas.append(f"{rng.randint(0, 99)}.{rng.randint(0, 99)}")
        elif categoria < 0.86:
            fichas.append(rng.choice(CORREOS))
        elif categoria < 0.93:
            fichas.append(rng.choice(ETIQUETAS))
        else:
            fichas.append(rng.choice(HORAS))
    texto = " ".join(fichas)
    coincidencias = list(re.finditer(patron, texto))
    if not 1 <= len(coincidencias) <= 10:
        return None
    instruccion = t(
        idioma,
        f"¿Cuántas coincidencias (no solapadas, como `re.findall`) tiene el patrón `r\"{patron}\"` en este texto?\n\n"
        f"```\n{texto}\n```",
        f"How many (non-overlapping, as in `re.findall`) matches does the pattern `r\"{patron}\"` have in this text?\n\n"
        f"```\n{texto}\n```",
    )
    lineas = [f"«{m.group()}» ({t(idioma, 'posición', 'position')} {m.start()})" for m in coincidencias]
    pasos = t(
        idioma,
        f"El patrón busca {descripcion_es}. Recorro el texto de izquierda a derecha; tras cada coincidencia la búsqueda "
        "continúa justo después de ella.",
        f"The pattern looks for {descripcion_en}. I scan left to right; after each match the search resumes right after it.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"{len(coincidencias)} {'coincidencia' if len(coincidencias) == 1 else 'coincidencias'}; ninguna solapa con otra y "
        "el resto del texto no cumple el patrón.",
        f"{len(coincidencias)} {'match' if len(coincidencias) == 1 else 'matches'}; none overlap and the rest of the text "
        "does not fit the pattern.",
    )
    _exigir(len(re.findall(patron, texto)) == len(coincidencias), "regex: findall y finditer difieren")
    return Problema(instruccion, pasos, str(len(coincidencias)), "regex_coincidencias")


# --- 18. Semántica de la división, el módulo y el redondeo ------------------------------------------

LENGUAJES_TRUNCAN = ("C", "Java", "Go", "Rust", "JavaScript", "C#")


def semantica_division(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("python", "trunca", "redondeo"))
    if modo == "redondeo":
        x = rng.choice(("0.5", "1.5", "2.5", "3.5", "4.5", "5.5", "6.5", "7.5", "8.5", "9.5", "-0.5", "-1.5", "-2.5", "-3.5"))
        valor = round(float(x))
        _exigir(valor % 2 == 0, "round: Python redondea al par")
        instruccion = t(
            idioma,
            f"En Python 3, ¿qué imprime `print(round({x}))`?",
            f"In Python 3, what does `print(round({x}))` print?",
        )
        abajo, arriba = math.floor(float(x)), math.ceil(float(x))
        lineas = [
            t(
                idioma,
                f"{x} está exactamente a medio camino entre {abajo} y {arriba}; no hay un entero «más cercano».",
                f"{x} is exactly halfway between {abajo} and {arriba}; there is no single \"nearest\" integer.",
            ),
            t(
                idioma,
                "Python usa redondeo al par más cercano (round half to even, IEEE 754), no «al alza»: de los dos candidatos "
                "elige el par.",
                "Python uses round half to even (IEEE 754), not half up: of the two candidates it picks the even one.",
            ),
            t(idioma, f"El par es {valor}.", f"The even one is {valor}."),
        ]
        comprobacion = t(
            idioma,
            f"`round({x})` devuelve un `int`, {valor}; con `round(2.5)` → 2 y `round(3.5)` → 4 se ve la misma regla.",
            f"`round({x})` returns an `int`, {valor}; `round(2.5)` → 2 and `round(3.5)` → 4 show the same rule.",
        )
        respuesta = str(valor)
    else:
        b = rng.choice((-9, -7, -5, -4, -3, 3, 4, 5, 6, 7, 8, 9))
        a = rng.choice([v for v in range(-60, 61) if v % b != 0 and v != 0])
        operador = rng.choice(("div", "mod"))
        exacto_cociente = Fraction(a, b)
        if modo == "python":
            cociente = a // b
            resto = a % b
            expresion = f"{a} // {b}" if operador == "div" else f"{a} % {b}"
            instruccion = t(idioma, f"En Python, ¿cuánto vale `{expresion}`?", f"In Python, what is `{expresion}`?")
            regla = t(
                idioma,
                "Python usa división «hacia abajo» (floor): el cociente se redondea hacia −∞ y el resto toma el signo del "
                "divisor, de modo que a == (a // b) * b + a % b.",
                "Python uses floor division: the quotient rounds toward −∞ and the remainder takes the sign of the divisor, "
                "so that a == (a // b) * b + a % b.",
            )
            redondeo = t(idioma, f"hacia −∞ → {cociente}", f"toward −∞ → {cociente}")
        else:
            lenguaje = rng.choice(LENGUAJES_TRUNCAN)
            cociente = int(exacto_cociente) if exacto_cociente >= 0 else -int(-exacto_cociente)
            resto = a - cociente * b
            if lenguaje == "JavaScript":
                expresion = f"Math.trunc({a} / {b})" if operador == "div" else f"{a} % {b}"
            else:
                expresion = f"{a} / {b}" if operador == "div" else f"{a} % {b}"
            tipo = t(idioma, "con enteros", "with integers") if lenguaje != "JavaScript" else ""
            instruccion = t(
                idioma,
                f"En {lenguaje}, {tipo} ¿cuánto vale `{expresion}`?".replace(",  ¿", ", ¿").replace(" ¿", " ¿"),
                f"In {lenguaje}, {tipo} what is `{expresion}`?".replace(",  what", ", what"),
            )
            regla = t(
                idioma,
                f"{lenguaje} trunca hacia cero: el cociente pierde la parte fraccionaria y el resto toma el signo del "
                "dividendo, de modo que a == q * b + r.",
                f"{lenguaje} truncates toward zero: the quotient drops the fractional part and the remainder takes the sign "
                "of the dividend, so that a == q * b + r.",
            )
            redondeo = t(idioma, f"hacia 0 → {cociente}", f"toward 0 → {cociente}")
        lineas = [
            regla,
            t(
                idioma,
                f"Cociente exacto: {a} / {b} = {_num(exacto_cociente) or redondear(exacto_cociente, 3)}; redondeo {redondeo}.",
                f"Exact quotient: {a} / {b} = {_num(exacto_cociente) or redondear(exacto_cociente, 3)}; rounding {redondeo}.",
            ),
            f"{t(idioma, 'Resto', 'Remainder')}: {a} − ({cociente}) × ({b}) = {a} − ({cociente * b}) = {resto}.",
        ]
        comprobacion = f"({cociente}) × ({b}) + ({resto}) = {cociente * b} + ({resto}) = {a}."
        respuesta = str(cociente if operador == "div" else resto)
        _exigir(cociente * b + resto == a, "división: la identidad no se cumple")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "semantica_division")


# --- 19. Versionado semántico ----------------------------------------------------------------------


def _version_txt(v: tuple[int, int, int]) -> str:
    return ".".join(map(str, v))


def semver(rng: random.Random, idioma: str) -> Problema | None:
    versiones = sorted({(rng.randint(1, 3), rng.randint(0, 9), rng.randint(0, 9)) for _ in range(rng.randint(6, 8))})
    if len(versiones) < 5:
        return None
    base = rng.choice(versiones[:-1])
    tipo = rng.choice(("caret", "tilde", "rango"))
    if tipo == "caret":
        restriccion = f"^{_version_txt(base)}"
        inferior, superior = base, (base[0] + 1, 0, 0)
        significado = t(
            idioma,
            f"`^` permite cambios que no tocan el primer número distinto de cero: ≥ {_version_txt(inferior)} y < {_version_txt(superior)}.",
            f"`^` allows changes that keep the leftmost non-zero number: ≥ {_version_txt(inferior)} and < {_version_txt(superior)}.",
        )
    elif tipo == "tilde":
        restriccion = f"~{_version_txt(base)}"
        inferior, superior = base, (base[0], base[1] + 1, 0)
        significado = t(
            idioma,
            f"`~` permite solo parches: ≥ {_version_txt(inferior)} y < {_version_txt(superior)}.",
            f"`~` allows patch updates only: ≥ {_version_txt(inferior)} and < {_version_txt(superior)}.",
        )
    else:
        superior = (base[0] + rng.choice((0, 1)), rng.randint(0, 9) if rng.random() < 0.5 else 0, 0)
        if superior <= base:
            superior = (base[0] + 1, 0, 0)
        inferior = base
        restriccion = f">={_version_txt(inferior)} <{_version_txt(superior)}"
        significado = t(
            idioma,
            f"El rango es explícito: ≥ {_version_txt(inferior)} y < {_version_txt(superior)}; el límite superior no se incluye.",
            f"The range is explicit: ≥ {_version_txt(inferior)} and < {_version_txt(superior)}; the upper bound is excluded.",
        )
    cumplen = [v for v in versiones if inferior <= v < superior]
    if not cumplen:
        return None
    preguntar_cuantas = rng.random() < 0.35
    disponibles = ", ".join(_version_txt(v) for v in versiones)
    if preguntar_cuantas:
        pregunta = t(idioma, "¿Cuántas de ellas satisfacen la restricción?", "How many of them satisfy the constraint?")
        respuesta = str(len(cumplen))
    else:
        pregunta = t(
            idioma,
            "¿Qué versión instalará el gestor de paquetes (la más alta que satisface la restricción)?",
            "Which version will the package manager install (the highest one satisfying the constraint)?",
        )
        respuesta = _version_txt(cumplen[-1])
    instruccion = t(
        idioma,
        f"Un `package.json` declara la dependencia `\"lib\": \"{restriccion}\"`. Las versiones publicadas son: {disponibles}. {pregunta}",
        f"A `package.json` declares the dependency `\"lib\": \"{restriccion}\"`. The published versions are: {disponibles}. {pregunta}",
    )
    lineas = [
        f"{_version_txt(v)}: " + (
            "✓"
            if inferior <= v < superior
            else ("✗ " + t(idioma, "por debajo del mínimo", "below the minimum") if v < inferior else "✗ " + t(idioma, "alcanza o supera el límite superior", "reaches or exceeds the upper bound"))
        )
        for v in versiones
    ]
    pasos = significado + "\n\n" + _enumerar(lineas)
    pasos += "\n\n" + t(idioma, "Cumplen: ", "Satisfying: ") + ", ".join(_version_txt(v) for v in cumplen) + "."
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"las versiones se comparan componente a componente (mayor, menor, parche), no como texto; la más alta que cumple es {_version_txt(cumplen[-1])} y son {len(cumplen)} en total.",
        f"versions compare component by component (major, minor, patch), not as text; the highest satisfying one is {_version_txt(cumplen[-1])} and there are {len(cumplen)} in total.",
    )
    return Problema(instruccion, pasos, respuesta, "semver")


# --- 20. Simulación de una caché LRU / FIFO --------------------------------------------------------


def cache_fallos(rng: random.Random, idioma: str) -> Problema | None:
    capacidad = rng.randint(2, 4)
    universo = rng.randint(capacidad + 1, capacidad + 3)
    accesos = [rng.randint(1, universo) for _ in range(rng.randint(10, 14))]
    politica = rng.choice(("LRU", "FIFO"))
    contenido: list[int] = []
    fallos, lineas = 0, []
    for indice, pagina in enumerate(accesos, 1):
        if pagina in contenido:
            if politica == "LRU":
                contenido.remove(pagina)
                contenido.append(pagina)
            estado = t(idioma, "acierto", "hit")
        else:
            fallos += 1
            expulsada = None
            if len(contenido) == capacidad:
                expulsada = contenido.pop(0)
            contenido.append(pagina)
            estado = t(idioma, "fallo", "miss") + (
                t(idioma, f", expulsa {expulsada}", f", evicts {expulsada}") if expulsada is not None else ""
            )
        lineas.append(f"{t(idioma, 'acceso', 'access')} {indice} ({t(idioma, 'página', 'page')} {pagina}): {estado} → {_lista(contenido)}")
    aciertos = len(accesos) - fallos
    if aciertos == 0 or fallos <= capacidad:
        return None
    preguntar_fallos = rng.random() < 0.7
    orden = t(
        idioma,
        "de la menos reciente a la más reciente" if politica == "LRU" else "de la más antigua a la más nueva",
        "from least to most recently used" if politica == "LRU" else "from oldest to newest",
    )
    instruccion = t(
        idioma,
        f"Una caché de {capacidad} marcos, inicialmente vacía, usa reemplazo {politica}. Recibe esta secuencia de accesos a "
        f"páginas: {', '.join(map(str, accesos))}. ¿Cuántos {'fallos' if preguntar_fallos else 'aciertos'} se producen?",
        f"A cache with {capacidad} frames, initially empty, uses {politica} replacement. It receives this sequence of page "
        f"accesses: {', '.join(map(str, accesos))}. How many {'misses' if preguntar_fallos else 'hits'} occur?",
    )
    regla = t(
        idioma,
        (
            "LRU expulsa la página usada hace más tiempo; un acierto la convierte en la más reciente."
            if politica == "LRU"
            else "FIFO expulsa la página que entró primero; los aciertos no cambian el orden de entrada."
        )
        + f" Muestro el contenido tras cada acceso, {orden}.",
        (
            "LRU evicts the page unused for the longest; a hit makes it the most recent."
            if politica == "LRU"
            else "FIFO evicts the page that entered first; hits do not change the entry order."
        )
        + f" I show the contents after each access, {orden}.",
    )
    pasos = regla + "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{t(idioma, 'Total', 'Total')}: {fallos} {t(idioma, 'fallos', 'misses')}, {aciertos} {t(idioma, 'aciertos', 'hits')}."
    pasos += f"\n\n{_comprobacion(idioma)}: {fallos} + {aciertos} = {len(accesos)} " + t(idioma, "accesos.", "accesses.")
    return Problema(instruccion, pasos, str(fallos if preguntar_fallos else aciertos), "cache_fallos")


# --- 21. Planificación de CPU ----------------------------------------------------------------------


def _planificacion_no_expulsiva(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(4, 5)
    rafagas = [rng.randint(1, 12) for _ in range(n)]
    algoritmo = rng.choice(("FCFS", "SJF"))
    orden = list(range(n)) if algoritmo == "FCFS" else sorted(range(n), key=lambda i: (rafagas[i], i))
    if algoritmo == "SJF" and orden == list(range(n)):
        return None
    reloj, esperas, lineas = 0, [0] * n, []
    for i in orden:
        esperas[i] = reloj
        lineas.append(f"P{i + 1} ({rafagas[i]}): {t(idioma, 'empieza en', 'starts at')} {reloj}, {t(idioma, 'termina en', 'ends at')} {reloj + rafagas[i]}, {t(idioma, 'espera', 'waits')} {reloj}")
        reloj += rafagas[i]
    total = sum(esperas)
    media = Fraction(total, n)
    pedir_media = media.denominator in (1, 2, 5) and rng.random() < 0.6
    descripcion = ", ".join(f"P{i + 1} = {r}" for i, r in enumerate(rafagas))
    pregunta = t(idioma, "¿Cuál es el tiempo de espera medio?", "What is the average waiting time?") if pedir_media else t(
        idioma, "¿Cuál es la suma de los tiempos de espera de todos los procesos?", "What is the sum of the waiting times of all processes?"
    )
    nombre = t(idioma, "FCFS (por orden de llegada, P1 primero)", "FCFS (first come first served, P1 first)") if algoritmo == "FCFS" else t(
        idioma, "SJF no expulsivo (la ráfaga más corta primero; a igual ráfaga, menor índice)", "non-preemptive SJF (shortest job first; ties by lower index)"
    )
    instruccion = t(
        idioma,
        f"Cinco procesos llegan en el instante 0 con estas ráfagas de CPU: {descripcion}. Se planifican con {nombre}. {pregunta}".replace("Cinco", "Cuatro" if n == 4 else "Cinco"),
        f"{'Four' if n == 4 else 'Five'} processes arrive at time 0 with these CPU bursts: {descripcion}. They are scheduled with {nombre}. {pregunta}",
    )
    regla = t(
        idioma,
        "El tiempo de espera de un proceso es el instante en que empieza (todos llegan en 0), es decir, la suma de las "
        "ráfagas de los que van antes.",
        "A process's waiting time is the instant it starts (everyone arrives at 0), i.e. the sum of the bursts scheduled "
        "before it.",
    )
    pasos = regla + "\n\n" + t(idioma, "Orden de ejecución: ", "Execution order: ") + " → ".join(f"P{i + 1}" for i in orden) + ".\n\n" + _enumerar(lineas)
    pasos += f"\n\n{t(idioma, 'Suma de esperas', 'Sum of waits')}: {' + '.join(str(esperas[i]) for i in orden)} = {total}."
    if pedir_media:
        pasos += f" {t(idioma, 'Media', 'Average')}: {total} / {n} = {_num(media)}."
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"el último proceso termina en {reloj} = suma de todas las ráfagas, y su espera {esperas[orden[-1]]} = {reloj} − {rafagas[orden[-1]]}.",
        f"the last process ends at {reloj} = sum of all bursts, and its wait {esperas[orden[-1]]} = {reloj} − {rafagas[orden[-1]]}.",
    )
    return Problema(instruccion, pasos, exacto(media) if pedir_media else str(total), "planificacion_cpu")


def _round_robin(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(3, 4)
    rafagas = [rng.randint(2, 8) for _ in range(n)]
    cuanto = rng.randint(2, 3)
    restantes = rafagas[:]
    cola = list(range(n))
    reloj, finales, lineas = 0, [0] * n, []
    while cola:
        i = cola.pop(0)
        trozo = min(cuanto, restantes[i])
        restantes[i] -= trozo
        lineas.append(f"t = {reloj}–{reloj + trozo}: P{i + 1} " + (
            t(idioma, f"(quedan {restantes[i]})", f"({restantes[i]} left)") if restantes[i] else t(idioma, "(termina)", "(finishes)")
        ))
        reloj += trozo
        if restantes[i]:
            cola.append(i)
        else:
            finales[i] = reloj
    objetivo = rng.randrange(n)
    if finales[objetivo] == sum(rafagas):
        return None
    descripcion = ", ".join(f"P{i + 1} = {r}" for i, r in enumerate(rafagas))
    instruccion = t(
        idioma,
        f"Procesos que llegan en el instante 0 con ráfagas {descripcion}, planificados con Round Robin de cuanto {cuanto} "
        f"(orden inicial P1, P2, …; un proceso que agota su cuanto vuelve al final de la cola). ¿En qué instante termina P{objetivo + 1}?",
        f"Processes arriving at time 0 with bursts {descripcion}, scheduled with Round Robin and quantum {cuanto} (initial "
        f"order P1, P2, …; a process that uses up its quantum goes to the back of the queue). At what time does P{objetivo + 1} finish?",
    )
    regla = t(
        idioma,
        f"Cada turno ejecuta como máximo {cuanto} unidades del proceso que está al frente de la cola; si le queda trabajo, "
        "vuelve al final.",
        f"Each turn runs at most {cuanto} units of the process at the front of the queue; if work remains, it goes to the back.",
    )
    pasos = regla + "\n\n" + _enumerar(lineas) + "\n\n" + t(idioma, "Instantes de fin: ", "Finish times: ") + ", ".join(
        f"P{i + 1} = {f}" for i, f in enumerate(finales)
    ) + "."
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"la CPU nunca está ociosa, así que el último fin es {reloj} = {' + '.join(map(str, rafagas))}; P{objetivo + 1} termina en {finales[objetivo]} ≥ su ráfaga {rafagas[objetivo]}.",
        f"the CPU is never idle, so the last finish is {reloj} = {' + '.join(map(str, rafagas))}; P{objetivo + 1} finishes at {finales[objetivo]} ≥ its burst {rafagas[objetivo]}.",
    )
    _exigir(reloj == sum(rafagas), "round robin: el reloj final no es la suma de ráfagas")
    return Problema(instruccion, pasos, str(finales[objetivo]), "planificacion_cpu")


def planificacion_cpu(rng: random.Random, idioma: str) -> Problema | None:
    return rng.choice((_planificacion_no_expulsiva, _planificacion_no_expulsiva, _round_robin))(rng, idioma)


# --- 22. Grafos: caminos mínimos, componentes y saltos ----------------------------------------------


def _grafo_conexo(rng: random.Random, n: int, extra: int, ponderado: bool) -> list[tuple[int, int, int]]:
    aristas: dict[tuple[int, int], int] = {}
    for v in range(1, n):
        u = rng.randrange(v)
        aristas[(u, v)] = rng.randint(1, 9) if ponderado else 1
    intentos = 0
    while len(aristas) < n - 1 + extra and intentos < 50:
        intentos += 1
        u, v = sorted(rng.sample(range(n), 2))
        if (u, v) not in aristas:
            aristas[(u, v)] = rng.randint(1, 9) if ponderado else 1
    lista = [(u, v, w) for (u, v), w in aristas.items()]
    rng.shuffle(lista)
    return lista


def _letra(i: int) -> str:
    return "ABCDEFGHI"[i]


def _dijkstra(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(5, 6)
    aristas = _grafo_conexo(rng, n, rng.randint(2, 4), True)
    vecinos: dict[int, list[tuple[int, int]]] = {i: [] for i in range(n)}
    for u, v, w in aristas:
        vecinos[u].append((v, w))
        vecinos[v].append((u, w))
    distancia = {0: 0}
    fijados: set[int] = set()
    lineas = []
    while len(fijados) < n:
        actual = min((v for v in distancia if v not in fijados), key=lambda v: (distancia[v], v))
        fijados.add(actual)
        cambios = []
        for v, w in sorted(vecinos[actual]):
            if v in fijados:
                continue
            nueva = distancia[actual] + w
            if v not in distancia or nueva < distancia[v]:
                anterior = distancia.get(v)
                distancia[v] = nueva
                cambios.append(f"{_letra(v)} = {distancia[actual]} + {w} = {nueva}" + (f" ({t(idioma, 'antes', 'was')} {anterior})" if anterior is not None else ""))
        lineas.append(
            t(idioma, f"Fijo {_letra(actual)} con distancia {distancia[actual]}.", f"Settle {_letra(actual)} at distance {distancia[actual]}.")
            + (" " + t(idioma, "Actualizo", "Update") + ": " + "; ".join(cambios) + "." if cambios else "")
        )
    objetivo = max(range(1, n), key=lambda v: (distancia[v], v))
    if distancia[objetivo] <= 3:
        return None
    # Segundo camino: Bellman-Ford sencillo.
    comprobada = {v: math.inf for v in range(n)}
    comprobada[0] = 0
    for _ in range(n):
        for u, v, w in aristas:
            comprobada[v] = min(comprobada[v], comprobada[u] + w)
            comprobada[u] = min(comprobada[u], comprobada[v] + w)
    _exigir(comprobada[objetivo] == distancia[objetivo], "dijkstra: Bellman-Ford discrepa")
    descripcion = ", ".join(f"{_letra(u)}-{_letra(v)} ({w})" for u, v, w in aristas)
    instruccion = t(
        idioma,
        f"Un grafo no dirigido tiene las aristas {descripcion} (entre paréntesis, el peso). ¿Cuál es la distancia mínima de "
        f"A a {_letra(objetivo)}?",
        f"An undirected graph has the edges {descripcion} (weight in brackets). What is the shortest distance from A to "
        f"{_letra(objetivo)}?",
    )
    regla = t(
        idioma,
        "Dijkstra: en cada paso fijo el vértice no fijado con menor distancia provisional y relajo sus aristas. Empiezo con "
        "A = 0 y el resto sin distancia.",
        "Dijkstra: at each step I settle the unsettled vertex with the smallest tentative distance and relax its edges. "
        "I start with A = 0 and the rest unknown.",
    )
    pasos = regla + "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"todas las distancias quedan fijadas ({', '.join(f'{_letra(v)} = {distancia[v]}' for v in range(n))}) y ninguna arista "
        "u-v (w) cumple dist(u) + w < dist(v), así que no hay camino más corto.",
        f"all distances are settled ({', '.join(f'{_letra(v)} = {distancia[v]}' for v in range(n))}) and no edge u-v (w) has "
        "dist(u) + w < dist(v), so no shorter path exists.",
    )
    return Problema(instruccion, pasos, str(distancia[objetivo]), "grafos")


def _componentes(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(6, 9)
    aristas = set()
    while len(aristas) < rng.randint(3, 6):
        u, v = sorted(rng.sample(range(1, n + 1), 2))
        aristas.add((u, v))
    lista = sorted(aristas)
    padre = {v: v for v in range(1, n + 1)}

    def raiz(v: int) -> int:
        while padre[v] != v:
            v = padre[v]
        return v

    for u, v in lista:
        padre[raiz(u)] = raiz(v)
    grupos: dict[int, list[int]] = {}
    for v in range(1, n + 1):
        grupos.setdefault(raiz(v), []).append(v)
    componentes = sorted(grupos.values())
    if len(componentes) in (1, n):
        return None
    instruccion = t(
        idioma,
        f"Un grafo no dirigido tiene los nodos 1 a {n} y las aristas {', '.join(f'{u}-{v}' for u, v in lista)}. ¿Cuántas "
        "componentes conexas tiene? (Un nodo aislado es una componente.)",
        f"An undirected graph has nodes 1 to {n} and edges {', '.join(f'{u}-{v}' for u, v in lista)}. How many connected "
        "components does it have? (An isolated node counts as a component.)",
    )
    lineas = [
        t(idioma, "componente ", "component ") + f"{{{', '.join(map(str, c))}}}" + (t(idioma, " (aislado)", " (isolated)") if len(c) == 1 else "")
        for c in componentes
    ]
    regla = t(
        idioma,
        "Agrupo los nodos unidos por algún camino (union-find): cada arista une las componentes de sus dos extremos; los "
        "nodos sin aristas quedan solos.",
        "I group nodes joined by some path (union-find): each edge merges the components of its two endpoints; nodes "
        "with no edges stay alone.",
    )
    pasos = regla + "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"los tamaños suman {' + '.join(str(len(c)) for c in componentes)} = {n} nodos y ninguna arista cruza entre dos componentes.",
        f"the sizes add up to {' + '.join(str(len(c)) for c in componentes)} = {n} nodes and no edge crosses between two components.",
    )
    _exigir(sum(len(c) for c in componentes) == n, "componentes: los tamaños no suman n")
    return Problema(instruccion, pasos, str(len(componentes)), "grafos")


def _saltos(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(6, 8)
    aristas = _grafo_conexo(rng, n, rng.randint(1, 3), False)
    vecinos: dict[int, set[int]] = {i: set() for i in range(n)}
    for u, v, _ in aristas:
        vecinos[u].add(v)
        vecinos[v].add(u)
    nivel = {0: 0}
    frontera = [0]
    lineas = [t(idioma, "nivel 0: A", "level 0: A")]
    while frontera:
        siguiente = []
        for u in frontera:
            for v in sorted(vecinos[u]):
                if v not in nivel:
                    nivel[v] = nivel[u] + 1
                    siguiente.append(v)
        if siguiente:
            lineas.append(f"{t(idioma, 'nivel', 'level')} {nivel[siguiente[0]]}: {', '.join(_letra(v) for v in siguiente)}")
        frontera = siguiente
    objetivo = max(range(1, n), key=lambda v: (nivel[v], v))
    if nivel[objetivo] < 3:
        return None
    instruccion = t(
        idioma,
        f"En una red con los enlaces {', '.join(f'{_letra(u)}-{_letra(v)}' for u, v, _ in aristas)}, ¿cuántos saltos tiene el "
        f"camino más corto de A a {_letra(objetivo)}?",
        f"In a network with links {', '.join(f'{_letra(u)}-{_letra(v)}' for u, v, _ in aristas)}, how many hops does the "
        f"shortest path from A to {_letra(objetivo)} have?",
    )
    regla = t(
        idioma,
        "Búsqueda en anchura (BFS) desde A: el nivel de cada nodo es su número mínimo de saltos.",
        "Breadth-first search from A: each node's level is its minimum hop count.",
    )
    pasos = regla + "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"{_letra(objetivo)} aparece en el nivel {nivel[objetivo]} y ningún vecino suyo está en un nivel menor que {nivel[objetivo] - 1}.",
        f"{_letra(objetivo)} appears at level {nivel[objetivo]} and none of its neighbours sits at a level below {nivel[objetivo] - 1}.",
    )
    _exigir(all(nivel[v] >= nivel[objetivo] - 1 for v in vecinos[objetivo]), "bfs: niveles incoherentes")
    return Problema(instruccion, pasos, str(nivel[objetivo]), "grafos")


def grafos(rng: random.Random, idioma: str) -> Problema | None:
    return rng.choice((_dijkstra, _componentes, _saltos))(rng, idioma)


# --- 23. Árbol binario de búsqueda -----------------------------------------------------------------


def arbol_bst(rng: random.Random, idioma: str) -> Problema | None:
    valores = rng.sample(range(1, 100), rng.randint(7, 9))
    raiz = valores[0]
    hijos: dict[int, list[int | None]] = {raiz: [None, None]}
    padre: dict[int, int | None] = {raiz: None}
    nivel = {raiz: 1}
    lineas = [t(idioma, f"{raiz} es la raíz (nivel 1).", f"{raiz} is the root (level 1).")]
    for v in valores[1:]:
        actual, camino = raiz, []
        while True:
            lado = 0 if v < actual else 1
            camino.append(f"{'<' if lado == 0 else '>'} {actual}")
            if hijos[actual][lado] is None:
                hijos[actual][lado] = v
                hijos[v] = [None, None]
                padre[v] = actual
                nivel[v] = nivel[actual] + 1
                break
            actual = hijos[actual][lado]
        lineas.append(
            f"{v}: {', '.join(camino)} → "
            + t(
                idioma,
                f"hijo {'izquierdo' if v < actual else 'derecho'} de {actual} (nivel {nivel[v]}).",
                f"{'left' if v < actual else 'right'} child of {actual} (level {nivel[v]}).",
            )
        )
    hojas = sorted(v for v, (izq, der) in hijos.items() if izq is None and der is None)
    altura = max(nivel.values())

    def altura_recursiva(v: int | None) -> int:
        return 0 if v is None else 1 + max(altura_recursiva(hijos[v][0]), altura_recursiva(hijos[v][1]))

    def preorden(v: int | None) -> list[int]:
        return [] if v is None else [v] + preorden(hijos[v][0]) + preorden(hijos[v][1])

    _exigir(altura_recursiva(raiz) == altura, "bst: altura por niveles ≠ altura recursiva")
    if altura < 3:
        return None
    modo = rng.choice(("altura", "hojas", "padre", "preorden"))
    contexto = t(
        idioma,
        f"Se insertan en este orden en un árbol binario de búsqueda vacío (menores a la izquierda, mayores a la derecha): "
        f"{', '.join(map(str, valores))}.",
        f"These values are inserted in this order into an empty binary search tree (smaller to the left, larger to the "
        f"right): {', '.join(map(str, valores))}.",
    )
    if modo == "altura":
        pregunta = t(idioma, "¿Cuántos niveles tiene el árbol (la raíz es el nivel 1)?", "How many levels does the tree have (the root is level 1)?")
        respuesta = altura
        cierre = t(
            idioma,
            f"El nivel más profundo es {altura}, alcanzado por {', '.join(str(v) for v in sorted(valores) if nivel[v] == altura)}.",
            f"The deepest level is {altura}, reached by {', '.join(str(v) for v in sorted(valores) if nivel[v] == altura)}.",
        )
    elif modo == "hojas":
        pregunta = t(idioma, "¿Cuántas hojas (nodos sin hijos) tiene el árbol?", "How many leaves (nodes without children) does the tree have?")
        respuesta = len(hojas)
        cierre = t(idioma, f"Hojas: {', '.join(map(str, hojas))} → {len(hojas)}.", f"Leaves: {', '.join(map(str, hojas))} → {len(hojas)}.")
    elif modo == "padre":
        objetivo = rng.choice(valores[1:])
        pregunta = t(idioma, f"¿Qué valor tiene el nodo padre de {objetivo}?", f"What is the value of the parent node of {objetivo}?")
        respuesta = padre[objetivo]
        cierre = t(
            idioma,
            f"{objetivo} se colgó de {respuesta} en su inserción, así que su padre es {respuesta}.",
            f"{objetivo} was attached to {respuesta} when inserted, so its parent is {respuesta}.",
        )
    else:
        orden = preorden(raiz)
        k = rng.randint(2, len(orden))
        pregunta = t(idioma, f"¿Qué valor ocupa la posición {k} del recorrido en preorden (raíz, izquierda, derecha)?", f"Which value is at position {k} of the preorder traversal (root, left, right)?")
        respuesta = orden[k - 1]
        cierre = t(
            idioma,
            f"Preorden: {', '.join(map(str, orden))}. La posición {k} es {respuesta}.",
            f"Preorder: {', '.join(map(str, orden))}. Position {k} is {respuesta}.",
        )
    pasos = t(
        idioma,
        "Construyo el árbol insertando en orden; cada valor baja desde la raíz comparando hasta encontrar un hueco.",
        "I build the tree by inserting in order; each value descends from the root comparing until it finds a free slot.",
    )
    pasos += "\n\n" + _enumerar(lineas) + f"\n\n{cierre}"
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"el recorrido en orden (izquierda, raíz, derecha) da los valores ordenados: {', '.join(map(str, sorted(valores)))}, "
        "como debe ocurrir en un BST bien construido.",
        f"the inorder traversal (left, root, right) yields the sorted values: {', '.join(map(str, sorted(valores)))}, as it "
        "must in a well-formed BST.",
    )
    return Problema(contexto + " " + pregunta, pasos, str(respuesta), "arbol_bst")


# --- 24. Dígitos de control y checksums -------------------------------------------------------------


def _luhn_valido(numero: str) -> bool:
    total = 0
    for posicion, caracter in enumerate(reversed(numero)):
        d = int(caracter)
        if posicion % 2 == 1:
            d = d * 2
            d = d - 9 if d > 9 else d
        total += d
    return total % 10 == 0


def checksums(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("luhn", "xor", "suma", "isbn"))
    if modo == "luhn":
        cuerpo = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(rng.randint(7, 10)))
        lineas, total = [], 0
        for posicion, caracter in enumerate(reversed(cuerpo)):
            d = int(caracter)
            if posicion % 2 == 0:
                doble = d * 2
                aportacion = doble - 9 if doble > 9 else doble
                lineas.append(f"{d} → ×2 = {doble}" + (f" → {doble} − 9 = {aportacion}" if doble > 9 else ""))
            else:
                aportacion = d
                lineas.append(f"{d} → {d}")
            total += aportacion
        control = (10 - total % 10) % 10
        _exigir(_luhn_valido(cuerpo + str(control)), "luhn: el número completo no valida")
        instruccion = t(
            idioma,
            f"Calcula el dígito de control de Luhn que hay que añadir al final del identificador {cuerpo} para que el número "
            "completo sea válido.",
            f"Compute the Luhn check digit to append to the identifier {cuerpo} so that the full number is valid.",
        )
        pasos = t(
            idioma,
            "Luhn: recorriendo el cuerpo desde la derecha, se dobla el 1.º, 3.º, 5.º… dígito (restando 9 si pasa de 9), se "
            "suma todo y el dígito de control es lo que falta para llegar a un múltiplo de 10.",
            "Luhn: walking the payload from the right, double the 1st, 3rd, 5th… digit (subtracting 9 if above 9), add "
            "everything up, and the check digit is what is missing to reach a multiple of 10.",
        )
        pasos += "\n\n" + t(idioma, "Dígitos de derecha a izquierda:", "Digits from right to left:") + "\n" + _enumerar(lineas)
        pasos += f"\n\n{t(idioma, 'Suma', 'Sum')}: {total}. {t(idioma, 'Control', 'Check digit')}: (10 − {total} mod 10) mod 10 = (10 − {total % 10}) mod 10 = {control}."
        pasos += f"\n\n{_comprobacion(idioma)}: " + t(
            idioma,
            f"con el dígito añadido, {cuerpo}{control}, la suma de Luhn (ahora doblando desde el segundo por la derecha) es múltiplo de 10.",
            f"with the digit appended, {cuerpo}{control}, the Luhn sum (now doubling from the second digit on the right) is a multiple of 10.",
        )
        return Problema(instruccion, pasos, str(control), "checksums")
    if modo in ("xor", "suma"):
        octetos = [rng.randint(0, 255) for _ in range(rng.randint(4, 7))]
        hex_lista = " ".join(f"{b:02x}" for b in octetos)
        if modo == "xor":
            acumulado, lineas = 0, []
            for b in octetos:
                nuevo = acumulado ^ b
                lineas.append(f"{acumulado:02x} ⊕ {b:02x} = {_binario(acumulado, 8)} ⊕ {_binario(b, 8)} = {_binario(nuevo, 8)} = {nuevo:02x}")
                acumulado = nuevo
            resultado = acumulado
            instruccion = t(
                idioma,
                f"Un protocolo serie (como las sentencias NMEA) protege cada trama con el XOR de todos sus bytes. Calcula el "
                f"checksum de los bytes {hex_lista} (hexadecimal). Responde en hexadecimal con dos dígitos en minúsculas.",
                f"A serial protocol (like NMEA sentences) protects each frame with the XOR of all its bytes. Compute the "
                f"checksum of the bytes {hex_lista} (hexadecimal). Answer in hexadecimal with two lowercase digits.",
            )
            pasos = t(idioma, "XOR acumulado byte a byte, empezando en 00:", "Running XOR byte by byte, starting at 00:") + "\n\n" + _enumerar(lineas)
            pasos += f"\n\n{_comprobacion(idioma)}: " + t(
                idioma,
                f"el XOR de los bytes con el checksum añadido es 00 ({resultado:02x} ⊕ {resultado:02x} = 00), que es como lo valida el receptor.",
                f"the XOR of the bytes with the checksum appended is 00 ({resultado:02x} ⊕ {resultado:02x} = 00), which is how the receiver validates it.",
            )
        else:
            suma = sum(octetos)
            reducido = suma % 256
            resultado = (256 - reducido) % 256
            instruccion = t(
                idioma,
                f"Un registro Intel HEX usa como checksum el complemento a dos de la suma de todos sus bytes, módulo 256. "
                f"Calcula el checksum de los bytes {hex_lista} (hexadecimal). Responde en hexadecimal con dos dígitos en minúsculas.",
                f"An Intel HEX record uses as checksum the two's complement of the sum of all its bytes, modulo 256. Compute "
                f"the checksum of the bytes {hex_lista} (hexadecimal). Answer in hexadecimal with two lowercase digits.",
            )
            etiqueta = t(idioma, "Complemento a dos", "Two's complement")
            lineas = [
                f"{t(idioma, 'Suma en decimal', 'Decimal sum')}: {' + '.join(str(b) for b in octetos)} = {suma}.",
                f"{suma} mod 256 = {reducido} ({reducido:02x}).",
                f"{etiqueta}: (256 − {reducido}) mod 256 = {resultado} = {resultado:02x}.",
            ]
            pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {reducido} + {resultado} = {reducido + resultado}" + t(
                idioma, ", múltiplo de 256: la suma de todos los bytes con el checksum vale 00 módulo 256.", ", a multiple of 256: all bytes plus the checksum sum to 00 modulo 256."
            )
            _exigir((suma + resultado) % 256 == 0, "checksum: la suma con el control no es 0")
        return Problema(instruccion, pasos, f"{resultado:02x}", "checksums")
    digitos = [rng.randint(0, 9) for _ in range(9)]
    if digitos[0] == 0:
        digitos[0] = rng.randint(1, 9)
    productos = [d * (10 - i) for i, d in enumerate(digitos)]
    suma = sum(productos)
    control = (11 - suma % 11) % 11
    texto_control = "x" if control == 10 else str(control)
    _exigir((suma + control) % 11 == 0, "isbn: la suma ponderada con el control no es múltiplo de 11")
    instruccion = t(
        idioma,
        f"Calcula el dígito de control ISBN-10 de los nueve dígitos {''.join(map(str, digitos))}. Si el resultado es 10, "
        "responde con la letra x.",
        f"Compute the ISBN-10 check digit for the nine digits {''.join(map(str, digitos))}. If the result is 10, answer "
        "with the letter x.",
    )
    lineas = [f"{d} × {10 - i} = {p}" for i, (d, p) in enumerate(zip(digitos, productos))]
    pasos = t(
        idioma,
        "ISBN-10: se multiplican los nueve dígitos por 10, 9, …, 2, se suma y el control c cumple (suma + c) mod 11 = 0.",
        "ISBN-10: multiply the nine digits by 10, 9, …, 2, add them up, and the check digit c satisfies (sum + c) mod 11 = 0.",
    )
    pasos += "\n\n" + _enumerar(lineas)
    pasos += f"\n\n{t(idioma, 'Suma', 'Sum')}: {suma}; {suma} mod 11 = {suma % 11}; c = (11 − {suma % 11}) mod 11 = {control}" + (
        t(idioma, ", que se escribe como X.", ", written as X.") if control == 10 else "."
    )
    pasos += f"\n\n{_comprobacion(idioma)}: {suma} + {control} = {suma + control} = {(suma + control) // 11} × 11."
    return Problema(instruccion, pasos, texto_control, "checksums")


# --- 25. Memoria: páginas, tablas y alineación -----------------------------------------------------


def memoria(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("pagina", "offset", "paginas_necesarias", "entradas", "fragmentacion", "alineacion"))
    if modo in ("pagina", "offset"):
        tamano = rng.choice((1024, 2048, 4096, 8192, 16384))
        direccion = rng.randint(tamano, 1 << 20)
        pagina, desplazamiento = divmod(direccion, tamano)
        bits = tamano.bit_length() - 1
        en_hex = rng.random() < 0.5
        mostrada = f"0x{direccion:x}" if en_hex else str(direccion)
        objetivo = t(idioma, "el número de página", "the page number") if modo == "pagina" else t(idioma, "el desplazamiento dentro de la página", "the offset within the page")
        instruccion = t(
            idioma,
            f"Con páginas de {tamano} bytes, ¿cuál es {objetivo} de la dirección virtual {mostrada}? Responde en decimal.",
            f"With {tamano}-byte pages, what is {objetivo} of virtual address {mostrada}? Answer in decimal.",
        )
        lineas = []
        if en_hex:
            lineas.append(f"0x{direccion:x} = {direccion} " + t(idioma, "en decimal.", "in decimal."))
        lineas += [
            t(
                idioma,
                f"{tamano} = 2^{bits}, así que los {bits} bits bajos son el desplazamiento y el resto el número de página.",
                f"{tamano} = 2^{bits}, so the low {bits} bits are the offset and the remaining bits the page number.",
            ),
            f"{direccion} ÷ {tamano} = {pagina}, {t(idioma, 'resto', 'remainder')} {desplazamiento}.",
        ]
        respuesta = pagina if modo == "pagina" else desplazamiento
        comprobacion = f"{pagina} × {tamano} + {desplazamiento} = {direccion}."
    elif modo == "paginas_necesarias":
        proceso = rng.randint(5, 20000)
        pagina_kib = rng.choice((4, 8, 16, 64))
        paginas = -(-proceso // pagina_kib)
        if proceso % pagina_kib == 0:
            return None
        instruccion = t(
            idioma,
            f"Un proceso ocupa {proceso} KiB y las páginas son de {pagina_kib} KiB. ¿Cuántas páginas necesita como mínimo?",
            f"A process takes {proceso} KiB and pages are {pagina_kib} KiB. How many pages does it need at minimum?",
        )
        lineas = [
            f"{proceso} ÷ {pagina_kib} = {proceso // pagina_kib}, {t(idioma, 'resto', 'remainder')} {proceso % pagina_kib}.",
            t(
                idioma,
                f"El resto no cabe en las {proceso // pagina_kib} páginas completas: hace falta una más, {paginas}.",
                f"The remainder does not fit in the {proceso // pagina_kib} full pages: one more is needed, {paginas}.",
            ),
        ]
        respuesta = paginas
        comprobacion = f"{paginas} × {pagina_kib} = {paginas * pagina_kib} ≥ {proceso} > {(paginas - 1) * pagina_kib} = {paginas - 1} × {pagina_kib}."
    elif modo == "entradas":
        bits = rng.choice((16, 20, 24, 32))
        tamano = rng.choice((1024, 4096, 8192, 65536))
        bits_offset = tamano.bit_length() - 1
        if bits_offset >= bits - 2:
            return None
        entradas = 1 << (bits - bits_offset)
        instruccion = t(
            idioma,
            f"Direcciones virtuales de {bits} bits y páginas de {tamano} bytes. ¿Cuántas entradas tiene una tabla de páginas "
            "de un solo nivel que cubra todo el espacio?",
            f"{bits}-bit virtual addresses and {tamano}-byte pages. How many entries does a single-level page table "
            "covering the whole address space have?",
        )
        lineas = [
            f"{tamano} = 2^{bits_offset} → {bits_offset} " + t(idioma, "bits de desplazamiento.", "offset bits."),
            f"{t(idioma, 'Bits de número de página', 'Page-number bits')}: {bits} − {bits_offset} = {bits - bits_offset}.",
            f"{t(idioma, 'Entradas', 'Entries')}: 2^{bits - bits_offset} = {entradas}.",
        ]
        respuesta = entradas
        comprobacion = f"{entradas} × {tamano} = {entradas * tamano} = 2^{bits}" + t(idioma, " bytes, todo el espacio.", " bytes, the whole space.")
    elif modo == "fragmentacion":
        tamano = rng.choice((1024, 2048, 4096, 8192))
        proceso = rng.randint(tamano + 1, 400000)
        sobrante = (tamano - proceso % tamano) % tamano
        if sobrante == 0:
            return None
        paginas = -(-proceso // tamano)
        instruccion = t(
            idioma,
            f"Un proceso de {proceso} bytes se carga en páginas de {tamano} bytes. ¿Cuántos bytes se desperdician por "
            "fragmentación interna en su última página?",
            f"A {proceso}-byte process is loaded into {tamano}-byte pages. How many bytes are wasted to internal "
            "fragmentation in its last page?",
        )
        lineas = [
            f"{proceso} ÷ {tamano} = {proceso // tamano}, {t(idioma, 'resto', 'remainder')} {proceso % tamano}: " + t(idioma, f"la última página solo usa {proceso % tamano} bytes.", f"the last page only uses {proceso % tamano} bytes."),
            f"{tamano} − {proceso % tamano} = {sobrante}.",
        ]
        respuesta = sobrante
        comprobacion = f"{paginas} × {tamano} − {proceso} = {paginas * tamano} − {proceso} = {sobrante}."
    else:
        alineacion = rng.choice((4, 8, 16, 64, 256, 4096))
        x = rng.randint(1, 100000)
        if x % alineacion == 0:
            return None
        siguiente = -(-x // alineacion) * alineacion
        instruccion = t(
            idioma,
            f"Un asignador debe devolver direcciones alineadas a {alineacion} bytes. Si el siguiente byte libre está en la "
            f"dirección {x}, ¿qué dirección devuelve (la primera ≥ {x} que sea múltiplo de {alineacion})?",
            f"An allocator must return addresses aligned to {alineacion} bytes. If the next free byte is at address {x}, "
            f"which address does it return (the first ≥ {x} that is a multiple of {alineacion})?",
        )
        lineas = [
            f"{x} mod {alineacion} = {x % alineacion}.",
            t(
                idioma,
                f"Faltan {alineacion} − {x % alineacion} = {alineacion - x % alineacion} bytes hasta el siguiente múltiplo: {x} + {alineacion - x % alineacion} = {siguiente}.",
                f"{alineacion} − {x % alineacion} = {alineacion - x % alineacion} bytes are missing to the next multiple: {x} + {alineacion - x % alineacion} = {siguiente}.",
            ),
            t(
                idioma,
                f"Con bits: ({x} + {alineacion - 1}) AND NOT {alineacion - 1} = {x + alineacion - 1} AND NOT {alineacion - 1} = {(x + alineacion - 1) & ~(alineacion - 1)}.",
                f"With bits: ({x} + {alineacion - 1}) AND NOT {alineacion - 1} = {x + alineacion - 1} AND NOT {alineacion - 1} = {(x + alineacion - 1) & ~(alineacion - 1)}.",
            ),
        ]
        _exigir((x + alineacion - 1) & ~(alineacion - 1) == siguiente, "alineación: el truco de bits discrepa")
        respuesta = siguiente
        comprobacion = f"{siguiente} ÷ {alineacion} = {siguiente // alineacion} " + t(idioma, "exacto, y", "exactly, and") + f" {siguiente} − {x} = {siguiente - x} < {alineacion}."
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "memoria")


# --- 26. Electrónica básica ------------------------------------------------------------------------

E12 = (10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82)
PARES_PARALELO = ((6, 3), (10, 10), (12, 6), (20, 5), (30, 60), (12, 4), (15, 10), (40, 10), (60, 30), (90, 45), (100, 100), (300, 600), (220, 220), (470, 470))


def _siguiente_e12(valor: Fraction) -> int:
    decada = 1
    while Fraction(E12[-1] * decada) < valor:
        decada *= 10
    for base in E12:
        if Fraction(base * decada) >= valor:
            return base * decada
    return E12[0] * decada * 10


def electronica(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("ohm", "serie", "paralelo", "divisor", "led", "potencia", "rc", "condensadores"))
    if modo == "ohm":
        tension = Fraction(rng.choice(("3.3", "5", "9", "12", "24")))
        resistencia = rng.choice(E12) * rng.choice((10, 100, 1000))
        corriente_ma = tension / resistencia * 1000
        respuesta = redondeo_seguro(corriente_ma, 2)
        if respuesta is None:
            return None
        instruccion = t(
            idioma,
            f"Una resistencia de {resistencia} Ω se conecta a {_num(tension)} V. ¿Qué corriente circula, en mA? Redondea a dos decimales.",
            f"A {resistencia} Ω resistor is connected across {_num(tension)} V. What current flows, in mA? Round to two decimals.",
        )
        lineas = [
            t(idioma, "Ley de Ohm: I = V / R.", "Ohm's law: I = V / R."),
            f"I = {_num(tension)} / {resistencia} = {redondear(tension / resistencia, 5)} A.",
            f"× 1000 → {respuesta} mA.",
        ]
        comprobacion = f"{respuesta} mA × {resistencia} Ω = {redondear(Fraction(respuesta) * resistencia / 1000, 2)} V ≈ {_num(tension)} V."
    elif modo == "serie":
        valores = [rng.choice(E12) * rng.choice((10, 100)) for _ in range(rng.randint(3, 4))]
        total = sum(valores)
        instruccion = t(
            idioma,
            f"Resistencias de {', '.join(str(v) for v in valores)} Ω en serie. ¿Resistencia equivalente en Ω?",
            f"Resistors of {', '.join(str(v) for v in valores)} Ω in series. Equivalent resistance in Ω?",
        )
        lineas = [t(idioma, "En serie las resistencias se suman (la misma corriente atraviesa todas).", "In series, resistances add (the same current flows through all)."), f"{' + '.join(map(str, valores))} = {total}."]
        respuesta = str(total)
        comprobacion = t(idioma, f"el total supera a la mayor ({max(valores)} Ω), como debe ser en serie.", f"the total exceeds the largest one ({max(valores)} Ω), as it must in series.")
    elif modo == "paralelo":
        r1, r2 = rng.choice(PARES_PARALELO)
        escala = rng.choice((1, 10))
        r1, r2 = r1 * escala, r2 * escala
        equivalente = Fraction(r1 * r2, r1 + r2)
        respuesta = exacto(equivalente)
        if respuesta is None or len(respuesta.split(".")[-1]) > 1 and "." in respuesta:
            return None
        instruccion = t(
            idioma,
            f"Resistencias de {r1} Ω y {r2} Ω en paralelo. ¿Resistencia equivalente en Ω?",
            f"Resistors of {r1} Ω and {r2} Ω in parallel. Equivalent resistance in Ω?",
        )
        lineas = [
            t(idioma, "Dos en paralelo: R = R1·R2 / (R1 + R2) (producto partido por suma).", "Two in parallel: R = R1·R2 / (R1 + R2) (product over sum)."),
            f"{r1} × {r2} = {r1 * r2}; {r1} + {r2} = {r1 + r2}; {r1 * r2} / {r1 + r2} = {respuesta}.",
        ]
        comprobacion = t(idioma, f"el resultado es menor que la menor de las dos ({min(r1, r2)} Ω), como siempre en paralelo.", f"the result is below the smaller of the two ({min(r1, r2)} Ω), as always in parallel.")
    elif modo == "divisor":
        vin = Fraction(rng.choice(("5", "9", "12", "24")))
        r1, r2 = rng.choice(((1000, 1000), (2000, 1000), (1000, 2000), (3000, 1000), (4700, 4700), (10000, 10000), (2200, 1000), (1000, 3000), (9000, 1000), (8200, 1800), (4700, 1000)))
        vout = vin * r2 / (r1 + r2)
        respuesta = redondeo_seguro(vout, 2)
        if respuesta is None:
            return None
        instruccion = t(
            idioma,
            f"Divisor de tensión: {_num(vin)} V de entrada, R1 = {r1} Ω arriba y R2 = {r2} Ω abajo (la salida se toma entre "
            "R1 y R2, sin carga). ¿Tensión de salida en V? Redondea a dos decimales.",
            f"Voltage divider: {_num(vin)} V input, R1 = {r1} Ω on top and R2 = {r2} Ω at the bottom (output taken between "
            "R1 and R2, unloaded). Output voltage in V? Round to two decimals.",
        )
        lineas = [
            "Vout = Vin × R2 / (R1 + R2).",
            f"R1 + R2 = {r1 + r2}; R2 / (R1 + R2) = {r2} / {r1 + r2} = {redondear(Fraction(r2, r1 + r2), 4)}.",
            f"Vout = {_num(vin)} × {redondear(Fraction(r2, r1 + r2), 4)} ≈ {respuesta} V.",
        ]
        comprobacion = t(
            idioma,
            f"la corriente es {_num(vin)} / {r1 + r2} = {redondear(vin / (r1 + r2) * 1000, 3)} mA y por R2 cae {redondear(vin / (r1 + r2) * r2, 3)} V, lo mismo.",
            f"the current is {_num(vin)} / {r1 + r2} = {redondear(vin / (r1 + r2) * 1000, 3)} mA and R2 drops {redondear(vin / (r1 + r2) * r2, 3)} V, the same.",
        )
    elif modo == "led":
        vs = Fraction(rng.choice(("3.3", "5", "9", "12")))
        vf = Fraction(rng.choice(("1.8", "2.0", "2.2", "3.0", "3.3")))
        if vf >= vs - Fraction(1, 2):
            return None
        corriente_ma = rng.choice((5, 10, 15, 20))
        resistencia = (vs - vf) / Fraction(corriente_ma, 1000)
        pedir_e12 = rng.random() < 0.5
        if pedir_e12:
            respuesta = str(_siguiente_e12(resistencia))
            pregunta = t(idioma, "¿Qué valor normalizado de la serie E12 (igual o inmediatamente superior al calculado) hay que usar?", "Which E12 standard value (equal to or just above the computed one) should be used?")
        else:
            respuesta = redondeo_seguro(resistencia, 1)
            if respuesta is None:
                return None
            pregunta = t(idioma, "¿Qué resistencia en Ω hace falta? Redondea a un decimal.", "What resistance in Ω is needed? Round to one decimal.")
        instruccion = t(
            idioma,
            f"Un LED con caída de {_num(vf)} V debe funcionar a {corriente_ma} mA desde {_num(vs)} V. {pregunta}",
            f"An LED with a {_num(vf)} V forward drop must run at {corriente_ma} mA from {_num(vs)} V. {pregunta}",
        )
        lineas = [
            t(idioma, f"La resistencia absorbe lo que sobra: {_num(vs)} − {_num(vf)} = {_num(vs - vf)} V.", f"The resistor takes the leftover voltage: {_num(vs)} − {_num(vf)} = {_num(vs - vf)} V."),
            f"R = {_num(vs - vf)} / {_num(Fraction(corriente_ma, 1000))} = {redondear(resistencia, 1)} Ω.",
        ]
        if pedir_e12:
            lineas.append(t(idioma, f"El valor E12 igual o superior más cercano es {respuesta} Ω (con uno menor la corriente superaría {corriente_ma} mA).", f"The nearest E12 value equal or above is {respuesta} Ω (a smaller one would push the current above {corriente_ma} mA)."))
        comprobacion = t(
            idioma,
            f"con {respuesta} Ω la corriente es {_num(vs - vf)} / {respuesta} ≈ {redondear((vs - vf) / Fraction(respuesta) * 1000, 2)} mA.",
            f"with {respuesta} Ω the current is {_num(vs - vf)} / {respuesta} ≈ {redondear((vs - vf) / Fraction(respuesta) * 1000, 2)} mA.",
        )
    elif modo == "potencia":
        tension = Fraction(rng.choice(("3.3", "5", "9", "12", "24")))
        resistencia = rng.choice(E12) * rng.choice((1, 10, 100))
        potencia = tension * tension / resistencia
        respuesta = redondeo_seguro(potencia, 3)
        if respuesta is None:
            return None
        instruccion = t(
            idioma,
            f"¿Qué potencia disipa, en W, una resistencia de {resistencia} Ω conectada a {_num(tension)} V? Redondea a tres decimales.",
            f"How much power, in W, does a {resistencia} Ω resistor dissipate when connected to {_num(tension)} V? Round to three decimals.",
        )
        lineas = [
            "P = V² / R.",
            f"{_num(tension)}² = {_num(tension * tension)}; / {resistencia} ≈ {respuesta} W.",
        ]
        comprobacion = t(
            idioma,
            f"I = V / R = {redondear(tension / resistencia, 4)} A y P = V × I = {_num(tension)} × {redondear(tension / resistencia, 4)} ≈ {redondear(tension * redondear_fraccion(tension / resistencia, 4), 3)} W.",
            f"I = V / R = {redondear(tension / resistencia, 4)} A and P = V × I = {_num(tension)} × {redondear(tension / resistencia, 4)} ≈ {redondear(tension * redondear_fraccion(tension / resistencia, 4), 3)} W.",
        )
    elif modo == "rc":
        r_kohm = Fraction(rng.choice(("1", "2.2", "4.7", "10", "22", "47", "100")))
        c_uf = Fraction(rng.choice(("0.1", "0.22", "0.47", "1", "2.2", "10", "100")))
        tau_ms = r_kohm * c_uf
        respuesta = exacto(tau_ms)
        instruccion = t(
            idioma,
            f"Circuito RC con R = {_num(r_kohm)} kΩ y C = {_num(c_uf)} µF. ¿Cuál es la constante de tiempo τ en ms?",
            f"RC circuit with R = {_num(r_kohm)} kΩ and C = {_num(c_uf)} µF. What is the time constant τ in ms?",
        )
        lineas = [
            t(idioma, "τ = R × C. Con R en kΩ (10^3) y C en µF (10^-6) el producto sale directamente en ms (10^-3).", "τ = R × C. With R in kΩ (10^3) and C in µF (10^-6) the product comes out directly in ms (10^-3)."),
            f"{_num(r_kohm)} × {_num(c_uf)} = {respuesta} ms.",
        ]
        comprobacion = t(
            idioma,
            f"en unidades base: {_num(r_kohm * 1000)} Ω × {_num(c_uf / 10**6)} F = {_num(tau_ms / 1000)} s = {respuesta} ms; a los {respuesta} ms el condensador alcanza el 63 % de la tensión final.",
            f"in base units: {_num(r_kohm * 1000)} Ω × {_num(c_uf / 10**6)} F = {_num(tau_ms / 1000)} s = {respuesta} ms; after {respuesta} ms the capacitor reaches 63 % of the final voltage.",
        )
    else:
        valores = [Fraction(rng.choice(("1", "2.2", "4.7", "10", "22", "47", "100"))) for _ in range(rng.randint(2, 3))]
        en_serie = rng.random() < 0.5 and len(valores) == 2
        if en_serie:
            equivalente = valores[0] * valores[1] / (valores[0] + valores[1])
            respuesta = redondeo_seguro(equivalente, 2)
            if respuesta is None:
                return None
            instruccion = t(
                idioma,
                f"Condensadores de {_num(valores[0])} µF y {_num(valores[1])} µF en serie. ¿Capacidad equivalente en µF? Redondea a dos decimales.",
                f"Capacitors of {_num(valores[0])} µF and {_num(valores[1])} µF in series. Equivalent capacitance in µF? Round to two decimals.",
            )
            lineas = [
                t(idioma, "Los condensadores se combinan al revés que las resistencias: en serie, C = C1·C2 / (C1 + C2).", "Capacitors combine the opposite way to resistors: in series, C = C1·C2 / (C1 + C2)."),
                f"{_num(valores[0])} × {_num(valores[1])} = {_num(valores[0] * valores[1])}; {_num(valores[0])} + {_num(valores[1])} = {_num(valores[0] + valores[1])}; " + t(idioma, "cociente", "quotient") + f" ≈ {respuesta}.",
            ]
            comprobacion = t(idioma, f"el resultado es menor que el menor de los dos ({_num(min(valores))} µF).", f"the result is below the smaller of the two ({_num(min(valores))} µF).")
        else:
            equivalente = sum(valores)
            respuesta = exacto(equivalente)
            instruccion = t(
                idioma,
                f"Condensadores de {', '.join(exacto(v) for v in valores)} µF en paralelo. ¿Capacidad equivalente en µF?",
                f"Capacitors of {', '.join(exacto(v) for v in valores)} µF in parallel. Equivalent capacitance in µF?",
            )
            lineas = [
                t(idioma, "En paralelo las capacidades se suman (las placas se suman).", "In parallel, capacitances add (the plates add up)."),
                f"{' + '.join(exacto(v) for v in valores)} = {respuesta}.",
            ]
            comprobacion = t(idioma, f"el total supera al mayor ({_num(max(valores))} µF).", f"the total exceeds the largest one ({_num(max(valores))} µF).")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "electronica")


def redondear_fraccion(valor: Fraction, decimales: int) -> Fraction:
    return Fraction(redondear(valor, decimales))


# --- 27. Microcontroladores ------------------------------------------------------------------------

TIPOS_EMBEBIDOS = (("uint8_t", 1), ("int16_t", 2), ("uint32_t", 4), ("float", 4), ("double", 8), ("int64_t", 8))


def microcontrolador(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("timer_top", "timer_f", "uart_bytes", "uart_tiempo", "adc_lectura", "adc_lsb", "ciclo", "ciclos", "array", "pwm"))
    if modo in ("timer_top", "timer_f"):
        f_cpu = rng.choice((8, 16, 20))
        prescaler = rng.choice((8, 64, 256, 1024))
        objetivo = rng.choice((1, 2, 4, 5, 10, 50, 100, 125, 200, 250, 500, 1000, 2000, 4000))
        top = Fraction(f_cpu * 10**6, prescaler * objetivo) - 1
        if top.denominator != 1 or not 1 <= top <= 65535:
            return None
        top = int(top)
        if modo == "timer_top":
            instruccion = t(
                idioma,
                f"Un temporizador de 16 bits corre a {f_cpu} MHz con prescaler {prescaler} y reinicia la cuenta al llegar a TOP "
                f"(cuenta de 0 a TOP, TOP + 1 ticks por periodo). ¿Qué TOP da una frecuencia de {objetivo} Hz exactos?",
                f"A 16-bit timer runs at {f_cpu} MHz with prescaler {prescaler} and resets when it reaches TOP (counting 0 to "
                f"TOP, TOP + 1 ticks per period). Which TOP gives exactly {objetivo} Hz?",
            )
            lineas = [
                f"{t(idioma, 'Frecuencia de tick', 'Tick frequency')}: {f_cpu} MHz / {prescaler} = {_num(Fraction(f_cpu * 10**6, prescaler))} Hz.",
                f"{t(idioma, 'Ticks por periodo', 'Ticks per period')}: {_num(Fraction(f_cpu * 10**6, prescaler))} / {objetivo} = {top + 1}.",
                f"TOP = {top + 1} − 1 = {top} (" + t(idioma, "cabe en 16 bits", "fits in 16 bits") + ").",
            ]
            respuesta = top
            comprobacion = f"{f_cpu} × 10^6 / ({prescaler} × ({top} + 1)) = {objetivo} Hz."
        else:
            instruccion = t(
                idioma,
                f"Un temporizador corre a {f_cpu} MHz con prescaler {prescaler} y cuenta de 0 a TOP = {top} antes de reiniciar "
                "(TOP + 1 ticks por periodo). ¿Qué frecuencia en Hz tiene el desbordamiento?",
                f"A timer runs at {f_cpu} MHz with prescaler {prescaler} and counts from 0 to TOP = {top} before resetting "
                "(TOP + 1 ticks per period). What is the overflow frequency in Hz?",
            )
            lineas = [
                f"{t(idioma, 'Frecuencia de tick', 'Tick frequency')}: {f_cpu} MHz / {prescaler} = {_num(Fraction(f_cpu * 10**6, prescaler))} Hz.",
                f"{t(idioma, 'Periodo', 'Period')}: {top} + 1 = {top + 1} ticks.",
                f"f = {_num(Fraction(f_cpu * 10**6, prescaler))} / {top + 1} = {objetivo} Hz.",
            ]
            respuesta = objetivo
            comprobacion = f"{objetivo} × {top + 1} × {prescaler} = {objetivo * (top + 1) * prescaler} = {f_cpu} × 10^6."
    elif modo in ("uart_bytes", "uart_tiempo"):
        baudios = rng.choice((9600, 19200, 38400, 57600, 115200))
        if modo == "uart_bytes":
            instruccion = t(
                idioma,
                f"Un UART a {baudios} baudios con formato 8N1 (1 bit de inicio, 8 de datos, sin paridad, 1 de parada). ¿Cuántos "
                "bytes por segundo puede transmitir como máximo?",
                f"A UART at {baudios} baud with 8N1 framing (1 start bit, 8 data bits, no parity, 1 stop bit). How many bytes "
                "per second can it transmit at most?",
            )
            lineas = [
                t(idioma, "Cada byte ocupa 1 + 8 + 1 = 10 bits en la línea.", "Each byte takes 1 + 8 + 1 = 10 bits on the wire."),
                f"{baudios} / 10 = {baudios // 10} bytes/s.",
            ]
            respuesta = baudios // 10
            comprobacion = t(idioma, f"solo el 80 % de los bits son datos: {baudios} × 0.8 / 8 = {baudios // 10}.", f"only 80 % of the bits are data: {baudios} × 0.8 / 8 = {baudios // 10}.")
        else:
            n = rng.randint(16, 2000)
            ms = Fraction(n * 10 * 1000, baudios)
            texto_ms = redondeo_seguro(ms, 2)
            if texto_ms is None:
                return None
            instruccion = t(
                idioma,
                f"¿Cuántos milisegundos tarda un UART a {baudios} baudios (8N1, 10 bits por byte) en enviar una trama de {n} "
                "bytes? Redondea a dos decimales.",
                f"How many milliseconds does a UART at {baudios} baud (8N1, 10 bits per byte) take to send a {n}-byte frame? "
                "Round to two decimals.",
            )
            lineas = [
                f"{n} × 10 = {n * 10} bits.",
                f"{n * 10} / {baudios} = {redondear(Fraction(n * 10, baudios), 5)} s = {texto_ms} ms.",
            ]
            respuesta = texto_ms
            comprobacion = t(idioma, f"a {baudios // 10} bytes/s, {n} bytes tardan {n} / {baudios // 10} ≈ {redondear(Fraction(n, baudios // 10), 4)} s.", f"at {baudios // 10} bytes/s, {n} bytes take {n} / {baudios // 10} ≈ {redondear(Fraction(n, baudios // 10), 4)} s.")
    elif modo in ("adc_lectura", "adc_lsb"):
        bits = rng.choice((8, 10, 12))
        vref = Fraction(rng.choice(("3.3", "5", "4.096")))
        niveles = 1 << bits
        lsb = vref / niveles
        if modo == "adc_lectura":
            tension = Fraction(rng.choice(("0.5", "1", "1.25", "1.5", "2", "2.5", "3")))
            if tension >= vref:
                return None
            lectura = math.floor(tension / lsb)
            instruccion = t(
                idioma,
                f"Un ADC de {bits} bits con referencia {_num(vref)} V mide {_num(tension)} V. ¿Qué valor entero devuelve "
                "(truncando hacia abajo)?",
                f"A {bits}-bit ADC with a {_num(vref)} V reference measures {_num(tension)} V. Which integer value does it "
                "return (truncating down)?",
            )
            lineas = [
                f"{t(idioma, 'Niveles', 'Levels')}: 2^{bits} = {niveles}; LSB = {_num(vref)} / {niveles} = {redondear(lsb * 1000, 4)} mV.",
                f"{_num(tension)} / {redondear(lsb, 7)} = {redondear(tension / lsb, 3)} → {t(idioma, 'truncado', 'truncated')}: {lectura}.",
            ]
            respuesta = lectura
            comprobacion = f"{lectura} × LSB = {redondear(lectura * lsb, 4)} V ≤ {_num(tension)} V < {redondear((lectura + 1) * lsb, 4)} V = {lectura + 1} × LSB."
        else:
            texto = redondeo_seguro(lsb * 1000, 3)
            if texto is None:
                return None
            instruccion = t(
                idioma,
                f"¿Cuántos mV representa un paso (1 LSB) de un ADC de {bits} bits con referencia {_num(vref)} V? Redondea a tres decimales.",
                f"How many mV does one step (1 LSB) of a {bits}-bit ADC with a {_num(vref)} V reference represent? Round to three decimals.",
            )
            lineas = [f"2^{bits} = {niveles} " + t(idioma, "niveles.", "levels."), f"{_num(vref)} V / {niveles} = {redondear(lsb, 7)} V ≈ {texto} mV."]
            respuesta = texto
            comprobacion = f"{texto} mV × {niveles} ≈ {redondear(Fraction(texto) * niveles / 1000, 3)} V ≈ {_num(vref)} V."
    elif modo in ("ciclo", "ciclos"):
        f_mhz = rng.choice((1, 2, 4, 8, 12, 16, 20, 24, 48, 72, 80, 100, 168))
        if modo == "ciclo":
            ns = Fraction(1000, f_mhz)
            texto = redondeo_seguro(ns, 2)
            if texto is None:
                return None
            instruccion = t(idioma, f"¿Cuánto dura un ciclo de reloj, en ns, a {f_mhz} MHz? Redondea a dos decimales.", f"How long is one clock cycle, in ns, at {f_mhz} MHz? Round to two decimals.")
            lineas = [f"T = 1 / f = 1 / ({f_mhz} × 10^6) s = 1000 / {f_mhz} ns.", f"1000 / {f_mhz} ≈ {texto} ns."]
            respuesta = texto
            comprobacion = f"{texto} ns × {f_mhz} × 10^6 ≈ {redondear(Fraction(texto) * f_mhz / 1000, 3)} s, " + t(
                idioma, "es decir, un segundo entero de reloj.", "that is, one full second of clock."
            )
        else:
            microsegundos = rng.choice((1, 2, 5, 10, 20, 50, 100))
            ciclos = f_mhz * microsegundos
            instruccion = t(idioma, f"A {f_mhz} MHz, ¿cuántos ciclos de reloj hay en {microsegundos} µs?", f"At {f_mhz} MHz, how many clock cycles are there in {microsegundos} µs?")
            lineas = [f"{f_mhz} MHz = {f_mhz} " + t(idioma, "ciclos por µs.", "cycles per µs."), f"{f_mhz} × {microsegundos} = {ciclos}."]
            respuesta = ciclos
            comprobacion = f"{ciclos} / ({f_mhz} × 10^6) = {_num(Fraction(ciclos, f_mhz * 10**6))} s = {microsegundos} µs."
    elif modo == "array":
        tipo, tamano = rng.choice(TIPOS_EMBEBIDOS)
        if rng.random() < 0.5:
            n = rng.randint(16, 2000)
            instruccion = t(idioma, f"¿Cuántos bytes de SRAM ocupa `{tipo} buf[{n}];`?", f"How many bytes of SRAM does `{tipo} buf[{n}];` take?")
            lineas = [f"sizeof({tipo}) = {tamano}.", f"{n} × {tamano} = {n * tamano}."]
            respuesta = n * tamano
            comprobacion = f"{n * tamano} / {tamano} = {n} " + t(idioma, "elementos.", "elements.")
        else:
            kib = rng.choice((1, 2, 4, 8, 16, 32))
            respuesta = kib * 1024 // tamano
            instruccion = t(idioma, f"En un microcontrolador con {kib} KiB de SRAM, ¿cuántos elementos `{tipo}` caben como máximo si se dedica toda la SRAM a un solo array?", f"On a microcontroller with {kib} KiB of SRAM, how many `{tipo}` elements fit at most if all the SRAM holds a single array?")
            lineas = [f"{kib} KiB = {kib} × 1024 = {kib * 1024} bytes.", f"sizeof({tipo}) = {tamano}; {kib * 1024} / {tamano} = {respuesta}."]
            comprobacion = f"{respuesta} × {tamano} = {respuesta * tamano} = {kib * 1024}."
    else:
        if rng.random() < 0.5:
            valor = rng.randint(1, 254)
            ciclo = Fraction(valor * 100, 255)
            texto = redondeo_seguro(ciclo, 1)
            if texto is None:
                return None
            instruccion = t(idioma, f"Un PWM de 8 bits recibe el valor {valor} (0 = apagado, 255 = siempre encendido). ¿Qué ciclo de trabajo en % representa? Redondea a un decimal.", f"An 8-bit PWM receives the value {valor} (0 = off, 255 = always on). Which duty cycle in % does it represent? Round to one decimal.")
            lineas = [f"{valor} / 255 = {redondear(Fraction(valor, 255), 4)}.", f"× 100 ≈ {texto} %."]
            respuesta = texto
            comprobacion = f"{texto} % " + t(idioma, "de 255 son", "of 255 is") + f" ≈ {redondear(Fraction(texto) * 255 / 100, 1)}."
        else:
            frecuencia = rng.choice((50, 100, 200, 400, 490, 500, 1000, 2000, 25000))
            periodo = Fraction(10**6, frecuencia)
            texto = redondeo_seguro(periodo, 2)
            if texto is None:
                return None
            instruccion = t(idioma, f"¿Cuál es el periodo, en µs, de una señal PWM de {frecuencia} Hz? Redondea a dos decimales.", f"What is the period, in µs, of a {frecuencia} Hz PWM signal? Round to two decimals.")
            lineas = [f"T = 1 / {frecuencia} s = 10^6 / {frecuencia} µs.", f"10^6 / {frecuencia} ≈ {texto} µs."]
            respuesta = texto
            comprobacion = f"{texto} µs × {frecuencia} ≈ {redondear(Fraction(texto) * frecuencia / 10**6, 3)} s."
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "microcontrolador")


# --- 28. Codificación: Base64, UTF-8 y bits --------------------------------------------------------

PIEZAS_UTF8 = (
    ("ascii", ("data", "log", "server", "ok", "id", "test", "v2")),
    ("dos", ("señal", "año", "camión", "más", "rápido", "código", "versión", "über")),
    ("tres", ("€", "£", "©", "→", "日本", "漢字", "東京", "✓")),
    ("cuatro", ("🚀", "😀", "✅", "🔧", "🐍")),
)


def codificacion(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("base64", "relleno", "utf8", "bits"))
    if modo in ("base64", "relleno"):
        n = rng.randint(1, 300)
        grupos = -(-n // 3)
        relleno = (3 - n % 3) % 3
        if modo == "base64":
            instruccion = t(idioma, f"¿Cuántos caracteres ocupa la codificación Base64 (con relleno `=`) de {n} bytes?", f"How many characters does the Base64 encoding (with `=` padding) of {n} bytes take?")
            lineas = [
                t(idioma, "Base64 convierte cada grupo de 3 bytes (24 bits) en 4 caracteres de 6 bits; el último grupo se completa con `=`.", "Base64 turns each group of 3 bytes (24 bits) into 4 six-bit characters; the last group is completed with `=`."),
                f"⌈{n} / 3⌉ = {grupos} " + t(idioma, "grupos.", "groups."),
                f"{grupos} × 4 = {grupos * 4}.",
            ]
            respuesta = grupos * 4
            comprobacion = t(idioma, f"la salida crece un 33 %: {n} × 4/3 ≈ {redondear(Fraction(n * 4, 3), 1)}, redondeado a múltiplo de 4 → {grupos * 4}.", f"the output grows by 33 %: {n} × 4/3 ≈ {redondear(Fraction(n * 4, 3), 1)}, rounded up to a multiple of 4 → {grupos * 4}.")
        else:
            if relleno == 0 and rng.random() < 0.6:
                return None
            instruccion = t(idioma, f"¿Cuántos caracteres `=` de relleno lleva la codificación Base64 de {n} bytes?", f"How many `=` padding characters does the Base64 encoding of {n} bytes have?")
            lineas = [
                f"{n} mod 3 = {n % 3}: " + t(idioma, f"el último grupo tiene {n % 3 or 3} byte(s).", f"the last group has {n % 3 or 3} byte(s)."),
                t(idioma, "Grupo completo → sin relleno; 2 bytes → un `=`; 1 byte → dos `=`.", "Full group → no padding; 2 bytes → one `=`; 1 byte → two `=`.") + f" → {relleno}.",
            ]
            respuesta = relleno
            comprobacion = f"({n} + {relleno}) mod 3 = {(n + relleno) % 3}: " + t(idioma, "con el relleno los bytes se completan a múltiplo de 3.", "with the padding the bytes round up to a multiple of 3.")
    elif modo == "utf8":
        piezas = [rng.choice(rng.choice(PIEZAS_UTF8)[1]) for _ in range(rng.randint(3, 5))]
        texto = " ".join(piezas)
        if len(texto.encode()) == len(texto):
            return None
        por_byte: dict[int, list[str]] = {1: [], 2: [], 3: [], 4: []}
        for caracter in texto:
            por_byte[len(caracter.encode())].append(caracter if caracter != " " else "␣")
        total = len(texto.encode())
        pedir_bytes = rng.random() < 0.7
        instruccion = t(
            idioma,
            f"¿Cuántos {'bytes ocupa en UTF-8' if pedir_bytes else 'puntos de código (caracteres, lo que devuelve `len` en Python) tiene'} la cadena \"{texto}\"?",
            f"How many {'bytes does the string take in UTF-8' if pedir_bytes else 'code points (characters, what Python `len` returns) does the string have'}: \"{texto}\"?",
        )
        lineas = [
            f"{t(idioma, 'ASCII (1 byte)', 'ASCII (1 byte)')}: {len(por_byte[1])} → {len(por_byte[1])} B ({', '.join(por_byte[1])})" if por_byte[1] else t(idioma, "ASCII (1 byte): ninguno.", "ASCII (1 byte): none."),
        ]
        for bytes_por_caracter, rango in ((2, "U+0080–U+07FF"), (3, "U+0800–U+FFFF"), (4, "≥ U+10000")):
            if por_byte[bytes_por_caracter]:
                lineas.append(f"{bytes_por_caracter} bytes ({rango}): {len(por_byte[bytes_por_caracter])} → {len(por_byte[bytes_por_caracter]) * bytes_por_caracter} B ({', '.join(por_byte[bytes_por_caracter])})")
        suma = " + ".join(f"{len(v)} × {k}" for k, v in por_byte.items() if v)
        if pedir_bytes:
            lineas.append(f"{t(idioma, 'Total', 'Total')}: {suma} = {total} B.")
            respuesta = total
            comprobacion = t(idioma, f"la cadena tiene {len(texto)} puntos de código y {total} bytes; {total} ≥ {len(texto)} porque ningún carácter ocupa menos de 1 byte.", f"the string has {len(texto)} code points and {total} bytes; {total} ≥ {len(texto)} because no character takes less than 1 byte.")
        else:
            lineas.append(f"{t(idioma, 'Puntos de código', 'Code points')}: {' + '.join(str(len(v)) for v in por_byte.values() if v)} = {len(texto)}.")
            respuesta = len(texto)
            comprobacion = t(idioma, f"en bytes serían {suma} = {total}, más que {len(texto)}: `len` cuenta caracteres, no bytes.", f"in bytes it would be {suma} = {total}, more than {len(texto)}: `len` counts characters, not bytes.")
        pasos_intro = t(
            idioma,
            "UTF-8 es de longitud variable: 1 byte para ASCII, 2 para letras acentuadas y ñ, 3 para símbolos como € y la mayoría de los ideogramas, 4 para emojis. Los espacios cuentan como ASCII.",
            "UTF-8 is variable-length: 1 byte for ASCII, 2 for accented letters and ñ, 3 for symbols like € and most ideographs, 4 for emoji. Spaces count as ASCII.",
        )
        pasos = pasos_intro + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
        return Problema(instruccion, pasos, str(respuesta), "codificacion")
    else:
        n = rng.randint(3, 100000)
        contar_hasta = rng.random() < 0.4
        if contar_hasta:
            bits = n.bit_length()
            instruccion = t(idioma, f"¿Cuántos bits hacen falta como mínimo para representar en binario sin signo el número {n}?", f"How many bits are needed at minimum to represent the number {n} in unsigned binary?")
            lineas = [f"2^{bits - 1} = {1 << (bits - 1)} ≤ {n} < {1 << bits} = 2^{bits}.", t(idioma, f"Con {bits - 1} bits el máximo es {(1 << (bits - 1)) - 1}, insuficiente; con {bits} llega a {(1 << bits) - 1}.", f"With {bits - 1} bits the maximum is {(1 << (bits - 1)) - 1}, not enough; with {bits} it reaches {(1 << bits) - 1}.")]
            respuesta = bits
            comprobacion = f"{n} " + t(idioma, "en binario es", "in binary is") + f" {bin(n)[2:]}, {bits} " + t(idioma, "dígitos.", "digits.")
        else:
            bits = (n - 1).bit_length()
            if 1 << bits == n:
                return None
            instruccion = t(idioma, f"Un campo debe distinguir {n} valores distintos (identificadores de 0 a {n - 1}). ¿Cuántos bits necesita como mínimo?", f"A field must distinguish {n} distinct values (identifiers from 0 to {n - 1}). How many bits does it need at minimum?")
            lineas = [f"2^{bits - 1} = {1 << (bits - 1)} < {n} ≤ {1 << bits} = 2^{bits}.", t(idioma, f"Con {bits - 1} bits solo hay {1 << (bits - 1)} combinaciones; con {bits} hay {1 << bits}, suficientes: ⌈log₂ {n}⌉ = {bits}.", f"With {bits - 1} bits there are only {1 << (bits - 1)} combinations; with {bits} there are {1 << bits}, enough: ⌈log₂ {n}⌉ = {bits}.")]
            respuesta = bits
            comprobacion = t(idioma, f"el mayor identificador, {n - 1}, se escribe {bin(n - 1)[2:]} en binario: {bits} dígitos.", f"the largest identifier, {n - 1}, is {bin(n - 1)[2:]} in binary: {bits} digits.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "codificacion")


# --- 29. Lógica booleana: tablas de verdad ---------------------------------------------------------

EXPRESIONES = (
    "(A and not B) or (B and C)", "(A or B) and not C", "A != B", "(A and B) or (not A and C)", "not (A or B) or C",
    "(A or C) and (B or not C)", "A and (B or C)", "(A and B) or (A and C)", "not A or B", "not (A and B)",
    "not A or not B", "(A or B) and (A or C)", "A or (B and C)", "A == (B and C)", "(A != B) != C", "A and not (B or C)",
)


def _evaluar_booleana(expresion: str, a: bool, b: bool, c: bool) -> bool:
    return bool(eval(expresion, {"__builtins__": {}}, {"A": a, "B": b, "C": c}))


def logica_booleana(rng: random.Random, idioma: str) -> Problema | None:
    comparar = rng.random() < 0.4
    e1 = rng.choice(EXPRESIONES)
    e2 = rng.choice([e for e in EXPRESIONES if e != e1]) if comparar else None
    filas = []
    verdaderas = diferentes = 0
    for a, b, c in itertools.product((False, True), repeat=3):
        v1 = _evaluar_booleana(e1, a, b, c)
        if comparar:
            v2 = _evaluar_booleana(e2, a, b, c)
            diferentes += v1 != v2
            filas.append(f"A={int(a)} B={int(b)} C={int(c)}: {int(v1)} {t(idioma, 'frente a', 'vs')} {int(v2)}" + (" ✗" if v1 != v2 else ""))
        else:
            verdaderas += v1
            filas.append(f"A={int(a)} B={int(b)} C={int(c)}: {int(v1)}")
    if not comparar and verdaderas in (0, 8):
        return None
    if comparar:
        instruccion = t(
            idioma,
            f"Con A, B y C booleanos, ¿en cuántas de las 8 combinaciones dan resultados distintos las expresiones de Python "
            f"`{e1}` y `{e2}`? (0 significa que son equivalentes).",
            f"With boolean A, B and C, in how many of the 8 combinations do the Python expressions `{e1}` and `{e2}` give "
            "different results? (0 means they are equivalent).",
        )
        respuesta = diferentes
        cierre = t(idioma, f"Difieren en {diferentes} fila(s)", f"They differ in {diferentes} row(s)") + (
            t(idioma, ": las expresiones son equivalentes.", ": the expressions are equivalent.") if diferentes == 0 else "."
        )
    else:
        instruccion = t(
            idioma,
            f"Con A, B y C booleanos, ¿para cuántas de las 8 combinaciones vale True la expresión de Python `{e1}`?",
            f"With boolean A, B and C, for how many of the 8 combinations is the Python expression `{e1}` True?",
        )
        respuesta = verdaderas
        cierre = t(idioma, f"Filas con 1: {verdaderas}.", f"Rows with 1: {verdaderas}.")
    pasos = t(
        idioma,
        "Tabla de verdad completa (1 = True, 0 = False); `not` se aplica antes que `and`, y `and` antes que `or`.",
        "Full truth table (1 = True, 0 = False); `not` binds tighter than `and`, and `and` tighter than `or`.",
    )
    pasos += "\n\n" + _enumerar(filas) + f"\n\n{cierre}"
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(
        idioma,
        f"8 combinaciones = 2³; {verdaderas if not comparar else diferentes} + {8 - (verdaderas if not comparar else diferentes)} = 8.",
        f"8 combinations = 2³; {verdaderas if not comparar else diferentes} + {8 - (verdaderas if not comparar else diferentes)} = 8.",
    )
    return Problema(instruccion, pasos, str(respuesta), "logica_booleana")


# --- 30. Tablas hash -------------------------------------------------------------------------------


def hash_tabla(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("sondeo", "redimension", "bucket"))
    if modo == "sondeo":
        m = rng.randint(7, 13)
        claves = rng.sample(range(10, 100), rng.randint(5, 7))
        tabla: list[int | None] = [None] * m
        colisiones, lineas = 0, []
        for clave in claves:
            indice = clave % m
            pasos_sondeo = 0
            while tabla[indice] is not None:
                indice = (indice + 1) % m
                pasos_sondeo += 1
            colisiones += pasos_sondeo
            tabla[indice] = clave
            detalle = t(idioma, "libre, se coloca", "free, placed") if pasos_sondeo == 0 else t(
                idioma, f"ocupado; tras {pasos_sondeo} salto(s) se coloca en {indice}", f"taken; after {pasos_sondeo} step(s) placed at {indice}"
            )
            lineas.append(f"{clave}: {clave} mod {m} = {clave % m} → {detalle}.")
        if colisiones == 0:
            return None
        pedir_indice = rng.random() < 0.5
        if pedir_indice:
            pregunta = t(idioma, f"¿En qué posición acaba la última clave, {claves[-1]}?", f"At which slot does the last key, {claves[-1]}, end up?")
            respuesta = tabla.index(claves[-1])
        else:
            pregunta = t(idioma, "¿Cuántos saltos de sondeo (posiciones ocupadas encontradas) se producen en total?", "How many probe steps (occupied slots encountered) happen in total?")
            respuesta = colisiones
        instruccion = t(
            idioma,
            f"Tabla hash de {m} posiciones (0 a {m - 1}), función h(k) = k mod {m} y resolución de colisiones por sondeo "
            f"lineal (si está ocupada, se prueba la siguiente, con vuelta al 0). Se insertan en orden: {', '.join(map(str, claves))}. {pregunta}",
            f"Hash table with {m} slots (0 to {m - 1}), hash h(k) = k mod {m} and linear probing (if taken, try the next slot, "
            f"wrapping to 0). Keys inserted in order: {', '.join(map(str, claves))}. {pregunta}",
        )
        ocupacion = ", ".join(f"{i}: {v}" for i, v in enumerate(tabla) if v is not None)
        pasos = _enumerar(lineas) + f"\n\n{t(idioma, 'Tabla final', 'Final table')}: {ocupacion}."
        comprobacion = t(idioma, f"{len(claves)} claves ocupan {sum(v is not None for v in tabla)} posiciones distintas y hubo {colisiones} salto(s).", f"{len(claves)} keys occupy {sum(v is not None for v in tabla)} distinct slots and there were {colisiones} probe step(s).")
    elif modo == "redimension":
        capacidad = rng.choice((8, 16))
        n = rng.randint(capacidad, 200)
        actual, lineas, tamano = capacidad, [], 0
        for tamano in range(1, n + 1):
            if tamano > Fraction(3, 4) * actual:
                lineas.append(t(idioma, f"al insertar el elemento {tamano} se supera 0.75 × {actual} = {_num(Fraction(3, 4) * actual)}: capacidad {actual} → {actual * 2}", f"inserting element {tamano} exceeds 0.75 × {actual} = {_num(Fraction(3, 4) * actual)}: capacity {actual} → {actual * 2}"))
                actual *= 2
        if not lineas:
            return None
        instruccion = t(
            idioma,
            f"Una tabla hash empieza con capacidad {capacidad} y factor de carga máximo 0.75: tras cada inserción, si "
            f"elementos > 0.75 × capacidad, la capacidad se duplica. ¿Qué capacidad tiene después de {n} inserciones?",
            f"A hash table starts with capacity {capacidad} and a maximum load factor of 0.75: after each insertion, if "
            f"elements > 0.75 × capacity, the capacity doubles. What is its capacity after {n} insertions?",
        )
        pasos = _enumerar(lineas)
        respuesta = actual
        comprobacion = f"{n} ≤ 0.75 × {actual} = {_num(Fraction(3, 4) * actual)} " + t(idioma, "y", "and") + f" {n} > 0.75 × {actual // 2} = {_num(Fraction(3, 4) * (actual // 2))}."
    else:
        m = rng.choice((7, 11, 13, 17, 31, 97, 101, 128, 256, 1024))
        clave = rng.randint(1000, 999999)
        respuesta = clave % m
        instruccion = t(idioma, f"Con h(k) = k mod {m}, ¿en qué bucket cae la clave {clave}?", f"With h(k) = k mod {m}, which bucket does key {clave} land in?")
        lineas = [f"{clave} ÷ {m} = {clave // m}, {t(idioma, 'resto', 'remainder')} {respuesta}."]
        if m & (m - 1) == 0:
            bits = m.bit_length() - 1
            lineas.append(t(idioma, f"Como {m} = 2^{bits}, el resto son los {bits} bits bajos: {clave} AND {m - 1} = {clave & (m - 1)}.", f"Since {m} = 2^{bits}, the remainder is the low {bits} bits: {clave} AND {m - 1} = {clave & (m - 1)}."))
        pasos = _enumerar(lineas)
        comprobacion = f"{clave // m} × {m} + {respuesta} = {clave}."
    pasos += f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "hash_tabla")


# --- 31. Recursión ---------------------------------------------------------------------------------


def recursion(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("fib", "hanoi", "mitad", "digitos"))
    if modo == "fib":
        n = rng.randint(5, 14)
        codigo = "llamadas = 0\n\ndef fib(n):\n    global llamadas\n    llamadas += 1\n    return n if n < 2 else fib(n - 1) + fib(n - 2)\n\n" f"fib({n})\nprint(llamadas)"
        obtenido = int(_ejecutar(codigo))
        tabla = {0: 1, 1: 1}
        for k in range(2, n + 1):
            tabla[k] = tabla[k - 1] + tabla[k - 2] + 1
        _exigir(tabla[n] == obtenido, "fib: la recurrencia no coincide con la ejecución")
        instruccion = t(idioma, "¿Qué imprime este programa (cuántas llamadas a `fib` se hacen en total)?", "What does this program print (how many calls to `fib` happen in total)?") + "\n\n" + _bloque(codigo)
        lineas = [f"C({k}) = " + (("1" if k < 2 else f"C({k - 1}) + C({k - 2}) + 1 = {tabla[k - 1]} + {tabla[k - 2]} + 1")) + f" = {tabla[k]}" for k in range(0, n + 1)]
        pasos = t(idioma, "Cada llamada cuenta 1 y, si n ≥ 2, provoca dos llamadas más: C(n) = C(n − 1) + C(n − 2) + 1, con C(0) = C(1) = 1.", "Each call counts 1 and, if n ≥ 2, triggers two more: C(n) = C(n − 1) + C(n − 2) + 1, with C(0) = C(1) = 1.")
        pasos += "\n\n" + _enumerar(lineas)
        fibs = [0, 1]
        for _ in range(n):
            fibs.append(fibs[-1] + fibs[-2])
        comprobacion = f"C(n) = 2·fib(n + 1) − 1 = 2 × {fibs[n + 1]} − 1 = {2 * fibs[n + 1] - 1}."
        _exigir(2 * fibs[n + 1] - 1 == obtenido, "fib: la fórmula cerrada discrepa")
        respuesta = obtenido
    elif modo == "hanoi":
        n = rng.randint(3, 12)
        codigo = "movimientos = 0\n\ndef hanoi(n, origen, destino, auxiliar):\n    global movimientos\n    if n == 0:\n        return\n    hanoi(n - 1, origen, auxiliar, destino)\n    movimientos += 1\n    hanoi(n - 1, auxiliar, destino, origen)\n\n" f"hanoi({n}, 'A', 'C', 'B')\nprint(movimientos)"
        obtenido = int(_ejecutar(codigo))
        _exigir(obtenido == (1 << n) - 1, "hanoi: 2^n − 1 discrepa")
        instruccion = t(idioma, "¿Qué imprime este programa?", "What does this program print?") + "\n\n" + _bloque(codigo)
        valores = [(1 << k) - 1 for k in range(n + 1)]
        lineas = [f"M({k}) = 2 × M({k - 1}) + 1 = 2 × {valores[k - 1]} + 1 = {valores[k]}" for k in range(1, n + 1)]
        pasos = t(idioma, "Mover n discos exige mover n − 1 al auxiliar, 1 al destino y n − 1 otra vez: M(n) = 2·M(n − 1) + 1, con M(0) = 0.", "Moving n disks requires moving n − 1 to the spare peg, 1 to the target and n − 1 again: M(n) = 2·M(n − 1) + 1, with M(0) = 0.")
        pasos += "\n\n" + _enumerar(lineas)
        comprobacion = f"M(n) = 2^n − 1 = {1 << n} − 1 = {obtenido}."
        respuesta = obtenido
    elif modo == "mitad":
        n = rng.randint(5, 5000)
        codigo = f"def f(n):\n    if n <= 1:\n        return 0\n    return 1 + f(n // 2)\n\nprint(f({n}))"
        obtenido = int(_ejecutar(codigo))
        secuencia, x = [n], n
        while x > 1:
            x //= 2
            secuencia.append(x)
        _exigir(obtenido == len(secuencia) - 1, "mitad: la secuencia no coincide")
        instruccion = t(idioma, "¿Qué imprime este programa?", "What does this program print?") + "\n\n" + _bloque(codigo)
        pasos = t(idioma, f"Cada nivel suma 1 y divide n entre 2 (entera) hasta que n ≤ 1. Valores de n en las llamadas: {' → '.join(map(str, secuencia))}.", f"Each level adds 1 and halves n (integer division) until n ≤ 1. Values of n across the calls: {' → '.join(map(str, secuencia))}.")
        pasos += "\n\n" + t(idioma, f"Hay {len(secuencia)} llamadas; la última devuelve 0 y las otras {len(secuencia) - 1} suman 1 cada una.", f"There are {len(secuencia)} calls; the last returns 0 and the other {len(secuencia) - 1} add 1 each.")
        comprobacion = f"⌊log₂ {n}⌋ = {obtenido}, " + t(idioma, "porque", "because") + f" 2^{obtenido} = {1 << obtenido} ≤ {n} < {1 << (obtenido + 1)}."
        respuesta = obtenido
    else:
        n = rng.randint(1000, 99999999)
        pedir_llamadas = rng.random() < 0.5
        if pedir_llamadas:
            codigo = f"llamadas = 0\n\ndef suma_digitos(n):\n    global llamadas\n    llamadas += 1\n    return n if n < 10 else n % 10 + suma_digitos(n // 10)\n\nsuma_digitos({n})\nprint(llamadas)"
        else:
            codigo = f"def suma_digitos(n):\n    return n if n < 10 else n % 10 + suma_digitos(n // 10)\n\nprint(suma_digitos({n}))"
        obtenido = int(_ejecutar(codigo))
        digitos = str(n)
        esperado = len(digitos) if pedir_llamadas else sum(int(d) for d in digitos)
        _exigir(obtenido == esperado, "dígitos: la ejecución discrepa")
        instruccion = t(idioma, "¿Qué imprime este programa?", "What does this program print?") + "\n\n" + _bloque(codigo)
        lineas = []
        x = n
        while x >= 10:
            lineas.append(f"suma_digitos({x}) = {x % 10} + suma_digitos({x // 10})")
            x //= 10
        lineas.append(f"suma_digitos({x}) = {x} " + t(idioma, "(caso base)", "(base case)"))
        pasos = t(idioma, "Cada llamada separa el último dígito y sigue con el resto; el caso base es n < 10.", "Each call peels off the last digit and continues with the rest; the base case is n < 10.")
        pasos += "\n\n" + _enumerar(lineas)
        if pedir_llamadas:
            pasos += "\n\n" + t(idioma, f"Una llamada por dígito: {len(digitos)}.", f"One call per digit: {len(digitos)}.")
            comprobacion = f"{n} " + t(idioma, "tiene", "has") + f" {len(digitos)} " + t(idioma, "dígitos.", "digits.")
        else:
            pasos += f"\n\n{t(idioma, 'Suma', 'Sum')}: {' + '.join(digitos)} = {esperado}."
            comprobacion = t(idioma, f"{n} mod 9 = {n % 9} y {esperado} mod 9 = {esperado % 9}: un número y la suma de sus dígitos coinciden módulo 9.", f"{n} mod 9 = {n % 9} and {esperado} mod 9 = {esperado % 9}: a number and its digit sum agree modulo 9.")
        respuesta = obtenido
    pasos += f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "recursion")


# --- 32. Rendimiento de red ------------------------------------------------------------------------


def red_rendimiento(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("bdp", "ventana", "segmentos", "propagacion", "pps"))
    if modo == "bdp":
        ancho = rng.choice((10, 50, 100, 200, 500, 1000, 10000))
        rtt = rng.choice((1, 2, 5, 10, 20, 40, 50, 80, 100, 150, 200))
        octetos = ancho * rtt * 125
        en_kb = octetos % 1000 == 0 and rng.random() < 0.5
        unidad = "KB (1000 bytes)" if en_kb else "bytes"
        instruccion = t(
            idioma,
            f"Enlace de {ancho} Mbit/s con RTT de {rtt} ms. ¿Cuál es el producto ancho de banda × retardo, en {unidad}? (Es la "
            "ventana TCP mínima para llenar el enlace).",
            f"A {ancho} Mbit/s link with a {rtt} ms RTT. What is the bandwidth-delay product, in {unidad}? (It is the minimum "
            "TCP window needed to fill the link).",
        )
        lineas = [
            f"{ancho} Mbit/s × {rtt} ms = {ancho} × 10^6 × {_num(Fraction(rtt, 1000))} = {ancho * rtt * 1000} bits.",
            f"÷ 8 = {octetos} bytes" + (f" = {octetos // 1000} KB." if en_kb else "."),
        ]
        respuesta = octetos // 1000 if en_kb else octetos
        comprobacion = t(idioma, f"{octetos} bytes × 8 / {_num(Fraction(rtt, 1000))} s = {ancho * 10**6} bit/s = {ancho} Mbit/s.", f"{octetos} bytes × 8 / {_num(Fraction(rtt, 1000))} s = {ancho * 10**6} bit/s = {ancho} Mbit/s.")
    elif modo == "ventana":
        ventana = rng.choice((16, 32, 64, 128, 256, 512, 1024))
        rtt = rng.choice((5, 10, 20, 40, 50, 80, 100, 200))
        caudal = Fraction(ventana * 1024 * 8, rtt * 1000)
        texto = redondeo_seguro(caudal, 2)
        if texto is None:
            return None
        instruccion = t(
            idioma,
            f"Una conexión TCP tiene una ventana de {ventana} KiB y un RTT de {rtt} ms, sin pérdidas. ¿Qué caudal máximo en "
            "Mbit/s puede alcanzar? Redondea a dos decimales.",
            f"A TCP connection has a {ventana} KiB window and a {rtt} ms RTT, with no losses. What maximum throughput in "
            "Mbit/s can it reach? Round to two decimals.",
        )
        lineas = [
            t(idioma, "Como máximo se envía una ventana por RTT: caudal = ventana / RTT.", "At most one window is sent per RTT: throughput = window / RTT."),
            f"{ventana} KiB = {ventana * 1024} bytes = {ventana * 1024 * 8} bits.",
            f"{ventana * 1024 * 8} bits / {_num(Fraction(rtt, 1000))} s = {ventana * 1024 * 8 * 1000 // rtt if (ventana * 1024 * 8 * 1000) % rtt == 0 else redondear(Fraction(ventana * 1024 * 8 * 1000, rtt), 0)} bit/s ≈ {texto} Mbit/s.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"a {texto} Mbit/s, en {rtt} ms viajan ≈ {redondear(Fraction(texto) * 10**6 * rtt / 1000 / 8 / 1024, 1)} KiB, la ventana.", f"at {texto} Mbit/s, {rtt} ms carries ≈ {redondear(Fraction(texto) * 10**6 * rtt / 1000 / 8 / 1024, 1)} KiB, the window.")
    elif modo == "segmentos":
        n = rng.randint(1500, 200000)
        mss = 1460
        segmentos = -(-n // mss)
        instruccion = t(
            idioma,
            f"Sobre Ethernet con MTU de 1500 bytes, cabeceras IPv4 y TCP de 20 bytes cada una y sin opciones, ¿cuántos "
            f"segmentos TCP hacen falta como mínimo para enviar {n} bytes de datos?",
            f"Over Ethernet with a 1500-byte MTU, 20-byte IPv4 and TCP headers and no options, how many TCP segments are "
            f"needed at minimum to send {n} bytes of data?",
        )
        lineas = [
            f"MSS = 1500 − 20 − 20 = {mss} " + t(idioma, "bytes de datos por segmento.", "bytes of data per segment."),
            f"{n} ÷ {mss} = {n // mss}, {t(idioma, 'resto', 'remainder')} {n % mss} → ⌈{n}/{mss}⌉ = {segmentos}.",
        ]
        respuesta = segmentos
        comprobacion = f"{segmentos} × {mss} = {segmentos * mss} ≥ {n} > {(segmentos - 1) * mss} = {segmentos - 1} × {mss}."
    elif modo == "propagacion":
        distancia = rng.choice((100, 200, 400, 600, 1000, 1500, 2000, 3000, 5000, 6000, 8000, 10000))
        ida = Fraction(distancia, 200)
        rtt = rng.random() < 0.5
        valor = ida * 2 if rtt else ida
        texto = exacto(valor)
        instruccion = t(
            idioma,
            f"Dos centros de datos están a {distancia} km por fibra, donde la luz viaja a unos 200000 km/s. ¿Cuál es "
            f"{'el RTT de propagación (ida y vuelta)' if rtt else 'el retardo de propagación de ida'} en ms?",
            f"Two data centres are {distancia} km apart over fibre, where light travels at about 200000 km/s. What is the "
            f"{'propagation RTT (round trip)' if rtt else 'one-way propagation delay'} in ms?",
        )
        lineas = [f"{distancia} km / 200000 km/s = {_num(Fraction(distancia, 200000))} s = {_num(ida)} ms " + t(idioma, "de ida.", "one way.")]
        if rtt:
            lineas.append(f"× 2 = {texto} ms " + t(idioma, "ida y vuelta.", "round trip."))
        respuesta = texto
        comprobacion = t(idioma, f"regla rápida: 1 ms por cada 200 km de fibra; {distancia} / 200 = {_num(ida)}.", f"rule of thumb: 1 ms per 200 km of fibre; {distancia} / 200 = {_num(ida)}.")
    else:
        ancho = rng.choice((10, 100, 1000, 10000))
        trama = rng.choice((64, 128, 256, 512, 1000, 1500))
        pps = Fraction(ancho * 10**6, trama * 8)
        texto = redondeo_seguro(pps, 0)
        if texto is None:
            return None
        instruccion = t(
            idioma,
            f"¿Cuántas tramas por segundo saturan un enlace de {ancho} Mbit/s si cada trama ocupa {trama} bytes en la línea? "
            "Redondea al entero.",
            f"How many frames per second saturate a {ancho} Mbit/s link if each frame takes {trama} bytes on the wire? Round "
            "to the nearest integer.",
        )
        lineas = [f"{trama} bytes = {trama * 8} bits " + t(idioma, "por trama.", "per frame."), f"{ancho} × 10^6 / {trama * 8} ≈ {texto}."]
        respuesta = texto
        comprobacion = f"{texto} × {trama * 8} ≈ {redondear(Fraction(texto) * trama * 8 / 10**6, 2)} × 10^6 bit/s."
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "red_rendimiento")


# --- 33. Disponibilidad y fiabilidad ---------------------------------------------------------------


def disponibilidad(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("serie", "paralelo", "caida", "mtbf", "afr"))
    if modo == "serie":
        componentes = [Fraction(rng.choice(("0.99", "0.995", "0.999", "0.98", "0.9999", "0.95"))) for _ in range(rng.randint(2, 3))]
        total = math.prod(componentes)
        texto = redondeo_seguro(total * 100, 2)
        if texto is None:
            return None
        instruccion = t(
            idioma,
            f"Una petición atraviesa {len(componentes)} componentes en serie con disponibilidades {', '.join(exacto(c) for c in componentes)} "
            "(fallos independientes). ¿Qué disponibilidad en % tiene el conjunto? Redondea a dos decimales.",
            f"A request passes through {len(componentes)} components in series with availabilities {', '.join(exacto(c) for c in componentes)} "
            "(independent failures). What is the availability of the whole, in %? Round to two decimals.",
        )
        lineas = [
            t(idioma, "En serie todos deben funcionar: las disponibilidades se multiplican.", "In series every component must work: availabilities multiply."),
            f"{' × '.join(exacto(c) for c in componentes)} = {_num(total)}.",
            f"× 100 ≈ {texto} %.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"el resultado es menor que el componente más débil ({_num(min(componentes))}): encadenar solo puede empeorar.", f"the result is below the weakest component ({_num(min(componentes))}): chaining can only make it worse.")
    elif modo == "paralelo":
        a, b = (Fraction(rng.choice(("0.9", "0.95", "0.98", "0.99", "0.995"))) for _ in range(2))
        total = 1 - (1 - a) * (1 - b)
        texto = redondeo_seguro(total * 100, 3)
        if texto is None:
            return None
        instruccion = t(
            idioma,
            f"Dos réplicas independientes con disponibilidades {_num(a)} y {_num(b)} sirven la misma función; basta con que "
            "una funcione. ¿Disponibilidad del conjunto en %? Redondea a tres decimales.",
            f"Two independent replicas with availabilities {_num(a)} and {_num(b)} serve the same function; one working "
            "is enough. Availability of the pair, in %? Round to three decimals.",
        )
        lineas = [
            t(idioma, "Falla el conjunto solo si fallan las dos: P(fallo) = (1 − a)(1 − b).", "The pair fails only if both fail: P(failure) = (1 − a)(1 − b)."),
            f"(1 − {_num(a)})(1 − {_num(b)}) = {_num(1 - a)} × {_num(1 - b)} = {_num((1 - a) * (1 - b))}.",
            f"1 − {_num((1 - a) * (1 - b))} = {_num(total)} → {texto} %.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"supera a la mejor réplica ({_num(max(a, b))}): la redundancia solo puede mejorar.", f"it exceeds the better replica ({_num(max(a, b))}): redundancy can only help.")
    elif modo == "caida":
        objetivo = Fraction(rng.choice(("99", "99.5", "99.9", "99.95", "99.99")))
        minutos = 525600 * (1 - objetivo / 100)
        texto = exacto(minutos)
        instruccion = t(
            idioma,
            f"Un SLA promete una disponibilidad del {_num(objetivo)} %. ¿Cuántos minutos de caída al año permite, con un año de "
            "365 días?",
            f"An SLA promises {_num(objetivo)} % availability. How many minutes of downtime per year does it allow, with a "
            "365-day year?",
        )
        lineas = [
            f"{t(idioma, 'Minutos al año', 'Minutes per year')}: 365 × 24 × 60 = 525600.",
            f"{t(idioma, 'Fracción de caída', 'Downtime fraction')}: 100 − {_num(objetivo)} = {_num(100 - objetivo)} % = {_num(1 - objetivo / 100)}.",
            f"525600 × {_num(1 - objetivo / 100)} = {texto} min.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"{texto} min son {redondear(minutos / 60, 2)} h; cada «nueve» extra divide la caída por 10.", f"{texto} min is {redondear(minutos / 60, 2)} h; every extra \"nine\" divides the downtime by 10.")
    elif modo == "mtbf":
        mtbf = rng.choice((500, 1000, 2000, 5000, 10000, 20000))
        mttr = rng.choice((1, 2, 4, 5, 8, 10, 24))
        total = Fraction(mtbf, mtbf + mttr) * 100
        texto = redondeo_seguro(total, 2)
        if texto is None:
            return None
        instruccion = t(
            idioma,
            f"Un servicio tiene un MTBF de {mtbf} h y un MTTR de {mttr} h. ¿Qué disponibilidad en % tiene? Redondea a dos decimales.",
            f"A service has an MTBF of {mtbf} h and an MTTR of {mttr} h. What is its availability in %? Round to two decimals.",
        )
        lineas = [
            t(idioma, "Disponibilidad = MTBF / (MTBF + MTTR): tiempo funcionando sobre tiempo total de cada ciclo.", "Availability = MTBF / (MTBF + MTTR): uptime over the total time of each cycle."),
            f"{mtbf} / ({mtbf} + {mttr}) = {mtbf} / {mtbf + mttr} = {redondear(Fraction(mtbf, mtbf + mttr), 6)}.",
            f"× 100 ≈ {texto} %.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"la indisponibilidad es MTTR / (MTBF + MTTR) = {mttr} / {mtbf + mttr} ≈ {redondear(Fraction(mttr, mtbf + mttr) * 100, 2)} %, y {texto} + {redondear(Fraction(mttr, mtbf + mttr) * 100, 2)} ≈ 100.", f"unavailability is MTTR / (MTBF + MTTR) = {mttr} / {mtbf + mttr} ≈ {redondear(Fraction(mttr, mtbf + mttr) * 100, 2)} %, and {texto} + {redondear(Fraction(mttr, mtbf + mttr) * 100, 2)} ≈ 100.")
    else:
        discos = rng.choice((50, 100, 200, 400, 500, 1000, 2000))
        afr = Fraction(rng.choice(("1", "1.5", "2", "2.5", "3", "4")))
        esperados = discos * afr / 100
        texto = exacto(esperados)
        instruccion = t(
            idioma,
            f"Un centro de datos tiene {discos} discos con una tasa anual de fallo (AFR) del {_num(afr)} %. ¿Cuántos fallos de "
            "disco cabe esperar al año?",
            f"A data centre has {discos} disks with an annualised failure rate (AFR) of {_num(afr)} %. How many disk failures "
            "should be expected per year?",
        )
        lineas = [
            t(idioma, "Valor esperado = número de discos × probabilidad de fallo de cada uno.", "Expected value = number of disks × failure probability of each."),
            f"{discos} × {_num(afr / 100)} = {texto}.",
        ]
        respuesta = texto
        comprobacion = t(idioma, f"{texto} fallos al año son uno cada ≈ {redondear(Fraction(365) / esperados, 1)} días.", f"{texto} failures per year is one every ≈ {redondear(Fraction(365) / esperados, 1)} days.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "disponibilidad")


# --- 34. SQL ejecutado de verdad en SQLite ---------------------------------------------------------

CLIENTES_SQL = ("ana", "luis", "marta", "pedro", "sofia", "diego", "carla", "hugo")
PRODUCTOS_SQL = ("teclado", "raton", "monitor", "cable", "dock", "webcam")
ESTADOS_SQL = ("pagado", "pendiente", "cancelado")
ESQUEMA_SQL = (
    "CREATE TABLE pedidos (id INTEGER PRIMARY KEY, cliente TEXT, producto TEXT, cantidad INTEGER, "
    "precio INTEGER, estado TEXT, descuento INTEGER);"
)


def _literal_sql(valor) -> str:
    if valor is None:
        return "NULL"
    return str(valor) if isinstance(valor, int) else f"'{valor}'"


def _consultar(script: str, consulta: str) -> list[tuple]:
    conexion = sqlite3.connect(":memory:")
    try:
        conexion.executescript(script)
        return conexion.execute(consulta).fetchall()
    finally:
        conexion.close()


def sql_ejecutado(rng: random.Random, idioma: str) -> Problema | None:
    filas = []
    for i in range(1, rng.randint(6, 9) + 1):
        estado = rng.choice(ESTADOS_SQL) if rng.random() < 0.8 else None
        descuento = rng.choice((5, 10, 15, 20)) if rng.random() < 0.4 else None
        filas.append((i, rng.choice(CLIENTES_SQL[:5]), rng.choice(PRODUCTOS_SQL[:4]), rng.randint(1, 5),
                      rng.choice((10, 15, 20, 25, 40, 60, 80, 120)), estado, descuento))
    if all(f[5] is not None for f in filas):
        i = rng.randrange(len(filas))
        filas[i] = filas[i][:5] + (None, filas[i][6])
    script = ESQUEMA_SQL + "\n" + "\n".join(f"INSERT INTO pedidos VALUES ({', '.join(_literal_sql(v) for v in f)});" for f in filas)
    importe = {f[0]: f[3] * f[4] for f in filas}
    modo = rng.choice(("suma_pagados", "grupos", "count_null", "avg", "top", "subconsulta", "distinct_null", "rank", "coalesce"))
    pregunta = t(idioma, "¿Qué valor devuelve esta consulta?", "What value does this query return?")
    if modo == "suma_pagados":
        consulta = "SELECT SUM(cantidad * precio) FROM pedidos WHERE estado = 'pagado';"
        pagados = [f for f in filas if f[5] == "pagado"]
        if not pagados:
            return None
        esperado = sum(importe[f[0]] for f in pagados)
        lineas = [f"id {f[0]}: {f[3]} × {f[4]} = {importe[f[0]]}" for f in pagados]
        regla = t(idioma, "Solo entran las filas con estado = 'pagado' (los NULL no igualan a nada); de cada una se suma cantidad × precio.", "Only rows with estado = 'pagado' qualify (NULL equals nothing); cantidad × precio is added for each.")
        cierre = f"{' + '.join(str(importe[f[0]]) for f in pagados)} = {esperado}"
    elif modo == "grupos":
        consulta = "SELECT cliente, COUNT(*) FROM pedidos GROUP BY cliente HAVING COUNT(*) >= 2;"
        pregunta = t(idioma, "¿Cuántas filas devuelve esta consulta?", "How many rows does this query return?")
        conteo: dict[str, int] = {}
        for f in filas:
            conteo[f[1]] = conteo.get(f[1], 0) + 1
        esperado = sum(1 for n in conteo.values() if n >= 2)
        lineas = [f"{c}: {n} pedido(s)" + (" ✓" if n >= 2 else "") for c, n in sorted(conteo.items())]
        regla = t(idioma, "GROUP BY forma un grupo por cliente y HAVING se queda con los grupos de dos o más pedidos; el resultado tiene una fila por grupo superviviente.", "GROUP BY forms one group per customer and HAVING keeps groups with two or more orders; the result has one row per surviving group.")
        cierre = t(idioma, f"grupos que cumplen: {esperado}", f"qualifying groups: {esperado}")
    elif modo == "count_null":
        consulta = "SELECT COUNT(descuento) FROM pedidos;"
        esperado = sum(1 for f in filas if f[6] is not None)
        lineas = [f"id {f[0]}: descuento = {_literal_sql(f[6])}" for f in filas]
        regla = t(idioma, "COUNT(columna) cuenta solo los valores no NULL, a diferencia de COUNT(*), que cuenta filas.", "COUNT(column) counts only non-NULL values, unlike COUNT(*), which counts rows.")
        cierre = t(idioma, f"{esperado} filas con descuento no NULL (COUNT(*) habría dado {len(filas)})", f"{esperado} rows with a non-NULL discount (COUNT(*) would have given {len(filas)})")
    elif modo == "avg":
        producto = rng.choice([f[2] for f in filas])
        seleccion = [f for f in filas if f[2] == producto]
        media = Fraction(sum(f[4] for f in seleccion), len(seleccion))
        consulta = f"SELECT AVG(precio) FROM pedidos WHERE producto = '{producto}';"
        texto = exacto(media)
        if texto is None or len(texto.split(".")[-1]) > 2 and "." in texto:
            texto = redondeo_seguro(media, 2)
            if texto is None:
                return None
            pregunta = t(idioma, "¿Qué valor devuelve esta consulta? Redondea a dos decimales.", "What value does this query return? Round to two decimals.")
        esperado = texto
        lineas = [f"id {f[0]}: precio {f[4]}" for f in seleccion]
        regla = t(idioma, f"AVG promedia el precio de las filas con producto = '{producto}' ({len(seleccion)} filas).", f"AVG averages precio over the rows with producto = '{producto}' ({len(seleccion)} rows).")
        cierre = f"({' + '.join(str(f[4]) for f in seleccion)}) / {len(seleccion)} = {sum(f[4] for f in seleccion)} / {len(seleccion)} ≈ {texto}"
    elif modo == "top":
        consulta = "SELECT cliente FROM pedidos ORDER BY cantidad * precio DESC LIMIT 1;"
        mayor = max(importe.values())
        if sum(1 for v in importe.values() if v == mayor) != 1:
            return None
        ganador = next(f for f in filas if importe[f[0]] == mayor)
        esperado = ganador[1]
        lineas = [f"id {f[0]} ({f[1]}): {f[3]} × {f[4]} = {importe[f[0]]}" for f in filas]
        regla = t(idioma, "Calculo cantidad × precio por fila, ordeno de mayor a menor y LIMIT 1 deja solo la primera.", "I compute cantidad × precio per row, sort from highest to lowest and LIMIT 1 keeps only the first.")
        cierre = t(idioma, f"el mayor importe es {mayor} (id {ganador[0]}), cliente {esperado}", f"the largest amount is {mayor} (id {ganador[0]}), customer {esperado}")
    elif modo == "subconsulta":
        consulta = "SELECT COUNT(*) FROM pedidos WHERE precio > (SELECT AVG(precio) FROM pedidos);"
        media = Fraction(sum(f[4] for f in filas), len(filas))
        esperado = sum(1 for f in filas if f[4] > media)
        lineas = [f"id {f[0]}: precio {f[4]}" + (" ✓" if f[4] > media else "") for f in filas]
        regla = t(idioma, f"La subconsulta calcula primero la media de precio: {sum(f[4] for f in filas)} / {len(filas)} = {_num(media)}. Después se cuentan las filas con precio estrictamente mayor.", f"The subquery first computes the average precio: {sum(f[4] for f in filas)} / {len(filas)} = {_num(media)}. Then rows with a strictly greater precio are counted.")
        cierre = t(idioma, f"filas por encima de la media: {esperado}", f"rows above the average: {esperado}")
    elif modo == "distinct_null":
        consulta = "SELECT COUNT(DISTINCT producto) FROM pedidos WHERE estado <> 'cancelado';"
        validas = [f for f in filas if f[5] is not None and f[5] != "cancelado"]
        esperado = len({f[2] for f in validas})
        lineas = [f"id {f[0]}: estado {_literal_sql(f[5])}, producto {f[2]}" + (" ✓" if f[5] is not None and f[5] != "cancelado" else "") for f in filas]
        regla = t(idioma, "Trampa: estado <> 'cancelado' es NULL (no verdadero) cuando estado es NULL, así que esas filas también quedan fuera. Entre las que pasan, cuento productos distintos.", "Trap: estado <> 'cancelado' is NULL (not true) when estado is NULL, so those rows are also excluded. Among the rows that pass, I count distinct products.")
        cierre = t(idioma, f"productos distintos entre las filas marcadas: {', '.join(sorted({f[2] for f in validas}))} → {esperado}", f"distinct products among the ticked rows: {', '.join(sorted({f[2] for f in validas}))} → {esperado}")
    elif modo == "rank":
        if sqlite3.sqlite_version_info < (3, 25):
            return None
        objetivo = rng.choice(filas)
        consulta = "SELECT id, RANK() OVER (ORDER BY cantidad * precio DESC) AS r FROM pedidos;"
        pregunta = t(idioma, f"¿Qué valor de r tiene la fila con id = {objetivo[0]}?", f"What value of r does the row with id = {objetivo[0]} get?")
        esperado = 1 + sum(1 for v in importe.values() if v > importe[objetivo[0]])
        lineas = [f"id {f[0]}: {importe[f[0]]}" for f in sorted(filas, key=lambda f: -importe[f[0]])]
        regla = t(idioma, "RANK() asigna 1 + número de filas con un importe estrictamente mayor; los empates comparten rango y dejan huecos.", "RANK() assigns 1 + the number of rows with a strictly larger amount; ties share a rank and leave gaps.")
        cierre = t(idioma, f"filas con importe mayor que {importe[objetivo[0]]}: {esperado - 1} → r = {esperado}", f"rows with an amount above {importe[objetivo[0]]}: {esperado - 1} → r = {esperado}")
    else:
        consulta = "SELECT SUM(cantidad * precio * (100 - COALESCE(descuento, 0)) / 100) FROM pedidos;"
        parciales = [(f[0], f[3] * f[4] * (100 - (f[6] or 0)) // 100) for f in filas]
        esperado = sum(p for _, p in parciales)
        lineas = [f"id {f[0]}: {f[3]} × {f[4]} × (100 − {f[6] or 0}) / 100 = {f[3] * f[4] * (100 - (f[6] or 0))} / 100 = {p}" for f, (_, p) in zip(filas, parciales)]
        regla = t(idioma, "COALESCE(descuento, 0) sustituye los NULL por 0. Todos los operandos son enteros, así que la división / 100 en SQLite es entera (trunca) fila a fila antes de sumar.", "COALESCE(descuento, 0) replaces NULL with 0. All operands are integers, so the / 100 division in SQLite is integer division (it truncates) row by row before summing.")
        cierre = f"{' + '.join(str(p) for _, p in parciales)} = {esperado}"
    resultado = _consultar(script, consulta)
    if modo == "grupos":
        obtenido = len(resultado)
    elif modo == "rank":
        obtenido = next(r for i, r in resultado if i == objetivo[0])
    else:
        obtenido = resultado[0][0]
    if modo == "avg":
        _exigir(abs(float(obtenido) - float(Fraction(esperado))) < 0.006, f"sql avg: sqlite {obtenido} ≠ {esperado}")
    else:
        _exigir(str(obtenido) == str(esperado), f"sql {modo}: sqlite {obtenido!r} ≠ {esperado!r}")
    instruccion = t(
        idioma,
        f"Dado este script de SQLite:\n\n{_bloque(script, 'sql')}\n\n{pregunta}\n\n{_bloque(consulta, 'sql')}",
        f"Given this SQLite script:\n\n{_bloque(script, 'sql')}\n\n{pregunta}\n\n{_bloque(consulta, 'sql')}",
    )
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{t(idioma, 'Resultado', 'Result')}: {cierre}."
    pasos += f"\n\n{_comprobacion(idioma)}: " + t(idioma, "ejecutada en SQLite, la consulta devuelve exactamente ese valor.", "run in SQLite, the query returns exactly that value.")
    return Problema(instruccion, pasos, str(esperado), "sql_ejecutado")


# --- 35. Navegar un documento JSON ------------------------------------------------------------------

NOMBRES_JSON = ("ana", "luis", "marta", "pedro", "sofia", "diego")
CIUDADES_JSON = ("madrid", "bogota", "lima", "quito", "sevilla", "monterrey")
ETIQUETAS_JSON = ("admin", "beta", "soporte", "ventas", "dev")


def json_datos(rng: random.Random, idioma: str) -> Problema | None:
    usuarios = []
    for i, nombre in enumerate(rng.sample(NOMBRES_JSON, rng.randint(4, 6)), start=1):
        usuarios.append({
            "id": i * 10 + rng.randint(0, 9),
            "nombre": nombre,
            "activo": rng.random() < 0.6,
            "puntos": rng.randint(0, 500),
            "etiquetas": rng.sample(ETIQUETAS_JSON, rng.randint(0, 3)),
            "direccion": {"ciudad": rng.choice(CIUDADES_JSON), "cp": rng.randint(10000, 99999)},
        })
    documento = {"usuarios": usuarios, "total": len(usuarios)}
    texto = json.dumps(documento, ensure_ascii=False, indent=2)
    _exigir(json.loads(texto) == documento, "json: la ida y vuelta no coincide")
    modo = rng.choice(("ruta", "suma_activos", "etiqueta", "max_puntos", "ultimo", "claves"))
    if modo == "ruta":
        k = rng.randrange(len(usuarios))
        campo = rng.choice(("ciudad", "cp"))
        expresion = f'datos["usuarios"][{k}]["direccion"]["{campo}"]'
        esperado = usuarios[k]["direccion"][campo]
        lineas = [
            t(idioma, f'`datos["usuarios"]` es la lista de {len(usuarios)} usuarios.', f'`datos["usuarios"]` is the list of {len(usuarios)} users.'),
            t(idioma, f"El índice {k} (empezando en 0) es el usuario «{usuarios[k]['nombre']}».", f"Index {k} (counting from 0) is user \"{usuarios[k]['nombre']}\"."),
            t(idioma, f'Su `direccion` es un objeto anidado; `["{campo}"]` vale {json.dumps(esperado, ensure_ascii=False)}.', f'Its `direccion` is a nested object; `["{campo}"]` is {json.dumps(esperado, ensure_ascii=False)}.'),
        ]
    elif modo == "suma_activos":
        expresion = 'sum(u["puntos"] for u in datos["usuarios"] if u["activo"])'
        activos = [u for u in usuarios if u["activo"]]
        esperado = sum(u["puntos"] for u in activos)
        lineas = [f"{u['nombre']}: activo = {json.dumps(u['activo'])}" + (f", puntos {u['puntos']} ✓" if u["activo"] else "") for u in usuarios]
        lineas.append(f"{t(idioma, 'Suma', 'Sum')}: {' + '.join(str(u['puntos']) for u in activos) or '0'} = {esperado}.")
    elif modo == "etiqueta":
        etiqueta = rng.choice(ETIQUETAS_JSON)
        expresion = f'sum(1 for u in datos["usuarios"] if "{etiqueta}" in u["etiquetas"])'
        esperado = sum(1 for u in usuarios if etiqueta in u["etiquetas"])
        lineas = [f"{u['nombre']}: {json.dumps(u['etiquetas'])}" + (" ✓" if etiqueta in u["etiquetas"] else "") for u in usuarios]
    elif modo == "max_puntos":
        mayor = max(u["puntos"] for u in usuarios)
        if sum(1 for u in usuarios if u["puntos"] == mayor) != 1:
            return None
        expresion = 'max(datos["usuarios"], key=lambda u: u["puntos"])["nombre"]'
        esperado = next(u["nombre"] for u in usuarios if u["puntos"] == mayor)
        lineas = [f"{u['nombre']}: {u['puntos']}" for u in usuarios]
        lineas.append(t(idioma, f"El máximo es {mayor}, de «{esperado}».", f"The maximum is {mayor}, belonging to \"{esperado}\"."))
    elif modo == "ultimo":
        expresion = 'datos["usuarios"][-1]["id"]'
        esperado = usuarios[-1]["id"]
        lineas = [t(idioma, f"El índice −1 es el último elemento de la lista: «{usuarios[-1]['nombre']}», con id {esperado}.", f"Index −1 is the last element of the list: \"{usuarios[-1]['nombre']}\", with id {esperado}.")]
    else:
        k = rng.randrange(len(usuarios))
        expresion = f'len(datos["usuarios"][{k}])'
        esperado = len(usuarios[k])
        lineas = [t(idioma, f"`len` de un diccionario cuenta sus claves de primer nivel: {', '.join(usuarios[k].keys())} → {esperado} (las claves anidadas de `direccion` no cuentan).", f"`len` of a dictionary counts its top-level keys: {', '.join(usuarios[k].keys())} → {esperado} (the nested keys inside `direccion` do not count).")]
    espacio = {"datos": json.loads(texto)}
    obtenido = eval(expresion, {"__builtins__": {"sum": sum, "len": len, "max": max}}, espacio)
    _exigir(obtenido == esperado, f"json: eval {obtenido!r} ≠ {esperado!r}")
    instruccion = t(
        idioma,
        f"`datos` es el resultado de `json.loads` sobre este documento:\n\n{_bloque(texto, 'json')}\n\n¿Qué devuelve `{expresion}`?",
        f"`datos` is the result of `json.loads` on this document:\n\n{_bloque(texto, 'json')}\n\nWhat does `{expresion}` return?",
    )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(idioma, "evaluada sobre el documento, la expresión devuelve exactamente", "evaluated on the document, the expression returns exactly") + f" {json.dumps(esperado, ensure_ascii=False)}."
    return Problema(instruccion, pasos, str(esperado), "json_datos")


# --- 36. Expresiones cron --------------------------------------------------------------------------

DIAS_SEMANA = {
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}


def _campo_cron(campo: str, valor: int) -> bool:
    """Indica si `valor` cumple un campo cron con listas, rangos y pasos (`*/n`, `a-b`, `a,b`)."""
    for parte in campo.split(","):
        paso = 1
        if "/" in parte:
            parte, paso_txt = parte.split("/")
            paso = int(paso_txt)
        if parte == "*":
            inicio, fin = 0, 10**6
        elif "-" in parte:
            inicio, fin = (int(x) for x in parte.split("-"))
        else:
            inicio = fin = int(parte)
        if inicio <= valor <= fin and (valor - inicio) % paso == 0:
            return True
    return False


def _coincide_cron(expresion: str, minuto: int, hora: int, dia_cron: int) -> bool:
    campo_min, campo_hora, _, _, campo_dow = expresion.split()
    dow = campo_dow.replace("7", "0")
    return _campo_cron(campo_min, minuto) and _campo_cron(campo_hora, hora) and _campo_cron(dow, dia_cron)


def _ejecuciones_semana(expresion: str) -> dict[int, list[tuple[int, int]]]:
    """Minutos (hora, minuto) en que dispara cada día de la semana; la clave 0 es lunes (cron 1)."""
    por_dia: dict[int, list[tuple[int, int]]] = {}
    for dia in range(7):
        dia_cron = (dia + 1) % 7
        por_dia[dia] = [(h, m) for h in range(24) for m in range(60) if _coincide_cron(expresion, m, h, dia_cron)]
    return por_dia


def cron(rng: random.Random, idioma: str) -> Problema | None:
    plantilla = rng.choice(("cada_n", "cada_n_horas", "diaria", "laborables", "franja", "medias", "finde", "lmv"))
    m, h = rng.randint(0, 59), rng.randint(0, 23)
    h1 = rng.randint(6, 12)
    h2 = rng.randint(h1 + 2, 20)
    if plantilla == "cada_n":
        n = rng.choice((5, 10, 15, 20, 30))
        expresion, formula, por_dia = f"*/{n} * * * *", f"60/{n} × 24 = {60 // n} × 24", 1440 // n
    elif plantilla == "cada_n_horas":
        n = rng.choice((2, 3, 4, 6, 8, 12))
        expresion, formula, por_dia = f"0 */{n} * * *", f"24/{n}", 24 // n
    elif plantilla == "diaria":
        expresion, formula, por_dia = f"{m} {h} * * *", "1", 1
    elif plantilla == "laborables":
        expresion, formula, por_dia = f"{m} {h} * * 1-5", None, None
    elif plantilla == "franja":
        n = rng.choice((10, 15, 20, 30))
        expresion, formula, por_dia = f"*/{n} {h1}-{h2} * * *", f"({h2} − {h1} + 1) × 60/{n} = {h2 - h1 + 1} × {60 // n}", (h2 - h1 + 1) * (60 // n)
    elif plantilla == "medias":
        expresion, formula, por_dia = f"0,30 {h1}-{h2} * * 1-5", None, None
    elif plantilla == "finde":
        expresion, formula, por_dia = f"{m} {h} * * {rng.choice(('0', '6', '7'))}", None, None
    else:
        expresion, formula, por_dia = f"0 {h} * * 1,3,5", None, None
    semana = _ejecuciones_semana(expresion)
    total_semana = sum(len(v) for v in semana.values())
    campos = t(idioma, "(minuto hora día-del-mes mes día-de-la-semana; 1-5 = lunes a viernes, 0 o 7 = domingo)", "(minute hour day-of-month month day-of-week; 1-5 = Monday to Friday, 0 or 7 = Sunday)")
    modo = rng.choice(("dia", "semana", "siguiente")) if por_dia is not None else rng.choice(("semana", "siguiente"))
    if modo == "dia":
        _exigir(len(semana[0]) == por_dia, f"cron {expresion}: fórmula {por_dia} ≠ enumeración {len(semana[0])}")
        instruccion = t(idioma, f"¿Cuántas veces al día se ejecuta la tarea cron `{expresion}` {campos}?", f"How many times a day does the cron job `{expresion}` run {campos}?")
        lineas = [t(idioma, f"Campos: minuto `{expresion.split()[0]}`, hora `{expresion.split()[1]}`, sin restricción de día.", f"Fields: minute `{expresion.split()[0]}`, hour `{expresion.split()[1]}`, no day restriction."), f"{formula} = {por_dia}."]
        respuesta = por_dia
        comprobacion = t(idioma, f"enumerando los 1440 minutos del día, coinciden exactamente {por_dia}; la primera ejecución es a las {semana[0][0][0]:02d}:{semana[0][0][1]:02d} y la última a las {semana[0][-1][0]:02d}:{semana[0][-1][1]:02d}.", f"enumerating the 1440 minutes of a day, exactly {por_dia} match; the first run is at {semana[0][0][0]:02d}:{semana[0][0][1]:02d} and the last at {semana[0][-1][0]:02d}:{semana[0][-1][1]:02d}.")
    elif modo == "semana":
        instruccion = t(idioma, f"¿Cuántas veces a la semana se ejecuta la tarea cron `{expresion}` {campos}?", f"How many times a week does the cron job `{expresion}` run {campos}?")
        lineas = [f"{DIAS_SEMANA[idioma][d]}: {len(v)}" for d, v in semana.items()]
        respuesta = total_semana
        comprobacion = f"{' + '.join(str(len(v)) for v in semana.values())} = {total_semana}."
    else:
        dia = rng.choice([d for d, v in semana.items() if len(v) >= 1])
        ejecuciones = semana[dia]
        if len(ejecuciones) < 2 and rng.random() < 0.5:
            return None
        ultima = ejecuciones[-1]
        tope = ultima[0] * 60 + ultima[1] - 1
        if tope < 0:
            return None
        ahora = rng.randint(0, tope)
        siguiente = next(e for e in ejecuciones if e[0] * 60 + e[1] > ahora)
        respuesta_txt = f"{siguiente[0]:02d}:{siguiente[1]:02d}"
        instruccion = t(
            idioma,
            f"La tarea cron `{expresion}` {campos} está programada. Si hoy es {DIAS_SEMANA[idioma][dia]} y son las {ahora // 60:02d}:{ahora % 60:02d}, ¿a qué hora (HH:MM) se ejecuta la próxima vez hoy?",
            f"The cron job `{expresion}` {campos} is scheduled. If today is {DIAS_SEMANA[idioma][dia]} and the time is {ahora // 60:02d}:{ahora % 60:02d}, at what time (HH:MM) does it next run today?",
        )
        proximas = [e for e in ejecuciones if e[0] * 60 + e[1] > ahora][:4]
        lineas = [
            t(idioma, f"El día de la semana ({DIAS_SEMANA[idioma][dia]}) cumple el campo `{expresion.split()[4]}`.", f"The weekday ({DIAS_SEMANA[idioma][dia]}) satisfies the `{expresion.split()[4]}` field."),
            t(idioma, f"Ejecuciones de hoy posteriores a las {ahora // 60:02d}:{ahora % 60:02d}: {', '.join(f'{a:02d}:{b:02d}' for a, b in proximas)}{'…' if len(proximas) == 4 else ''}.", f"Today's runs after {ahora // 60:02d}:{ahora % 60:02d}: {', '.join(f'{a:02d}:{b:02d}' for a, b in proximas)}{'…' if len(proximas) == 4 else ''}."),
            t(idioma, f"La primera es {respuesta_txt}.", f"The first one is {respuesta_txt}."),
        ]
        respuesta = respuesta_txt
        comprobacion = t(idioma, f"{respuesta_txt} cumple minuto `{expresion.split()[0]}` y hora `{expresion.split()[1]}`, y ningún minuto entre {ahora // 60:02d}:{ahora % 60:02d} y esa hora los cumple.", f"{respuesta_txt} satisfies minute `{expresion.split()[0]}` and hour `{expresion.split()[1]}`, and no minute between {ahora // 60:02d}:{ahora % 60:02d} and then does.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "cron")


# --- 37. IEEE 754 y fracciones binarias ------------------------------------------------------------


def _valor_float32_exacto(rng: random.Random) -> Fraction:
    if rng.random() < 0.4:
        return Fraction(rng.randint(1, 300)) * rng.choice((1, -1))
    return Fraction(rng.randint(1, 63), 1 << rng.randint(1, 4)) * rng.choice((1, 1, -1))


def ieee754(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("codificar", "decodificar", "fraccion"))
    if modo == "fraccion":
        denominador = 1 << rng.randint(2, 5)
        valor = Fraction(rng.randint(1, denominador - 1), denominador)
        bits, resto, lineas = [], valor, []
        while resto:
            resto *= 2
            bit = 1 if resto >= 1 else 0
            lineas.append(f"{_num(resto / 2)} × 2 = {_num(resto)} → {t(idioma, 'bit', 'bit')} {bit}" + (f", {t(idioma, 'queda', 'carry on with')} {_num(resto - 1)}" if bit and resto - 1 else ""))
            if bit:
                resto -= 1
            bits.append(str(bit))
        binario = "0." + "".join(bits)
        _exigir(sum(Fraction(int(b), 1 << (i + 1)) for i, b in enumerate(bits)) == valor, "fracción binaria")
        instruccion = t(idioma, f"Escribe {_num(valor)} en binario (parte fraccionaria exacta, sin exponente).", f"Write {_num(valor)} in binary (exact fractional part, no exponent).")
        pasos = t(idioma, "Multiplico por 2 repetidamente: la parte entera de cada producto es el siguiente bit tras la coma.", "I repeatedly multiply by 2: the integer part of each product is the next bit after the point.") + "\n\n" + _enumerar(lineas)
        pasos += f"\n\n{_comprobacion(idioma)}: {' + '.join(f'{b}·2^-{i + 1}' for i, b in enumerate(bits) if b == '1')} = {_num(valor)}."
        return Problema(instruccion, pasos, binario, "ieee754")
    valor = _valor_float32_exacto(rng)
    empaquetado = struct.pack(">f", float(valor))
    hexadecimal = empaquetado.hex()
    bits32 = format(int.from_bytes(empaquetado, "big"), "032b")
    signo, exp_bits, mant_bits = bits32[0], bits32[1:9], bits32[9:]
    exponente = int(exp_bits, 2) - 127
    magnitud = abs(valor)
    _exigir((1 + Fraction(int(mant_bits, 2), 1 << 23)) * Fraction(2) ** exponente == magnitud, "ieee754: descomposición")
    mantisa_frac = magnitud / Fraction(2) ** exponente - 1
    lineas = [
        t(idioma, f"Signo: {'negativo → 1' if valor < 0 else 'positivo → 0'}.", f"Sign: {'negative → 1' if valor < 0 else 'positive → 0'}."),
        t(idioma, f"Normalizo: {_num(magnitud)} = {_num(1 + mantisa_frac)} × 2^{exponente}.", f"Normalise: {_num(magnitud)} = {_num(1 + mantisa_frac)} × 2^{exponente}."),
        t(idioma, f"Exponente con sesgo 127: {exponente} + 127 = {exponente + 127} = {exp_bits}.", f"Biased exponent (bias 127): {exponente} + 127 = {exponente + 127} = {exp_bits}."),
        t(idioma, f"Mantisa (23 bits, sin el 1 implícito): {_num(mantisa_frac)} = {mant_bits}.", f"Mantissa (23 bits, implicit 1 dropped): {_num(mantisa_frac)} = {mant_bits}."),
        t(idioma, f"Bits: {signo} {exp_bits} {_agrupar(mant_bits)} → hexadecimal {hexadecimal}.", f"Bits: {signo} {exp_bits} {_agrupar(mant_bits)} → hexadecimal {hexadecimal}."),
    ]
    if modo == "codificar":
        instruccion = t(idioma, f"Representa {_num(valor)} como float de 32 bits IEEE 754 (binary32). Responde con los 8 dígitos hexadecimales en minúsculas, sin prefijo.", f"Represent {_num(valor)} as a 32-bit IEEE 754 float (binary32). Answer with the 8 lowercase hexadecimal digits, no prefix.")
        respuesta = hexadecimal
        comprobacion = t(idioma, f"(−1)^{signo} × {_num(1 + mantisa_frac)} × 2^{exponente} = {_num(valor)}.", f"(−1)^{signo} × {_num(1 + mantisa_frac)} × 2^{exponente} = {_num(valor)}.")
    else:
        instruccion = t(idioma, f"El patrón de bits 0x{hexadecimal} es un float de 32 bits IEEE 754. ¿Qué valor decimal representa?", f"The bit pattern 0x{hexadecimal} is a 32-bit IEEE 754 float. Which decimal value does it represent?")
        lineas = [
            f"0x{hexadecimal} = {signo} {exp_bits} {_agrupar(mant_bits)} ({t(idioma, 'signo, exponente, mantisa', 'sign, exponent, mantissa')}).",
            t(idioma, f"Exponente: {exp_bits} = {exponente + 127}; menos el sesgo 127 → {exponente}.", f"Exponent: {exp_bits} = {exponente + 127}; minus the 127 bias → {exponente}."),
            t(idioma, f"Mantisa: 1 + {mant_bits} en binario = 1 + {_num(mantisa_frac)} = {_num(1 + mantisa_frac)}.", f"Mantissa: 1 + binary {mant_bits} = 1 + {_num(mantisa_frac)} = {_num(1 + mantisa_frac)}."),
            f"({'−' if signo == '1' else '+'}) {_num(1 + mantisa_frac)} × 2^{exponente} = {_num(valor)}.",
        ]
        respuesta = _num(valor)
        comprobacion = t(idioma, f"codificar {_num(valor)} de vuelta da {hexadecimal}.", f"encoding {_num(valor)} back yields {hexadecimal}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "ieee754")


# --- 38. Programación dinámica ---------------------------------------------------------------------

PALABRAS_EDICION = ("casa", "caso", "cosa", "masa", "mesa", "pesa", "peso", "piso", "gato", "pato", "plato", "plata", "rata", "ramo", "remo", "reto", "roto", "moto")


def _lcs_fuerza_bruta(a: str, b: str) -> int:
    mejor = 0
    for mascara in range(1 << len(a)):
        sub = "".join(c for i, c in enumerate(a) if mascara >> i & 1)
        it = iter(b)
        if all(c in it for c in sub):
            mejor = max(mejor, len(sub))
    return mejor


def programacion_dinamica(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("monedas_formas", "monedas_minimo", "lcs", "edicion", "mochila"))
    if modo in ("monedas_formas", "monedas_minimo"):
        monedas = rng.choice(((1, 2, 5), (1, 3, 4), (2, 3, 5), (1, 5, 10), (3, 4)))
        cantidad = rng.randint(7, 20)
        if modo == "monedas_formas":
            dp = [1] + [0] * cantidad
            lineas = []
            for moneda in monedas:
                for x in range(moneda, cantidad + 1):
                    dp[x] += dp[x - moneda]
                lineas.append(t(idioma, f"tras la moneda {moneda}: dp = {_lista(dp)}", f"after coin {moneda}: dp = {_lista(dp)}"))
            esperado = dp[cantidad]
            fuerza = sum(1 for combo in itertools.product(*(range(cantidad // m + 1) for m in monedas)) if sum(c * m for c, m in zip(combo, monedas)) == cantidad)
            _exigir(fuerza == esperado, "monedas: formas")
            if esperado == 0:
                return None
            instruccion = t(idioma, f"Con monedas de {', '.join(map(str, monedas))} (cantidad ilimitada de cada una), ¿de cuántas formas distintas se puede formar exactamente {cantidad}? El orden no importa.", f"With coins of {', '.join(map(str, monedas))} (unlimited supply), in how many distinct ways can exactly {cantidad} be formed? Order does not matter.")
            regla = t(idioma, "dp[x] = formas de sumar x. Recorro las monedas una a una (así no se cuentan ordenaciones) y para cada x sumo dp[x − moneda].", "dp[x] = ways to make x. I process coins one at a time (so orderings are not counted) and for each x add dp[x − coin].")
            comprobacion = t(idioma, f"una enumeración por fuerza bruta de todas las combinaciones de cantidades da también {esperado}.", f"a brute-force enumeration of all count combinations also gives {esperado}.")
        else:
            inf = 10**9
            dp = [0] + [inf] * cantidad
            for x in range(1, cantidad + 1):
                dp[x] = min((dp[x - m] + 1 for m in monedas if m <= x), default=inf)
            esperado = dp[cantidad]
            if esperado >= inf:
                return None
            fuerza = min((sum(combo) for combo in itertools.product(*(range(cantidad // m + 1) for m in monedas)) if sum(c * m for c, m in zip(combo, monedas)) == cantidad), default=None)
            _exigir(fuerza == esperado, "monedas: mínimo")
            codicioso, resto = 0, cantidad
            for m in sorted(monedas, reverse=True):
                codicioso += resto // m
                resto %= m
            lineas = [f"dp = {_lista(dp)}"]
            lineas.append(t(idioma, f"dp[{cantidad}] = {esperado}.", f"dp[{cantidad}] = {esperado}."))
            if resto == 0 and codicioso != esperado:
                lineas.append(t(idioma, f"El método codicioso (mayor moneda primero) usaría {codicioso}: no es óptimo con estas monedas.", f"The greedy method (largest coin first) would use {codicioso}: not optimal with these coins."))
            instruccion = t(idioma, f"Con monedas de {', '.join(map(str, monedas))}, ¿cuál es el mínimo número de monedas para formar exactamente {cantidad}?", f"With coins of {', '.join(map(str, monedas))}, what is the minimum number of coins to form exactly {cantidad}?")
            regla = t(idioma, "dp[x] = mínimo de monedas para x, con dp[0] = 0 y dp[x] = 1 + min(dp[x − m]) sobre las monedas m ≤ x.", "dp[x] = minimum coins for x, with dp[0] = 0 and dp[x] = 1 + min(dp[x − m]) over coins m ≤ x.")
            comprobacion = t(idioma, f"probando todas las combinaciones de cantidades, el mínimo también es {esperado}.", f"trying every combination of counts, the minimum is also {esperado}.")
    elif modo == "lcs":
        alfabeto = "abcd"
        a = "".join(rng.choice(alfabeto) for _ in range(rng.randint(4, 6)))
        b = "".join(rng.choice(alfabeto) for _ in range(rng.randint(4, 6)))
        tabla = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
        for i in range(1, len(a) + 1):
            for j in range(1, len(b) + 1):
                tabla[i][j] = tabla[i - 1][j - 1] + 1 if a[i - 1] == b[j - 1] else max(tabla[i - 1][j], tabla[i][j - 1])
        esperado = tabla[len(a)][len(b)]
        _exigir(_lcs_fuerza_bruta(a, b) == esperado, "lcs")
        if esperado < 2:
            return None
        lineas = [f"{t(idioma, 'fila', 'row')} {a[i - 1]}: {_lista(tabla[i][1:])}" for i in range(1, len(a) + 1)]
        instruccion = t(idioma, f"¿Cuál es la longitud de la subsecuencia común más larga (LCS) de \"{a}\" y \"{b}\"?", f"What is the length of the longest common subsequence (LCS) of \"{a}\" and \"{b}\"?")
        regla = t(idioma, f"Tabla L[i][j] = LCS de los prefijos a[:i] y b[:j]: si los caracteres coinciden, L[i−1][j−1] + 1; si no, max(L[i−1][j], L[i][j−1]). Columnas: {' '.join(b)}.", f"Table L[i][j] = LCS of prefixes a[:i] and b[:j]: if the characters match, L[i−1][j−1] + 1; otherwise max(L[i−1][j], L[i][j−1]). Columns: {' '.join(b)}.")
        comprobacion = t(idioma, f"la esquina inferior derecha vale {esperado} y una enumeración de todas las subsecuencias de \"{a}\" confirma que ninguna más larga aparece en \"{b}\".", f"the bottom-right corner is {esperado} and enumerating every subsequence of \"{a}\" confirms no longer one appears in \"{b}\".")
    elif modo == "edicion":
        a, b = rng.sample(PALABRAS_EDICION, 2)
        tabla = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
        for i in range(len(a) + 1):
            for j in range(len(b) + 1):
                if i == 0 or j == 0:
                    tabla[i][j] = i + j
                else:
                    tabla[i][j] = min(tabla[i - 1][j] + 1, tabla[i][j - 1] + 1, tabla[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
        esperado = tabla[len(a)][len(b)]

        def _recursivo(x: str, y: str) -> int:
            if not x or not y:
                return len(x) + len(y)
            if x[0] == y[0]:
                return _recursivo(x[1:], y[1:])
            return 1 + min(_recursivo(x[1:], y), _recursivo(x, y[1:]), _recursivo(x[1:], y[1:]))

        _exigir(_recursivo(a, b) == esperado, "edición")
        lineas = [f"{t(idioma, 'fila', 'row')} ∅: {_lista(tabla[0])}"] + [f"{t(idioma, 'fila', 'row')} {a[i - 1]}: {_lista(tabla[i])}" for i in range(1, len(a) + 1)]
        instruccion = t(idioma, f"¿Cuál es la distancia de edición (Levenshtein: inserción, borrado o sustitución cuestan 1) entre \"{a}\" y \"{b}\"?", f"What is the edit distance (Levenshtein: insertion, deletion or substitution cost 1) between \"{a}\" and \"{b}\"?")
        regla = t(idioma, f"Tabla D[i][j] = distancia entre a[:i] y b[:j]; D[i][0] = i, D[0][j] = j y D[i][j] = min(D[i−1][j] + 1, D[i][j−1] + 1, D[i−1][j−1] + [a_i ≠ b_j]). Columnas: ∅ {' '.join(b)}.", f"Table D[i][j] = distance between a[:i] and b[:j]; D[i][0] = i, D[0][j] = j and D[i][j] = min(D[i−1][j] + 1, D[i][j−1] + 1, D[i−1][j−1] + [a_i ≠ b_j]). Columns: ∅ {' '.join(b)}.")
        comprobacion = t(idioma, f"la esquina inferior derecha vale {esperado}; una recursión directa sobre las dos cadenas da lo mismo.", f"the bottom-right corner is {esperado}; a direct recursion over both strings agrees.")
    else:
        objetos = [(rng.randint(1, 6), rng.randint(1, 12)) for _ in range(rng.randint(3, 4))]
        capacidad = rng.randint(5, 12)
        mejor = 0
        subconjuntos = []
        for r in range(len(objetos) + 1):
            for sub in itertools.combinations(range(len(objetos)), r):
                peso = sum(objetos[i][0] for i in sub)
                valor = sum(objetos[i][1] for i in sub)
                if peso <= capacidad:
                    subconjuntos.append((sub, peso, valor))
                    mejor = max(mejor, valor)
        if sum(1 for _, _, v in subconjuntos if v == mejor) != 1:
            return None
        dp = [0] * (capacidad + 1)
        for peso, valor in objetos:
            for c in range(capacidad, peso - 1, -1):
                dp[c] = max(dp[c], dp[c - peso] + valor)
        _exigir(dp[capacidad] == mejor, "mochila")
        esperado = mejor
        lineas = [f"{{{', '.join(str(i + 1) for i in sub)}}}: {t(idioma, 'peso', 'weight')} {p}, {t(idioma, 'valor', 'value')} {v}" + (" ✓" if v == mejor else "") for sub, p, v in subconjuntos if sub]
        instruccion = t(idioma, f"Mochila 0/1 con capacidad {capacidad}. Objetos (peso, valor): {', '.join(f'{i + 1}: ({p}, {v})' for i, (p, v) in enumerate(objetos))}. ¿Cuál es el valor máximo que cabe?", f"0/1 knapsack with capacity {capacidad}. Items (weight, value): {', '.join(f'{i + 1}: ({p}, {v})' for i, (p, v) in enumerate(objetos))}. What is the maximum value that fits?")
        regla = t(idioma, f"Con {len(objetos)} objetos hay {1 << len(objetos)} subconjuntos; listo los que caben (peso ≤ {capacidad}) y tomo el de mayor valor.", f"With {len(objetos)} items there are {1 << len(objetos)} subsets; I list those that fit (weight ≤ {capacidad}) and take the most valuable.")
        comprobacion = t(idioma, f"la tabla dp de la mochila (dp[c] = mejor valor con capacidad c) termina en dp = {_lista(dp)}, y dp[{capacidad}] = {esperado}.", f"the knapsack dp table (dp[c] = best value with capacity c) ends as dp = {_lista(dp)}, and dp[{capacidad}] = {esperado}.")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "programacion_dinamica")


# --- 39. Recuentos en algoritmos de ordenación y búsqueda ---------------------------------------------


def ordenacion_conteo(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("burbuja", "insercion", "seleccion", "binaria"))
    datos = rng.sample(range(1, 60), rng.randint(6, 8))
    if modo == "burbuja":
        a = datos[:]
        intercambios = 0
        for i in range(len(a)):
            for j in range(len(a) - 1 - i):
                if a[j] > a[j + 1]:
                    a[j], a[j + 1] = a[j + 1], a[j]
                    intercambios += 1
        inversiones = [(x, y) for i, x in enumerate(datos) for y in datos[i + 1:] if x > y]
        _exigir(len(inversiones) == intercambios, "burbuja: inversiones ≠ intercambios")
        if intercambios == 0:
            return None
        instruccion = t(idioma, f"¿Cuántos intercambios de elementos adyacentes realiza el ordenamiento burbuja (bubble sort) estándar para ordenar {_lista(datos)} de menor a mayor?", f"How many adjacent swaps does standard bubble sort perform to sort {_lista(datos)} in ascending order?")
        regla = t(idioma, "Cada intercambio de burbuja deshace exactamente una inversión (un par i < j con a[i] > a[j]), así que el total es el número de inversiones.", "Each bubble swap undoes exactly one inversion (a pair i < j with a[i] > a[j]), so the total is the number of inversions.")
        lineas = [f"{x}: {t(idioma, 'menores a su derecha', 'smaller values to its right')}: {_lista([y for y in datos[i + 1:] if y < x])} → {sum(1 for y in datos[i + 1:] if y < x)}" for i, x in enumerate(datos)]
        esperado = intercambios
        comprobacion = t(idioma, f"simulando la burbuja pasada a pasada se cuentan también {intercambios} intercambios.", f"simulating bubble sort pass by pass also counts {intercambios} swaps.")
    elif modo == "insercion":
        a = datos[:]
        comparaciones, lineas = 0, []
        for i in range(1, len(a)):
            clave, j, desplazados = a[i], i - 1, 0
            while j >= 0 and a[j] > clave:
                a[j + 1] = a[j]
                j -= 1
                desplazados += 1
                comparaciones += 1
            if j >= 0:
                comparaciones += 1
            a[j + 1] = clave
            lineas.append(t(idioma, f"insertar {clave}: {desplazados} desplazamiento(s), {desplazados + (1 if j >= 0 else 0)} comparación(es) → {_lista(a[:i + 1])}", f"insert {clave}: {desplazados} shift(s), {desplazados + (1 if j >= 0 else 0)} comparison(s) → {_lista(a[:i + 1])}"))
        codigo = "def insercion(a):\n    comparaciones = 0\n    for i in range(1, len(a)):\n        clave, j = a[i], i - 1\n        while j >= 0:\n            comparaciones += 1\n            if a[j] <= clave:\n                break\n            a[j + 1] = a[j]\n            j -= 1\n        a[j + 1] = clave\n    return comparaciones\n\n" f"print(insercion({_lista(datos)}))"
        _exigir(int(_ejecutar(codigo)) == comparaciones, "inserción: comparaciones")
        instruccion = t(idioma, "¿Qué imprime este programa (número de comparaciones `a[j] <= clave` del ordenamiento por inserción)?", "What does this program print (number of `a[j] <= clave` comparisons made by insertion sort)?") + "\n\n" + _bloque(codigo)
        regla = t(idioma, "Cada elemento se compara con los anteriores de derecha a izquierda hasta encontrar uno menor o igual (una comparación extra) o agotar el prefijo (sin comparación extra).", "Each element is compared with the previous ones from right to left until a smaller-or-equal one is found (one extra comparison) or the prefix runs out (no extra comparison).")
        esperado = comparaciones
        comprobacion = t(idioma, f"la suma de comparaciones por inserción da {comparaciones}; con la lista ya ordenada serían {len(datos) - 1} y con la inversa {len(datos) * (len(datos) - 1) // 2}.", f"adding the comparisons per insertion gives {comparaciones}; for an already sorted list it would be {len(datos) - 1} and for the reverse {len(datos) * (len(datos) - 1) // 2}.")
    elif modo == "seleccion":
        a = datos[:]
        intercambios, lineas = 0, []
        for i in range(len(a) - 1):
            minimo = min(range(i, len(a)), key=lambda k: a[k])
            if minimo != i:
                a[i], a[minimo] = a[minimo], a[i]
                intercambios += 1
                lineas.append(t(idioma, f"posición {i}: el mínimo del resto es {a[i]} (estaba en {minimo}) → intercambio → {_lista(a)}", f"position {i}: minimum of the rest is {a[i]} (was at {minimo}) → swap → {_lista(a)}"))
            else:
                lineas.append(t(idioma, f"posición {i}: {a[i]} ya es el mínimo → sin intercambio", f"position {i}: {a[i]} is already the minimum → no swap"))
        if intercambios == 0:
            return None
        instruccion = t(idioma, f"El ordenamiento por selección recorre las posiciones 0 a n−2, busca el mínimo del resto y lo intercambia con la posición actual solo si no está ya ahí. ¿Cuántos intercambios hace sobre {_lista(datos)}?", f"Selection sort walks positions 0 to n−2, finds the minimum of the rest and swaps it into the current position only if it is not already there. How many swaps does it make on {_lista(datos)}?")
        regla = t(idioma, "Como máximo hay un intercambio por posición; cuento solo las posiciones donde el mínimo no estaba ya colocado.", "There is at most one swap per position; I count only the positions where the minimum was not already in place.")
        esperado = intercambios
        comprobacion = t(idioma, f"{intercambios} intercambios ≤ n − 1 = {len(datos) - 1}, y la lista final {_lista(a)} está ordenada.", f"{intercambios} swaps ≤ n − 1 = {len(datos) - 1}, and the final list {_lista(a)} is sorted.")
    else:
        ordenados = sorted(rng.sample(range(1, 100), rng.randint(9, 16)))
        objetivo = rng.choice(ordenados)
        lo, hi, iteraciones, lineas = 0, len(ordenados) - 1, 0, []
        while lo <= hi:
            iteraciones += 1
            mid = (lo + hi) // 2
            if ordenados[mid] == objetivo:
                lineas.append(f"lo = {lo}, hi = {hi} → mid = {mid}, a[mid] = {ordenados[mid]} = {objetivo} ✓")
                break
            if ordenados[mid] < objetivo:
                lineas.append(f"lo = {lo}, hi = {hi} → mid = {mid}, a[mid] = {ordenados[mid]} < {objetivo} → lo = {mid + 1}")
                lo = mid + 1
            else:
                lineas.append(f"lo = {lo}, hi = {hi} → mid = {mid}, a[mid] = {ordenados[mid]} > {objetivo} → hi = {mid - 1}")
                hi = mid - 1
        if iteraciones < 2:
            return None
        codigo = "def busqueda(a, x):\n    lo, hi, iteraciones = 0, len(a) - 1, 0\n    while lo <= hi:\n        iteraciones += 1\n        mid = (lo + hi) // 2\n        if a[mid] == x:\n            return iteraciones\n        if a[mid] < x:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n\n" f"print(busqueda({_lista(ordenados)}, {objetivo}))"
        _exigir(int(_ejecutar(codigo)) == iteraciones, "búsqueda binaria")
        instruccion = t(idioma, "¿Qué imprime este programa (iteraciones de la búsqueda binaria hasta encontrar x)?", "What does this program print (binary search iterations until x is found)?") + "\n\n" + _bloque(codigo)
        regla = t(idioma, f"Sigo lo, hi y mid = (lo + hi) // 2 en cada vuelta sobre {len(ordenados)} elementos.", f"I track lo, hi and mid = (lo + hi) // 2 on each iteration over {len(ordenados)} elements.")
        esperado = iteraciones
        comprobacion = t(idioma, f"{iteraciones} ≤ ⌈log₂({len(ordenados)} + 1)⌉ = {math.ceil(math.log2(len(ordenados) + 1))}, el máximo posible para este tamaño.", f"{iteraciones} ≤ ⌈log₂({len(ordenados)} + 1)⌉ = {math.ceil(math.log2(len(ordenados) + 1))}, the maximum possible for this size.")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "ordenacion_conteo")


# --- 40. Montículos, pilas y notación polaca inversa -----------------------------------------------


def heap_rpn_pila(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("heap", "rpn", "profundidad", "pila"))
    if modo == "heap":
        valores = rng.sample(range(1, 60), rng.randint(6, 8))
        monticulo: list[int] = []
        lineas = []
        for v in valores:
            heapq.heappush(monticulo, v)
            lineas.append(f"push {v} → {_lista(monticulo)}")
        extraer = rng.random() < 0.4
        if extraer:
            minimo = heapq.heappop(monticulo)
            lineas.append(t(idioma, f"pop devuelve {minimo}; el último elemento sube a la raíz y baja (sift-down) → {_lista(monticulo)}", f"pop returns {minimo}; the last element moves to the root and sifts down → {_lista(monticulo)}"))
            instruccion = t(idioma, f"Se insertan en un montículo binario de mínimos (array, sift-up estándar) los valores {', '.join(map(str, valores))} en ese orden y luego se extrae el mínimo. ¿Qué valor queda en la raíz?", f"The values {', '.join(map(str, valores))} are pushed in that order onto a binary min-heap (array, standard sift-up) and then the minimum is popped. Which value is left at the root?")
            esperado = monticulo[0]
            comprobacion = t(idioma, f"la raíz es el menor de los restantes: min({_lista(sorted(monticulo))}) = {esperado}.", f"the root is the smallest remaining value: min({_lista(sorted(monticulo))}) = {esperado}.")
        else:
            k = rng.randint(1, 2)
            instruccion = t(idioma, f"Se insertan en un montículo binario de mínimos (array, sift-up estándar: el nuevo elemento sube mientras sea menor que su padre en (i−1)//2) los valores {', '.join(map(str, valores))} en ese orden. ¿Qué valor queda en la posición {k} del array?", f"The values {', '.join(map(str, valores))} are pushed in that order onto a binary min-heap (array, standard sift-up: the new element rises while smaller than its parent at (i−1)//2). Which value is at index {k} of the array?")
            esperado = monticulo[k]
            comprobacion = t(idioma, f"el array final {_lista(monticulo)} cumple la propiedad de montículo (cada padre ≤ sus hijos) y la posición {k} es hija de la raíz {monticulo[0]} ≤ {esperado}.", f"the final array {_lista(monticulo)} satisfies the heap property (each parent ≤ its children) and index {k} is a child of the root {monticulo[0]} ≤ {esperado}.")
        regla = t(idioma, "Estado del array tras cada operación:", "Array state after each operation:")
    elif modo == "rpn":
        operandos = [rng.randint(1, 9) for _ in range(4)]
        operadores = [rng.choice("+-*") for _ in range(3)]
        tokens = [str(operandos[0]), str(operandos[1]), operadores[0], str(operandos[2]), operadores[1], str(operandos[3]), operadores[2]]
        pila: list[int] = []
        lineas = []
        for token in tokens:
            if token.isdigit():
                pila.append(int(token))
                lineas.append(f"{token}: push → {_lista(pila)}")
            else:
                b, a = pila.pop(), pila.pop()
                resultado = a + b if token == "+" else a - b if token == "-" else a * b
                pila.append(resultado)
                lineas.append(f"{token}: {a} {token} {b} = {resultado} → {_lista(pila)}")
        esperado = pila[0]
        expresion = f"((({operandos[0]} {operadores[0]} {operandos[1]}) {operadores[1]} {operandos[2]}) {operadores[2]} {operandos[3]})"
        _exigir(eval(expresion) == esperado, "rpn")
        instruccion = t(idioma, f"Evalúa la expresión en notación polaca inversa (RPN): `{' '.join(tokens)}`.", f"Evaluate the reverse Polish notation (RPN) expression: `{' '.join(tokens)}`.")
        regla = t(idioma, "Recorro los tokens con una pila: un número se apila; un operador saca dos operandos (el segundo sacado es el izquierdo) y apila el resultado.", "I scan the tokens with a stack: a number is pushed; an operator pops two operands (the second popped is the left one) and pushes the result.")
        comprobacion = t(idioma, f"en notación infija equivale a {expresion} = {esperado}.", f"in infix notation it is {expresion} = {esperado}.")
    elif modo == "profundidad":
        profundidad_objetivo = rng.randint(2, 4)
        cadena, actual, maxima = "", 0, 0
        for _ in range(rng.randint(8, 14)):
            if actual == 0 or (actual < profundidad_objetivo and rng.random() < 0.6):
                cadena += "("
                actual += 1
                maxima = max(maxima, actual)
            else:
                cadena += ")"
                actual -= 1
        cadena += ")" * actual
        if maxima < 2:
            return None
        nivel, lineas = 0, []
        for i, c in enumerate(cadena):
            nivel += 1 if c == "(" else -1
            lineas.append(f"{t(idioma, 'posición', 'position')} {i} `{c}`: {t(idioma, 'nivel', 'level')} {nivel}")
        esperado = maxima
        instruccion = t(idioma, f"¿Cuál es la profundidad máxima de anidamiento de los paréntesis en `{cadena}`?", f"What is the maximum nesting depth of the parentheses in `{cadena}`?")
        regla = t(idioma, "Llevo un contador: +1 al abrir, −1 al cerrar; la profundidad máxima es el mayor valor alcanzado.", "I keep a counter: +1 on open, −1 on close; the maximum depth is the largest value reached.")
        comprobacion = t(idioma, f"el contador termina en 0 (cadena equilibrada) y su máximo es {esperado}.", f"the counter ends at 0 (balanced string) and its maximum is {esperado}.")
    else:
        operaciones = []
        pila = []
        for _ in range(rng.randint(6, 9)):
            if pila and rng.random() < 0.4:
                operaciones.append("pop")
            else:
                operaciones.append(f"push {rng.randint(1, 50)}")
        lineas = []
        for op in operaciones:
            if op == "pop":
                sacado = pila.pop()
                lineas.append(f"pop → {t(idioma, 'sale', 'removes')} {sacado} → {_lista(pila)}")
            else:
                pila.append(int(op.split()[1]))
                lineas.append(f"{op} → {_lista(pila)}")
        if not pila:
            return None
        pedir_cima = rng.random() < 0.6
        esperado = pila[-1] if pedir_cima else len(pila)
        instruccion = t(idioma, f"Sobre una pila vacía se ejecutan en orden: {', '.join(operaciones)}. ¿{'Qué valor queda en la cima' if pedir_cima else 'Cuántos elementos quedan en la pila'}?", f"Starting from an empty stack, these operations run in order: {', '.join(operaciones)}. {'Which value is on top' if pedir_cima else 'How many elements remain on the stack'}?")
        regla = t(idioma, "LIFO: push añade por arriba y pop quita el último añadido.", "LIFO: push adds on top and pop removes the most recently added.")
        comprobacion = t(idioma, f"la pila final es {_lista(pila)} (fondo a la izquierda): {len(pila)} elementos, cima {pila[-1]}.", f"the final stack is {_lista(pila)} (bottom on the left): {len(pila)} elements, top {pila[-1]}.")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "heap_rpn_pila")


# --- 41. Aritmética modular ------------------------------------------------------------------------

PRIMOS_PEQUENOS = (7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47)


def modular(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("potencia", "inverso", "ultimo_digito", "mcm"))
    if modo == "potencia":
        a, b, m = rng.randint(2, 12), rng.randint(10, 60), rng.choice(PRIMOS_PEQUENOS + (100, 1000, 97))
        esperado = pow(a, b, m)
        potencias, actual, lineas = {}, a % m, []
        exponente = 1
        while exponente <= b:
            potencias[exponente] = actual
            lineas.append(f"{a}^{exponente} mod {m} = {actual}")
            actual = actual * actual % m
            exponente *= 2
        bits = [1 << i for i in range(b.bit_length()) if b >> i & 1]
        producto = 1
        for e in bits:
            producto = producto * potencias[e] % m
        _exigir(producto == esperado, "potencia modular")
        instruccion = t(idioma, f"Calcula {a}^{b} mod {m} sin calcular la potencia completa.", f"Compute {a}^{b} mod {m} without evaluating the full power.")
        regla = t(idioma, f"Exponenciación rápida: {b} = {' + '.join(map(str, bits))} en binario, así que basta con las potencias de exponente 2^k, cada una el cuadrado de la anterior módulo {m}.", f"Fast exponentiation: {b} = {' + '.join(map(str, bits))} in binary, so only the powers with exponent 2^k are needed, each the square of the previous one modulo {m}.")
        cierre = f"{a}^{b} ≡ {' × '.join(str(potencias[e]) for e in bits)} ≡ {esperado} (mod {m})"
        comprobacion = t(idioma, f"`pow({a}, {b}, {m})` en Python devuelve {esperado}.", f"`pow({a}, {b}, {m})` in Python returns {esperado}.")
    elif modo == "inverso":
        m = rng.choice(PRIMOS_PEQUENOS)
        a = rng.randint(2, m - 1)
        esperado = pow(a, -1, m)
        viejo_r, r, viejo_s, s = a, m, 1, 0
        lineas = [f"({viejo_r}, {r}) " + t(idioma, "con coeficientes", "with coefficients") + f" ({viejo_s}, {s})"]
        while r:
            q = viejo_r // r
            viejo_r, r = r, viejo_r - q * r
            viejo_s, s = s, viejo_s - q * s
            lineas.append(f"q = {q} → ({viejo_r}, {r}), ({viejo_s}, {s})")
        _exigir(viejo_r == 1 and viejo_s % m == esperado, "inverso modular")
        instruccion = t(idioma, f"Halla el inverso de {a} módulo {m}, es decir, el x en [1, {m - 1}] con {a}·x ≡ 1 (mod {m}).", f"Find the inverse of {a} modulo {m}, i.e. the x in [1, {m - 1}] with {a}·x ≡ 1 (mod {m}).")
        regla = t(idioma, f"Algoritmo de Euclides extendido sobre ({a}, {m}): mantengo pares (resto, coeficiente de {a}) hasta que el resto llega a 0; el coeficiente del último resto no nulo (1) es el inverso, reducido módulo {m}.", f"Extended Euclid on ({a}, {m}): I keep pairs (remainder, coefficient of {a}) until the remainder reaches 0; the coefficient of the last non-zero remainder (1) is the inverse, reduced modulo {m}.")
        cierre = f"{viejo_s} mod {m} = {esperado}"
        comprobacion = f"{a} × {esperado} = {a * esperado} = {a * esperado // m} × {m} + 1."
    elif modo == "ultimo_digito":
        a, n = rng.choice((2, 3, 4, 7, 8, 9, 12, 13, 17)), rng.randint(20, 400)
        esperado = pow(a, n, 10)
        ciclo, x = [], a % 10
        while x not in ciclo:
            ciclo.append(x)
            x = x * a % 10
        longitud = len(ciclo)
        instruccion = t(idioma, f"¿Cuál es el último dígito decimal de {a}^{n}?", f"What is the last decimal digit of {a}^{n}?")
        regla = t(idioma, f"El último dígito de las potencias de {a} se repite con periodo {longitud}: {', '.join(map(str, ciclo))}.", f"The last digit of the powers of {a} repeats with period {longitud}: {', '.join(map(str, ciclo))}.")
        posicion = (n - 1) % longitud
        lineas = [f"{n} mod {longitud} = {n % longitud}" + t(idioma, f" → posición {posicion + 1} del ciclo", f" → position {posicion + 1} in the cycle")]
        _exigir(ciclo[posicion] == esperado, "último dígito")
        cierre = f"{a}^{n} " + t(idioma, "termina en", "ends in") + f" {esperado}"
        comprobacion = t(idioma, f"`pow({a}, {n}, 10)` = {esperado}.", f"`pow({a}, {n}, 10)` = {esperado}.")
    else:
        a, b = rng.choice((4, 6, 8, 9, 10, 12, 14, 15, 18, 20, 24, 30, 36, 45)), rng.choice((6, 8, 9, 10, 12, 15, 16, 18, 20, 25, 27, 40))
        if a == b:
            return None
        g = math.gcd(a, b)
        esperado = a * b // g
        instruccion = t(idioma, f"Dos tareas periódicas empiezan juntas en el minuto 0; una se repite cada {a} minutos y la otra cada {b}. ¿En qué minuto vuelven a coincidir por primera vez?", f"Two periodic jobs start together at minute 0; one repeats every {a} minutes and the other every {b}. At which minute do they first coincide again?")
        regla = t(idioma, "Coinciden en los múltiplos comunes: el primero es el mínimo común múltiplo, mcm(a, b) = a·b / mcd(a, b).", "They coincide at common multiples: the first is the least common multiple, lcm(a, b) = a·b / gcd(a, b).")
        lineas = [f"mcd({a}, {b}) = {g}", f"{a} × {b} / {g} = {a * b} / {g} = {esperado}"]
        cierre = f"mcm = {esperado}"
        comprobacion = f"{esperado} / {a} = {esperado // a} " + t(idioma, "y", "and") + f" {esperado} / {b} = {esperado // b}, " + t(idioma, "ambos enteros, y ningún múltiplo menor de ambos existe por debajo.", "both integers, and no smaller common multiple exists.")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{t(idioma, 'Resultado', 'Result')}: {cierre}.\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "modular")


# --- 42. Vectores y matrices -----------------------------------------------------------------------


def _matriz_txt(matriz: list[list[int]]) -> str:
    return "[" + ", ".join(_lista(fila) for fila in matriz) + "]"


def vectores_matrices(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("punto", "producto", "det2", "det3", "transpuesta", "coseno"))
    if modo == "punto":
        n = rng.randint(3, 5)
        u, v = [rng.randint(-5, 9) for _ in range(n)], [rng.randint(-5, 9) for _ in range(n)]
        esperado = sum(a * b for a, b in zip(u, v))
        lineas = [f"{a} × {b} = {a * b}" for a, b in zip(u, v)]
        instruccion = t(idioma, f"Calcula el producto escalar de {_lista(u)} y {_lista(v)}.", f"Compute the dot product of {_lista(u)} and {_lista(v)}.")
        regla = t(idioma, "Producto escalar: suma de los productos componente a componente.", "Dot product: sum of the component-wise products.")
        cierre = f"{' + '.join(f'({a * b})' for a, b in zip(u, v))} = {esperado}"
        comprobacion = t(idioma, f"tiene {n} términos, uno por componente; el signo lo deciden los productos negativos.", f"there are {n} terms, one per component; the negative products decide the sign.")
        respuesta = str(esperado)
    elif modo == "producto":
        a = [[rng.randint(-3, 6) for _ in range(2)] for _ in range(2)]
        b = [[rng.randint(-3, 6) for _ in range(2)] for _ in range(2)]
        i, j = rng.randrange(2), rng.randrange(2)
        esperado = sum(a[i][k] * b[k][j] for k in range(2))
        producto = [[sum(a[r][k] * b[k][c] for k in range(2)) for c in range(2)] for r in range(2)]
        instruccion = t(idioma, f"Con A = {_matriz_txt(a)} y B = {_matriz_txt(b)} (listas de filas), ¿cuánto vale el elemento de la fila {i} y columna {j} de A·B (índices desde 0)?", f"With A = {_matriz_txt(a)} and B = {_matriz_txt(b)} (lists of rows), what is the element at row {i}, column {j} of A·B (0-based indexes)?")
        regla = t(idioma, f"(A·B)[i][j] = fila i de A por columna j de B: {_lista(a[i])} · {_lista([b[k][j] for k in range(2)])}.", f"(A·B)[i][j] = row i of A times column j of B: {_lista(a[i])} · {_lista([b[k][j] for k in range(2)])}.")
        lineas = [f"{a[i][k]} × {b[k][j]} = {a[i][k] * b[k][j]}" for k in range(2)]
        cierre = f"{' + '.join(f'({a[i][k] * b[k][j]})' for k in range(2))} = {esperado}"
        comprobacion = t(idioma, f"la matriz completa es A·B = {_matriz_txt(producto)}.", f"the full matrix is A·B = {_matriz_txt(producto)}.")
        respuesta = str(esperado)
    elif modo == "det2":
        a = [[rng.randint(-6, 9) for _ in range(2)] for _ in range(2)]
        esperado = a[0][0] * a[1][1] - a[0][1] * a[1][0]
        instruccion = t(idioma, f"Calcula el determinante de {_matriz_txt(a)} (lista de filas).", f"Compute the determinant of {_matriz_txt(a)} (list of rows).")
        regla = "det = a·d − b·c."
        lineas = [f"{a[0][0]} × {a[1][1]} = {a[0][0] * a[1][1]}", f"{a[0][1]} × {a[1][0]} = {a[0][1] * a[1][0]}"]
        cierre = f"{a[0][0] * a[1][1]} − ({a[0][1] * a[1][0]}) = {esperado}"
        comprobacion = t(idioma, f"{'la matriz es singular (filas proporcionales)' if esperado == 0 else 'un determinante distinto de 0 significa que la matriz es invertible'}; intercambiar las filas cambia el signo: {-esperado}.", f"{'the matrix is singular (proportional rows)' if esperado == 0 else 'a non-zero determinant means the matrix is invertible'}; swapping the rows flips the sign: {-esperado}.")
        respuesta = str(esperado)
    elif modo == "det3":
        a = [[rng.randint(-3, 5) for _ in range(3)] for _ in range(3)]
        sarrus = (a[0][0] * a[1][1] * a[2][2] + a[0][1] * a[1][2] * a[2][0] + a[0][2] * a[1][0] * a[2][1]
                  - a[0][2] * a[1][1] * a[2][0] - a[0][0] * a[1][2] * a[2][1] - a[0][1] * a[1][0] * a[2][2])
        menores = [a[1][1] * a[2][2] - a[1][2] * a[2][1], a[1][0] * a[2][2] - a[1][2] * a[2][0], a[1][0] * a[2][1] - a[1][1] * a[2][0]]
        cofactores = a[0][0] * menores[0] - a[0][1] * menores[1] + a[0][2] * menores[2]
        _exigir(sarrus == cofactores, "det3: Sarrus ≠ cofactores")
        esperado = cofactores
        instruccion = t(idioma, f"Calcula el determinante de la matriz 3×3 {_matriz_txt(a)} (lista de filas).", f"Compute the determinant of the 3×3 matrix {_matriz_txt(a)} (list of rows).")
        regla = t(idioma, "Desarrollo por la primera fila: det = a₀₀·M₀₀ − a₀₁·M₀₁ + a₀₂·M₀₂, con M los determinantes 2×2 que quedan al tapar fila 0 y la columna correspondiente.", "Expansion along the first row: det = a₀₀·M₀₀ − a₀₁·M₀₁ + a₀₂·M₀₂, where M are the 2×2 determinants left after removing row 0 and the matching column.")
        lineas = [f"M₀₀ = {a[1][1]}·{a[2][2]} − {a[1][2]}·{a[2][1]} = {menores[0]}", f"M₀₁ = {a[1][0]}·{a[2][2]} − {a[1][2]}·{a[2][0]} = {menores[1]}", f"M₀₂ = {a[1][0]}·{a[2][1]} − {a[1][1]}·{a[2][0]} = {menores[2]}"]
        cierre = f"{a[0][0]}·({menores[0]}) − {a[0][1]}·({menores[1]}) + {a[0][2]}·({menores[2]}) = {esperado}"
        comprobacion = t(idioma, f"la regla de Sarrus da también {sarrus}.", f"Sarrus' rule also gives {sarrus}.")
        respuesta = str(esperado)
    elif modo == "transpuesta":
        filas, columnas = rng.randint(2, 3), rng.randint(2, 4)
        a = [[rng.randint(0, 20) for _ in range(columnas)] for _ in range(filas)]
        i, j = rng.randrange(columnas), rng.randrange(filas)
        esperado = a[j][i]
        instruccion = t(idioma, f"Si A = {_matriz_txt(a)} (lista de filas, {filas}×{columnas}), ¿qué valor ocupa la fila {i} y columna {j} de la transpuesta Aᵀ (índices desde 0)?", f"If A = {_matriz_txt(a)} (list of rows, {filas}×{columnas}), which value sits at row {i}, column {j} of the transpose Aᵀ (0-based indexes)?")
        regla = t(idioma, f"Aᵀ[i][j] = A[j][i]; la transpuesta es {columnas}×{filas}.", f"Aᵀ[i][j] = A[j][i]; the transpose is {columnas}×{filas}.")
        lineas = [f"Aᵀ[{i}][{j}] = A[{j}][{i}] = {esperado}"]
        cierre = str(esperado)
        comprobacion = t(idioma, f"la fila {j} de A es {_lista(a[j])} y su elemento {i} es {esperado}.", f"row {j} of A is {_lista(a[j])} and its element {i} is {esperado}.")
        respuesta = str(esperado)
    else:
        u, v = [rng.randint(0, 6) for _ in range(3)], [rng.randint(0, 6) for _ in range(3)]
        if not any(u) or not any(v):
            return None
        punto = sum(a * b for a, b in zip(u, v))
        nu, nv = math.sqrt(sum(a * a for a in u)), math.sqrt(sum(b * b for b in v))
        coseno = punto / (nu * nv)
        respuesta = f"{coseno:.3f}".rstrip("0").rstrip(".")
        instruccion = t(idioma, f"Calcula la similitud coseno entre los vectores {_lista(u)} y {_lista(v)}. Redondea a tres decimales.", f"Compute the cosine similarity between the vectors {_lista(u)} and {_lista(v)}. Round to three decimals.")
        regla = t(idioma, "cos θ = (u · v) / (‖u‖ ‖v‖).", "cos θ = (u · v) / (‖u‖ ‖v‖).")
        lineas = [f"u · v = {punto}", f"‖u‖ = √{sum(a * a for a in u)} ≈ {nu:.4f}", f"‖v‖ = √{sum(b * b for b in v)} ≈ {nv:.4f}"]
        cierre = f"{punto} / ({nu:.4f} × {nv:.4f}) ≈ {respuesta}"
        comprobacion = t(idioma, "el valor está en [0, 1] porque todas las componentes son no negativas.", "the value lies in [0, 1] because all components are non-negative.")
        esperado = respuesta
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{t(idioma, 'Resultado', 'Result')}: {cierre}.\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "vectores_matrices")


# --- 43. Estadística descriptiva -------------------------------------------------------------------


def estadistica(rng: random.Random, idioma: str) -> Problema | None:
    datos = [rng.randint(1, 100) for _ in range(rng.randint(6, 10))]
    ordenados = sorted(datos)
    n = len(datos)
    modo = rng.choice(("media", "mediana", "moda", "varianza", "percentil"))
    contexto = t(idioma, f"Latencias medidas (ms): {_lista(datos)}.", f"Measured latencies (ms): {_lista(datos)}.")
    if modo == "media":
        media = Fraction(sum(datos), n)
        respuesta = redondeo_seguro(media, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuál es la media? Redondea a dos decimales si hace falta.", "What is the mean? Round to two decimals if needed.")
        lineas = [f"{t(idioma, 'Suma', 'Sum')}: {' + '.join(map(str, datos))} = {sum(datos)}.", f"{sum(datos)} / {n} = {_num(media)}."]
        comprobacion = t(idioma, f"la media está entre el mínimo {ordenados[0]} y el máximo {ordenados[-1]}.", f"the mean lies between the minimum {ordenados[0]} and the maximum {ordenados[-1]}.")
    elif modo == "mediana":
        mediana = Fraction(ordenados[n // 2]) if n % 2 else Fraction(ordenados[n // 2 - 1] + ordenados[n // 2], 2)
        respuesta = _num(mediana)
        pregunta = t(idioma, "¿Cuál es la mediana?", "What is the median?")
        lineas = [t(idioma, f"Ordenados: {_lista(ordenados)} ({n} valores).", f"Sorted: {_lista(ordenados)} ({n} values).")]
        if n % 2:
            lineas.append(t(idioma, f"n impar: el valor central es la posición {n // 2 + 1}: {ordenados[n // 2]}.", f"n odd: the middle value is position {n // 2 + 1}: {ordenados[n // 2]}."))
        else:
            lineas.append(t(idioma, f"n par: media de las posiciones {n // 2} y {n // 2 + 1}: ({ordenados[n // 2 - 1]} + {ordenados[n // 2]}) / 2 = {respuesta}.", f"n even: average of positions {n // 2} and {n // 2 + 1}: ({ordenados[n // 2 - 1]} + {ordenados[n // 2]}) / 2 = {respuesta}."))
        comprobacion = t(idioma, f"hay {sum(1 for x in datos if Fraction(x) < mediana)} valores por debajo y {sum(1 for x in datos if Fraction(x) > mediana)} por encima.", f"{sum(1 for x in datos if Fraction(x) < mediana)} values lie below and {sum(1 for x in datos if Fraction(x) > mediana)} above.")
    elif modo == "moda":
        datos = datos[:-2] + [datos[0], datos[0]]
        rng.shuffle(datos)
        cuenta: dict[int, int] = {}
        for x in datos:
            cuenta[x] = cuenta.get(x, 0) + 1
        maximo = max(cuenta.values())
        if sum(1 for c in cuenta.values() if c == maximo) != 1:
            return None
        moda = next(x for x, c in cuenta.items() if c == maximo)
        respuesta = str(moda)
        contexto = t(idioma, f"Códigos de estado observados: {_lista(datos)}.", f"Observed status codes: {_lista(datos)}.")
        pregunta = t(idioma, "¿Cuál es la moda (el valor más frecuente)?", "What is the mode (the most frequent value)?")
        lineas = [f"{x}: {c}" for x, c in sorted(cuenta.items())]
        comprobacion = t(idioma, f"{moda} aparece {maximo} veces y ningún otro valor llega a {maximo}.", f"{moda} appears {maximo} times and no other value reaches {maximo}.")
    elif modo == "varianza":
        media = Fraction(sum(datos), n)
        varianza = Fraction(sum((Fraction(x) - media) ** 2 for x in datos), n)
        respuesta = redondeo_seguro(varianza, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuál es la varianza poblacional (dividiendo entre n)? Redondea a dos decimales.", "What is the population variance (dividing by n)? Round to two decimals.")
        lineas = [f"{t(idioma, 'Media', 'Mean')}: {sum(datos)} / {n} = {_num(media)}."]
        lineas += [f"({x} − {_num(media)})² = {_num((Fraction(x) - media) ** 2)}" for x in datos]
        lineas.append(f"{t(idioma, 'Suma', 'Sum')} / {n} = {_num(sum((Fraction(x) - media) ** 2 for x in datos))} / {n} ≈ {respuesta}.")
        comprobacion = t(idioma, f"atajo E[x²] − media²: {_num(Fraction(sum(x * x for x in datos), n))} − {_num(media ** 2)} = {_num(Fraction(sum(x * x for x in datos), n) - media ** 2)}.", f"shortcut E[x²] − mean²: {_num(Fraction(sum(x * x for x in datos), n))} − {_num(media ** 2)} = {_num(Fraction(sum(x * x for x in datos), n) - media ** 2)}.")
    else:
        p = rng.choice((50, 90, 95, 99))
        indice = math.ceil(p / 100 * n)
        respuesta = str(ordenados[indice - 1])
        pregunta = t(idioma, f"¿Cuál es el percentil {p} con el método del rango más cercano (el valor en la posición ⌈p/100 × n⌉ de la lista ordenada)?", f"What is the {p}th percentile using the nearest-rank method (the value at position ⌈p/100 × n⌉ of the sorted list)?")
        lineas = [t(idioma, f"Ordenados: {_lista(ordenados)}.", f"Sorted: {_lista(ordenados)}."), f"⌈{p}/100 × {n}⌉ = ⌈{_num(Fraction(p * n, 100))}⌉ = {indice}.", t(idioma, f"La posición {indice} vale {respuesta}.", f"Position {indice} holds {respuesta}.")]
        comprobacion = t(idioma, f"al menos el {p} % de los valores ({indice} de {n}) son ≤ {respuesta}.", f"at least {p} % of the values ({indice} of {n}) are ≤ {respuesta}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(f"{contexto} {pregunta}", pasos, respuesta, "estadistica")


# --- 44. Métricas de clasificación -----------------------------------------------------------------


def metricas_ml(rng: random.Random, idioma: str) -> Problema | None:
    tp, fp, fn, tn = (rng.randint(1, 120) for _ in range(4))
    modo = rng.choice(("precision", "recall", "f1", "exactitud", "especificidad", "particion"))
    contexto = t(idioma, f"Matriz de confusión de un clasificador binario: VP = {tp}, FP = {fp}, FN = {fn}, VN = {tn}.", f"Confusion matrix of a binary classifier: TP = {tp}, FP = {fp}, FN = {fn}, TN = {tn}.")
    if modo == "particion":
        total = rng.choice((1000, 1250, 2000, 3600, 5000, 7500, 12000))
        entrenamiento, validacion = total * 8 // 10, total // 10
        prueba = total - entrenamiento - validacion
        objetivo = rng.choice(("entrenamiento", "validacion", "prueba"))
        valores = {"entrenamiento": entrenamiento, "validacion": validacion, "prueba": prueba}
        nombres = {"entrenamiento": t(idioma, "entrenamiento", "training"), "validacion": t(idioma, "validación", "validation"), "prueba": t(idioma, "prueba", "test")}
        instruccion = t(idioma, f"Un dataset de {total} ejemplos se parte 80/10/10 (entrenamiento/validación/prueba), redondeando hacia abajo los dos primeros y dando el resto a prueba. ¿Cuántos ejemplos tiene el conjunto de {nombres[objetivo]}?", f"A dataset of {total} examples is split 80/10/10 (training/validation/test), rounding the first two down and giving the remainder to test. How many examples does the {nombres[objetivo]} set have?")
        lineas = [f"{t(idioma, 'Entrenamiento', 'Training')}: ⌊0.8 × {total}⌋ = {entrenamiento}.", f"{t(idioma, 'Validación', 'Validation')}: ⌊0.1 × {total}⌋ = {validacion}.", f"{t(idioma, 'Prueba', 'Test')}: {total} − {entrenamiento} − {validacion} = {prueba}."]
        pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {entrenamiento} + {validacion} + {prueba} = {total}."
        return Problema(instruccion, pasos, str(valores[objetivo]), "metricas_ml")
    if modo == "precision":
        valor = Fraction(tp, tp + fp)
        formula, cuenta = "VP / (VP + FP)", f"{tp} / ({tp} + {fp}) = {tp} / {tp + fp}"
        nombre = t(idioma, "la precisión", "the precision")
        significado = t(idioma, "de los positivos predichos, cuántos lo eran de verdad", "of the predicted positives, how many really were")
    elif modo == "recall":
        valor = Fraction(tp, tp + fn)
        formula, cuenta = "VP / (VP + FN)", f"{tp} / ({tp} + {fn}) = {tp} / {tp + fn}"
        nombre = t(idioma, "la exhaustividad (recall)", "the recall")
        significado = t(idioma, "de los positivos reales, cuántos se detectaron", "of the real positives, how many were detected")
    elif modo == "f1":
        valor = Fraction(2 * tp, 2 * tp + fp + fn)
        formula, cuenta = "2·VP / (2·VP + FP + FN)", f"2 × {tp} / (2 × {tp} + {fp} + {fn}) = {2 * tp} / {2 * tp + fp + fn}"
        nombre = "F1"
        significado = t(idioma, "media armónica de precisión y recall", "harmonic mean of precision and recall")
    elif modo == "exactitud":
        valor = Fraction(tp + tn, tp + fp + fn + tn)
        formula, cuenta = "(VP + VN) / total", f"({tp} + {tn}) / {tp + fp + fn + tn} = {tp + tn} / {tp + fp + fn + tn}"
        nombre = t(idioma, "la exactitud (accuracy)", "the accuracy")
        significado = t(idioma, "fracción de predicciones correctas", "fraction of correct predictions")
    else:
        valor = Fraction(tn, tn + fp)
        formula, cuenta = "VN / (VN + FP)", f"{tn} / ({tn} + {fp}) = {tn} / {tn + fp}"
        nombre = t(idioma, "la especificidad", "the specificity")
        significado = t(idioma, "de los negativos reales, cuántos se clasificaron como negativos", "of the real negatives, how many were classified as negative")
    respuesta = redondeo_seguro(valor, 3)
    if respuesta is None:
        return None
    instruccion = f"{contexto} " + t(idioma, f"Calcula {nombre}. Redondea a tres decimales.", f"Compute {nombre}. Round to three decimals.")
    lineas = [f"{nombre[0].upper() + nombre[1:]} = {formula} ({significado}).", f"{cuenta} ≈ {respuesta}."]
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(idioma, f"el valor está en [0, 1]; en porcentaje, {_num(valor * 100) if exacto(valor * 100) else redondear(valor * 100, 1)} %.", f"the value lies in [0, 1]; as a percentage, {_num(valor * 100) if exacto(valor * 100) else redondear(valor * 100, 1)} %.")
    return Problema(instruccion, pasos, respuesta, "metricas_ml")


# --- 45. Tamaño de redes neuronales ----------------------------------------------------------------


def redes_neuronales(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("densa", "conv_params", "conv_salida", "mlp", "flops"))
    if modo == "densa":
        entrada, salida = rng.choice((64, 128, 256, 512, 784, 1024)), rng.choice((10, 32, 64, 128, 256, 512))
        esperado = entrada * salida + salida
        instruccion = t(idioma, f"¿Cuántos parámetros entrenables tiene una capa densa (lineal) con {entrada} entradas y {salida} salidas, incluido el sesgo?", f"How many trainable parameters does a dense (linear) layer with {entrada} inputs and {salida} outputs have, including the bias?")
        lineas = [f"{t(idioma, 'Pesos', 'Weights')}: {entrada} × {salida} = {entrada * salida}.", f"{t(idioma, 'Sesgos', 'Biases')}: {salida}.", f"{entrada * salida} + {salida} = {esperado}."]
        comprobacion = t(idioma, f"equivale a {salida} × ({entrada} + 1) = {esperado}: cada neurona de salida tiene {entrada} pesos y un sesgo.", f"it equals {salida} × ({entrada} + 1) = {esperado}: each output neuron has {entrada} weights and one bias.")
    elif modo == "conv_params":
        k, cin, cout = rng.choice((1, 3, 5, 7)), rng.choice((1, 3, 16, 32, 64)), rng.choice((8, 16, 32, 64, 128))
        esperado = k * k * cin * cout + cout
        instruccion = t(idioma, f"¿Cuántos parámetros tiene una convolución 2D con núcleo {k}×{k}, {cin} canales de entrada y {cout} de salida, con sesgo?", f"How many parameters does a 2D convolution with a {k}×{k} kernel, {cin} input channels and {cout} output channels have, with bias?")
        lineas = [f"{t(idioma, 'Cada filtro', 'Each filter')}: {k} × {k} × {cin} = {k * k * cin} {t(idioma, 'pesos', 'weights')}.", f"{cout} {t(idioma, 'filtros', 'filters')}: {k * k * cin} × {cout} = {k * k * cin * cout}.", f"+ {cout} {t(idioma, 'sesgos', 'biases')} = {esperado}."]
        comprobacion = t(idioma, "no depende del tamaño de la imagen: los pesos se comparten en todas las posiciones.", "it does not depend on the image size: the weights are shared across all positions.")
    elif modo == "conv_salida":
        n, k, s, p = rng.choice((28, 32, 64, 128, 224)), rng.choice((3, 5, 7)), rng.choice((1, 2)), rng.choice((0, 1, 2))
        esperado = (n + 2 * p - k) // s + 1
        instruccion = t(idioma, f"Una convolución con núcleo {k}, stride {s} y padding {p} se aplica a una entrada de {n}×{n}. ¿Cuál es el ancho (en píxeles) de la salida?", f"A convolution with kernel {k}, stride {s} and padding {p} is applied to a {n}×{n} input. What is the width (in pixels) of the output?")
        lineas = [t(idioma, "Fórmula: ⌊(n + 2p − k) / s⌋ + 1.", "Formula: ⌊(n + 2p − k) / s⌋ + 1."), f"({n} + 2 × {p} − {k}) / {s} = {n + 2 * p - k} / {s} → ⌊{_num(Fraction(n + 2 * p - k, s))}⌋ + 1 = {esperado}."]
        comprobacion = t(idioma, f"la última ventana empieza en la posición {(esperado - 1) * s} de la entrada con padding ({n + 2 * p} de ancho) y termina en {(esperado - 1) * s + k - 1} ≤ {n + 2 * p - 1}.", f"the last window starts at position {(esperado - 1) * s} of the padded input ({n + 2 * p} wide) and ends at {(esperado - 1) * s + k - 1} ≤ {n + 2 * p - 1}.")
    elif modo == "mlp":
        capas = [rng.choice((784, 512, 256, 128))] + [rng.choice((256, 128, 64, 32)) for _ in range(rng.randint(1, 2))] + [rng.choice((10, 2, 1))]
        parciales = [capas[i] * capas[i + 1] + capas[i + 1] for i in range(len(capas) - 1)]
        esperado = sum(parciales)
        instruccion = t(idioma, f"Un MLP tiene capas de tamaños {' → '.join(map(str, capas))} (lineales con sesgo). ¿Cuántos parámetros entrenables tiene en total?", f"An MLP has layers of sizes {' → '.join(map(str, capas))} (linear with bias). How many trainable parameters does it have in total?")
        lineas = [f"{capas[i]} → {capas[i + 1]}: {capas[i]} × {capas[i + 1]} + {capas[i + 1]} = {parciales[i]}" for i in range(len(capas) - 1)]
        lineas.append(f"{' + '.join(map(str, parciales))} = {esperado}.")
        comprobacion = t(idioma, f"en float32 ocupan {esperado} × 4 = {esperado * 4} bytes ≈ {redondear(Fraction(esperado * 4, 10**6), 2)} MB.", f"in float32 they take {esperado} × 4 = {esperado * 4} bytes ≈ {redondear(Fraction(esperado * 4, 10**6), 2)} MB.")
    else:
        m, n, k = rng.choice((64, 128, 256, 512)), rng.choice((256, 512, 1024, 4096)), rng.choice((256, 512, 1024, 4096))
        esperado = 2 * m * n * k
        instruccion = t(idioma, f"¿Cuántas operaciones de coma flotante (FLOPs, contando una multiplicación y una suma como dos) hace el producto de una matriz {m}×{n} por otra {n}×{k}?", f"How many floating-point operations (FLOPs, counting a multiply and an add as two) does the product of an {m}×{n} matrix by an {n}×{k} matrix take?")
        lineas = [t(idioma, f"La salida tiene {m} × {k} = {m * k} elementos.", f"The output has {m} × {k} = {m * k} elements."), t(idioma, f"Cada uno es un producto escalar de longitud {n}: {n} multiplicaciones y {n} sumas = {2 * n} FLOPs.", f"Each is a dot product of length {n}: {n} multiplies and {n} adds = {2 * n} FLOPs."), f"{m * k} × {2 * n} = {esperado}."]
        comprobacion = t(idioma, f"2·m·n·k = 2 × {m} × {n} × {k} = {esperado} ≈ {redondear(Fraction(esperado, 10**9), 2)} GFLOP.", f"2·m·n·k = 2 × {m} × {n} × {k} = {esperado} ≈ {redondear(Fraction(esperado, 10**9), 2)} GFLOP.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "redes_neuronales")


# --- 46. Memoria de modelos de lenguaje -------------------------------------------------------------

PRECISIONES = {"fp32": 4, "fp16": 2, "bf16": 2, "int8": 1}


def llm_memoria(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("pesos", "nf4", "kv_cache", "tokens_s", "lora", "entrenamiento"))
    if modo == "pesos":
        params = rng.choice((1, 3, 4, 7, 8, 13, 14, 32, 70))
        precision = rng.choice(sorted(PRECISIONES))
        bytes_param = PRECISIONES[precision]
        esperado = params * bytes_param
        instruccion = t(idioma, f"¿Cuántos GB (1 GB = 10^9 bytes) ocupan los pesos de un modelo de {params} mil millones de parámetros almacenado en {precision}?", f"How many GB (1 GB = 10^9 bytes) do the weights of a {params}-billion-parameter model stored in {precision} take?")
        lineas = [t(idioma, f"{precision} usa {bytes_param} byte(s) por parámetro.", f"{precision} uses {bytes_param} byte(s) per parameter."), f"{params} × 10^9 × {bytes_param} = {esperado} × 10^9 bytes = {esperado} GB."]
        comprobacion = t(idioma, f"en GiB (2^30 bytes) serían ≈ {redondear(Fraction(esperado * 10**9, 2**30), 2)}; cambia la unidad, no la cantidad de bytes.", f"in GiB (2^30 bytes) it would be ≈ {redondear(Fraction(esperado * 10**9, 2**30), 2)}; the unit changes, the byte count does not.")
        respuesta = str(esperado)
    elif modo == "nf4":
        params = rng.choice((3, 4, 7, 8, 13, 14, 32, 70))
        valor = Fraction(params, 2)
        instruccion = t(idioma, f"Un modelo de {params} mil millones de parámetros se cuantiza a 4 bits (NF4). Ignorando los factores de escala, ¿cuántos GB (10^9 bytes) ocupan los pesos?", f"A {params}-billion-parameter model is quantised to 4 bits (NF4). Ignoring the scale factors, how many GB (10^9 bytes) do the weights take?")
        lineas = [t(idioma, "4 bits = 0.5 bytes por parámetro.", "4 bits = 0.5 bytes per parameter."), f"{params} × 10^9 × 0.5 = {_num(valor)} × 10^9 bytes = {_num(valor)} GB."]
        comprobacion = t(idioma, f"frente a fp16 ({params * 2} GB) es una reducción de 4×.", f"compared with fp16 ({params * 2} GB) that is a 4× reduction.")
        respuesta = _num(valor)
    elif modo == "kv_cache":
        capas, cabezas, dim, tokens = rng.choice((24, 28, 32, 40, 48)), rng.choice((4, 8, 16, 32)), rng.choice((64, 128)), rng.choice((1024, 2048, 4096, 8192))
        por_token_capa = 2 * cabezas * dim * 2
        total = por_token_capa * capas * tokens
        _exigir(total % 2**20 == 0 and total == 2 * capas * cabezas * dim * 2 * tokens, "kv cache")
        esperado = total // 2**20
        instruccion = t(idioma, f"Un modelo tiene {capas} capas, {cabezas} cabezas de clave/valor y dimensión de cabeza {dim}; la caché KV se guarda en fp16. ¿Cuántos MiB ocupa la caché para un contexto de {tokens} tokens?", f"A model has {capas} layers, {cabezas} key/value heads and head dimension {dim}; the KV cache is kept in fp16. How many MiB does the cache take for a {tokens}-token context?")
        lineas = [t(idioma, f"Por token y capa: 2 (K y V) × {cabezas} × {dim} × 2 bytes = {por_token_capa} bytes.", f"Per token and layer: 2 (K and V) × {cabezas} × {dim} × 2 bytes = {por_token_capa} bytes."), t(idioma, f"Por token: {por_token_capa} × {capas} capas = {por_token_capa * capas} bytes.", f"Per token: {por_token_capa} × {capas} layers = {por_token_capa * capas} bytes."), f"{por_token_capa * capas} × {tokens} = {total} bytes = {total} / 2^20 = {esperado} MiB."]
        comprobacion = t(idioma, f"doblar el contexto doblaría la caché ({2 * esperado} MiB): crece linealmente con los tokens.", f"doubling the context would double the cache ({2 * esperado} MiB): it grows linearly with the tokens.")
        respuesta = str(esperado)
    elif modo == "tokens_s":
        params, bytes_param = rng.choice((3, 7, 8, 13, 14, 32, 70)), rng.choice((2, 1))
        ancho = rng.choice((300, 400, 500, 600, 800, 900, 1000, 2000))
        pesos = params * bytes_param
        valor = Fraction(ancho, pesos)
        respuesta = redondeo_seguro(valor, 1)
        if respuesta is None:
            return None
        precision = "fp16" if bytes_param == 2 else "int8"
        instruccion = t(idioma, f"Una GPU con {ancho} GB/s de ancho de banda de memoria genera texto con un modelo de {params} mil millones de parámetros en {precision}. Si cada token requiere leer todos los pesos una vez y el límite es el ancho de banda, ¿cuántos tokens por segundo como máximo? Redondea a un decimal.", f"A GPU with {ancho} GB/s of memory bandwidth generates text with a {params}-billion-parameter model in {precision}. If each token requires reading all the weights once and bandwidth is the limit, how many tokens per second at most? Round to one decimal.")
        lineas = [t(idioma, f"Pesos: {params} × {bytes_param} = {pesos} GB.", f"Weights: {params} × {bytes_param} = {pesos} GB."), f"{ancho} GB/s / {pesos} GB = {_num(valor)} tokens/s ≈ {respuesta}."]
        comprobacion = t(idioma, f"cada token tarda al menos {pesos} / {ancho} = {redondear(Fraction(pesos * 1000, ancho), 1)} ms en leer los pesos.", f"each token needs at least {pesos} / {ancho} = {redondear(Fraction(pesos * 1000, ancho), 1)} ms to read the weights.")
    elif modo == "lora":
        entrada, salida, rango = rng.choice((1024, 2048, 4096)), rng.choice((1024, 2048, 4096, 11008)), rng.choice((4, 8, 16, 32, 64))
        capas, proyecciones = rng.choice((24, 28, 32)), rng.choice((1, 2, 4))
        por_matriz = rango * (entrada + salida)
        esperado = por_matriz * capas * proyecciones
        instruccion = t(idioma, f"Se aplica LoRA de rango {rango} a {proyecciones} matriz(es) de {entrada}×{salida} en cada una de {capas} capas. ¿Cuántos parámetros entrenables añade LoRA en total (A y B, sin sesgos)?", f"LoRA of rank {rango} is applied to {proyecciones} matrix(es) of {entrada}×{salida} in each of {capas} layers. How many trainable parameters does LoRA add in total (A and B, no biases)?")
        lineas = [t(idioma, f"Por matriz: A es {rango}×{entrada} y B es {salida}×{rango} → {rango} × ({entrada} + {salida}) = {por_matriz}.", f"Per matrix: A is {rango}×{entrada} and B is {salida}×{rango} → {rango} × ({entrada} + {salida}) = {por_matriz}."), f"{por_matriz} × {proyecciones} × {capas} = {esperado}."]
        completo = entrada * salida * capas * proyecciones
        comprobacion = t(idioma, f"las matrices completas tienen {completo} parámetros; LoRA entrena el {redondear(Fraction(esperado * 100, completo), 2)} %.", f"the full matrices have {completo} parameters; LoRA trains {redondear(Fraction(esperado * 100, completo), 2)} % of that.")
        respuesta = str(esperado)
    else:
        params = rng.choice((1, 3, 7, 8, 13))
        esperado = params * 16
        instruccion = t(idioma, f"Entrenamiento completo con precisión mixta y Adam: pesos y gradientes en fp16 (2 bytes cada uno) más copia maestra de los pesos y los dos momentos de Adam en fp32 (4 bytes cada uno). ¿Cuántos GB (10^9 bytes) de memoria ocupan esos estados para un modelo de {params} mil millones de parámetros, sin contar activaciones?", f"Full training with mixed precision and Adam: fp16 weights and gradients (2 bytes each) plus an fp32 master copy of the weights and Adam's two moments (4 bytes each). How many GB (10^9 bytes) do those states take for a {params}-billion-parameter model, ignoring activations?")
        lineas = [t(idioma, "Por parámetro: 2 + 2 + 4 + 4 + 4 = 16 bytes.", "Per parameter: 2 + 2 + 4 + 4 + 4 = 16 bytes."), f"{params} × 10^9 × 16 = {esperado} × 10^9 bytes = {esperado} GB."]
        comprobacion = t(idioma, f"son 8× los {params * 2} GB de los pesos en fp16: por eso el ajuste completo necesita mucha más memoria que la inferencia.", f"that is 8× the {params * 2} GB of fp16 weights: this is why full fine-tuning needs far more memory than inference.")
        respuesta = str(esperado)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "llm_memoria")


# --- 47. Limitadores de tasa -----------------------------------------------------------------------


def limitador_tasa(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("cubo", "ventana_fija", "maximo"))
    if modo == "cubo":
        capacidad, tasa = rng.randint(2, 5), rng.choice((1, 1, 2))
        llegadas = sorted(rng.choice(range(0, 10)) for _ in range(rng.randint(8, 12)))
        tokens, ultimo, aceptadas, lineas = capacidad, 0, 0, []
        for tiempo in llegadas:
            tokens = min(capacidad, tokens + (tiempo - ultimo) * tasa)
            ultimo = tiempo
            disponibles = tokens
            if tokens >= 1:
                tokens -= 1
                aceptadas += 1
                marca = "✓"
            else:
                marca = "✗"
            lineas.append(f"t = {tiempo} s: {t(idioma, 'tokens disponibles', 'tokens available')} {disponibles} → {marca}, {t(idioma, 'quedan', 'left')} {tokens}")
        rechazadas = len(llegadas) - aceptadas
        if rechazadas == 0:
            return None
        simulado, cubo = 0, capacidad
        for segundo in range(max(llegadas) + 1):
            if segundo:
                cubo = min(capacidad, cubo + tasa)
            for _ in [x for x in llegadas if x == segundo]:
                if cubo >= 1:
                    cubo -= 1
                    simulado += 1
        _exigir(simulado == aceptadas, "token bucket: simulación por segundos")
        preguntar_rechazadas = rng.random() < 0.5
        instruccion = t(idioma, f"Un limitador token bucket tiene capacidad {capacidad} y se rellena a {tasa} token(s) por segundo (empieza lleno en t = 0, el relleno se acumula de forma continua hasta la capacidad). Llegan peticiones de coste 1 en los instantes t = {', '.join(map(str, llegadas))} segundos. ¿Cuántas se {'rechazan' if preguntar_rechazadas else 'aceptan'}?", f"A token bucket limiter has capacity {capacidad} and refills at {tasa} token(s) per second (full at t = 0, refill accrues continuously up to the capacity). Requests of cost 1 arrive at t = {', '.join(map(str, llegadas))} seconds. How many are {'rejected' if preguntar_rechazadas else 'accepted'}?")
        regla = t(idioma, "En cada llegada sumo los tokens rellenados desde la anterior (sin pasar de la capacidad); si hay al menos 1, la petición pasa y consume uno.", "At each arrival I add the tokens refilled since the previous one (capped at the capacity); if at least 1 is available, the request passes and consumes one.")
        esperado = rechazadas if preguntar_rechazadas else aceptadas
        comprobacion = t(idioma, f"{aceptadas} aceptadas + {rechazadas} rechazadas = {len(llegadas)} peticiones.", f"{aceptadas} accepted + {rechazadas} rejected = {len(llegadas)} requests.")
    elif modo == "ventana_fija":
        limite = rng.randint(2, 5)
        llegadas = sorted(rng.choice(range(0, 180)) for _ in range(rng.randint(9, 14)))
        ventanas: dict[int, int] = {}
        for tiempo in llegadas:
            ventanas[tiempo // 60] = ventanas.get(tiempo // 60, 0) + 1
        rechazadas = sum(max(0, n - limite) for n in ventanas.values())
        if rechazadas == 0:
            return None
        contador, ventana_actual, secuencial = 0, -1, 0
        for tiempo in llegadas:
            if tiempo // 60 != ventana_actual:
                ventana_actual, contador = tiempo // 60, 0
            contador += 1
            if contador > limite:
                secuencial += 1
        _exigir(secuencial == rechazadas, "ventana fija")
        instruccion = t(idioma, f"Un limitador de ventana fija admite {limite} peticiones por minuto (ventanas alineadas: [0, 60), [60, 120), …). Llegan peticiones en t = {', '.join(map(str, llegadas))} segundos. ¿Cuántas se rechazan?", f"A fixed-window limiter allows {limite} requests per minute (aligned windows: [0, 60), [60, 120), …). Requests arrive at t = {', '.join(map(str, llegadas))} seconds. How many are rejected?")
        regla = t(idioma, "Agrupo por ventana (t // 60) y en cada una sobran las peticiones por encima del límite.", "I group by window (t // 60) and in each one the requests above the limit are rejected.")
        lineas = [f"{t(idioma, 'ventana', 'window')} [{v * 60}, {v * 60 + 60}): {n} {t(idioma, 'peticiones', 'requests')} → {max(0, n - limite)} {t(idioma, 'rechazadas', 'rejected')}" for v, n in sorted(ventanas.items())]
        esperado = rechazadas
        comprobacion = f"{' + '.join(str(max(0, n - limite)) for _, n in sorted(ventanas.items()))} = {rechazadas}."
    else:
        capacidad, tasa, duracion = rng.choice((10, 20, 50, 100)), rng.choice((1, 2, 5, 10)), rng.choice((5, 10, 30, 60))
        esperado = capacidad + tasa * duracion
        instruccion = t(idioma, f"Un token bucket de capacidad {capacidad} se rellena a {tasa} tokens/s y está lleno. ¿Cuál es el número máximo de peticiones de coste 1 que puede aceptar en un intervalo de {duracion} segundos?", f"A token bucket of capacity {capacidad} refills at {tasa} tokens/s and is full. What is the maximum number of cost-1 requests it can accept within a {duracion}-second interval?")
        regla = t(idioma, "El máximo es la ráfaga inicial (todo el cubo) más todo lo que se rellena durante el intervalo.", "The maximum is the initial burst (the whole bucket) plus everything refilled during the interval.")
        lineas = [f"{capacidad} + {tasa} × {duracion} = {capacidad} + {tasa * duracion} = {esperado}"]
        comprobacion = t(idioma, f"la tasa media sostenida a largo plazo es solo {tasa}/s; la ráfaga de {capacidad} se gasta una vez.", f"the long-run sustained rate is only {tasa}/s; the {capacidad} burst is spent once.")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "limitador_tasa")


# --- 48. Reintentos con espera exponencial ----------------------------------------------------------


def backoff(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("total", "tope", "exito"))
    if modo == "exito":
        p_txt = rng.choice(("0.5", "0.4", "0.3", "0.25", "0.2", "0.15", "0.1", "0.05"))
        intentos = rng.randint(2, 6)
        p = Fraction(p_txt)
        valor = 1 - p**intentos
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Cada intento de una llamada falla de forma independiente con probabilidad {p_txt}. Con {intentos} intentos en total (el primero más los reintentos), ¿cuál es la probabilidad de que al menos uno tenga éxito? Redondea a cuatro decimales.", f"Each attempt of a call fails independently with probability {p_txt}. With {intentos} attempts in total (the first plus retries), what is the probability that at least one succeeds? Round to four decimals.")
        lineas = [t(idioma, f"Fallan todos: {p_txt}^{intentos} = {_decimal_finito(p**intentos)}.", f"All fail: {p_txt}^{intentos} = {_decimal_finito(p**intentos)}."), f"1 − {_decimal_finito(p**intentos)} = {_decimal_finito(valor)} ≈ {respuesta}."]
        pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: " + t(idioma, f"con un intento más la probabilidad subiría a {redondear(1 - p ** (intentos + 1), 4)}.", f"with one more attempt the probability would rise to {redondear(1 - p ** (intentos + 1), 4)}.")
        return Problema(instruccion, pasos, respuesta, "backoff")
    base = rng.choice((50, 100, 200, 250, 300, 500, 750, 1000))
    intentos = rng.randint(3, 8)
    tope = rng.choice((1000, 2000, 3000, 4000, 5000, 8000, 10000, 15000, 30000, 60000)) if modo == "tope" or rng.random() < 0.5 else None
    esperas = [min(base * 2**i, tope) if tope else base * 2**i for i in range(intentos)]
    if modo == "tope":
        indice = next((i for i in range(intentos) if base * 2**i >= tope), None)
        if indice is None or indice == 0:
            return None
        esperado = indice + 1
        instruccion = t(idioma, f"Reintentos con espera exponencial: la primera espera es {base} ms y cada una dobla la anterior, con un tope de {tope} ms. ¿En qué número de reintento (1 = primero) la espera alcanza el tope por primera vez?", f"Exponential backoff: the first wait is {base} ms and each one doubles the previous, capped at {tope} ms. At which retry number (1 = first) does the wait first reach the cap?")
        lineas = [f"{t(idioma, 'reintento', 'retry')} {i + 1}: {base} × 2^{i} = {base * 2**i} ms" + (f" → {t(idioma, 'tope', 'cap')} {tope}" if base * 2**i >= tope else "") for i in range(indice + 1)]
        comprobacion = t(idioma, f"{base} × 2^{indice - 1} = {base * 2 ** (indice - 1)} < {tope} ≤ {base * 2**indice}.", f"{base} × 2^{indice - 1} = {base * 2 ** (indice - 1)} < {tope} ≤ {base * 2**indice}.")
    else:
        esperado = sum(esperas)
        if tope is None:
            _exigir(esperado == base * (2**intentos - 1), "backoff: suma geométrica")
        instruccion = t(idioma, f"Una operación falla {intentos} veces seguidas; antes de cada reintento se espera con backoff exponencial: {base} ms la primera vez, doblando después{f', con un máximo de {tope} ms por espera' if tope else ''}. ¿Cuántos milisegundos se espera en total en los {intentos} reintentos?", f"An operation fails {intentos} times in a row; before each retry the client waits with exponential backoff: {base} ms the first time, doubling afterwards{f', capped at {tope} ms per wait' if tope else ''}. How many milliseconds are spent waiting in total over the {intentos} retries?")
        lineas = [f"{t(idioma, 'espera', 'wait')} {i + 1}: {base} × 2^{i} = {base * 2**i} ms" + (f" → {t(idioma, 'tope', 'cap')} {tope}" if tope and base * 2**i > tope else "") for i in range(intentos)]
        lineas.append(f"{' + '.join(map(str, esperas))} = {esperado} ms.")
        comprobacion = t(idioma, f"sin tope la suma geométrica sería {base} × (2^{intentos} − 1) = {base * (2**intentos - 1)} ms.", f"without a cap the geometric sum would be {base} × (2^{intentos} − 1) = {base * (2**intentos - 1)} ms.") if tope else t(idioma, f"suma geométrica: {base} × (2^{intentos} − 1) = {esperado}; equivale a {_num(Fraction(esperado, 1000))} s.", f"geometric sum: {base} × (2^{intentos} − 1) = {esperado}; that is {_num(Fraction(esperado, 1000))} s.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "backoff")


# --- 49. Particionado, réplicas y quórums -----------------------------------------------------------


def sharding_quorum(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("quorum_r", "fallos_escritura", "mayoria", "shard_crc", "rebalanceo", "por_nodo"))
    if modo in ("quorum_r", "fallos_escritura"):
        n = rng.randint(3, 9)
        w = rng.randint(1, n)
        if modo == "quorum_r":
            esperado = n - w + 1
            _exigir(esperado == min(r for r in range(1, n + 1) if r + w > n), "quórum R")
            instruccion = t(idioma, f"Un almacén replica cada clave en N = {n} nodos y confirma una escritura cuando W = {w} réplicas la aceptan. ¿Cuál es el mínimo R (réplicas consultadas en una lectura) que garantiza leer siempre la última escritura?", f"A store replicates each key on N = {n} nodes and acknowledges a write once W = {w} replicas accept it. What is the minimum R (replicas queried on a read) that guarantees reading the latest write?")
            lineas = [t(idioma, "Condición de solapamiento: R + W > N, así que R ≥ N − W + 1.", "Overlap condition: R + W > N, so R ≥ N − W + 1."), f"R = {n} − {w} + 1 = {esperado}."]
            comprobacion = t(idioma, f"con R = {esperado}, R + W = {esperado + w} > {n}; con R = {esperado - 1} sería {esperado - 1 + w}, que no supera N.", f"with R = {esperado}, R + W = {esperado + w} > {n}; with R = {esperado - 1} it would be {esperado - 1 + w}, which does not exceed N.")
        else:
            esperado = n - w
            instruccion = t(idioma, f"Con N = {n} réplicas y quórum de escritura W = {w}, ¿cuántos nodos pueden estar caídos a la vez sin que las escrituras dejen de confirmarse?", f"With N = {n} replicas and write quorum W = {w}, how many nodes can be down at once while writes still get acknowledged?")
            lineas = [t(idioma, f"Hacen falta {w} nodos vivos; los otros {n} − {w} = {esperado} pueden fallar.", f"{w} live nodes are needed; the other {n} − {w} = {esperado} may fail.")]
            comprobacion = t(idioma, f"con {esperado + 1} caídos quedarían {n - esperado - 1} < {w} y la escritura no alcanzaría el quórum.", f"with {esperado + 1} down only {n - esperado - 1} < {w} would remain and the write would not reach quorum.")
    elif modo == "mayoria":
        n = rng.choice((3, 4, 5, 6, 7, 8, 9, 11))
        mayoria = n // 2 + 1
        tolerados = n - mayoria
        _exigir(tolerados == (n - 1) // 2, "mayoría")
        pedir_tolerados = rng.random() < 0.6
        esperado = tolerados if pedir_tolerados else mayoria
        instruccion = t(idioma, f"Un clúster de consenso (estilo Raft) tiene {n} nodos y necesita mayoría estricta para elegir líder y confirmar entradas. ¿{'Cuántos nodos pueden fallar sin perder disponibilidad' if pedir_tolerados else 'Cuántos nodos forman la mayoría'}?", f"A consensus cluster (Raft-style) has {n} nodes and needs a strict majority to elect a leader and commit entries. {'How many nodes can fail without losing availability' if pedir_tolerados else 'How many nodes make a majority'}?")
        lineas = [f"{t(idioma, 'Mayoría', 'Majority')}: ⌊{n} / 2⌋ + 1 = {mayoria}.", f"{t(idioma, 'Fallos tolerados', 'Tolerated failures')}: {n} − {mayoria} = {tolerados}."]
        comprobacion = t(idioma, f"{'un clúster de ' + str(n + 1) + ' nodos toleraría los mismos ' + str((n) // 2) + ' fallos: por eso se usan tamaños impares' if n % 2 else 'con ' + str(n - 1) + ' nodos (impar) se toleran los mismos ' + str((n - 2) // 2) + ' fallos: el nodo extra no añade tolerancia'}.", f"{'a cluster of ' + str(n + 1) + ' nodes would tolerate the same ' + str(n // 2) + ' failures: this is why odd sizes are used' if n % 2 else 'with ' + str(n - 1) + ' nodes (odd) the same ' + str((n - 2) // 2) + ' failures are tolerated: the extra node adds no tolerance'}.")
    elif modo == "shard_crc":
        clave = f"{rng.choice(PALABRAS)}:{rng.randint(1, 9999)}"
        crc = zlib.crc32(clave.encode("utf-8"))
        n = rng.choice((3, 4, 5, 7, 8, 10, 12, 16))
        esperado = crc % n
        _exigir((crc // n) * n + esperado == crc, "shard crc")
        instruccion = t(idioma, f"Las claves se reparten entre {n} shards con shard = crc32(clave) mod {n}. Si crc32(\"{clave}\") = {crc} (0x{crc:08x}), ¿a qué shard va la clave?", f"Keys are spread over {n} shards with shard = crc32(key) mod {n}. If crc32(\"{clave}\") = {crc} (0x{crc:08x}), which shard does the key go to?")
        lineas = [f"{crc} / {n} = {crc // n} {t(idioma, 'resto', 'remainder')} {crc - (crc // n) * n}.", f"shard = {esperado}."]
        comprobacion = f"{crc // n} × {n} + {esperado} = {crc}."
    elif modo == "rebalanceo":
        n, claves = rng.randint(2, 6), rng.choice((60, 100, 120, 200, 240))
        periodo = n * (n + 1)
        se_quedan = sum(1 for k in range(claves) if k % n == k % (n + 1))
        formula = (claves // periodo) * n + min(claves % periodo, n)
        _exigir(se_quedan == formula, "rebalanceo")
        esperado = claves - se_quedan
        instruccion = t(idioma, f"Un sistema asigna la clave k (enteros de 0 a {claves - 1}) al nodo k mod N. Al pasar de N = {n} a N = {n + 1} nodos, ¿cuántas claves cambian de nodo?", f"A system assigns key k (integers 0 to {claves - 1}) to node k mod N. When going from N = {n} to N = {n + 1} nodes, how many keys move to a different node?")
        lineas = [t(idioma, f"k mod {n} = k mod {n + 1} solo si k mod {periodo} < {n} (ambos restos coinciden exactamente cuando k ≡ r mod {periodo} con r < {n}).", f"k mod {n} = k mod {n + 1} only if k mod {periodo} < {n} (both remainders agree exactly when k ≡ r mod {periodo} with r < {n})."), t(idioma, f"Claves que no se mueven: ⌊{claves} / {periodo}⌋ × {n} + min({claves} mod {periodo}, {n}) = {claves // periodo} × {n} + {min(claves % periodo, n)} = {se_quedan}.", f"Keys that stay: ⌊{claves} / {periodo}⌋ × {n} + min({claves} mod {periodo}, {n}) = {claves // periodo} × {n} + {min(claves % periodo, n)} = {se_quedan}."), f"{claves} − {se_quedan} = {esperado}."]
        comprobacion = t(idioma, f"enumerando las {claves} claves se cuentan también {esperado}; con hashing consistente se moverían solo ≈ {claves // (n + 1)} (1/{n + 1} del total).", f"enumerating all {claves} keys also counts {esperado}; with consistent hashing only ≈ {claves // (n + 1)} would move (1/{n + 1} of the total).")
    else:
        datos, factor, nodos = rng.choice((600, 900, 1200, 1800, 2400, 3000, 4800)), rng.choice((2, 3)), rng.choice((3, 4, 5, 6, 8, 10, 12))
        valor = Fraction(datos * factor, nodos)
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        esperado = respuesta
        instruccion = t(idioma, f"Un clúster de {nodos} nodos guarda {datos} GB de datos con factor de replicación {factor}, repartidos de forma uniforme. ¿Cuántos GB almacena cada nodo?", f"A cluster of {nodos} nodes stores {datos} GB of data with replication factor {factor}, spread evenly. How many GB does each node store?")
        lineas = [f"{t(idioma, 'Total con réplicas', 'Total with replicas')}: {datos} × {factor} = {datos * factor} GB.", f"{datos * factor} / {nodos} = {respuesta} GB {t(idioma, 'por nodo', 'per node')}."]
        comprobacion = t(idioma, f"{respuesta} × {nodos} = {datos * factor} GB, es decir, {factor} copias de {datos} GB.", f"{respuesta} × {nodos} = {datos * factor} GB, i.e. {factor} copies of {datos} GB.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "sharding_quorum")


# --- 50. Tuberías de shell sobre un archivo pequeño -------------------------------------------------

NIVELES_LOG = ("info", "warn", "error", "debug")
SERVICIOS_LOG = ("api", "auth", "db", "cache", "worker")
MENSAJES_LOG = ("peticion recibida", "timeout al conectar", "reintento 2", "memoria baja", "sesion expirada", "disco al 90", "respuesta 200", "cola llena")
_exigir(not any(palabra in mensaje for mensaje in MENSAJES_LOG for palabra in NIVELES_LOG + SERVICIOS_LOG), "los mensajes del log no deben contener niveles ni servicios (grep los contaría)")


def _log_aleatorio(rng: random.Random) -> list[tuple[str, str, str]]:
    return [(rng.choice(NIVELES_LOG), rng.choice(SERVICIOS_LOG), rng.choice(MENSAJES_LOG)) for _ in range(rng.randint(7, 11))]


def shell_pipeline(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("grep_c", "grep_v_wc", "uniq_top", "awk_sum", "sort_u", "primer_error", "grep_pipe"))
    if modo in ("awk_sum", "sort_u"):
        filas = [(rng.choice(SERVICIOS_LOG), rng.randint(5, 900)) for _ in range(rng.randint(6, 10))]
        contenido = "\n".join(f"{s},{ms}" for s, ms in filas)
        archivo = "latencias.csv"
        if modo == "awk_sum":
            orden = f"awk -F, '{{s += $2}} END {{print s}}' {archivo}"
            esperado = sum(ms for _, ms in filas)
            _exigir(esperado == sum(int(linea.split(",")[1]) for linea in contenido.splitlines()), "awk")
            regla = t(idioma, "awk separa cada línea por comas (-F,), acumula el segundo campo y al final imprime la suma.", "awk splits each line on commas (-F,), accumulates the second field and prints the sum at the end.")
            lineas = [f"{s}: {ms}" for s, ms in filas]
            cierre = f"{' + '.join(str(ms) for _, ms in filas)} = {esperado}"
        else:
            orden = f"cut -d, -f1 {archivo} | sort -u | wc -l"
            distintos = sorted({s for s, _ in filas})
            esperado = len(distintos)
            _exigir(esperado == len({linea.split(",")[0] for linea in contenido.splitlines()}), "sort -u")
            regla = t(idioma, "cut se queda con el primer campo (el servicio), sort -u ordena y elimina duplicados y wc -l cuenta las líneas resultantes.", "cut keeps the first field (the service), sort -u sorts and removes duplicates and wc -l counts the resulting lines.")
            lineas = [t(idioma, f"Servicios distintos: {', '.join(distintos)}.", f"Distinct services: {', '.join(distintos)}.")]
            cierre = str(esperado)
    else:
        registros = _log_aleatorio(rng)
        archivo = "app.log"
        contenido = "\n".join(f"2026-03-{3 + i // 4:02d} {8 + i % 12:02d}:{(i * 7) % 60:02d} {nivel} {servicio} {mensaje}" for i, (nivel, servicio, mensaje) in enumerate(registros))
        if modo == "grep_c":
            nivel = rng.choice(NIVELES_LOG)
            orden = f"grep -c {nivel} {archivo}"
            esperado = sum(1 for r in registros if r[0] == nivel)
            _exigir(esperado == sum(1 for linea in contenido.splitlines() if nivel in linea), "grep -c")
            regla = t(idioma, f"grep -c cuenta las líneas que contienen «{nivel}» (no las apariciones).", f"grep -c counts the lines containing \"{nivel}\" (not the occurrences).")
            lineas = [f"{t(idioma, 'línea', 'line')} {i + 1}: {r[0]}" + (" ✓" if r[0] == nivel else "") for i, r in enumerate(registros)]
            cierre = str(esperado)
        elif modo == "grep_v_wc":
            nivel = rng.choice(NIVELES_LOG)
            orden = f"grep -v {nivel} {archivo} | wc -l"
            esperado = sum(1 for r in registros if r[0] != nivel)
            _exigir(esperado == len([linea for linea in contenido.splitlines() if nivel not in linea]), "grep -v")
            regla = t(idioma, f"grep -v deja pasar las líneas que no contienen «{nivel}»; wc -l las cuenta.", f"grep -v passes the lines that do not contain \"{nivel}\"; wc -l counts them.")
            lineas = [t(idioma, f"Líneas totales: {len(registros)}; con «{nivel}»: {len(registros) - esperado}.", f"Total lines: {len(registros)}; containing \"{nivel}\": {len(registros) - esperado}.")]
            cierre = f"{len(registros)} − {len(registros) - esperado} = {esperado}"
        elif modo == "uniq_top":
            orden = f"cut -d' ' -f4 {archivo} | sort | uniq -c | sort -rn | head -1"
            cuenta: dict[str, int] = {}
            for r in registros:
                cuenta[r[1]] = cuenta.get(r[1], 0) + 1
            maximo = max(cuenta.values())
            if sum(1 for c in cuenta.values() if c == maximo) != 1:
                return None
            esperado = next(s for s, c in sorted(cuenta.items()) if c == maximo)
            regla = t(idioma, "El campo 4 (separado por espacios) es el servicio; sort | uniq -c cuenta cada valor, sort -rn ordena por el recuento descendente y head -1 deja el más frecuente.", "Field 4 (space-separated) is the service; sort | uniq -c counts each value, sort -rn orders by the count descending and head -1 keeps the most frequent.")
            lineas = [f"{s}: {c}" for s, c in sorted(cuenta.items(), key=lambda par: (-par[1], par[0]))]
            cierre = t(idioma, f"la primera línea de salida es «{maximo} {esperado}»; el servicio es {esperado}", f"the first output line is \"{maximo} {esperado}\"; the service is {esperado}")
            instruccion = t(idioma, f"Contenido de `{archivo}`:\n\n{_bloque(contenido, 'text')}\n\n¿Qué servicio aparece en la salida de este comando?\n\n{_bloque(orden, 'bash')}", f"Contents of `{archivo}`:\n\n{_bloque(contenido, 'text')}\n\nWhich service appears in the output of this command?\n\n{_bloque(orden, 'bash')}")
            pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{t(idioma, 'Resultado', 'Result')}: {cierre}."
            return Problema(instruccion, pasos, esperado, "shell_pipeline")
        elif modo == "primer_error":
            nivel = rng.choice(("error", "warn"))
            indices = [i + 1 for i, r in enumerate(registros) if r[0] == nivel]
            if not indices:
                return None
            orden = f"grep -n {nivel} {archivo} | head -1 | cut -d: -f1"
            esperado = indices[0]
            regla = t(idioma, f"grep -n antepone «número:» a cada línea que contiene «{nivel}»; head -1 toma la primera y cut -d: -f1 extrae el número.", f"grep -n prefixes each line containing \"{nivel}\" with \"number:\"; head -1 takes the first and cut -d: -f1 extracts the number.")
            lineas = [t(idioma, f"Líneas con «{nivel}»: {', '.join(map(str, indices))}.", f"Lines containing \"{nivel}\": {', '.join(map(str, indices))}.")]
            cierre = t(idioma, f"la primera es la {esperado}", f"the first one is {esperado}")
        else:
            nivel, servicio = rng.choice(("error", "warn", "info")), rng.choice(SERVICIOS_LOG)
            orden = f"grep {nivel} {archivo} | grep -c {servicio}"
            esperado = sum(1 for r in registros if r[0] == nivel and r[1] == servicio)
            _exigir(esperado == sum(1 for linea in contenido.splitlines() if nivel in linea and servicio in linea), "grep | grep -c")
            regla = t(idioma, f"El primer grep filtra las líneas con «{nivel}»; el segundo cuenta cuántas de esas contienen además «{servicio}».", f"The first grep filters lines containing \"{nivel}\"; the second counts how many of those also contain \"{servicio}\".")
            lineas = [f"{t(idioma, 'línea', 'line')} {i + 1}: {r[0]} {r[1]}" + (" ✓" if r[0] == nivel and r[1] == servicio else "") for i, r in enumerate(registros) if r[0] == nivel]
            if not lineas:
                lineas = [t(idioma, f"Ninguna línea contiene «{nivel}».", f"No line contains \"{nivel}\".")]
            cierre = str(esperado)
    instruccion = t(idioma, f"Contenido de `{archivo}`:\n\n{_bloque(contenido, 'text')}\n\n¿Qué imprime este comando?\n\n{_bloque(orden, 'bash')}", f"Contents of `{archivo}`:\n\n{_bloque(contenido, 'text')}\n\nWhat does this command print?\n\n{_bloque(orden, 'bash')}")
    pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{t(idioma, 'Resultado', 'Result')}: {cierre}."
    return Problema(instruccion, pasos, str(esperado), "shell_pipeline")


# --- 51. IPv6 --------------------------------------------------------------------------------------


def _grupos_ipv6(rng: random.Random) -> list[int]:
    grupos = [rng.choice((0, 0, rng.randrange(1, 0x10000), rng.randrange(1, 0x1000), rng.randrange(1, 0x100))) for _ in range(8)]
    grupos[0] = rng.choice((0x2001, 0x2a02, 0xfd00, 0xfe80, 0x2600))
    if all(g != 0 for g in grupos[1:]):
        grupos[rng.randint(2, 6)] = 0
    return grupos


def _comprimir_ipv6(grupos: list[int]) -> tuple[str, int, int]:
    """Compresión RFC 5952 propia: devuelve (texto, inicio, longitud) de la racha de ceros sustituida (longitud 0 si ninguna)."""
    mejor_inicio, mejor_longitud, i = -1, 0, 0
    while i < 8:
        if grupos[i] == 0:
            j = i
            while j < 8 and grupos[j] == 0:
                j += 1
            if j - i > mejor_longitud:
                mejor_inicio, mejor_longitud = i, j - i
            i = j
        else:
            i += 1
    cortos = [format(g, "x") for g in grupos]
    if mejor_longitud < 2:
        return ":".join(cortos), -1, 0
    izquierda = ":".join(cortos[:mejor_inicio])
    derecha = ":".join(cortos[mejor_inicio + mejor_longitud:])
    return f"{izquierda}::{derecha}", mejor_inicio, mejor_longitud


def ipv6(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("comprimir", "expandir", "subredes", "red", "eui64"))
    if modo in ("comprimir", "expandir"):
        grupos = _grupos_ipv6(rng)
        expandida = ":".join(f"{g:04x}" for g in grupos)
        direccion = ipaddress.IPv6Address(expandida)
        comprimida, inicio, longitud = _comprimir_ipv6(grupos)
        _exigir(comprimida == direccion.compressed and expandida == direccion.exploded, "ipv6: compresión")
        if longitud < 2:
            return None
        if modo == "comprimir":
            instruccion = t(idioma, f"Escribe la dirección IPv6 {expandida} en su forma comprimida canónica (RFC 5952: sin ceros a la izquierda, la racha más larga de grupos a cero sustituida por `::`, minúsculas).", f"Write the IPv6 address {expandida} in its canonical compressed form (RFC 5952: no leading zeros, the longest run of zero groups replaced by `::`, lowercase).")
            lineas = [t(idioma, f"Sin ceros a la izquierda en cada grupo: {':'.join(format(g, 'x') for g in grupos)}.", f"Leading zeros dropped in each group: {':'.join(format(g, 'x') for g in grupos)}."), t(idioma, f"La racha más larga de grupos a cero empieza en el grupo {inicio + 1} y tiene {longitud} grupos; se sustituye por `::` (solo se puede hacer una vez y no se aplica a rachas de un grupo).", f"The longest run of zero groups starts at group {inicio + 1} and spans {longitud} groups; it is replaced by `::` (allowed only once and not for single-group runs)."), f"→ {comprimida}"]
            respuesta = comprimida
            comprobacion = t(idioma, f"la forma comprimida tiene {comprimida.count(':') - 1 if '::' in comprimida else comprimida.count(':') + 1} grupos explícitos; `::` repone los {longitud} que faltan hasta 8.", f"the compressed form shows {comprimida.count(':') - 1 if '::' in comprimida else comprimida.count(':') + 1} explicit groups; `::` restores the {longitud} missing ones up to 8.")
        else:
            explicitos = [g for g in comprimida.split(":") if g]
            instruccion = t(idioma, f"Expande la dirección IPv6 {comprimida} a su forma completa de ocho grupos de cuatro dígitos hexadecimales en minúsculas.", f"Expand the IPv6 address {comprimida} to its full form of eight groups of four lowercase hexadecimal digits.")
            lineas = [t(idioma, f"Grupos explícitos: {len(explicitos)}; `::` representa {8 - len(explicitos)} grupos a cero.", f"Explicit groups: {len(explicitos)}; `::` stands for {8 - len(explicitos)} zero groups."), t(idioma, "Cada grupo se rellena con ceros a la izquierda hasta cuatro dígitos.", "Each group is left-padded with zeros to four digits."), f"→ {expandida}"]
            respuesta = expandida
            comprobacion = t(idioma, f"{len(explicitos)} + {8 - len(explicitos)} = 8 grupos; comprimir de nuevo devuelve {comprimida}.", f"{len(explicitos)} + {8 - len(explicitos)} = 8 groups; compressing again gives {comprimida}.")
    elif modo == "subredes":
        prefijo = rng.choice((32, 36, 40, 44, 48, 52, 56, 60))
        esperado = 2 ** (64 - prefijo)
        respuesta = str(esperado)
        instruccion = t(idioma, f"¿Cuántas subredes /64 caben en un prefijo IPv6 /{prefijo}?", f"How many /64 subnets fit in an IPv6 /{prefijo} prefix?")
        lineas = [t(idioma, f"Bits libres entre /{prefijo} y /64: 64 − {prefijo} = {64 - prefijo}.", f"Free bits between /{prefijo} and /64: 64 − {prefijo} = {64 - prefijo}."), f"2^{64 - prefijo} = {esperado}."]
        comprobacion = t(idioma, f"cada /64 tiene a su vez 2^64 direcciones; el prefijo /{prefijo} contiene 2^{128 - prefijo} direcciones en total.", f"each /64 in turn holds 2^64 addresses; the /{prefijo} prefix contains 2^{128 - prefijo} addresses in total.")
    elif modo == "red":
        grupos = _grupos_ipv6(rng)
        for i in range(4, 8):
            if grupos[i] == 0:
                grupos[i] = rng.randrange(1, 0x10000)
        prefijo = rng.choice((32, 40, 48, 52, 56, 60, 64))
        direccion = ":".join(f"{g:04x}" for g in grupos)
        red = ipaddress.IPv6Network(f"{direccion}/{prefijo}", strict=False)
        completos, bits_parciales = prefijo // 16, prefijo % 16
        grupos_red = grupos[:completos] + ([grupos[completos] & (0xFFFF << (16 - bits_parciales)) & 0xFFFF] if bits_parciales else []) + [0] * (8 - completos - (1 if bits_parciales else 0))
        propia = ipaddress.IPv6Address(":".join(f"{g:04x}" for g in grupos_red)).compressed
        _exigir(propia == red.network_address.compressed, "ipv6: red")
        respuesta = propia
        instruccion = t(idioma, f"¿Cuál es la dirección de red (comprimida, minúsculas) de {direccion}/{prefijo}?", f"What is the network address (compressed, lowercase) of {direccion}/{prefijo}?")
        lineas = [t(idioma, f"/{prefijo} cubre {completos} grupos completos de 16 bits" + (f" y {bits_parciales} bits del grupo {completos + 1}" if bits_parciales else "") + ".", f"/{prefijo} covers {completos} full 16-bit groups" + (f" and {bits_parciales} bits of group {completos + 1}" if bits_parciales else "") + ".")]
        if bits_parciales:
            mascara = (0xFFFF << (16 - bits_parciales)) & 0xFFFF
            lineas.append(t(idioma, f"Grupo {completos + 1}: {grupos[completos]:04x} AND {mascara:04x} = {grupos_red[completos]:04x}.", f"Group {completos + 1}: {grupos[completos]:04x} AND {mascara:04x} = {grupos_red[completos]:04x}."))
        lineas.append(t(idioma, f"El resto de grupos se pone a cero: {':'.join(f'{g:04x}' for g in grupos_red)} → comprimida {propia}.", f"The remaining groups are zeroed: {':'.join(f'{g:04x}' for g in grupos_red)} → compressed {propia}."))
        comprobacion = t(idioma, f"la red tiene 2^{128 - prefijo} direcciones y la original está dentro porque comparte los primeros {prefijo} bits.", f"the network has 2^{128 - prefijo} addresses and the original is inside it because it shares the first {prefijo} bits.")
    else:
        mac = [rng.randrange(256) for _ in range(6)]
        mac[0] &= 0xFE
        eui = mac[:3] + [0xFF, 0xFE] + mac[3:]
        eui[0] ^= 0x02
        grupos_eui = [eui[i] << 8 | eui[i + 1] for i in range(0, 8, 2)]
        respuesta = ":".join(f"{g:04x}" for g in grupos_eui)
        entero = int.from_bytes(bytes(mac[:3]) + b"\xff\xfe" + bytes(mac[3:]), "big") ^ (1 << 57)
        _exigir(entero == int.from_bytes(bytes(eui), "big"), "eui-64")
        mac_txt = ":".join(f"{b:02x}" for b in mac)
        instruccion = t(idioma, f"Calcula el identificador de interfaz EUI-64 modificado (64 bits, cuatro grupos hexadecimales en minúsculas) que SLAAC deriva de la dirección MAC {mac_txt}.", f"Compute the modified EUI-64 interface identifier (64 bits, four lowercase hexadecimal groups) that SLAAC derives from the MAC address {mac_txt}.")
        lineas = [t(idioma, f"Se inserta ff:fe entre los tres primeros y los tres últimos bytes: {':'.join(f'{b:02x}' for b in mac[:3])}:ff:fe:{':'.join(f'{b:02x}' for b in mac[3:])}.", f"Insert ff:fe between the first three and the last three bytes: {':'.join(f'{b:02x}' for b in mac[:3])}:ff:fe:{':'.join(f'{b:02x}' for b in mac[3:])}."), t(idioma, f"Se invierte el bit U/L (el séptimo bit del primer byte, valor 0x02): {mac[0]:02x} XOR 02 = {eui[0]:02x}.", f"Flip the U/L bit (the seventh bit of the first byte, value 0x02): {mac[0]:02x} XOR 02 = {eui[0]:02x}."), t(idioma, f"Agrupado en 16 bits: {respuesta}.", f"Grouped into 16-bit words: {respuesta}.")]
        comprobacion = t(idioma, f"los bytes 4 y 5 del identificador son ff y fe, y el primer byte difiere de la MAC solo en el bit 0x02 ({mac[0]:02x} → {eui[0]:02x}).", f"bytes 4 and 5 of the identifier are ff and fe, and the first byte differs from the MAC only in the 0x02 bit ({mac[0]:02x} → {eui[0]:02x}).")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "ipv6")


# --- 52. Cachés HTTP --------------------------------------------------------------------------------


def cache_http(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("restante", "caduca", "heuristica", "hit_ratio", "swr", "age_intermedio"))
    if modo == "restante":
        max_age = rng.choice((60, 120, 300, 600, 900, 3600))
        age = rng.randint(0, max_age // 2)
        transcurrido = rng.randint(1, max_age - age - 1)
        esperado = max_age - age - transcurrido
        _exigir(esperado > 0, "cache: restante")
        instruccion = t(idioma, f"Una respuesta llega con `Cache-Control: max-age={max_age}` y `Age: {age}`. Han pasado {transcurrido} segundos desde que la caché la recibió. ¿Cuántos segundos de frescura le quedan?", f"A response arrives with `Cache-Control: max-age={max_age}` and `Age: {age}`. {transcurrido} seconds have passed since the cache received it. How many seconds of freshness remain?")
        lineas = [t(idioma, f"Edad actual = Age + tiempo en esta caché = {age} + {transcurrido} = {age + transcurrido} s.", f"Current age = Age + time in this cache = {age} + {transcurrido} = {age + transcurrido} s."), f"{t(idioma, 'Frescura restante', 'Remaining freshness')} = max-age − {t(idioma, 'edad', 'age')} = {max_age} − {age + transcurrido} = {esperado} s."]
        comprobacion = t(idioma, f"la respuesta pasará a estar obsoleta (stale) dentro de {esperado} s; el Age de los intermediarios cuenta aunque no haya transcurrido aquí.", f"the response becomes stale in {esperado} s; the intermediaries' Age counts even though it did not elapse here.")
    elif modo == "caduca":
        max_age = rng.choice((60, 120, 300, 600, 900, 1800, 3600, 7200))
        recibida = dt.datetime(2026, 1, 1, rng.randint(0, 20), rng.randint(0, 59), rng.randint(0, 59))
        caduca = recibida + dt.timedelta(seconds=max_age)
        segundos = recibida.hour * 3600 + recibida.minute * 60 + recibida.second + max_age
        _exigir(caduca.day == 1 and segundos == caduca.hour * 3600 + caduca.minute * 60 + caduca.second, "cache: caduca")
        esperado = caduca.strftime("%H:%M:%S")
        instruccion = t(idioma, f"Una caché recibe a las {recibida.strftime('%H:%M:%S')} una respuesta con `Cache-Control: max-age={max_age}` y sin cabecera Age. ¿A qué hora (HH:MM:SS) deja de estar fresca?", f"A cache receives at {recibida.strftime('%H:%M:%S')} a response with `Cache-Control: max-age={max_age}` and no Age header. At what time (HH:MM:SS) does it stop being fresh?")
        lineas = [f"{max_age} s = {max_age // 3600} h {max_age % 3600 // 60} min {max_age % 60} s.", f"{recibida.strftime('%H:%M:%S')} + {max_age} s = {esperado}."]
        comprobacion = t(idioma, f"en segundos desde medianoche: {segundos - max_age} + {max_age} = {segundos} = {esperado}.", f"in seconds since midnight: {segundos - max_age} + {max_age} = {segundos} = {esperado}.")
    elif modo == "heuristica":
        dias = rng.choice((5, 10, 20, 30, 50, 100, 365))
        valor = Fraction(dias * 24, 10)
        esperado = _num(valor)
        instruccion = t(idioma, f"Una respuesta no trae max-age ni Expires, pero sí `Last-Modified` de hace {dias} días. Con la heurística habitual (10 % del tiempo desde la última modificación), ¿cuántas horas se considera fresca?", f"A response carries no max-age or Expires, but its `Last-Modified` is {dias} days old. With the usual heuristic (10 % of the time since the last modification), for how many hours is it considered fresh?")
        lineas = [f"{dias} {t(idioma, 'días', 'days')} = {dias * 24} h.", f"10 % × {dias * 24} = {esperado} h."]
        comprobacion = t(idioma, f"{esperado} h = {_num(valor / 24)} días, la décima parte de {dias}.", f"{esperado} h = {_num(valor / 24)} days, one tenth of {dias}.")
    elif modo == "hit_ratio":
        aciertos, fallos = rng.randint(100, 9000), rng.randint(50, 3000)
        valor = Fraction(aciertos, aciertos + fallos)
        esperado = redondeo_seguro(valor, 3)
        if esperado is None:
            return None
        instruccion = t(idioma, f"En una hora una CDN registra {aciertos} aciertos (hits) y {fallos} fallos (misses). ¿Cuál es la tasa de aciertos? Redondea a tres decimales.", f"In one hour a CDN logs {aciertos} hits and {fallos} misses. What is the hit ratio? Round to three decimals.")
        lineas = [f"{t(idioma, 'Peticiones', 'Requests')}: {aciertos} + {fallos} = {aciertos + fallos}.", f"{aciertos} / {aciertos + fallos} = {_num(valor)} ≈ {esperado}."]
        comprobacion = t(idioma, f"la tasa de fallos es 1 − {esperado} = {redondear(1 - valor, 3)}; cada fallo va al origen.", f"the miss ratio is 1 − {esperado} = {redondear(1 - valor, 3)}; every miss goes to the origin.")
    elif modo == "swr":
        max_age, swr = rng.choice((60, 300, 600, 3600)), rng.choice((30, 60, 120, 300, 600))
        edad = rng.randint(max_age + 1, max_age + swr - 1)
        esperado = max_age + swr - edad
        instruccion = t(idioma, f"Una respuesta tiene `Cache-Control: max-age={max_age}, stale-while-revalidate={swr}` y su edad actual es {edad} s. ¿Durante cuántos segundos más puede la caché seguir sirviéndola (obsoleta) mientras revalida en segundo plano?", f"A response has `Cache-Control: max-age={max_age}, stale-while-revalidate={swr}` and its current age is {edad} s. For how many more seconds may the cache keep serving it (stale) while revalidating in the background?")
        lineas = [t(idioma, f"Fresca hasta la edad {max_age}; obsoleta pero servible hasta {max_age} + {swr} = {max_age + swr} s.", f"Fresh until age {max_age}; stale but servable until {max_age} + {swr} = {max_age + swr} s."), t(idioma, f"Ya lleva {edad} s (está obsoleta desde hace {edad - max_age} s): quedan {max_age + swr} − {edad} = {esperado} s.", f"It is already {edad} s old (stale for {edad - max_age} s): {max_age + swr} − {edad} = {esperado} s remain.")]
        comprobacion = t(idioma, f"{edad} + {esperado} = {max_age + swr}, el final de la ventana stale-while-revalidate.", f"{edad} + {esperado} = {max_age + swr}, the end of the stale-while-revalidate window.")
    else:
        max_age = rng.choice((300, 600, 900, 3600, 86400))
        en_cdn = rng.randint(10, max_age // 3)
        en_navegador = rng.randint(10, max_age // 3)
        esperado = max_age - en_cdn - en_navegador
        instruccion = t(idioma, f"El origen responde con `Cache-Control: max-age={max_age}`. La CDN la guarda {en_cdn} s y la entrega al navegador con `Age: {en_cdn}`; el navegador la tiene desde hace {en_navegador} s. ¿Cuántos segundos de frescura le quedan en el navegador?", f"The origin responds with `Cache-Control: max-age={max_age}`. The CDN holds it for {en_cdn} s and delivers it to the browser with `Age: {en_cdn}`; the browser has had it for {en_navegador} s. How many seconds of freshness remain in the browser?")
        lineas = [t(idioma, f"La edad se acumula a lo largo de la cadena: {en_cdn} + {en_navegador} = {en_cdn + en_navegador} s.", f"Age accumulates along the chain: {en_cdn} + {en_navegador} = {en_cdn + en_navegador} s."), f"{max_age} − {en_cdn + en_navegador} = {esperado} s."]
        comprobacion = t(idioma, f"si el navegador ignorase Age creería que le quedan {max_age - en_navegador} s, {en_cdn} s de más.", f"if the browser ignored Age it would think {max_age - en_navegador} s remain, {en_cdn} s too many.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "cache_http")


# --- 53. Orden de bytes ------------------------------------------------------------------------------


def endianness(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("byte", "leer", "int16", "swap"))
    valor = rng.randrange(0x01000000, 0x100000000)
    little, big = valor.to_bytes(4, "little"), valor.to_bytes(4, "big")
    _exigir(struct.pack("<I", valor) == little and struct.pack(">I", valor) == big, "endianness: struct")
    base = rng.choice((0x1000, 0x2000, 0x7ffc, 0x20000000, 0x4000))
    if modo == "byte":
        k = rng.randrange(4)
        orden_le = rng.random() < 0.6
        datos = little if orden_le else big
        esperado = f"{datos[k]:02x}"
        nombre = "little-endian" if orden_le else "big-endian"
        instruccion = t(idioma, f"Un uint32 con valor {_hex32(valor)} se almacena en la dirección {_hex32(base)} en {nombre}. ¿Qué byte (dos dígitos hexadecimales) hay en la dirección {_hex32(base + k)}?", f"A uint32 with value {_hex32(valor)} is stored at address {_hex32(base)} in {nombre}. Which byte (two hexadecimal digits) is at address {_hex32(base + k)}?")
        lineas = [t(idioma, f"Bytes del valor de más a menos significativo: {' '.join(f'{b:02x}' for b in big)}.", f"Bytes of the value from most to least significant: {' '.join(f'{b:02x}' for b in big)}."), t(idioma, f"{nombre} coloca primero el {'menos' if orden_le else 'más'} significativo: {' '.join(f'{_hex32(base + i)} = {b:02x}' for i, b in enumerate(datos))}.", f"{nombre} puts the {'least' if orden_le else 'most'} significant first: {' '.join(f'{_hex32(base + i)} = {b:02x}' for i, b in enumerate(datos))}."), f"{_hex32(base + k)} → {esperado}."]
        comprobacion = t(idioma, f"en {'big' if orden_le else 'little'}-endian ese mismo byte estaría en {_hex32(base + 3 - k)}.", f"in {'big' if orden_le else 'little'}-endian that same byte would sit at {_hex32(base + 3 - k)}.")
    elif modo == "leer":
        orden_le = rng.random() < 0.6
        datos = little if orden_le else big
        esperado = str(valor)
        nombre = "little-endian" if orden_le else "big-endian"
        _exigir(struct.unpack("<I" if orden_le else ">I", datos)[0] == valor, "endianness: unpack")
        instruccion = t(idioma, f"En memoria, a partir de {_hex32(base)}, hay estos bytes en direcciones crecientes: {' '.join(f'{b:02x}' for b in datos)}. Interpretados como un uint32 {nombre}, ¿qué valor decimal representan?", f"In memory, starting at {_hex32(base)}, these bytes appear at increasing addresses: {' '.join(f'{b:02x}' for b in datos)}. Read as a {nombre} uint32, what decimal value do they represent?")
        lineas = [t(idioma, f"{nombre}: el byte en la dirección más baja es el {'menos' if orden_le else 'más'} significativo, así que el valor es 0x{big.hex()}.", f"{nombre}: the byte at the lowest address is the {'least' if orden_le else 'most'} significant, so the value is 0x{big.hex()}."), " + ".join(f"0x{b:02x} × 256^{3 - i}" for i, b in enumerate(big)) + f" = {valor}."]
        comprobacion = t(idioma, f"leídos en el otro orden darían 0x{little.hex()} = {int.from_bytes(datos, 'big' if orden_le else 'little')}.", f"read in the other order they would give 0x{little.hex()} = {int.from_bytes(datos, 'big' if orden_le else 'little')}.")
    elif modo == "int16":
        valor16 = rng.randrange(-32768, 32768)
        if -256 < valor16 < 256:
            return None
        datos = struct.pack("<h", valor16)
        sin_signo = int.from_bytes(datos, "little")
        _exigir(sin_signo - (65536 if sin_signo >= 32768 else 0) == valor16, "int16")
        esperado = str(valor16)
        instruccion = t(idioma, f"Dos bytes consecutivos en memoria (direcciones crecientes) son {datos[0]:02x} {datos[1]:02x}. ¿Qué valor representan como int16 con signo en little-endian?", f"Two consecutive bytes in memory (increasing addresses) are {datos[0]:02x} {datos[1]:02x}. What value do they represent as a little-endian signed int16?")
        lineas = [t(idioma, f"Little-endian: el valor es 0x{datos[1]:02x}{datos[0]:02x} = {sin_signo} sin signo.", f"Little-endian: the value is 0x{datos[1]:02x}{datos[0]:02x} = {sin_signo} unsigned.")]
        if sin_signo >= 32768:
            lineas.append(t(idioma, f"El bit 15 está a 1, así que es negativo: {sin_signo} − 65536 = {valor16}.", f"Bit 15 is set, so it is negative: {sin_signo} − 65536 = {valor16}."))
        else:
            lineas.append(t(idioma, "El bit 15 está a 0: el valor con signo coincide con el sin signo.", "Bit 15 is clear: the signed value equals the unsigned one."))
        comprobacion = t(idioma, f"`struct.unpack('<h', bytes.fromhex('{datos.hex()}'))` devuelve ({valor16},).", f"`struct.unpack('<h', bytes.fromhex('{datos.hex()}'))` returns ({valor16},).")
    else:
        invertido = int.from_bytes(little, "big")
        _exigir(invertido == int.from_bytes(big[::-1], "big"), "bswap")
        esperado = f"{invertido:08x}"
        instruccion = t(idioma, f"¿Qué devuelve bswap32({_hex32(valor)}), es decir, el valor con sus cuatro bytes en orden inverso? Responde con ocho dígitos hexadecimales en minúsculas, sin prefijo.", f"What does bswap32({_hex32(valor)}) return, i.e. the value with its four bytes reversed? Answer with eight lowercase hexadecimal digits, no prefix.")
        lineas = [f"{t(idioma, 'Bytes', 'Bytes')}: {' '.join(f'{b:02x}' for b in big)}.", f"{t(idioma, 'Invertidos', 'Reversed')}: {' '.join(f'{b:02x}' for b in big[::-1])} → {esperado}."]
        comprobacion = t(idioma, "aplicar bswap32 dos veces devuelve el valor original; es la conversión entre big-endian y little-endian (htonl/ntohl en una máquina little-endian).", "applying bswap32 twice returns the original; it is the big-endian/little-endian conversion (htonl/ntohl on a little-endian machine).")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "endianness")


# --- 54. Registros de hardware y campos de bits ------------------------------------------------------


def registros_hardware(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("extraer", "mascara", "poner", "escribir", "bit"))
    registro = rng.randrange(0, 2**32)
    bits = _binario(registro, 32)
    inferior = rng.randint(0, 24)
    ancho = rng.randint(1, 8)
    superior = inferior + ancho - 1
    mascara = ((1 << ancho) - 1) << inferior
    _exigir(mascara == sum(1 << i for i in range(inferior, superior + 1)), "máscara")
    nombre_reg = rng.choice(("CTRL", "STATUS", "CFG", "MODER", "CR1", "ISR"))
    if modo == "extraer":
        campo = (registro >> inferior) & ((1 << ancho) - 1)
        _exigir(campo == int(bits[31 - superior : 32 - inferior], 2), "extraer campo")
        esperado = str(campo)
        instruccion = t(idioma, f"El registro {nombre_reg} vale {_hex32(registro)}. ¿Qué valor (decimal) tiene el campo de bits [{superior}:{inferior}]?", f"Register {nombre_reg} holds {_hex32(registro)}. What is the (decimal) value of bit field [{superior}:{inferior}]?")
        lineas = [t(idioma, f"En binario (bit 31 a la izquierda): {_agrupar(bits)}.", f"In binary (bit 31 on the left): {_agrupar(bits)}."), t(idioma, f"Los bits {superior}..{inferior} son {bits[31 - superior : 32 - inferior]} = {campo}.", f"Bits {superior}..{inferior} are {bits[31 - superior : 32 - inferior]} = {campo}."), f"({_hex32(registro)} >> {inferior}) & 0x{(1 << ancho) - 1:x} = {campo}."]
        comprobacion = t(idioma, f"el campo tiene {ancho} bit(s), así que su valor está en [0, {(1 << ancho) - 1}].", f"the field has {ancho} bit(s), so its value lies in [0, {(1 << ancho) - 1}].")
    elif modo == "mascara":
        esperado = f"{mascara:08x}"
        instruccion = t(idioma, f"Escribe la máscara de 32 bits que selecciona los bits [{superior}:{inferior}] de un registro. Responde con ocho dígitos hexadecimales en minúsculas, sin prefijo.", f"Write the 32-bit mask that selects bits [{superior}:{inferior}] of a register. Answer with eight lowercase hexadecimal digits, no prefix.")
        lineas = [f"{ancho} {t(idioma, 'bits a uno', 'set bits')}: (1 << {ancho}) − 1 = 0x{(1 << ancho) - 1:x}.", f"{t(idioma, 'Desplazados', 'Shifted')} {inferior} {t(idioma, 'posiciones', 'positions')}: 0x{(1 << ancho) - 1:x} << {inferior} = {_hex32(mascara)}.", t(idioma, f"En binario: {_agrupar(_binario(mascara, 32))}.", f"In binary: {_agrupar(_binario(mascara, 32))}.")]
        comprobacion = t(idioma, f"la máscara tiene exactamente {ancho} bits a uno (popcount) y su bit menos significativo a uno es el {inferior}.", f"the mask has exactly {ancho} set bits (popcount) and its lowest set bit is bit {inferior}.")
    elif modo == "poner":
        a_uno = [i for i in range(32) if not registro >> i & 1]
        a_cero = [i for i in range(32) if registro >> i & 1]
        if not a_uno or not a_cero:
            return None
        k, j = rng.choice(a_uno), rng.choice(a_cero)
        nuevo = (registro | (1 << k)) & ~(1 << j) & 0xFFFFFFFF
        bits_nuevo = list(bits[::-1])
        bits_nuevo[k], bits_nuevo[j] = "1", "0"
        _exigir(int("".join(bits_nuevo[::-1]), 2) == nuevo, "poner/quitar bit")
        esperado = f"{nuevo:08x}"
        instruccion = t(idioma, f"Sobre {nombre_reg} = {_hex32(registro)} se ejecuta `{nombre_reg} |= (1 << {k}); {nombre_reg} &= ~(1 << {j});`. ¿Qué valor queda? Responde con ocho dígitos hexadecimales en minúsculas, sin prefijo.", f"On {nombre_reg} = {_hex32(registro)} the code `{nombre_reg} |= (1 << {k}); {nombre_reg} &= ~(1 << {j});` runs. What value remains? Answer with eight lowercase hexadecimal digits, no prefix.")
        lineas = [t(idioma, f"Poner el bit {k} (vale 0x{1 << k:x}): {_hex32(registro)} | 0x{1 << k:x} = {_hex32(registro | (1 << k))}.", f"Set bit {k} (worth 0x{1 << k:x}): {_hex32(registro)} | 0x{1 << k:x} = {_hex32(registro | (1 << k))}."), t(idioma, f"Borrar el bit {j} (máscara ~0x{1 << j:x}): {_hex32(registro | (1 << k))} & {_hex32(~(1 << j))} = {_hex32(nuevo)}.", f"Clear bit {j} (mask ~0x{1 << j:x}): {_hex32(registro | (1 << k))} & {_hex32(~(1 << j))} = {_hex32(nuevo)}.")]
        comprobacion = t(idioma, f"el resultado difiere del original exactamente en los bits {k} y {j}: {_hex32(registro ^ nuevo)}.", f"the result differs from the original exactly in bits {k} and {j}: {_hex32(registro ^ nuevo)}.")
    elif modo == "escribir":
        nuevo_campo = rng.randrange(0, 1 << ancho)
        actual = (registro >> inferior) & ((1 << ancho) - 1)
        if nuevo_campo == actual:
            return None
        nuevo = (registro & ~mascara & 0xFFFFFFFF) | (nuevo_campo << inferior)
        bits_lista = list(bits)
        bits_lista[31 - superior : 32 - inferior] = list(_binario(nuevo_campo, ancho))
        _exigir(int("".join(bits_lista), 2) == nuevo, "escribir campo")
        esperado = f"{nuevo:08x}"
        instruccion = t(idioma, f"{nombre_reg} vale {_hex32(registro)}. Se quiere escribir el valor {nuevo_campo} en el campo [{superior}:{inferior}] sin tocar los demás bits. ¿Qué valor queda en el registro? Responde con ocho dígitos hexadecimales en minúsculas, sin prefijo.", f"{nombre_reg} holds {_hex32(registro)}. The value {nuevo_campo} must be written into field [{superior}:{inferior}] without touching the other bits. What value ends up in the register? Answer with eight lowercase hexadecimal digits, no prefix.")
        lineas = [f"{t(idioma, 'Máscara del campo', 'Field mask')}: 0x{(1 << ancho) - 1:x} << {inferior} = {_hex32(mascara)}.", t(idioma, f"Limpiar el campo: {_hex32(registro)} & ~{_hex32(mascara)} = {_hex32(registro & ~mascara)}.", f"Clear the field: {_hex32(registro)} & ~{_hex32(mascara)} = {_hex32(registro & ~mascara)}."), t(idioma, f"Insertar el valor: {nuevo_campo} << {inferior} = {_hex32(nuevo_campo << inferior)}; OR → {_hex32(nuevo)}.", f"Insert the value: {nuevo_campo} << {inferior} = {_hex32(nuevo_campo << inferior)}; OR → {_hex32(nuevo)}.")]
        comprobacion = t(idioma, f"extraer el campo del resultado da ({_hex32(nuevo)} >> {inferior}) & 0x{(1 << ancho) - 1:x} = {nuevo_campo}, y fuera de la máscara nada cambió ({_hex32((registro ^ nuevo) & ~mascara)}).", f"extracting the field from the result gives ({_hex32(nuevo)} >> {inferior}) & 0x{(1 << ancho) - 1:x} = {nuevo_campo}, and nothing changed outside the mask ({_hex32((registro ^ nuevo) & ~mascara)}).")
    else:
        k = rng.randint(0, 31)
        valor_bit = registro >> k & 1
        _exigir(str(valor_bit) == bits[31 - k], "bit")
        esperado = str(valor_bit)
        instruccion = t(idioma, f"¿Vale 0 o 1 el bit {k} del registro {nombre_reg} = {_hex32(registro)}?", f"Is bit {k} of register {nombre_reg} = {_hex32(registro)} a 0 or a 1?")
        nibble = (registro >> (k // 4 * 4)) & 0xF
        lineas = [t(idioma, f"El bit {k} está en el dígito hexadecimal {k // 4} desde la derecha (bits {k // 4 * 4 + 3}..{k // 4 * 4}), que vale {nibble:x} = {_binario(nibble, 4)}.", f"Bit {k} lies in hexadecimal digit {k // 4} from the right (bits {k // 4 * 4 + 3}..{k // 4 * 4}), which is {nibble:x} = {_binario(nibble, 4)}."), t(idioma, f"Dentro de ese dígito es el bit {k % 4} (desde la derecha): {valor_bit}.", f"Within that digit it is bit {k % 4} (from the right): {valor_bit}.")]
        comprobacion = f"({_hex32(registro)} >> {k}) & 1 = {valor_bit}."
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "registros_hardware")


# --- 55. Aritmética en punto fijo -------------------------------------------------------------------


def punto_fijo(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("codificar", "decodificar", "resolucion", "producto", "maximo"))
    n = rng.choice((4, 6, 8, 10, 12))
    m = 16 - n
    formato = f"Q{m - 1}.{n}"
    descripcion = t(idioma, f"formato {formato} (16 bits con signo en complemento a dos, {n} bits fraccionarios)", f"{formato} format (16-bit two's complement, {n} fractional bits)")
    if modo == "codificar":
        bruto = rng.randrange(-(1 << 15), 1 << 15)
        if bruto % (1 << max(0, n - 6)) and n > 6:
            bruto -= bruto % (1 << (n - 6))
        if bruto == 0:
            return None
        valor = Fraction(bruto, 1 << n)
        decimal = _decimal_finito(valor)
        _exigir(decimal is not None and Fraction(decimal) == valor and Fraction(decimal) * (1 << n) == bruto, "punto fijo: codificar")
        esperado = str(bruto)
        instruccion = t(idioma, f"Representa {decimal} en {descripcion}. ¿Qué entero (con signo) se almacena?", f"Represent {decimal} in {descripcion}. Which (signed) integer is stored?")
        lineas = [t(idioma, f"El entero almacenado es valor × 2^{n}.", f"The stored integer is value × 2^{n}."), f"{decimal} × {1 << n} = {bruto}."]
        comprobacion = t(idioma, f"{bruto} / {1 << n} = {decimal}; cabe en 16 bits porque está en [−32768, 32767].", f"{bruto} / {1 << n} = {decimal}; it fits in 16 bits because it lies in [−32768, 32767].")
    elif modo == "decodificar":
        bruto = rng.randrange(-(1 << 15), 1 << 15)
        if bruto == 0:
            return None
        valor = Fraction(bruto, 1 << n)
        esperado = _decimal_finito(valor)
        _exigir(esperado is not None and Fraction(esperado) == valor, "punto fijo: decodificar")
        instruccion = t(idioma, f"Un registro en {descripcion} contiene el entero {bruto}. ¿Qué valor real representa? Da el decimal exacto.", f"A register in {descripcion} holds the integer {bruto}. Which real value does it represent? Give the exact decimal.")
        lineas = [t(idioma, f"Valor = entero / 2^{n}.", f"Value = integer / 2^{n}."), f"{bruto} / {1 << n} = {esperado}."]
        comprobacion = t(idioma, f"{esperado} × {1 << n} = {bruto}; la expansión es finita porque el denominador es una potencia de 2.", f"{esperado} × {1 << n} = {bruto}; the expansion is finite because the denominator is a power of 2.")
    elif modo == "resolucion":
        valor = Fraction(1, 1 << n)
        esperado = _decimal_finito(valor)
        instruccion = t(idioma, f"¿Cuál es la resolución (el menor incremento representable) del {descripcion}? Da el decimal exacto.", f"What is the resolution (smallest representable step) of the {descripcion}? Give the exact decimal.")
        lineas = [f"{t(idioma, 'Resolución', 'Resolution')} = 2^−{n} = 1 / {1 << n} = {esperado}."]
        comprobacion = t(idioma, f"{1 << n} pasos de {esperado} suman exactamente 1.", f"{1 << n} steps of {esperado} add up to exactly 1.")
    elif modo == "producto":
        a, b = rng.randrange(-(1 << 10), 1 << 10), rng.randrange(-(1 << 10), 1 << 10)
        if a == 0 or b == 0:
            return None
        producto = a * b
        bruto = producto >> n
        _exigir(bruto == math.floor(Fraction(a, 1 << n) * Fraction(b, 1 << n) * (1 << n)), "punto fijo: producto")
        if not -(1 << 15) <= bruto < (1 << 15):
            return None
        esperado = str(bruto)
        instruccion = t(idioma, f"En {descripcion} se multiplican los enteros almacenados {a} y {b}. El producto se reescala con un desplazamiento aritmético a la derecha de {n} bits (redondeo hacia −∞). ¿Qué entero queda almacenado?", f"In {descripcion} the stored integers {a} and {b} are multiplied. The product is rescaled with an arithmetic right shift by {n} bits (rounding toward −∞). Which integer is stored?")
        lineas = [f"{a} × {b} = {producto} ({t(idioma, 'tiene', 'has')} 2×{n} = {2 * n} {t(idioma, 'bits fraccionarios', 'fractional bits')}).", f"{producto} >> {n} = ⌊{producto} / {1 << n}⌋ = {bruto}."]
        comprobacion = t(idioma, f"en valores reales: {_decimal_finito(Fraction(a, 1 << n))} × {_decimal_finito(Fraction(b, 1 << n))} = {_decimal_finito(Fraction(producto, 1 << (2 * n)))}, y {bruto} / {1 << n} = {_decimal_finito(Fraction(bruto, 1 << n))} es su truncamiento a {n} bits fraccionarios.", f"in real values: {_decimal_finito(Fraction(a, 1 << n))} × {_decimal_finito(Fraction(b, 1 << n))} = {_decimal_finito(Fraction(producto, 1 << (2 * n)))}, and {bruto} / {1 << n} = {_decimal_finito(Fraction(bruto, 1 << n))} is its truncation to {n} fractional bits.")
    else:
        valor = Fraction((1 << 15) - 1, 1 << n)
        esperado = _decimal_finito(valor)
        instruccion = t(idioma, f"¿Cuál es el mayor valor positivo representable en {descripcion}? Da el decimal exacto.", f"What is the largest positive value representable in {descripcion}? Give the exact decimal.")
        lineas = [t(idioma, "El mayor entero de 16 bits con signo es 2^15 − 1 = 32767.", "The largest signed 16-bit integer is 2^15 − 1 = 32767."), f"32767 / 2^{n} = 32767 / {1 << n} = {esperado}."]
        comprobacion = t(idioma, f"equivale a 2^{m - 1} − 2^−{n} = {1 << (m - 1)} − {_decimal_finito(Fraction(1, 1 << n))}; el valor más negativo es −{1 << (m - 1)}.", f"it equals 2^{m - 1} − 2^−{n} = {1 << (m - 1)} − {_decimal_finito(Fraction(1, 1 << n))}; the most negative value is −{1 << (m - 1)}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "punto_fijo")


# --- 56. Mapas de memoria de un microcontrolador ---------------------------------------------------


def _regiones(rng: random.Random) -> list[tuple[str, int, int]]:
    return [
        ("flash", 0x08000000, rng.choice((128, 256, 512, 1024)) * 1024),
        ("sram", 0x20000000, rng.choice((32, 64, 128, 192, 256)) * 1024),
        ("perifericos", 0x40000000, rng.choice((256, 512)) * 1024 * 1024),
    ]


def mapa_memoria(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("region", "fin", "offset", "elementos", "heap"))
    regiones = _regiones(rng)
    tabla = "\n".join(f"{nombre}: {t(idioma, 'base', 'base')} {_hex32(base)}, {t(idioma, 'tamaño', 'size')} {tamano // 1024 if tamano < 2**20 else tamano // 2**20} {'KiB' if tamano < 2**20 else 'MiB'}" for nombre, base, tamano in regiones)
    if modo == "region":
        nombre, base, tamano = rng.choice(regiones)
        if rng.random() < 0.25:
            direccion = base + tamano + rng.randrange(0, 0x1000)
            esperado = "ninguna"
        else:
            direccion = base + rng.randrange(0, tamano)
            esperado = nombre
        for n2, b2, t2 in regiones:
            dentro = b2 <= direccion < b2 + t2
            _exigir(dentro == (n2 == esperado), "mapa: región")
        instruccion = t(idioma, f"Mapa de memoria:\n\n{_bloque(tabla, 'text')}\n\n¿En qué región cae la dirección {_hex32(direccion)}? Responde con el nombre de la región o «ninguna».", f"Memory map:\n\n{_bloque(tabla, 'text')}\n\nWhich region does address {_hex32(direccion)} fall in? Answer with the region name or \"ninguna\" (none).")
        lineas = [f"{n2}: [{_hex32(b2)}, {_hex32(b2 + t2 - 1)}]" + (" ✓" if b2 <= direccion < b2 + t2 else "") for n2, b2, t2 in regiones]
        if esperado == "ninguna":
            lineas.append(t(idioma, f"{_hex32(direccion)} está {direccion - (base + tamano)} bytes por encima del final de {nombre} y no llega a la siguiente región.", f"{_hex32(direccion)} lies {direccion - (base + tamano)} bytes past the end of {nombre} and does not reach the next region."))
        else:
            lineas.append(t(idioma, f"{_hex32(direccion)} − {_hex32(base)} = {direccion - base} bytes de desplazamiento dentro de {nombre} (< {tamano}).", f"{_hex32(direccion)} − {_hex32(base)} = {direccion - base} bytes offset inside {nombre} (< {tamano})."))
        comprobacion = t(idioma, "las regiones no se solapan, así que a lo sumo una contiene la dirección.", "the regions do not overlap, so at most one contains the address.")
    elif modo == "fin":
        nombre, base, tamano = rng.choice(regiones)
        esperado = _hex32(base + tamano - 1)
        instruccion = t(idioma, f"Mapa de memoria:\n\n{_bloque(tabla, 'text')}\n\n¿Cuál es la última dirección válida (inclusive) de {nombre}? Responde en hexadecimal con prefijo 0x y ocho dígitos en minúsculas.", f"Memory map:\n\n{_bloque(tabla, 'text')}\n\nWhat is the last valid address (inclusive) of {nombre}? Answer in hexadecimal with the 0x prefix and eight lowercase digits.")
        lineas = [f"{t(idioma, 'Tamaño en bytes', 'Size in bytes')}: {tamano} = {_hex32(tamano)}.", f"{_hex32(base)} + {_hex32(tamano)} − 1 = {esperado}."]
        comprobacion = t(idioma, f"la dirección siguiente, {_hex32(base + tamano)}, ya queda fuera; el rango tiene exactamente {tamano} direcciones.", f"the next address, {_hex32(base + tamano)}, is already outside; the range has exactly {tamano} addresses.")
    elif modo == "offset":
        periferico, base_periferico = rng.choice((("GPIOA", 0x40020000), ("GPIOB", 0x40020400), ("USART1", 0x40011000), ("TIM2", 0x40000000), ("SPI1", 0x40013000), ("RCC", 0x40023800)))
        registro, desplazamiento = rng.choice((("MODER", 0x00), ("ODR", 0x14), ("IDR", 0x10), ("BSRR", 0x18), ("CR1", 0x00), ("SR", 0x04), ("DR", 0x24), ("AHB1ENR", 0x30)))
        esperado = _hex32(base_periferico + desplazamiento)
        instruccion = t(idioma, f"El periférico {periferico} tiene su base en {_hex32(base_periferico)} y su registro {registro} está en el desplazamiento 0x{desplazamiento:02x}. ¿Cuál es la dirección absoluta de {periferico}->{registro}? Responde en hexadecimal con prefijo 0x y ocho dígitos en minúsculas.", f"Peripheral {periferico} has its base at {_hex32(base_periferico)} and its {registro} register sits at offset 0x{desplazamiento:02x}. What is the absolute address of {periferico}->{registro}? Answer in hexadecimal with the 0x prefix and eight lowercase digits.")
        lineas = [f"{_hex32(base_periferico)} + 0x{desplazamiento:02x} = {esperado}."]
        comprobacion = t(idioma, f"el desplazamiento 0x{desplazamiento:02x} = {desplazamiento} bytes es el registro número {desplazamiento // 4} del bloque (registros de 32 bits).", f"offset 0x{desplazamiento:02x} = {desplazamiento} bytes is register number {desplazamiento // 4} of the block (32-bit registers).")
    elif modo == "elementos":
        tipo, tamano_elemento = rng.choice((("uint8_t", 1), ("uint16_t", 2), ("uint32_t", 4), ("float", 4), ("uint64_t", 8)))
        cantidad = rng.choice((16, 32, 50, 64, 100, 128, 200, 256))
        base = 0x20000000 + rng.choice((0, 0x100, 0x400, 0x800, 0x1000))
        esperado = _hex32(base + (cantidad - 1) * tamano_elemento)
        instruccion = t(idioma, f"Un array `{tipo} buf[{cantidad}]` empieza en {_hex32(base)}. ¿En qué dirección está su último elemento, `buf[{cantidad - 1}]`? Responde en hexadecimal con prefijo 0x y ocho dígitos en minúsculas.", f"An array `{tipo} buf[{cantidad}]` starts at {_hex32(base)}. At which address is its last element, `buf[{cantidad - 1}]`? Answer in hexadecimal with the 0x prefix and eight lowercase digits.")
        lineas = [f"sizeof({tipo}) = {tamano_elemento}.", f"{_hex32(base)} + {cantidad - 1} × {tamano_elemento} = {_hex32(base)} + {(cantidad - 1) * tamano_elemento} = {esperado}."]
        comprobacion = t(idioma, f"el array ocupa {cantidad * tamano_elemento} bytes y termina (exclusive) en {_hex32(base + cantidad * tamano_elemento)}.", f"the array takes {cantidad * tamano_elemento} bytes and ends (exclusive) at {_hex32(base + cantidad * tamano_elemento)}.")
    else:
        sram = next(tamano for nombre, _, tamano in regiones if nombre == "sram")
        datos, bss, pila = rng.choice((512, 1024, 2048, 3072)), rng.choice((1024, 2048, 4096, 8192)), rng.choice((1024, 2048, 4096))
        esperado = str(sram - datos - bss - pila)
        instruccion = t(idioma, f"La SRAM tiene {sram // 1024} KiB. El enlazador coloca .data ({datos} bytes) y .bss ({bss} bytes) al principio y reserva {pila} bytes para la pila al final. ¿Cuántos bytes quedan para el montón (heap)?", f"The SRAM has {sram // 1024} KiB. The linker places .data ({datos} bytes) and .bss ({bss} bytes) at the start and reserves {pila} bytes for the stack at the end. How many bytes are left for the heap?")
        lineas = [f"{sram // 1024} KiB = {sram} bytes.", f"{sram} − {datos} − {bss} − {pila} = {esperado}."]
        comprobacion = t(idioma, f"{datos} + {bss} + {pila} + {esperado} = {sram}; el heap ocupa el {redondear(Fraction(int(esperado) * 100, sram), 1)} % de la SRAM.", f"{datos} + {bss} + {pila} + {esperado} = {sram}; the heap takes {redondear(Fraction(int(esperado) * 100, sram), 1)} % of the SRAM.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "mapa_memoria")


# --- 57. Lógica digital secuencial y temporización ---------------------------------------------------


def logica_digital(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("contador", "division", "desplazamiento", "fsm", "camino_critico", "fmax"))
    if modo == "contador":
        bits_n = rng.choice((3, 4, 5, 8))
        inicial, pulsos = rng.randrange(0, 1 << bits_n), rng.randint(3, 40)
        ascendente = rng.random() < 0.7
        esperado = (inicial + pulsos if ascendente else inicial - pulsos) % (1 << bits_n)
        estado = inicial
        for _ in range(pulsos):
            estado = (estado + (1 if ascendente else -1)) % (1 << bits_n)
        _exigir(estado == esperado, "contador")
        sin_modulo = inicial + pulsos if ascendente else inicial - pulsos
        desborda = not 0 <= sin_modulo < (1 << bits_n)
        instruccion = t(idioma, f"Un contador binario {'ascendente' if ascendente else 'descendente'} de {bits_n} bits parte de {inicial} ({_binario(inicial, bits_n)}) y recibe {pulsos} pulsos de reloj. ¿Qué valor decimal muestra al final?", f"A {bits_n}-bit binary {'up' if ascendente else 'down'} counter starts at {inicial} ({_binario(inicial, bits_n)}) and receives {pulsos} clock pulses. What decimal value does it show at the end?")
        lineas = [t(idioma, f"Un contador de {bits_n} bits cuenta módulo 2^{bits_n} = {1 << bits_n}.", f"A {bits_n}-bit counter counts modulo 2^{bits_n} = {1 << bits_n}."), f"({inicial} {'+' if ascendente else '−'} {pulsos}) mod {1 << bits_n} = {sin_modulo} mod {1 << bits_n} = {esperado}."]
        comprobacion = t(idioma, f"en binario {_binario(esperado, bits_n)}; {'desborda' if desborda else 'no desborda'} porque {sin_modulo} está {'fuera' if desborda else 'dentro'} de [0, {(1 << bits_n) - 1}].", f"in binary {_binario(esperado, bits_n)}; it {'wraps' if desborda else 'does not wrap'} because {sin_modulo} is {'outside' if desborda else 'inside'} [0, {(1 << bits_n) - 1}].")
        respuesta = str(esperado)
    elif modo == "division":
        etapas = rng.randint(2, 12)
        entrada_hz = rng.choice((32768, 1_000_000, 4_000_000, 8_000_000, 16_000_000, 1_048_576))
        valor = Fraction(entrada_hz, 1 << etapas)
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un contador asíncrono (ripple) de {etapas} etapas, cada una un flip-flop T que divide por 2, recibe un reloj de {entrada_hz} Hz. ¿Qué frecuencia en Hz tiene la salida de la última etapa?", f"A {etapas}-stage ripple counter, each stage a T flip-flop dividing by 2, receives a {entrada_hz} Hz clock. What frequency in Hz does the last stage output?")
        lineas = [t(idioma, f"{etapas} etapas dividen por 2^{etapas} = {1 << etapas}.", f"{etapas} stages divide by 2^{etapas} = {1 << etapas}."), f"{entrada_hz} / {1 << etapas} = {respuesta} Hz."]
        comprobacion = t(idioma, f"el periodo de salida es {_num(Fraction(1 << etapas, entrada_hz) * 1000)} ms, {1 << etapas} veces el del reloj.", f"the output period is {_num(Fraction(1 << etapas, entrada_hz) * 1000)} ms, {1 << etapas} times the clock's.")
    elif modo == "desplazamiento":
        bits_entrada = [rng.randrange(2) for _ in range(rng.randint(5, 10))]
        registro = 0
        for bit in bits_entrada:
            registro = ((registro << 1) | bit) & 0xFF
        cadena = "".join(map(str, bits_entrada))
        _exigir(registro == int(cadena[-8:], 2), "registro de desplazamiento")
        respuesta = str(registro)
        instruccion = t(idioma, f"Un registro de desplazamiento de 8 bits (SIPO) empieza en 0. En cada flanco de reloj el contenido se desplaza una posición a la izquierda y el bit de entrada serie entra por el bit 0. Entran, en orden, los bits {' '.join(cadena)}. ¿Qué valor decimal contiene al final?", f"An 8-bit shift register (SIPO) starts at 0. On each clock edge the contents shift one position left and the serial input bit enters at bit 0. The bits {' '.join(cadena)} enter in that order. What decimal value does it hold at the end?")
        lineas = [t(idioma, f"Tras {len(bits_entrada)} flancos el registro contiene los últimos 8 bits recibidos, el primero de ellos en la posición más alta: {_binario(registro, 8)}.", f"After {len(bits_entrada)} edges the register holds the last 8 bits received, the first of them in the highest position: {_binario(registro, 8)}.")]
        if len(bits_entrada) > 8:
            lineas.insert(0, t(idioma, f"Se desplazaron fuera los {len(bits_entrada) - 8} primeros bits ({cadena[: len(bits_entrada) - 8]}).", f"The first {len(bits_entrada) - 8} bits ({cadena[: len(bits_entrada) - 8]}) were shifted out."))
        lineas.append(f"{_binario(registro, 8)} = {_suma_potencias(registro)}.")
        comprobacion = t(idioma, f"el bit 0 es el último que entró ({bits_entrada[-1]}) y coincide con la paridad de {registro}.", f"bit 0 is the last bit that entered ({bits_entrada[-1]}) and matches the parity of {registro}.")
    elif modo == "fsm":
        estados = ("s0", "s1", "s2")
        transiciones = {(s, e): rng.choice(estados) for s in estados for e in (0, 1)}
        entrada = [rng.randrange(2) for _ in range(rng.randint(5, 9))]
        actual, lineas, visitados = "s0", [], {"s0"}
        for bit in entrada:
            siguiente = transiciones[(actual, bit)]
            lineas.append(f"{actual} --{bit}--> {siguiente}")
            actual = siguiente
            visitados.add(actual)
        if len(visitados) < 2:
            return None
        secuencia = "s0"
        for bit in entrada:
            secuencia = transiciones[(secuencia, bit)]
        _exigir(secuencia == actual, "fsm")
        tabla = "\n".join(f"{s}: 0 → {transiciones[(s, 0)]}, 1 → {transiciones[(s, 1)]}" for s in estados)
        respuesta = actual
        instruccion = t(idioma, f"Una máquina de estados finita empieza en s0 y tiene esta tabla de transiciones (estado: entrada → siguiente):\n\n{_bloque(tabla, 'text')}\n\n¿En qué estado termina tras leer la entrada {''.join(map(str, entrada))}?", f"A finite state machine starts at s0 and has this transition table (state: input → next):\n\n{_bloque(tabla, 'text')}\n\nWhich state does it end in after reading the input {''.join(map(str, entrada))}?")
        comprobacion = t(idioma, f"{len(entrada)} símbolos, {len(entrada)} transiciones; el estado final es {actual}.", f"{len(entrada)} symbols, {len(entrada)} transitions; the final state is {actual}.")
    elif modo == "camino_critico":
        entradas = ["a", "b", "c", "d"]
        puertas: list[tuple[str, str, str, str, int]] = []
        disponibles = entradas[:]
        for i in range(rng.randint(3, 5)):
            x, y = rng.sample(disponibles, 2)
            nombre = f"g{i + 1}"
            puertas.append((nombre, rng.choice(("AND", "OR", "XOR", "NAND")), x, y, rng.randint(1, 4)))
            disponibles.append(nombre)
        llegada = {e: 0 for e in entradas}
        for nombre, _, x, y, retardo in puertas:
            llegada[nombre] = max(llegada[x], llegada[y]) + retardo

        def _mas_largo(senal: str) -> int:
            if senal in entradas:
                return 0
            _, _, x, y, retardo = next(p for p in puertas if p[0] == senal)
            return retardo + max(_mas_largo(x), _mas_largo(y))

        salida = puertas[-1][0]
        esperado = llegada[salida]
        _exigir(_mas_largo(salida) == esperado, "camino crítico")
        netlist = "\n".join(f"{nombre} = {op}({x}, {y})  # {retardo} ns" for nombre, op, x, y, retardo in puertas)
        respuesta = str(esperado)
        instruccion = t(idioma, f"Las entradas a, b, c, d están disponibles en t = 0. Cada puerta tiene el retardo indicado:\n\n{_bloque(netlist, 'text')}\n\n¿En qué instante (ns) es estable la salida {salida}?", f"Inputs a, b, c, d are available at t = 0. Each gate has the delay shown:\n\n{_bloque(netlist, 'text')}\n\nAt what time (ns) is output {salida} stable?")
        lineas = [f"{nombre}: max({x} = {llegada[x]}, {y} = {llegada[y]}) + {retardo} = {llegada[nombre]} ns" for nombre, _, x, y, retardo in puertas]
        comprobacion = t(idioma, "cada puerta espera a su entrada más tardía; el camino crítico es el que acumula esos máximos hasta la salida.", "each gate waits for its latest input; the critical path is the one that accumulates those maxima up to the output.")
    else:
        t_cq, t_logica, t_setup = rng.choice((Fraction(1, 2), 1, Fraction(3, 2), 2)), rng.choice((2, 3, 4, 5, 6, 8)), rng.choice((Fraction(1, 2), 1, Fraction(3, 2)))
        periodo = t_cq + t_logica + t_setup
        valor = Fraction(1000) / periodo
        respuesta = redondeo_seguro(valor, 1)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Entre dos registros hay lógica combinacional con retardo {_num(t_logica)} ns; los flip-flops tienen t_cq = {_num(t_cq)} ns y t_setup = {_num(t_setup)} ns (sin desfase de reloj). ¿Cuál es la frecuencia máxima de reloj en MHz? Redondea a un decimal.", f"Between two registers there is combinational logic with a {_num(t_logica)} ns delay; the flip-flops have t_cq = {_num(t_cq)} ns and t_setup = {_num(t_setup)} ns (no clock skew). What is the maximum clock frequency in MHz? Round to one decimal.")
        lineas = [f"T_min = t_cq + t_logica + t_setup = {_num(t_cq)} + {_num(t_logica)} + {_num(t_setup)} = {_num(periodo)} ns.", f"f_max = 1 / {_num(periodo)} ns = {_num(valor)} MHz ≈ {respuesta}."]
        comprobacion = t(idioma, f"a {respuesta} MHz el periodo es ≈ {redondear(Fraction(1000) / Fraction(respuesta), 3)} ns, justo lo que tarda el camino registro a registro.", f"at {respuesta} MHz the period is ≈ {redondear(Fraction(1000) / Fraction(respuesta), 3)} ns, exactly what the register-to-register path takes.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "logica_digital")


# --- 58. Baterías y consumo -------------------------------------------------------------------------


def baterias(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("autonomia", "energia", "ciclo_trabajo", "carga", "pack"))
    if modo == "autonomia":
        capacidad, corriente = rng.choice((500, 1000, 1200, 2000, 2500, 3000, 4000, 5000)), rng.choice((20, 25, 40, 50, 80, 100, 150, 200, 250))
        valor = Fraction(capacidad, corriente)
        respuesta = redondeo_seguro(valor, 1)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Una batería de {capacidad} mAh alimenta un dispositivo que consume {corriente} mA constantes. Suponiendo que se aprovecha toda la capacidad, ¿cuántas horas dura? Redondea a un decimal.", f"A {capacidad} mAh battery powers a device drawing a constant {corriente} mA. Assuming the full capacity is usable, how many hours does it last? Round to one decimal.")
        lineas = [t(idioma, "Horas = capacidad (mAh) / corriente (mA).", "Hours = capacity (mAh) / current (mA)."), f"{capacidad} / {corriente} = {_num(valor)} h ≈ {respuesta}."]
        comprobacion = t(idioma, f"{respuesta} h × {corriente} mA ≈ {redondear(Fraction(respuesta) * corriente, 0)} mAh.", f"{respuesta} h × {corriente} mA ≈ {redondear(Fraction(respuesta) * corriente, 0)} mAh.")
    elif modo == "energia":
        capacidad, tension_txt = rng.choice((1000, 2000, 2500, 3000, 3500, 4000, 5000, 10000)), rng.choice(("3.7", "3.6", "3.2", "5", "12", "7.4"))
        valor = Fraction(capacidad) * Fraction(tension_txt) / 1000
        respuesta = _num(valor)
        instruccion = t(idioma, f"¿Cuántos vatios-hora (Wh) almacena una batería de {capacidad} mAh a {tension_txt} V nominales?", f"How many watt-hours (Wh) does a {capacidad} mAh battery at a nominal {tension_txt} V store?")
        lineas = ["Wh = Ah × V.", f"{capacidad} mAh = {_num(Fraction(capacidad, 1000))} Ah; {_num(Fraction(capacidad, 1000))} × {tension_txt} = {respuesta} Wh."]
        comprobacion = t(idioma, f"{respuesta} Wh = {_num(valor * 3600)} J; a 1 W duraría {respuesta} h.", f"{respuesta} Wh = {_num(valor * 3600)} J; at 1 W it would last {respuesta} h.")
    elif modo == "ciclo_trabajo":
        activo_ma, activo_ms, periodo_s, reposo_ua = rng.choice((20, 30, 50, 80, 100, 120)), rng.choice((50, 100, 200, 250, 500)), rng.choice((1, 2, 5, 10, 30, 60)), rng.choice((5, 10, 20, 50, 100))
        periodo_ms = periodo_s * 1000
        if activo_ms >= periodo_ms:
            return None
        media = (Fraction(activo_ma) * activo_ms + Fraction(reposo_ua, 1000) * (periodo_ms - activo_ms)) / periodo_ms
        respuesta = redondeo_seguro(media, 3)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un sensor se despierta cada {periodo_s} s, consume {activo_ma} mA durante {activo_ms} ms y el resto del tiempo duerme a {reposo_ua} µA. ¿Cuál es su consumo medio en mA? Redondea a tres decimales.", f"A sensor wakes every {periodo_s} s, draws {activo_ma} mA for {activo_ms} ms and sleeps at {reposo_ua} µA the rest of the time. What is its average current in mA? Round to three decimals.")
        lineas = [f"{t(idioma, 'Periodo', 'Period')}: {periodo_s} s = {periodo_ms} ms; {t(idioma, 'reposo', 'sleep')}: {periodo_ms} − {activo_ms} = {periodo_ms - activo_ms} ms.", f"{t(idioma, 'Carga activa', 'Active charge')}: {activo_ma} mA × {activo_ms} ms = {activo_ma * activo_ms} mA·ms.", f"{t(idioma, 'Carga en reposo', 'Sleep charge')}: {_num(Fraction(reposo_ua, 1000))} mA × {periodo_ms - activo_ms} ms = {_num(Fraction(reposo_ua, 1000) * (periodo_ms - activo_ms))} mA·ms.", f"({activo_ma * activo_ms} + {_num(Fraction(reposo_ua, 1000) * (periodo_ms - activo_ms))}) / {periodo_ms} = {_num(media)} mA ≈ {respuesta}."]
        comprobacion = t(idioma, f"con una pila de 2000 mAh duraría ≈ {redondear(Fraction(2000) / Fraction(respuesta) / 24, 0)} días.", f"a 2000 mAh cell would last ≈ {redondear(Fraction(2000) / Fraction(respuesta) / 24, 0)} days.")
    elif modo == "carga":
        capacidad = rng.choice((1000, 2000, 2500, 3000, 4000, 5000))
        tasa_c = rng.choice(("0.2", "0.5", "1", "2"))
        corriente = Fraction(capacidad) * Fraction(tasa_c)
        horas = Fraction(1) / Fraction(tasa_c)
        respuesta = _num(horas)
        instruccion = t(idioma, f"Una batería de {capacidad} mAh se carga a {tasa_c}C. ¿Qué corriente de carga en mA implica y cuántas horas tarda la carga ideal (sin pérdidas)? Responde solo con las horas.", f"A {capacidad} mAh battery is charged at {tasa_c}C. What charge current in mA does that imply and how many hours does an ideal (lossless) charge take? Answer with the hours only.")
        lineas = [t(idioma, f"xC significa una corriente de x veces la capacidad numérica: {tasa_c} × {capacidad} = {_num(corriente)} mA.", f"xC means a current of x times the numeric capacity: {tasa_c} × {capacidad} = {_num(corriente)} mA."), f"{t(idioma, 'Horas', 'Hours')} = {capacidad} / {_num(corriente)} = {respuesta} h."]
        comprobacion = t(idioma, f"equivale a 1 / {tasa_c} = {respuesta} h, independientemente de la capacidad.", f"it equals 1 / {tasa_c} = {respuesta} h, regardless of capacity.")
    else:
        serie, paralelo = rng.randint(1, 6), rng.randint(1, 4)
        if serie == paralelo == 1:
            return None
        tension_txt, capacidad = rng.choice(("3.7", "3.6", "3.2")), rng.choice((2000, 2500, 3000, 3400, 3500, 5000))
        tension_pack = Fraction(tension_txt) * serie
        capacidad_pack = capacidad * paralelo
        energia = tension_pack * capacidad_pack / 1000
        objetivo = rng.choice(("tension", "capacidad", "energia"))
        valores = {"tension": _num(tension_pack), "capacidad": str(capacidad_pack), "energia": _num(energia)}
        pregunta = {"tension": t(idioma, "¿Qué tensión nominal (V) tiene el pack?", "What nominal voltage (V) does the pack have?"), "capacidad": t(idioma, "¿Qué capacidad (mAh) tiene el pack?", "What capacity (mAh) does the pack have?"), "energia": t(idioma, "¿Cuánta energía (Wh) almacena el pack?", "How much energy (Wh) does the pack store?")}[objetivo]
        respuesta = valores[objetivo]
        instruccion = t(idioma, f"Un pack {serie}S{paralelo}P usa celdas de {tension_txt} V y {capacidad} mAh. {pregunta}", f"A {serie}S{paralelo}P pack uses {tension_txt} V, {capacidad} mAh cells. {pregunta}")
        lineas = [t(idioma, f"{serie} en serie suman tensión: {serie} × {tension_txt} = {_num(tension_pack)} V.", f"{serie} in series add voltage: {serie} × {tension_txt} = {_num(tension_pack)} V."), t(idioma, f"{paralelo} en paralelo suman capacidad: {paralelo} × {capacidad} = {capacidad_pack} mAh.", f"{paralelo} in parallel add capacity: {paralelo} × {capacidad} = {capacidad_pack} mAh."), f"{t(idioma, 'Energía', 'Energy')}: {_num(tension_pack)} × {_num(Fraction(capacidad_pack, 1000))} = {_num(energia)} Wh."]
        comprobacion = t(idioma, f"la energía también es {serie * paralelo} celdas × {_num(Fraction(tension_txt) * capacidad / 1000)} Wh = {_num(energia)} Wh.", f"the energy is also {serie * paralelo} cells × {_num(Fraction(tension_txt) * capacidad / 1000)} Wh = {_num(energia)} Wh.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "baterias")


# --- 59. Audio, vídeo e imagen ----------------------------------------------------------------------

RESOLUCIONES = ((640, 480), (1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (1024, 768), (1600, 900))


def multimedia(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("pcm_bytes", "bitrate", "video_bits", "archivo", "fotogramas", "imagen", "aspecto"))
    if modo == "pcm_bytes":
        tasa, bits, canales, segundos = rng.choice((8000, 16000, 22050, 44100, 48000)), rng.choice((8, 16, 24)), rng.choice((1, 2)), rng.choice((10, 30, 60, 180, 300))
        esperado = tasa * bits * canales * segundos // 8
        _exigir(tasa * bits * canales * segundos % 8 == 0, "pcm")
        instruccion = t(idioma, f"¿Cuántos bytes ocupa un audio PCM sin comprimir de {segundos} s a {tasa} Hz, {bits} bits por muestra y {canales} canal(es)?", f"How many bytes does {segundos} s of uncompressed PCM audio at {tasa} Hz, {bits} bits per sample and {canales} channel(s) take?")
        lineas = [f"{t(idioma, 'Bits por segundo', 'Bits per second')}: {tasa} × {bits} × {canales} = {tasa * bits * canales}.", f"× {segundos} s = {tasa * bits * canales * segundos} bits; / 8 = {esperado} bytes."]
        comprobacion = t(idioma, f"≈ {redondear(Fraction(esperado, 10**6), 2)} MB; un WAV añade solo una cabecera de 44 bytes.", f"≈ {redondear(Fraction(esperado, 10**6), 2)} MB; a WAV adds only a 44-byte header.")
        respuesta = str(esperado)
    elif modo == "bitrate":
        tasa, bits, canales = rng.choice((8000, 16000, 22050, 44100, 48000, 96000)), rng.choice((8, 16, 24)), rng.choice((1, 2))
        valor = Fraction(tasa * bits * canales, 1000)
        respuesta = _num(valor)
        instruccion = t(idioma, f"¿Cuál es la tasa de bits (kbit/s, 1 kbit = 1000 bits) de audio PCM a {tasa} Hz, {bits} bits y {canales} canal(es)?", f"What is the bit rate (kbit/s, 1 kbit = 1000 bits) of PCM audio at {tasa} Hz, {bits} bits and {canales} channel(s)?")
        lineas = [f"{tasa} × {bits} × {canales} = {tasa * bits * canales} bit/s.", f"/ 1000 = {respuesta} kbit/s."]
        comprobacion = t(idioma, f"un MP3 a 128 kbit/s comprime esto ≈ {redondear(valor / 128, 1)} veces.", f"a 128 kbit/s MP3 compresses this ≈ {redondear(valor / 128, 1)} times.")
    elif modo == "video_bits":
        (ancho, alto), bpp, fps = rng.choice(RESOLUCIONES), rng.choice((24, 12, 30)), rng.choice((24, 25, 30, 60))
        bits_s = ancho * alto * bpp * fps
        valor = Fraction(bits_s, 10**6)
        respuesta = _num(valor)
        instruccion = t(idioma, f"Vídeo sin comprimir de {ancho}×{alto} a {fps} fps con {bpp} bits por píxel. ¿Cuántos Mbit/s (1 Mbit = 10^6 bits) requiere?", f"Uncompressed {ancho}×{alto} video at {fps} fps with {bpp} bits per pixel. How many Mbit/s (1 Mbit = 10^6 bits) does it need?")
        lineas = [f"{t(idioma, 'Píxeles por fotograma', 'Pixels per frame')}: {ancho} × {alto} = {ancho * alto}.", f"{t(idioma, 'Bits por fotograma', 'Bits per frame')}: {ancho * alto} × {bpp} = {ancho * alto * bpp}.", f"× {fps} fps = {bits_s} bit/s = {respuesta} Mbit/s."]
        comprobacion = t(idioma, f"son ≈ {redondear(Fraction(bits_s, 8 * 10**6), 1)} MB por segundo; un códec como H.264 lo reduce a unos pocos Mbit/s.", f"that is ≈ {redondear(Fraction(bits_s, 8 * 10**6), 1)} MB per second; a codec such as H.264 brings it down to a few Mbit/s.")
    elif modo == "archivo":
        kbps, segundos = rng.choice((64, 96, 128, 192, 256, 320, 1500, 2500, 5000, 8000)), rng.choice((30, 60, 90, 180, 240, 600, 3600))
        valor = Fraction(kbps * 1000 * segundos, 8 * 10**6)
        respuesta = _num(valor)
        instruccion = t(idioma, f"Un flujo a {kbps} kbit/s dura {segundos} s. ¿Cuántos MB (10^6 bytes) ocupa el archivo?", f"A {kbps} kbit/s stream lasts {segundos} s. How many MB (10^6 bytes) does the file take?")
        lineas = [f"{kbps} × 1000 × {segundos} = {kbps * 1000 * segundos} bits.", f"/ 8 = {kbps * 1000 * segundos // 8 if kbps * 1000 * segundos % 8 == 0 else _num(Fraction(kbps * 1000 * segundos, 8))} bytes = {respuesta} MB."]
        comprobacion = t(idioma, f"regla rápida: kbit/s × s / 8000 = MB → {kbps} × {segundos} / 8000 = {respuesta}.", f"rule of thumb: kbit/s × s / 8000 = MB → {kbps} × {segundos} / 8000 = {respuesta}.")
    elif modo == "fotogramas":
        fps, minutos, segundos = rng.choice((24, 25, 30, 50, 60)), rng.randint(0, 5), rng.randint(0, 59)
        total_s = minutos * 60 + segundos
        if total_s == 0:
            return None
        esperado = fps * total_s
        respuesta = str(esperado)
        instruccion = t(idioma, f"¿Cuántos fotogramas tiene un clip de {minutos}:{segundos:02d} (min:s) a {fps} fps?", f"How many frames does a {minutos}:{segundos:02d} (min:s) clip at {fps} fps have?")
        lineas = [f"{minutos}:{segundos:02d} = {minutos} × 60 + {segundos} = {total_s} s.", f"{total_s} × {fps} = {esperado} {t(idioma, 'fotogramas', 'frames')}."]
        comprobacion = t(idioma, f"el fotograma número {esperado} (contando desde 1) es el último; a {fps} fps cada uno dura {_num(Fraction(1000, fps))} ms.", f"frame number {esperado} (counting from 1) is the last one; at {fps} fps each lasts {_num(Fraction(1000, fps))} ms.")
    elif modo == "imagen":
        (ancho, alto), bytes_pixel = rng.choice(RESOLUCIONES), rng.choice((3, 4, 1))
        bruto = ancho * alto * bytes_pixel
        factor = rng.choice((5, 8, 10, 12, 20, 25))
        comprimido = Fraction(bruto, factor)
        pedir_bruto = rng.random() < 0.5
        if not pedir_bruto and exacto(comprimido) is None:
            return None
        respuesta = str(bruto) if pedir_bruto else exacto(comprimido)
        instruccion = t(idioma, f"Una imagen de {ancho}×{alto} con {bytes_pixel} byte(s) por píxel se comprime con una relación {factor}:1. ¿Cuántos bytes ocupa {'sin comprimir' if pedir_bruto else 'comprimida'}?", f"A {ancho}×{alto} image with {bytes_pixel} byte(s) per pixel is compressed at a {factor}:1 ratio. How many bytes does it take {'uncompressed' if pedir_bruto else 'compressed'}?")
        lineas = [f"{t(idioma, 'Sin comprimir', 'Uncompressed')}: {ancho} × {alto} × {bytes_pixel} = {bruto} bytes.", f"{t(idioma, 'Comprimida', 'Compressed')}: {bruto} / {factor} = {_num(comprimido)} bytes."]
        comprobacion = t(idioma, f"{bruto} bytes ≈ {redondear(Fraction(bruto, 2**20), 2)} MiB; el ahorro es del {redondear(Fraction(100 * (factor - 1), factor), 1)} %.", f"{bruto} bytes ≈ {redondear(Fraction(bruto, 2**20), 2)} MiB; the saving is {redondear(Fraction(100 * (factor - 1), factor), 1)} %.")
    else:
        ancho, alto = rng.choice(RESOLUCIONES + ((800, 600), (1366, 768), (2048, 1536), (1920, 1200), (3440, 1440)))
        g = math.gcd(ancho, alto)
        respuesta = f"{ancho // g}:{alto // g}"
        _exigir(Fraction(ancho, alto) == Fraction(ancho // g, alto // g), "aspecto")
        instruccion = t(idioma, f"¿Cuál es la relación de aspecto de {ancho}×{alto}, reducida a enteros coprimos (formato a:b)?", f"What is the aspect ratio of {ancho}×{alto}, reduced to coprime integers (a:b format)?")
        lineas = [f"mcd({ancho}, {alto}) = {g}.", f"{ancho}/{g} : {alto}/{g} = {respuesta}."]
        comprobacion = t(idioma, f"{ancho // g} × {g} = {ancho} y {alto // g} × {g} = {alto}; el cociente ancho/alto es {redondear(Fraction(ancho, alto), 3)}.", f"{ancho // g} × {g} = {ancho} and {alto // g} × {g} = {alto}; the width/height quotient is {redondear(Fraction(ancho, alto), 3)}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "multimedia")


# --- 60. Almacenamiento y E/S -------------------------------------------------------------------------

RAID_UTIL = {0: lambda n: n, 1: lambda n: 1, 5: lambda n: n - 1, 6: lambda n: n - 2, 10: lambda n: n // 2}
RAID_MIN = {0: 2, 1: 2, 5: 3, 6: 4, 10: 4}


def almacenamiento_io(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("raid", "bloques", "iops", "tbw", "tiempo_io", "rotacional"))
    if modo == "raid":
        nivel = rng.choice((0, 1, 5, 6, 10))
        discos = rng.randint(RAID_MIN[nivel], 8) if nivel != 1 else 2
        if nivel == 10 and discos % 2:
            discos += 1
        tamano = rng.choice((1, 2, 4, 8, 12, 16, 20))
        utiles = RAID_UTIL[nivel](discos)
        esperado = utiles * tamano
        explicacion = {
            0: t(idioma, "RAID 0 reparte sin redundancia: se usan todos los discos.", "RAID 0 stripes with no redundancy: every disk is usable."),
            1: t(idioma, "RAID 1 duplica: la capacidad útil es la de un solo disco.", "RAID 1 mirrors: usable capacity is that of a single disk."),
            5: t(idioma, "RAID 5 dedica el equivalente a un disco a paridad: n − 1 útiles.", "RAID 5 spends the equivalent of one disk on parity: n − 1 usable."),
            6: t(idioma, "RAID 6 usa doble paridad: n − 2 útiles.", "RAID 6 uses double parity: n − 2 usable."),
            10: t(idioma, "RAID 10 refleja pares y los reparte: la mitad de los discos es útil.", "RAID 10 mirrors pairs and stripes them: half the disks are usable."),
        }[nivel]
        instruccion = t(idioma, f"¿Cuántos TB útiles ofrece un RAID {nivel} de {discos} discos de {tamano} TB?", f"How many usable TB does a RAID {nivel} of {discos} disks of {tamano} TB each provide?")
        lineas = [explicacion, f"{utiles} × {tamano} = {esperado} TB."]
        comprobacion = t(idioma, f"la capacidad bruta es {discos * tamano} TB; la eficiencia es {utiles}/{discos} = {redondear(Fraction(100 * utiles, discos), 1)} %.", f"raw capacity is {discos * tamano} TB; efficiency is {utiles}/{discos} = {redondear(Fraction(100 * utiles, discos), 1)} %.")
        respuesta = str(esperado)
    elif modo == "bloques":
        bloque = rng.choice((512, 4096, 8192))
        tamano = rng.randint(1, 200000)
        bloques = -(-tamano // bloque)
        desperdicio = bloques * bloque - tamano
        _exigir(bloques == math.ceil(tamano / bloque) and 0 <= desperdicio < bloque, "bloques")
        pedir_bloques = rng.random() < 0.5
        respuesta = str(bloques if pedir_bloques else desperdicio)
        instruccion = t(idioma, f"Un sistema de archivos usa bloques de {bloque} bytes. Un archivo de {tamano} bytes, ¿{'cuántos bloques ocupa' if pedir_bloques else 'cuántos bytes desperdicia en su último bloque (fragmentación interna)'}?", f"A file system uses {bloque}-byte blocks. For a {tamano}-byte file, {'how many blocks does it occupy' if pedir_bloques else 'how many bytes are wasted in its last block (internal fragmentation)'}?")
        lineas = [f"{tamano} / {bloque} = {tamano // bloque} {t(idioma, 'resto', 'remainder')} {tamano % bloque} → ⌈{_num(Fraction(tamano, bloque))}⌉ = {bloques} {t(idioma, 'bloques', 'blocks')}.", f"{t(idioma, 'Desperdicio', 'Waste')}: {bloques} × {bloque} − {tamano} = {desperdicio} bytes."]
        comprobacion = t(idioma, f"{bloques - 1} bloques ({(bloques - 1) * bloque} bytes) no bastan y {bloques} ({bloques * bloque}) sobran {desperdicio}.", f"{bloques - 1} blocks ({(bloques - 1) * bloque} bytes) are not enough and {bloques} ({bloques * bloque}) leave {desperdicio} spare.")
    elif modo == "iops":
        rpm, busqueda_txt = rng.choice((5400, 7200, 10000, 15000)), rng.choice(("4", "4.5", "5", "6", "8", "9"))
        rotacional = Fraction(30000, rpm)
        latencia = rotacional + Fraction(busqueda_txt)
        valor = Fraction(1000) / latencia
        respuesta = redondeo_seguro(valor, 0)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un disco de {rpm} rpm tiene un tiempo medio de búsqueda de {busqueda_txt} ms; el tiempo de transferencia de un bloque pequeño es despreciable. ¿Cuántas IOPS aleatorias aproximadas puede servir? Redondea al entero.", f"A {rpm} rpm disk has an average seek time of {busqueda_txt} ms; the transfer time of a small block is negligible. Roughly how many random IOPS can it serve? Round to the nearest integer.")
        lineas = [t(idioma, f"Latencia rotacional media = media vuelta: 60000 / {rpm} / 2 = {_num(rotacional)} ms.", f"Average rotational latency = half a revolution: 60000 / {rpm} / 2 = {_num(rotacional)} ms."), f"{t(idioma, 'Tiempo por operación', 'Time per operation')}: {busqueda_txt} + {_num(rotacional)} = {_num(latencia)} ms.", f"IOPS = 1000 / {_num(latencia)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"un SSD NVMe hace cientos de miles de IOPS: unas {redondear(Fraction(500000) / Fraction(respuesta), 0)} veces más.", f"an NVMe SSD does hundreds of thousands of IOPS: about {redondear(Fraction(500000) / Fraction(respuesta), 0)} times more.")
    elif modo == "tbw":
        tbw, diario = rng.choice((150, 300, 600, 1200, 2400)), rng.choice((20, 40, 50, 100, 200, 500))
        dias = Fraction(tbw * 1000, diario)
        anios = dias / 365
        respuesta = redondeo_seguro(anios, 1)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un SSD tiene una resistencia de {tbw} TBW (terabytes escritos, 1 TB = 1000 GB). Si se escriben {diario} GB al día, ¿cuántos años dura hasta agotar la garantía de escritura? Redondea a un decimal.", f"An SSD is rated for {tbw} TBW (terabytes written, 1 TB = 1000 GB). If {diario} GB are written per day, how many years until the write endurance is used up? Round to one decimal.")
        lineas = [f"{tbw} TB = {tbw * 1000} GB.", f"{tbw * 1000} / {diario} = {_num(dias)} {t(idioma, 'días', 'days')}.", f"/ 365 = {_num(anios)} ≈ {respuesta} {t(idioma, 'años', 'years')}."]
        comprobacion = t(idioma, f"equivale a {redondear(Fraction(diario) * 365 / 1000, 1)} TB al año frente a {tbw} TB de resistencia.", f"that is {redondear(Fraction(diario) * 365 / 1000, 1)} TB per year against {tbw} TB of endurance.")
    elif modo == "tiempo_io":
        operaciones, iops = rng.choice((10000, 50000, 120000, 500000, 1000000)), rng.choice((100, 150, 200, 5000, 20000, 100000))
        valor = Fraction(operaciones, iops)
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Una tarea hace {operaciones} lecturas aleatorias de 4 KiB en un dispositivo que sirve {iops} IOPS de forma sostenida. ¿Cuántos segundos tarda como mínimo?", f"A job performs {operaciones} random 4 KiB reads on a device that sustains {iops} IOPS. How many seconds does it take at minimum?")
        lineas = [f"{operaciones} / {iops} = {respuesta} s."]
        comprobacion = t(idioma, f"son {operaciones * 4} KiB = {_num(Fraction(operaciones * 4, 1024))} MiB leídos; el límite aquí son las operaciones, no el ancho de banda.", f"that is {operaciones * 4} KiB = {_num(Fraction(operaciones * 4, 1024))} MiB read; the limit here is operations, not bandwidth.")
    else:
        rpm = rng.choice((5400, 7200, 10000, 15000))
        valor = Fraction(30000, rpm)
        respuesta = redondeo_seguro(valor, 2)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"¿Cuál es la latencia rotacional media (ms) de un disco de {rpm} rpm? Redondea a dos decimales.", f"What is the average rotational latency (ms) of a {rpm} rpm disk? Round to two decimals.")
        lineas = [f"{t(idioma, 'Una vuelta', 'One revolution')}: 60000 / {rpm} = {_num(Fraction(60000, rpm))} ms.", t(idioma, f"De media hay que esperar media vuelta: {_num(Fraction(60000, rpm))} / 2 = {_num(valor)} ≈ {respuesta} ms.", f"On average half a revolution is needed: {_num(Fraction(60000, rpm))} / 2 = {_num(valor)} ≈ {respuesta} ms.")]
        comprobacion = t(idioma, f"{rpm} rpm = {_num(Fraction(rpm, 60))} vueltas por segundo.", f"{rpm} rpm = {_num(Fraction(rpm, 60))} revolutions per second.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "almacenamiento_io")


# --- 61. Tiempo de CPU y jerarquía de memoria -------------------------------------------------------


def tiempo_cpu(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("tiempo", "cpi_mezcla", "amat", "amat2", "mips", "frecuencia"))
    if modo == "tiempo":
        instrucciones, cpi_txt, ghz_txt = rng.choice((1, 2, 3, 5, 6, 9, 12)), rng.choice(("1", "1.2", "1.5", "2", "2.5", "3")), rng.choice(("1", "1.5", "2", "2.5", "3", "4"))
        valor = Fraction(instrucciones) * 10**9 * Fraction(cpi_txt) / (Fraction(ghz_txt) * 10**9)
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un programa ejecuta {instrucciones} × 10^9 instrucciones con un CPI medio de {cpi_txt} en una CPU a {ghz_txt} GHz. ¿Cuántos segundos tarda?", f"A program executes {instrucciones} × 10^9 instructions with an average CPI of {cpi_txt} on a {ghz_txt} GHz CPU. How many seconds does it take?")
        lineas = [t(idioma, "Tiempo = instrucciones × CPI / frecuencia.", "Time = instructions × CPI / frequency."), f"{instrucciones} × 10^9 × {cpi_txt} = {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9 {t(idioma, 'ciclos', 'cycles')}.", f"/ ({ghz_txt} × 10^9 {t(idioma, 'ciclos/s', 'cycles/s')}) = {respuesta} s."]
        comprobacion = t(idioma, f"a {ghz_txt} GHz cada ciclo dura {_num(Fraction(1, Fraction(ghz_txt)))} ns; {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9 ciclos × {_num(Fraction(1, Fraction(ghz_txt)))} ns = {respuesta} s.", f"at {ghz_txt} GHz each cycle lasts {_num(Fraction(1, Fraction(ghz_txt)))} ns; {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9 cycles × {_num(Fraction(1, Fraction(ghz_txt)))} ns = {respuesta} s.")
    elif modo == "cpi_mezcla":
        porcentajes = rng.choice(((50, 30, 20), (40, 40, 20), (60, 25, 15), (45, 35, 20), (70, 20, 10), (55, 30, 15)))
        cpis = (rng.choice((1, 1, 2)), rng.choice((2, 3, 4, 5)), rng.choice((2, 3, 4)))
        valor = sum(Fraction(p, 100) * c for p, c in zip(porcentajes, cpis))
        respuesta = exacto(valor)
        _exigir(respuesta is not None, "cpi mezcla")
        clases = (t(idioma, "ALU", "ALU"), t(idioma, "carga/almacenamiento", "load/store"), t(idioma, "salto", "branch"))
        instruccion = t(idioma, f"Mezcla de instrucciones de un programa: {porcentajes[0]} % {clases[0]} (CPI {cpis[0]}), {porcentajes[1]} % {clases[1]} (CPI {cpis[1]}) y {porcentajes[2]} % {clases[2]} (CPI {cpis[2]}). ¿Cuál es el CPI medio?", f"Instruction mix of a program: {porcentajes[0]} % {clases[0]} (CPI {cpis[0]}), {porcentajes[1]} % {clases[1]} (CPI {cpis[1]}) and {porcentajes[2]} % {clases[2]} (CPI {cpis[2]}). What is the average CPI?")
        lineas = [f"{p / 100:g} × {c} = {_num(Fraction(p, 100) * c)}" for p, c in zip(porcentajes, cpis)]
        lineas.append(f"{' + '.join(_num(Fraction(p, 100) * c) for p, c in zip(porcentajes, cpis))} = {respuesta}.")
        comprobacion = t(idioma, f"está entre el CPI mínimo ({min(cpis)}) y el máximo ({max(cpis)}), más cerca de la clase mayoritaria.", f"it lies between the minimum CPI ({min(cpis)}) and the maximum ({max(cpis)}), closer to the majority class.")
    elif modo == "amat":
        acierto, fallo_txt, penal = rng.choice((1, 2, 3)), rng.choice(("0.01", "0.02", "0.03", "0.05", "0.08", "0.1")), rng.choice((50, 80, 100, 120, 150, 200))
        valor = acierto + Fraction(fallo_txt) * penal
        respuesta = exacto(valor)
        _exigir(respuesta is not None, "amat")
        instruccion = t(idioma, f"Una caché acierta en {acierto} ciclo(s), falla el {Fraction(fallo_txt) * 100:g} % de las veces y cada fallo cuesta {penal} ciclos adicionales. ¿Cuál es el tiempo medio de acceso a memoria (AMAT) en ciclos?", f"A cache hits in {acierto} cycle(s), misses {Fraction(fallo_txt) * 100:g} % of the time and each miss costs {penal} extra cycles. What is the average memory access time (AMAT) in cycles?")
        lineas = [t(idioma, "AMAT = tiempo de acierto + tasa de fallos × penalización.", "AMAT = hit time + miss rate × miss penalty."), f"{acierto} + {fallo_txt} × {penal} = {acierto} + {_num(Fraction(fallo_txt) * penal)} = {respuesta}."]
        comprobacion = t(idioma, f"los fallos, aunque raros, aportan {_num(Fraction(fallo_txt) * penal)} ciclos de media: {redondear(Fraction(fallo_txt) * penal / valor * 100, 1)} % del total.", f"misses, though rare, contribute {_num(Fraction(fallo_txt) * penal)} cycles on average: {redondear(Fraction(fallo_txt) * penal / valor * 100, 1)} % of the total.")
    elif modo == "amat2":
        h1, m1_txt, h2, m2_txt, mem = 1, rng.choice(("0.05", "0.1", "0.2")), rng.choice((8, 10, 12, 15)), rng.choice(("0.2", "0.25", "0.4", "0.5")), rng.choice((100, 150, 200))
        m1, m2 = Fraction(m1_txt), Fraction(m2_txt)
        valor = h1 + m1 * (h2 + m2 * mem)
        respuesta = exacto(valor)
        _exigir(respuesta is not None, "amat2")
        instruccion = t(idioma, f"Jerarquía de dos niveles: L1 acierta en {h1} ciclo con tasa de fallos {m1_txt}; L2 tarda {h2} ciclos y su tasa de fallos local es {m2_txt}; la memoria principal cuesta {mem} ciclos. ¿Cuál es el AMAT en ciclos?", f"Two-level hierarchy: L1 hits in {h1} cycle with miss rate {m1_txt}; L2 takes {h2} cycles and its local miss rate is {m2_txt}; main memory costs {mem} cycles. What is the AMAT in cycles?")
        lineas = [t(idioma, "AMAT = h1 + m1 × (h2 + m2 × memoria).", "AMAT = h1 + m1 × (h2 + m2 × memory)."), f"{t(idioma, 'Penalización de L1', 'L1 miss penalty')}: {h2} + {m2_txt} × {mem} = {_num(h2 + m2 * mem)}.", f"{h1} + {m1_txt} × {_num(h2 + m2 * mem)} = {h1} + {_num(m1 * (h2 + m2 * mem))} = {respuesta}."]
        comprobacion = t(idioma, f"la tasa de fallos global es {m1_txt} × {m2_txt} = {_num(m1 * m2)}: solo esa fracción de accesos llega a memoria.", f"the global miss rate is {m1_txt} × {m2_txt} = {_num(m1 * m2)}: only that fraction of accesses reaches memory.")
    elif modo == "mips":
        mhz, cpi_txt = rng.choice((100, 200, 400, 500, 800, 1000, 1200, 2000, 3000)), rng.choice(("1", "1.25", "1.5", "2", "2.5", "4"))
        valor = Fraction(mhz) / Fraction(cpi_txt)
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"¿Cuántos MIPS (millones de instrucciones por segundo) alcanza un procesador a {mhz} MHz con CPI {cpi_txt}?", f"How many MIPS (million instructions per second) does a {mhz} MHz processor with CPI {cpi_txt} reach?")
        lineas = [t(idioma, "MIPS = frecuencia (MHz) / CPI.", "MIPS = frequency (MHz) / CPI."), f"{mhz} / {cpi_txt} = {respuesta}."]
        comprobacion = t(idioma, f"{respuesta} × 10^6 instrucciones × {cpi_txt} ciclos = {mhz} × 10^6 ciclos por segundo.", f"{respuesta} × 10^6 instructions × {cpi_txt} cycles = {mhz} × 10^6 cycles per second.")
    else:
        instrucciones, cpi_txt, segundos = rng.choice((2, 4, 6, 8, 10, 12, 15)), rng.choice(("1", "1.5", "2", "2.5")), rng.choice((1, 2, 4, 5, 8, 10))
        valor = Fraction(instrucciones) * Fraction(cpi_txt) / segundos
        respuesta = exacto(valor)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un programa de {instrucciones} × 10^9 instrucciones con CPI {cpi_txt} debe terminar en {segundos} s. ¿Qué frecuencia mínima en GHz necesita la CPU?", f"A program of {instrucciones} × 10^9 instructions with CPI {cpi_txt} must finish in {segundos} s. What minimum frequency in GHz does the CPU need?")
        lineas = [f"{t(idioma, 'Ciclos', 'Cycles')}: {instrucciones} × 10^9 × {cpi_txt} = {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9.", f"/ {segundos} s = {respuesta} × 10^9 Hz = {respuesta} GHz."]
        comprobacion = t(idioma, f"a {respuesta} GHz, {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9 ciclos tardan exactamente {segundos} s.", f"at {respuesta} GHz, {_num(Fraction(instrucciones) * Fraction(cpi_txt))} × 10^9 cycles take exactly {segundos} s.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "tiempo_cpu")


# --- 62. Entropía e información ----------------------------------------------------------------------

ALFABETOS = {10: ("dígitos", "digits"), 26: ("letras minúsculas", "lowercase letters"), 36: ("letras minúsculas y dígitos", "lowercase letters and digits"), 52: ("letras mayúsculas y minúsculas", "upper- and lowercase letters"), 62: ("letras y dígitos", "letters and digits"), 94: ("caracteres ASCII imprimibles", "printable ASCII characters"), 7776: ("palabras de una lista Diceware", "words from a Diceware list")}
DISTRIBUCIONES_DIADICAS = (((1, 2), (1, 4), (1, 4)), ((1, 2), (1, 4), (1, 8), (1, 8)), ((1, 4), (1, 4), (1, 4), (1, 4)), ((1, 2), (1, 8), (1, 8), (1, 8), (1, 8)), ((1, 4), (1, 4), (1, 8), (1, 8), (1, 8), (1, 8)), ((1, 2), (1, 2)), ((1, 8),) * 8)


def _huffman_total(frecuencias: list[int]) -> int:
    monticulo = list(frecuencias)
    heapq.heapify(monticulo)
    total = 0
    while len(monticulo) > 1:
        a, b = heapq.heappop(monticulo), heapq.heappop(monticulo)
        total += a + b
        heapq.heappush(monticulo, a + b)
    return total


def entropia(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("bits_clave", "longitud_minima", "espacio", "shannon", "bits_para"))
    if modo in ("bits_clave", "longitud_minima"):
        alfabeto = rng.choice(sorted(ALFABETOS))
        nombre = t(idioma, *ALFABETOS[alfabeto])
        por_simbolo = math.log2(alfabeto)
        if modo == "bits_clave":
            longitud = rng.randint(3, 10) if alfabeto == 7776 else rng.randint(4, 24)
            bits = por_simbolo * longitud
            if abs(bits * 10 - round(bits * 10) - 0.5) < 1e-6 or abs(bits * 10 - round(bits * 10) + 0.5) < 1e-6:
                return None
            respuesta = f"{bits:.1f}".rstrip("0").rstrip(".")
            _exigir(Fraction(alfabeto) ** longitud >= Fraction(2) ** (math.floor(bits) - 1), "entropía: cota")
            instruccion = t(idioma, f"Una contraseña de {longitud} símbolos elegidos de forma uniforme e independiente entre {alfabeto} {nombre}. ¿Cuántos bits de entropía tiene? Redondea a un decimal.", f"A password of {longitud} symbols chosen uniformly and independently from {alfabeto} {nombre}. How many bits of entropy does it have? Round to one decimal.")
            lineas = [t(idioma, f"Cada símbolo aporta log₂({alfabeto}) ≈ {por_simbolo:.4f} bits.", f"Each symbol contributes log₂({alfabeto}) ≈ {por_simbolo:.4f} bits."), f"{longitud} × {por_simbolo:.4f} ≈ {bits:.2f} → {respuesta} bits."]
            comprobacion = t(idioma, f"equivale a {alfabeto}^{longitud} ≈ 2^{respuesta} combinaciones posibles.", f"that is {alfabeto}^{longitud} ≈ 2^{respuesta} possible combinations.")
        else:
            objetivo = rng.choice((32, 40, 48, 56, 64, 72, 80, 96, 100, 112, 128, 160, 192, 256))
            longitud = math.ceil(objetivo / por_simbolo)
            while Fraction(alfabeto) ** longitud < Fraction(2) ** objetivo:
                longitud += 1
            _exigir(Fraction(alfabeto) ** (longitud - 1) < Fraction(2) ** objetivo <= Fraction(alfabeto) ** longitud, "longitud mínima")
            respuesta = str(longitud)
            instruccion = t(idioma, f"¿Cuál es la longitud mínima de una contraseña formada con {alfabeto} {nombre} (uniformes e independientes) para alcanzar al menos {objetivo} bits de entropía?", f"What is the minimum length of a password made of {alfabeto} {nombre} (uniform and independent) to reach at least {objetivo} bits of entropy?")
            lineas = [f"log₂({alfabeto}) ≈ {por_simbolo:.4f} {t(idioma, 'bits por símbolo', 'bits per symbol')}.", f"{objetivo} / {por_simbolo:.4f} ≈ {objetivo / por_simbolo:.2f} → ⌈·⌉ = {longitud}."]
            comprobacion = t(idioma, f"{longitud - 1} símbolos darían ≈ {(longitud - 1) * por_simbolo:.1f} bits (< {objetivo}); {longitud} dan ≈ {longitud * por_simbolo:.1f}.", f"{longitud - 1} symbols would give ≈ {(longitud - 1) * por_simbolo:.1f} bits (< {objetivo}); {longitud} give ≈ {longitud * por_simbolo:.1f}.")
    elif modo == "espacio":
        alfabeto, longitud = rng.choice((10, 16, 26, 36)), rng.randint(3, 6)
        esperado = alfabeto**longitud
        respuesta = str(esperado)
        nombre = t(idioma, *ALFABETOS[alfabeto]) if alfabeto in ALFABETOS else t(idioma, "dígitos hexadecimales", "hexadecimal digits")
        instruccion = t(idioma, f"¿Cuántos códigos distintos de {longitud} símbolos se pueden formar con {alfabeto} {nombre}, permitiendo repeticiones?", f"How many distinct {longitud}-symbol codes can be formed from {alfabeto} {nombre}, repetitions allowed?")
        lineas = [t(idioma, f"Cada posición tiene {alfabeto} opciones independientes.", f"Each position has {alfabeto} independent options."), f"{alfabeto}^{longitud} = {esperado}."]
        comprobacion = t(idioma, f"son log₂({esperado}) ≈ {math.log2(esperado):.1f} bits de información.", f"that is log₂({esperado}) ≈ {math.log2(esperado):.1f} bits of information.")
    elif modo == "shannon":
        distribucion = rng.choice(DISTRIBUCIONES_DIADICAS)
        simbolos = "abcdefgh"[: len(distribucion)]
        total = rng.choice((16, 24, 32, 40, 48, 64, 80, 96, 120, 160, 200, 320))
        frecuencias = [int(Fraction(n, d) * total) for n, d in distribucion]
        _exigir(sum(frecuencias) == total, "shannon: frecuencias")
        valor = sum(Fraction(n, d) * (math.log2(d) - math.log2(n)) for n, d in distribucion)
        valor = Fraction(valor).limit_denominator(1000)
        huffman = _huffman_total(frecuencias)
        _exigir(valor * total == huffman, "shannon: Huffman diádico")
        respuesta = _num(valor)
        instruccion = t(idioma, f"En un mensaje de {total} símbolos aparecen {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. ¿Cuál es la entropía de Shannon en bits por símbolo?", f"In a {total}-symbol message the counts are {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. What is the Shannon entropy in bits per symbol?")
        lineas = [f"p({s}) = {f}/{total} = 1/{d}; −p·log₂p = (1/{d}) × {int(math.log2(d))} = {_num(Fraction(int(math.log2(d)), d))}" for s, f, (n, d) in zip(simbolos, frecuencias, distribucion)]
        lineas.append(f"H = {' + '.join(_num(Fraction(int(math.log2(d)), d)) for _, d in distribucion)} = {respuesta} bits.")
        comprobacion = t(idioma, f"como las probabilidades son potencias de 2, un código de Huffman alcanza exactamente H: {huffman} bits en total / {total} símbolos = {respuesta}; un código fijo usaría {math.ceil(math.log2(len(distribucion)))} bits por símbolo.", f"since the probabilities are powers of 2, a Huffman code achieves exactly H: {huffman} bits in total / {total} symbols = {respuesta}; a fixed-length code would use {math.ceil(math.log2(len(distribucion)))} bits per symbol.")
    else:
        n = rng.choice((5, 7, 9, 12, 17, 20, 33, 50, 64, 65, 100, 129, 200, 300, 500, 1000, 1025, 2000, 4096, 5000, 10000, 65537, 100000, 1000000))
        bits = (n - 1).bit_length()
        _exigir(2 ** (bits - 1) < n <= 2**bits, "bits para n")
        respuesta = str(bits)
        instruccion = t(idioma, f"¿Cuántos bits hacen falta como mínimo para codificar {n} valores distintos?", f"How many bits are needed at minimum to encode {n} distinct values?")
        lineas = [f"2^{bits - 1} = {2 ** (bits - 1)} < {n} ≤ 2^{bits} = {2**bits}.", f"⌈log₂({n})⌉ = {bits}."]
        comprobacion = t(idioma, f"con {bits} bits sobran {2**bits - n} códigos sin usar; con {bits - 1} solo habría {2 ** (bits - 1)} códigos para {n} valores.", f"with {bits} bits {2**bits - n} codes are left unused; with {bits - 1} bits there would be only {2 ** (bits - 1)} codes for {n} values.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "entropia")


# --- 63. Operaciones con cadenas -------------------------------------------------------------------


def cadenas(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("slice", "split", "find", "count", "palindromo", "cesar", "racha", "rotar"))
    s = "".join(rng.choice("abcde") for _ in range(rng.randint(8, 12)))
    if modo == "slice":
        inicio, fin, paso = rng.choice((0, 1, 2, 3, -5, -4)), rng.choice((None, 6, 7, 8, -1, -2)), rng.choice((1, 1, 2, -1))
        if paso < 0:
            inicio, fin = rng.choice((None, -1, 7)), rng.choice((None, 1, 2))
        expresion = f"s[{'' if inicio is None else inicio}:{'' if fin is None else fin}{f':{paso}' if paso != 1 else ''}]"
        esperado = eval(expresion, {"s": s})
        if len(esperado) < 2:
            return None
        indices = list(range(len(s)))[inicio:fin:paso]
        _exigir("".join(s[i] for i in indices) == esperado, "slice")
        instruccion = t(idioma, f"En Python, con `s = \"{s}\"`, ¿qué devuelve `{expresion}`?", f"In Python, with `s = \"{s}\"`, what does `{expresion}` return?")
        lineas = [t(idioma, f"Índices de s: {' '.join(f'{c}={i}' for i, c in enumerate(s))} (negativos: {' '.join(f'{c}={i - len(s)}' for i, c in enumerate(s))}).", f"Indexes of s: {' '.join(f'{c}={i}' for i, c in enumerate(s))} (negative: {' '.join(f'{c}={i - len(s)}' for i, c in enumerate(s))})."), t(idioma, f"El corte toma las posiciones {_lista(indices)} (fin excluido, paso {paso}).", f"The slice takes positions {_lista(indices)} (end excluded, step {paso})."), f"→ \"{esperado}\""]
        comprobacion = t(idioma, f"{len(indices)} caracteres: {' '.join(s[i] for i in indices)}.", f"{len(indices)} characters: {' '.join(s[i] for i in indices)}.")
    elif modo == "split":
        campos = [rng.choice(("a", "bb", "", "c", "", "dd")) for _ in range(rng.randint(4, 7))]
        texto = ",".join(campos)
        esperado = len(texto.split(","))
        _exigir(esperado == texto.count(",") + 1 == len(campos), "split")
        instruccion = t(idioma, f"En Python, ¿qué devuelve `len(\"{texto}\".split(\",\"))`?", f"In Python, what does `len(\"{texto}\".split(\",\"))` return?")
        lineas = [t(idioma, f"split(\",\") devuelve un campo por cada tramo entre comas, incluidos los vacíos: {campos}.", f"split(\",\") returns one field per stretch between commas, empty ones included: {campos}."), t(idioma, f"Hay {texto.count(',')} comas → {texto.count(',')} + 1 = {esperado} campos.", f"There are {texto.count(',')} commas → {texto.count(',')} + 1 = {esperado} fields.")]
        comprobacion = t(idioma, f"{sum(1 for c in campos if c == '')} de los campos son cadenas vacías; `split()` sin argumento los habría eliminado.", f"{sum(1 for c in campos if c == '')} of the fields are empty strings; `split()` without arguments would have dropped them.")
        esperado = str(esperado)
    elif modo == "find":
        sub = "".join(rng.choice("abcde") for _ in range(2))
        esperado = s.find(sub)
        posiciones = [i for i in range(len(s) - 1) if s[i : i + 2] == sub]
        _exigir((posiciones[0] if posiciones else -1) == esperado, "find")
        instruccion = t(idioma, f"En Python, ¿qué devuelve `\"{s}\".find(\"{sub}\")`?", f"In Python, what does `\"{s}\".find(\"{sub}\")` return?")
        lineas = [t(idioma, "find devuelve el índice de la primera aparición, o −1 si no aparece.", "find returns the index of the first occurrence, or −1 if absent."), t(idioma, f"Apariciones de \"{sub}\" (índice inicial): {_lista(posiciones) if posiciones else 'ninguna'}.", f"Occurrences of \"{sub}\" (start index): {_lista(posiciones) if posiciones else 'none'}.")]
        comprobacion = t(idioma, f"s[{esperado}:{esperado + 2}] = \"{s[esperado:esperado + 2]}\"." if esperado >= 0 else f"ninguna ventana de dos caracteres de \"{s}\" es \"{sub}\".", f"s[{esperado}:{esperado + 2}] = \"{s[esperado:esperado + 2]}\"." if esperado >= 0 else f"no two-character window of \"{s}\" equals \"{sub}\".")
        esperado = str(esperado)
    elif modo == "count":
        letra = rng.choice("abc")
        s = "".join(rng.choice((letra, letra, letra, "x", "y")) for _ in range(rng.randint(8, 12)))
        sub = letra * 2
        esperado = s.count(sub)
        solapadas = len(re.findall(f"(?={sub})", s))
        if esperado == 0 or esperado == solapadas:
            return None
        _exigir(esperado == len(re.findall(sub, s)), "count")
        instruccion = t(idioma, f"En Python, ¿qué devuelve `\"{s}\".count(\"{sub}\")`?", f"In Python, what does `\"{s}\".count(\"{sub}\")` return?")
        rachas = [len(m.group()) for m in re.finditer(f"{letra}+", s)]
        lineas = [t(idioma, "count cuenta apariciones sin solapamiento: tras encontrar una, sigue buscando después de ella.", "count counts non-overlapping occurrences: after a match it resumes right after it."), t(idioma, f"Rachas de «{letra}»: {_lista(rachas)}; cada racha de longitud L aporta ⌊L/2⌋: {' + '.join(str(r // 2) for r in rachas)} = {esperado}.", f"Runs of \"{letra}\": {_lista(rachas)}; each run of length L contributes ⌊L/2⌋: {' + '.join(str(r // 2) for r in rachas)} = {esperado}.")]
        comprobacion = t(idioma, f"con solapamiento serían {solapadas} (cada racha aporta L − 1).", f"with overlaps it would be {solapadas} (each run contributes L − 1).")
        esperado = str(esperado)
    elif modo == "palindromo":
        s = "".join(rng.choice("abc") for _ in range(rng.randint(7, 11)))
        pares = [(i, len(s) - 1 - i) for i in range(len(s) // 2)]
        distintos = [(i, j) for i, j in pares if s[i] != s[j]]
        esperado = len(distintos)
        if esperado == 0:
            return None
        lista = list(s)
        for i, j in distintos:
            lista[j] = lista[i]
        _exigir(lista == lista[::-1] and sum(1 for a, b in zip(s, lista) if a != b) == esperado, "palíndromo")
        instruccion = t(idioma, f"¿Cuál es el mínimo número de caracteres que hay que sustituir en \"{s}\" para convertirla en un palíndromo?", f"What is the minimum number of characters that must be replaced in \"{s}\" to turn it into a palindrome?")
        lineas = [t(idioma, f"Comparo cada posición i con su simétrica {len(s) - 1}−i: {', '.join(f's[{i}]={s[i]}/s[{j}]={s[j]}' + (' ✗' if s[i] != s[j] else ' ✓') for i, j in pares)}.", f"Compare each position i with its mirror {len(s) - 1}−i: {', '.join(f's[{i}]={s[i]}/s[{j}]={s[j]}' + (' ✗' if s[i] != s[j] else ' ✓') for i, j in pares)}."), t(idioma, f"Cada par distinto necesita exactamente una sustitución: {esperado}.", f"Each mismatched pair needs exactly one replacement: {esperado}.")]
        comprobacion = t(idioma, f"por ejemplo \"{''.join(lista)}\" se obtiene con {esperado} cambio(s) y es palíndromo{'; el carácter central no influye' if len(s) % 2 else ''}.", f"for instance \"{''.join(lista)}\" is reached with {esperado} change(s) and is a palindrome{'; the middle character does not matter' if len(s) % 2 else ''}.")
        esperado = str(esperado)
    elif modo == "cesar":
        palabra = rng.choice(PALABRAS)
        k = rng.randint(1, 25)
        esperado = "".join(chr((ord(c) - 97 + k) % 26 + 97) for c in palabra)
        _exigir("".join(chr((ord(c) - 97 - k) % 26 + 97) for c in esperado) == palabra, "césar")
        instruccion = t(idioma, f"Aplica un desplazamiento César de {k} posiciones (a→{chr(97 + k)}) a la palabra \"{palabra}\". ¿Qué cadena resulta?", f"Apply a Caesar shift of {k} positions (a→{chr(97 + k)}) to the word \"{palabra}\". What string results?")
        lineas = [f"{c} ({ord(c) - 97}) → ({ord(c) - 97} + {k}) mod 26 = {(ord(c) - 97 + k) % 26} → {e}" for c, e in zip(palabra, esperado)]
        comprobacion = t(idioma, f"desplazar \"{esperado}\" {26 - k} posiciones (o −{k}) devuelve \"{palabra}\".", f"shifting \"{esperado}\" by {26 - k} positions (or −{k}) returns \"{palabra}\".")
    elif modo == "racha":
        s = "".join(rng.choice("aab") for _ in range(rng.randint(9, 14)))
        rachas = [m.group() for m in re.finditer(r"(.)\1*", s)]
        esperado = max(len(r) for r in rachas)
        if sum(1 for r in rachas if len(r) == esperado) != 1 or esperado < 3:
            return None
        mejor, actual = 1, 1
        for a, b in zip(s, s[1:]):
            actual = actual + 1 if a == b else 1
            mejor = max(mejor, actual)
        _exigir(mejor == esperado, "racha")
        instruccion = t(idioma, f"¿Cuál es la longitud de la racha más larga de caracteres idénticos consecutivos en \"{s}\"?", f"What is the length of the longest run of identical consecutive characters in \"{s}\"?")
        lineas = [t(idioma, f"Rachas: {' | '.join(rachas)} → longitudes {_lista(len(r) for r in rachas)}.", f"Runs: {' | '.join(rachas)} → lengths {_lista(len(r) for r in rachas)}."), f"max = {esperado}."]
        comprobacion = t(idioma, f"la racha ganadora es \"{next(r for r in rachas if len(r) == esperado)}\" y es la única de longitud {esperado}.", f"the winning run is \"{next(r for r in rachas if len(r) == esperado)}\" and it is the only one of length {esperado}.")
        esperado = str(esperado)
    else:
        k = rng.randint(1, len(s) - 1)
        esperado = s[k:] + s[:k]
        if esperado == s:
            return None
        _exigir("".join(s[(i + k) % len(s)] for i in range(len(s))) == esperado, "rotar")
        instruccion = t(idioma, f"Rota la cadena \"{s}\" {k} posiciones a la izquierda (los {k} primeros caracteres pasan al final). ¿Qué cadena resulta?", f"Rotate the string \"{s}\" {k} positions to the left (the first {k} characters move to the end). What string results?")
        lineas = [f"s[{k}:] = \"{s[k:]}\"", f"s[:{k}] = \"{s[:k]}\"", f"\"{s[k:]}\" + \"{s[:k]}\" = \"{esperado}\""]
        comprobacion = t(idioma, f"rotar el resultado {len(s) - k} posiciones más a la izquierda (o {k} a la derecha) devuelve \"{s}\".", f"rotating the result {len(s) - k} more positions left (or {k} right) returns \"{s}\".")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "cadenas")


# --- 64. Conjuntos y principio de inclusión-exclusión -----------------------------------------------


def conjuntos(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("union", "interseccion", "diferencia", "simetrica", "encuesta", "tres"))
    if modo in ("union", "interseccion", "diferencia", "simetrica"):
        a = sorted(rng.sample(range(1, 16), rng.randint(4, 7)))
        b = sorted(rng.sample(range(1, 16), rng.randint(4, 7)))
        sa, sb = set(a), set(b)
        resultado = {"union": sa | sb, "interseccion": sa & sb, "diferencia": sa - sb, "simetrica": sa ^ sb}[modo]
        simbolo = {"union": "∪", "interseccion": "∩", "diferencia": "−", "simetrica": "△"}[modo]
        esperado = len(resultado)
        _exigir(esperado == {"union": len(sa) + len(sb) - len(sa & sb), "interseccion": sum(1 for x in a if x in sb), "diferencia": len(sa) - len(sa & sb), "simetrica": len(sa) + len(sb) - 2 * len(sa & sb)}[modo], "conjuntos")
        nombre = {"union": t(idioma, "la unión A ∪ B", "the union A ∪ B"), "interseccion": t(idioma, "la intersección A ∩ B", "the intersection A ∩ B"), "diferencia": t(idioma, "la diferencia A − B (elementos de A que no están en B)", "the difference A − B (elements of A not in B)"), "simetrica": t(idioma, "la diferencia simétrica A △ B (elementos en exactamente uno de los dos)", "the symmetric difference A △ B (elements in exactly one of the two)")}[modo]
        instruccion = t(idioma, f"A = {{{', '.join(map(str, a))}}} y B = {{{', '.join(map(str, b))}}}. ¿Cuántos elementos tiene {nombre}?", f"A = {{{', '.join(map(str, a))}}} and B = {{{', '.join(map(str, b))}}}. How many elements does {nombre} have?")
        lineas = [f"A ∩ B = {{{', '.join(map(str, sorted(sa & sb)))}}} → {len(sa & sb)} {t(idioma, 'comunes', 'in common')}.", f"A {simbolo} B = {{{', '.join(map(str, sorted(resultado)))}}}."]
        formula = {"union": f"|A| + |B| − |A ∩ B| = {len(sa)} + {len(sb)} − {len(sa & sb)} = {esperado}", "interseccion": f"|A ∩ B| = {esperado}", "diferencia": f"|A| − |A ∩ B| = {len(sa)} − {len(sa & sb)} = {esperado}", "simetrica": f"|A| + |B| − 2|A ∩ B| = {len(sa)} + {len(sb)} − 2 × {len(sa & sb)} = {esperado}"}[modo]
        comprobacion = f"{formula}."
    elif modo == "encuesta":
        total = rng.choice((40, 50, 60, 80, 100, 120))
        ambos = rng.randint(3, 15)
        solo_p, solo_j = rng.randint(5, 30), rng.randint(5, 30)
        ninguno = total - ambos - solo_p - solo_j
        if ninguno < 0:
            return None
        p, j = solo_p + ambos, solo_j + ambos
        objetivo = rng.choice(("solo_p", "ninguno", "alguno"))
        esperado = {"solo_p": solo_p, "ninguno": ninguno, "alguno": total - ninguno}[objetivo]
        personas = [("p" if i < p else "") + ("j" if solo_p <= i < solo_p + ambos + solo_j else "") for i in range(total)]
        _exigir(sum(1 for x in personas if x == "p") == solo_p and sum(1 for x in personas if x == "") == ninguno and sum(1 for x in personas if x) == total - ninguno, "encuesta")
        pregunta = {"solo_p": t(idioma, "¿Cuántos usan solo Python?", "How many use only Python?"), "ninguno": t(idioma, "¿Cuántos no usan ninguno de los dos?", "How many use neither?"), "alguno": t(idioma, "¿Cuántos usan al menos uno de los dos?", "How many use at least one of the two?")}[objetivo]
        instruccion = t(idioma, f"En un equipo de {total} personas, {p} usan Python, {j} usan Java y {ambos} usan ambos. {pregunta}", f"In a team of {total} people, {p} use Python, {j} use Java and {ambos} use both. {pregunta}")
        lineas = [f"{t(idioma, 'Solo Python', 'Only Python')}: {p} − {ambos} = {solo_p}.", f"{t(idioma, 'Solo Java', 'Only Java')}: {j} − {ambos} = {solo_j}.", f"{t(idioma, 'Al menos uno', 'At least one')}: {p} + {j} − {ambos} = {total - ninguno}.", f"{t(idioma, 'Ninguno', 'Neither')}: {total} − {total - ninguno} = {ninguno}."]
        comprobacion = f"{solo_p} + {ambos} + {solo_j} + {ninguno} = {total}."
    else:
        universo = range(1, 21)
        a, b, c = (set(rng.sample(universo, rng.randint(6, 10))) for _ in range(3))
        esperado = len(a | b | c)
        formula = len(a) + len(b) + len(c) - len(a & b) - len(a & c) - len(b & c) + len(a & b & c)
        _exigir(formula == esperado, "inclusión-exclusión")
        instruccion = t(idioma, f"Tres conjuntos cumplen |A| = {len(a)}, |B| = {len(b)}, |C| = {len(c)}, |A ∩ B| = {len(a & b)}, |A ∩ C| = {len(a & c)}, |B ∩ C| = {len(b & c)} y |A ∩ B ∩ C| = {len(a & b & c)}. ¿Cuánto vale |A ∪ B ∪ C|?", f"Three sets satisfy |A| = {len(a)}, |B| = {len(b)}, |C| = {len(c)}, |A ∩ B| = {len(a & b)}, |A ∩ C| = {len(a & c)}, |B ∩ C| = {len(b & c)} and |A ∩ B ∩ C| = {len(a & b & c)}. What is |A ∪ B ∪ C|?")
        lineas = [t(idioma, "Inclusión-exclusión: |A ∪ B ∪ C| = |A| + |B| + |C| − |A ∩ B| − |A ∩ C| − |B ∩ C| + |A ∩ B ∩ C|.", "Inclusion-exclusion: |A ∪ B ∪ C| = |A| + |B| + |C| − |A ∩ B| − |A ∩ C| − |B ∩ C| + |A ∩ B ∩ C|."), f"{len(a)} + {len(b)} + {len(c)} − {len(a & b)} − {len(a & c)} − {len(b & c)} + {len(a & b & c)} = {esperado}."]
        comprobacion = t(idioma, f"los conjuntos de ejemplo A = {sorted(a)}, B = {sorted(b)}, C = {sorted(c)} tienen esos tamaños y su unión tiene {esperado} elementos.", f"the example sets A = {sorted(a)}, B = {sorted(b)}, C = {sorted(c)} have those sizes and their union has {esperado} elements.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(esperado), "conjuntos")


# --- 65. Zonas horarias y tiempo Unix --------------------------------------------------------------

DESFASES = (-8 * 60, -5 * 60, -3 * 60, 0, 60, 120, 180, 330, 480, 540, 570, 600)


def _utc_txt(minutos: int) -> str:
    signo = "+" if minutos >= 0 else "−"
    horas, resto = divmod(abs(minutos), 60)
    return f"UTC{signo}{horas}" + (f":{resto:02d}" if resto else "")


def zonas_horarias(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("convertir", "vuelo", "epoch_fecha", "epoch_hora", "diferencia"))
    if modo == "convertir":
        origen, destino = rng.sample(DESFASES, 2)
        hora = dt.datetime(2026, 6, 15, rng.randint(0, 23), rng.choice((0, 15, 30, 45)), tzinfo=dt.timezone(dt.timedelta(minutes=origen)))
        convertida = hora.astimezone(dt.timezone(dt.timedelta(minutes=destino)))
        minutos_total = (hora.hour * 60 + hora.minute + destino - origen) % 1440
        _exigir(minutos_total == convertida.hour * 60 + convertida.minute, "zona horaria")
        esperado = convertida.strftime("%H:%M")
        dia = convertida.date() - hora.date()
        instruccion = t(idioma, f"Son las {hora.strftime('%H:%M')} en una zona {_utc_txt(origen)}. ¿Qué hora (HH:MM) es en una zona {_utc_txt(destino)}?", f"It is {hora.strftime('%H:%M')} in a {_utc_txt(origen)} zone. What time (HH:MM) is it in a {_utc_txt(destino)} zone?")
        lineas = [t(idioma, f"Diferencia: ({_utc_txt(destino)}) − ({_utc_txt(origen)}) = {'+' if destino - origen >= 0 else '−'}{abs(destino - origen) // 60} h {abs(destino - origen) % 60:02d} min.", f"Difference: ({_utc_txt(destino)}) − ({_utc_txt(origen)}) = {'+' if destino - origen >= 0 else '−'}{abs(destino - origen) // 60} h {abs(destino - origen) % 60:02d} min."), f"{hora.strftime('%H:%M')} {'+' if destino - origen >= 0 else '−'} {abs(destino - origen) // 60}:{abs(destino - origen) % 60:02d} = {esperado}" + (t(idioma, " (del día siguiente)", " (the next day)") if dia.days > 0 else t(idioma, " (del día anterior)", " (the previous day)") if dia.days < 0 else "") + "."]
        comprobacion = t(idioma, f"en UTC son las {hora.astimezone(dt.timezone.utc).strftime('%H:%M')}; sumando {_utc_txt(destino)[3:]} se llega a {esperado}.", f"in UTC it is {hora.astimezone(dt.timezone.utc).strftime('%H:%M')}; adding {_utc_txt(destino)[3:]} gives {esperado}.")
    elif modo == "vuelo":
        origen, destino = rng.sample(DESFASES, 2)
        salida = dt.datetime(2026, 6, 15, rng.randint(5, 23), rng.choice((0, 10, 20, 30, 40, 50)), tzinfo=dt.timezone(dt.timedelta(minutes=origen)))
        duracion = rng.randint(90, 15 * 60)
        llegada = (salida + dt.timedelta(minutes=duracion)).astimezone(dt.timezone(dt.timedelta(minutes=destino)))
        dias = (llegada.date() - salida.date()).days  # −1 al cruzar la línea de cambio de fecha hacia el oeste
        if dias not in (-1, 0, 1):
            return None
        reloj = (llegada.hour * 60 + llegada.minute) - (salida.hour * 60 + salida.minute) + 1440 * dias
        _exigir(reloj - (destino - origen) == duracion, "vuelo")
        esperado = str(duracion)
        que_dia = {-1: t(idioma, " del día anterior", " the previous day"), 0: "", 1: t(idioma, " del día siguiente", " the next day")}[dias]
        ajuste_dia = {-1: " − 24 h", 0: "", 1: " + 24 h"}[dias]
        instruccion = t(idioma, f"Un vuelo sale a las {salida.strftime('%H:%M')} hora local ({_utc_txt(origen)}) y llega a las {llegada.strftime('%H:%M')} hora local ({_utc_txt(destino)}){que_dia}. ¿Cuántos minutos dura el vuelo?", f"A flight departs at {salida.strftime('%H:%M')} local time ({_utc_txt(origen)}) and lands at {llegada.strftime('%H:%M')} local time ({_utc_txt(destino)}){que_dia}. How many minutes does the flight last?")
        lineas = [t(idioma, f"Diferencia de relojes: {llegada.strftime('%H:%M')} − {salida.strftime('%H:%M')}{ajuste_dia} = {reloj} min.", f"Clock difference: {llegada.strftime('%H:%M')} − {salida.strftime('%H:%M')}{ajuste_dia} = {reloj} min."), t(idioma, f"El destino va {'+' if destino - origen >= 0 else '−'}{abs(destino - origen)} min respecto al origen; se descuenta: {reloj} − ({destino - origen}) = {duracion} min.", f"The destination is {'+' if destino - origen >= 0 else '−'}{abs(destino - origen)} min relative to the origin; subtract it: {reloj} − ({destino - origen}) = {duracion} min.")]
        comprobacion = t(idioma, f"en UTC: sale a las {salida.astimezone(dt.timezone.utc).strftime('%H:%M')} y llega a las {llegada.astimezone(dt.timezone.utc).strftime('%H:%M')}; {duracion} min = {duracion // 60} h {duracion % 60:02d} min.", f"in UTC: departs {salida.astimezone(dt.timezone.utc).strftime('%H:%M')} and lands {llegada.astimezone(dt.timezone.utc).strftime('%H:%M')}; {duracion} min = {duracion // 60} h {duracion % 60:02d} min.")
    elif modo in ("epoch_fecha", "epoch_hora"):
        marca = rng.randrange(1_000_000_000, 2_000_000_000)
        momento = dt.datetime.fromtimestamp(marca, tz=dt.timezone.utc)
        dias, resto = divmod(marca, 86400)
        horas, resto_h = divmod(resto, 3600)
        minutos, segundos = divmod(resto_h, 60)
        fecha = dt.date(1970, 1, 1) + dt.timedelta(days=dias)
        _exigir(fecha == momento.date() and (horas, minutos, segundos) == (momento.hour, momento.minute, momento.second), "epoch")
        if modo == "epoch_fecha":
            esperado = fecha.isoformat()
            instruccion = t(idioma, f"¿A qué fecha UTC (AAAA-MM-DD) corresponde la marca de tiempo Unix {marca}?", f"Which UTC date (YYYY-MM-DD) does the Unix timestamp {marca} correspond to?")
            lineas = [f"{marca} / 86400 = {dias} {t(idioma, 'días completos', 'full days')} ({t(idioma, 'resto', 'remainder')} {resto} s).", t(idioma, f"1970-01-01 + {dias} días = {esperado}.", f"1970-01-01 + {dias} days = {esperado}.")]
            comprobacion = t(idioma, f"{dias} días son {dias // 365} años y {dias % 365} días aproximadamente (sin contar bisiestos exactos), lo que lleva a {fecha.year}; `datetime.fromtimestamp({marca}, UTC)` da {momento.strftime('%Y-%m-%d %H:%M:%S')}.", f"{dias} days are roughly {dias // 365} years and {dias % 365} days (ignoring exact leap days), which lands in {fecha.year}; `datetime.fromtimestamp({marca}, UTC)` gives {momento.strftime('%Y-%m-%d %H:%M:%S')}.")
        else:
            esperado = f"{horas:02d}:{minutos:02d}:{segundos:02d}"
            instruccion = t(idioma, f"¿Qué hora UTC (HH:MM:SS) marca la marca de tiempo Unix {marca}?", f"What UTC time (HH:MM:SS) does the Unix timestamp {marca} mark?")
            lineas = [f"{marca} mod 86400 = {resto} {t(idioma, 'segundos desde medianoche', 'seconds since midnight')}.", f"{resto} / 3600 = {horas} h, {t(idioma, 'resto', 'remainder')} {resto_h}; {resto_h} / 60 = {minutos} min, {t(idioma, 'resto', 'remainder')} {segundos} s.", f"→ {esperado}."]
            comprobacion = f"{horas} × 3600 + {minutos} × 60 + {segundos} = {resto}."
    else:
        inicio = rng.randrange(1_600_000_000, 1_800_000_000)
        duracion = rng.choice((900, 1800, 3600, 5400, 7200, 10800, 86400, 90000, 172800, 259200))
        fin = inicio + duracion
        valor = Fraction(duracion, 3600)
        esperado = _num(valor)
        _exigir((dt.datetime.fromtimestamp(fin, tz=dt.timezone.utc) - dt.datetime.fromtimestamp(inicio, tz=dt.timezone.utc)).total_seconds() == duracion, "diferencia epoch")
        instruccion = t(idioma, f"Un trabajo empezó en la marca de tiempo Unix {inicio} y terminó en la {fin}. ¿Cuántas horas duró?", f"A job started at Unix timestamp {inicio} and finished at {fin}. How many hours did it take?")
        lineas = [f"{fin} − {inicio} = {duracion} s.", f"{duracion} / 3600 = {esperado} h."]
        comprobacion = t(idioma, f"{duracion} s = {duracion // 60} min; las marcas Unix están en UTC, así que no intervienen zonas ni horario de verano.", f"{duracion} s = {duracion // 60} min; Unix timestamps are in UTC, so no zones or daylight saving are involved.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "zonas_horarias")


# --- 66. Costes de nube y de API --------------------------------------------------------------------


def costes_nube(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("instancia", "almacenamiento", "egreso", "tokens", "funciones", "equilibrio"))
    if modo == "instancia":
        precio_txt, horas = rng.choice(("0.0416", "0.0832", "0.096", "0.192", "0.384", "0.768", "1.536", "3.06")), rng.choice((730, 720, 744))
        valor = Fraction(precio_txt) * horas
        esperado = _num(valor)
        instruccion = t(idioma, f"Una instancia cuesta {precio_txt} $/hora bajo demanda. ¿Cuánto cuesta (en dólares) tenerla encendida un mes de {horas} horas?", f"An on-demand instance costs ${precio_txt}/hour. How much (in dollars) does it cost to keep it running for a {horas}-hour month?")
        lineas = [f"{precio_txt} × {horas} = {esperado}."]
        comprobacion = t(idioma, f"al año serían ≈ {redondear(valor * 12, 2)} $; apagarla 12 h al día ahorraría la mitad.", f"per year that is ≈ ${redondear(valor * 12, 2)}; switching it off 12 h a day would save half.")
    elif modo == "almacenamiento":
        gb, precio_gb_txt, peticiones_mil, precio_pet_txt = rng.choice((100, 250, 500, 1000, 2000, 5000)), rng.choice(("0.023", "0.021", "0.0125", "0.004")), rng.choice((100, 500, 1000, 2000, 10000)), rng.choice(("0.005", "0.0004", "0.01"))
        coste_gb = Fraction(precio_gb_txt) * gb
        coste_pet = Fraction(precio_pet_txt) * peticiones_mil
        valor = coste_gb + coste_pet
        esperado = _num(valor)
        instruccion = t(idioma, f"Almacenamiento de objetos: {gb} GB al mes a {precio_gb_txt} $/GB-mes y {peticiones_mil} mil peticiones a {precio_pet_txt} $ por cada mil. ¿Cuál es la factura mensual en dólares?", f"Object storage: {gb} GB per month at ${precio_gb_txt}/GB-month and {peticiones_mil} thousand requests at ${precio_pet_txt} per thousand. What is the monthly bill in dollars?")
        lineas = [f"{t(idioma, 'Almacenamiento', 'Storage')}: {gb} × {precio_gb_txt} = {_num(coste_gb)}.", f"{t(idioma, 'Peticiones', 'Requests')}: {peticiones_mil} × {precio_pet_txt} = {_num(coste_pet)}.", f"{_num(coste_gb)} + {_num(coste_pet)} = {esperado}."]
        comprobacion = t(idioma, f"el almacenamiento es el {redondear(coste_gb / valor * 100, 1)} % del total.", f"storage is {redondear(coste_gb / valor * 100, 1)} % of the total.")
    elif modo == "egreso":
        gb, gratis, precio_txt = rng.choice((150, 400, 800, 1200, 2500, 5000)), rng.choice((0, 100)), rng.choice(("0.09", "0.085", "0.05", "0.12"))
        facturables = gb - gratis
        valor = Fraction(precio_txt) * facturables
        esperado = _num(valor)
        instruccion = t(idioma, f"La salida de datos a Internet cuesta {precio_txt} $/GB{f' tras los primeros {gratis} GB gratuitos' if gratis else ''}. ¿Cuánto cuesta (dólares) transferir {gb} GB en un mes?", f"Internet egress costs ${precio_txt}/GB{f' after the first {gratis} free GB' if gratis else ''}. How much (dollars) does transferring {gb} GB in a month cost?")
        lineas = ([f"{t(idioma, 'GB facturables', 'Billable GB')}: {gb} − {gratis} = {facturables}."] if gratis else []) + [f"{facturables} × {precio_txt} = {esperado}."]
        comprobacion = t(idioma, f"el coste medio por GB transferido es {redondear(valor / gb, 4)} $.", f"the average cost per transferred GB is ${redondear(valor / gb, 4)}.")
    elif modo == "tokens":
        entrada_m, salida_m = rng.choice((Fraction(1, 2), 1, 2, 5, 10, 25, 50)), rng.choice((Fraction(1, 10), Fraction(1, 4), Fraction(1, 2), 1, 2, 5))
        precio_in, precio_out = rng.choice(("0.25", "0.8", "1", "3", "5", "15")), rng.choice(("1.25", "4", "5", "15", "25", "75"))
        coste_in, coste_out = Fraction(precio_in) * entrada_m, Fraction(precio_out) * salida_m
        valor = coste_in + coste_out
        esperado = _num(valor)
        instruccion = t(idioma, f"Una API de modelos de lenguaje cobra {precio_in} $ por millón de tokens de entrada y {precio_out} $ por millón de salida. Un lote procesa {_num(entrada_m)} millones de tokens de entrada y genera {_num(salida_m)} millones de salida. ¿Cuánto cuesta en dólares?", f"A language-model API charges ${precio_in} per million input tokens and ${precio_out} per million output tokens. A batch processes {_num(entrada_m)} million input tokens and generates {_num(salida_m)} million output tokens. How much does it cost in dollars?")
        lineas = [f"{t(idioma, 'Entrada', 'Input')}: {_num(entrada_m)} × {precio_in} = {_num(coste_in)}.", f"{t(idioma, 'Salida', 'Output')}: {_num(salida_m)} × {precio_out} = {_num(coste_out)}.", f"{_num(coste_in)} + {_num(coste_out)} = {esperado}."]
        comprobacion = t(idioma, f"la salida es {redondear(Fraction(precio_out) / Fraction(precio_in), 1)}× más cara por token que la entrada y supone el {redondear(coste_out / valor * 100, 1)} % del coste.", f"output is {redondear(Fraction(precio_out) / Fraction(precio_in), 1)}× more expensive per token than input and makes up {redondear(coste_out / valor * 100, 1)} % of the cost.")
    elif modo == "funciones":
        invocaciones_m, duracion_ms, memoria_txt = rng.choice((1, 2, 5, 10, 20, 50)), rng.choice((100, 200, 250, 500, 800, 1000)), rng.choice(("0.125", "0.25", "0.5", "1", "2"))
        precio_gbs_txt, precio_m_txt = "0.00002", "0.2"
        gb_s = Fraction(invocaciones_m) * 10**6 * Fraction(duracion_ms, 1000) * Fraction(memoria_txt)
        coste_computo = gb_s * Fraction(precio_gbs_txt)
        coste_pet = Fraction(precio_m_txt) * invocaciones_m
        valor = coste_computo + coste_pet
        esperado = _num(valor)
        instruccion = t(idioma, f"Una plataforma de funciones cobra {precio_gbs_txt} $ por GB-segundo y {precio_m_txt} $ por millón de invocaciones. Una función con {memoria_txt} GB de memoria tarda {duracion_ms} ms y se invoca {invocaciones_m} millones de veces al mes. ¿Cuál es el coste mensual en dólares?", f"A functions platform charges ${precio_gbs_txt} per GB-second and ${precio_m_txt} per million invocations. A function with {memoria_txt} GB of memory runs for {duracion_ms} ms and is invoked {invocaciones_m} million times a month. What is the monthly cost in dollars?")
        lineas = [f"GB-s: {invocaciones_m} × 10^6 × {_num(Fraction(duracion_ms, 1000))} s × {memoria_txt} GB = {_num(gb_s)}.", f"{t(idioma, 'Cómputo', 'Compute')}: {_num(gb_s)} × {precio_gbs_txt} = {_num(coste_computo)}.", f"{t(idioma, 'Invocaciones', 'Invocations')}: {invocaciones_m} × {precio_m_txt} = {_num(coste_pet)}.", f"{_num(coste_computo)} + {_num(coste_pet)} = {esperado}."]
        comprobacion = t(idioma, f"el coste total por millón de invocaciones es {redondear(valor / invocaciones_m, 2)} $, de los que {precio_m_txt} $ son la tarifa por peticiones.", f"the total cost per million invocations is ${redondear(valor / invocaciones_m, 2)}, of which ${precio_m_txt} is the request charge.")
    else:
        mensual_demanda, descuento = rng.choice((70, 100, 140, 200, 350, 500, 700)), rng.choice((Fraction(30, 100), Fraction(40, 100), Fraction(45, 100), Fraction(60, 100)))
        mensual_reserva = mensual_demanda * (1 - descuento)
        anticipo = rng.choice((200, 300, 500, 600, 900, 1200, 1500))
        ahorro_mensual = mensual_demanda - mensual_reserva
        meses = math.ceil(Fraction(anticipo) / ahorro_mensual)
        if meses > 24 or meses < 2:
            return None
        _exigir(ahorro_mensual * (meses - 1) < anticipo <= ahorro_mensual * meses, "equilibrio")
        esperado = str(meses)
        instruccion = t(idioma, f"Bajo demanda una instancia cuesta {mensual_demanda} $/mes. La reserva exige un pago inicial de {anticipo} $ y rebaja la cuota mensual un {_num(descuento * 100)} %. ¿A partir de qué mes (entero) la reserva ha ahorrado ya más de lo que costó el pago inicial?", f"On demand an instance costs ${mensual_demanda}/month. The reservation requires an upfront payment of ${anticipo} and lowers the monthly fee by {_num(descuento * 100)} %. From which (whole) month onwards has the reservation saved at least as much as the upfront payment cost?")
        lineas = [f"{t(idioma, 'Cuota con reserva', 'Reserved monthly fee')}: {mensual_demanda} × (1 − {_num(descuento)}) = {_num(mensual_reserva)}.", f"{t(idioma, 'Ahorro mensual', 'Monthly saving')}: {mensual_demanda} − {_num(mensual_reserva)} = {_num(ahorro_mensual)}.", f"{anticipo} / {_num(ahorro_mensual)} = {_num(Fraction(anticipo) / ahorro_mensual)} → ⌈·⌉ = {meses} {t(idioma, 'meses', 'months')}."]
        comprobacion = t(idioma, f"tras {meses - 1} meses el ahorro es {_num(ahorro_mensual * (meses - 1))} < {anticipo}; tras {meses}, {_num(ahorro_mensual * meses)} ≥ {anticipo}.", f"after {meses - 1} months the saving is {_num(ahorro_mensual * (meses - 1))} < {anticipo}; after {meses}, {_num(ahorro_mensual * meses)} ≥ {anticipo}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, esperado, "costes_nube")


# --- 67. Probabilidad -------------------------------------------------------------------------------


def probabilidad(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("dados", "al_menos_uno", "bayes", "colision", "binomial", "sin_reemplazo", "esperanza"))
    if modo == "dados":
        k = rng.randint(2, 12)
        pares = [(a, b) for a in range(1, 7) for b in range(1, 7) if a + b == k]
        valor = Fraction(len(pares), 36)
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Se lanzan dos dados equilibrados de seis caras. ¿Cuál es la probabilidad de que la suma sea {k}? Redondea a cuatro decimales.", f"Two fair six-sided dice are rolled. What is the probability that the sum is {k}? Round to four decimals.")
        lineas = [t(idioma, "Hay 6 × 6 = 36 resultados equiprobables.", "There are 6 × 6 = 36 equally likely outcomes."), t(idioma, f"Suman {k}: {', '.join(f'({a},{b})' for a, b in pares)} → {len(pares)} casos.", f"Summing to {k}: {', '.join(f'({a},{b})' for a, b in pares)} → {len(pares)} cases."), f"{len(pares)} / 36 = {_num(valor)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"el número de casos para la suma k es 6 − |k − 7| = 6 − {abs(k - 7)} = {len(pares)}.", f"the number of cases for sum k is 6 − |k − 7| = 6 − {abs(k - 7)} = {len(pares)}.")
    elif modo == "al_menos_uno":
        p_txt, n = rng.choice(("0.01", "0.02", "0.05", "0.1", "0.2")), rng.randint(2, 12)
        p = Fraction(p_txt)
        valor = 1 - (1 - p) ** n
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un sistema tiene {n} componentes independientes y cada uno falla en un año con probabilidad {p_txt}. ¿Cuál es la probabilidad de que al menos uno falle en el año? Redondea a cuatro decimales.", f"A system has {n} independent components and each fails within a year with probability {p_txt}. What is the probability that at least one fails during the year? Round to four decimals.")
        lineas = [t(idioma, f"P(ninguno falla) = (1 − {p_txt})^{n} = {_num(1 - p)}^{n} = {redondear((1 - p) ** n, 6)}.", f"P(none fails) = (1 − {p_txt})^{n} = {_num(1 - p)}^{n} = {redondear((1 - p) ** n, 6)}."), f"P({t(idioma, 'al menos uno', 'at least one')}) = 1 − {redondear((1 - p) ** n, 6)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"la aproximación n·p = {_num(p * n)} sobreestima ligeramente porque cuenta dos veces los fallos simultáneos.", f"the n·p = {_num(p * n)} approximation slightly overestimates because it double-counts simultaneous failures.")
    elif modo == "bayes":
        poblacion = 100000
        prevalencia_txt, sensibilidad_txt, especificidad_txt = rng.choice(("0.001", "0.005", "0.01", "0.02", "0.05")), rng.choice(("0.9", "0.95", "0.99")), rng.choice(("0.9", "0.95", "0.98", "0.99"))
        prevalencia, sensibilidad, especificidad = Fraction(prevalencia_txt), Fraction(sensibilidad_txt), Fraction(especificidad_txt)
        enfermos = prevalencia * poblacion
        sanos = poblacion - enfermos
        vp, fp = enfermos * sensibilidad, sanos * (1 - especificidad)
        if any(x.denominator != 1 for x in (enfermos, vp, fp)):
            return None
        valor = vp / (vp + fp)
        respuesta = redondeo_seguro(valor, 3)
        if respuesta is None:
            return None
        formula = prevalencia * sensibilidad / (prevalencia * sensibilidad + (1 - prevalencia) * (1 - especificidad))
        _exigir(formula == valor, "bayes")
        instruccion = t(idioma, f"Una prueba detecta un fallo con sensibilidad {sensibilidad_txt} (acierta en los que lo tienen) y especificidad {especificidad_txt} (acierta en los que no). El fallo afecta al {_num(prevalencia * 100)} % de las unidades. Si una unidad da positivo, ¿cuál es la probabilidad de que tenga realmente el fallo? Redondea a tres decimales.", f"A test detects a fault with sensitivity {sensibilidad_txt} (correct on units that have it) and specificity {especificidad_txt} (correct on those that do not). The fault affects {_num(prevalencia * 100)} % of units. If a unit tests positive, what is the probability that it really has the fault? Round to three decimals.")
        lineas = [t(idioma, f"De {poblacion} unidades: {int(enfermos)} con fallo y {int(sanos)} sin él.", f"Out of {poblacion} units: {int(enfermos)} faulty and {int(sanos)} fine."), t(idioma, f"Verdaderos positivos: {int(enfermos)} × {sensibilidad_txt} = {int(vp)}.", f"True positives: {int(enfermos)} × {sensibilidad_txt} = {int(vp)}."), t(idioma, f"Falsos positivos: {int(sanos)} × (1 − {especificidad_txt}) = {int(fp)}.", f"False positives: {int(sanos)} × (1 − {especificidad_txt}) = {int(fp)}."), f"P({t(idioma, 'fallo | positivo', 'fault | positive')}) = {int(vp)} / ({int(vp)} + {int(fp)}) = {int(vp)} / {int(vp + fp)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"por Bayes: {prevalencia_txt} × {sensibilidad_txt} / ({prevalencia_txt} × {sensibilidad_txt} + {_num(1 - prevalencia)} × {_num(1 - especificidad)}) = {redondear(formula, 4)}; los falsos positivos dominan cuando la prevalencia es baja.", f"by Bayes: {prevalencia_txt} × {sensibilidad_txt} / ({prevalencia_txt} × {sensibilidad_txt} + {_num(1 - prevalencia)} × {_num(1 - especificidad)}) = {redondear(formula, 4)}; false positives dominate when prevalence is low.")
    elif modo == "colision":
        m, n = rng.choice((365, 1000, 256, 65536, 10000)), rng.randint(3, 25)
        ninguna = Fraction(1)
        for i in range(n):
            ninguna *= Fraction(m - i, m)
        valor = 1 - ninguna
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None or valor < Fraction(1, 10000):
            return None
        aproximacion = 1 - math.exp(-n * (n - 1) / (2 * m))
        instruccion = t(idioma, f"Se asignan {n} identificadores al azar, uniformes e independientes, de un espacio de {m} valores. ¿Cuál es la probabilidad de que al menos dos coincidan? Redondea a cuatro decimales.", f"{n} identifiers are drawn uniformly and independently at random from a space of {m} values. What is the probability that at least two coincide? Round to four decimals.")
        lineas = [t(idioma, f"P(todos distintos) = ∏ (1 − i/{m}) para i = 0..{n - 1} = {m}/{m} × {m - 1}/{m} × … × {m - n + 1}/{m} ≈ {redondear(ninguna, 6)}.", f"P(all distinct) = ∏ (1 − i/{m}) for i = 0..{n - 1} = {m}/{m} × {m - 1}/{m} × … × {m - n + 1}/{m} ≈ {redondear(ninguna, 6)}."), f"1 − {redondear(ninguna, 6)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"la aproximación 1 − e^(−n(n−1)/2m) = 1 − e^(−{n * (n - 1)}/{2 * m}) ≈ {aproximacion:.4f} está muy cerca.", f"the approximation 1 − e^(−n(n−1)/2m) = 1 − e^(−{n * (n - 1)}/{2 * m}) ≈ {aproximacion:.4f} is very close.")
    elif modo == "binomial":
        n, p_txt = rng.randint(3, 8), rng.choice(("0.5", "0.25", "0.2", "0.1", "0.75"))
        k = rng.randint(0, n)
        p = Fraction(p_txt)
        valor = math.comb(n, k) * p**k * (1 - p) ** (n - k)
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None or valor < Fraction(1, 10000):
            return None
        instruccion = t(idioma, f"Cada petición a un servicio falla con probabilidad {p_txt}, de forma independiente. De {n} peticiones, ¿cuál es la probabilidad de que fallen exactamente {k}? Redondea a cuatro decimales.", f"Each request to a service fails with probability {p_txt}, independently. Out of {n} requests, what is the probability that exactly {k} fail? Round to four decimals.")
        lineas = [t(idioma, f"Binomial: C({n}, {k}) × {p_txt}^{k} × {_num(1 - p)}^{n - k}.", f"Binomial: C({n}, {k}) × {p_txt}^{k} × {_num(1 - p)}^{n - k}."), f"C({n}, {k}) = {math.comb(n, k)}; {p_txt}^{k} = {_decimal_finito(p**k)}; {_num(1 - p)}^{n - k} = {_decimal_finito((1 - p) ** (n - k))}.", f"{math.comb(n, k)} × {_decimal_finito(p**k)} × {_decimal_finito((1 - p) ** (n - k))} = {_decimal_finito(valor)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"la esperanza de fallos es n·p = {_num(n * p)}; {k} está {'en' if abs(k - n * p) < 1 else 'lejos de'} la zona más probable.", f"the expected number of failures is n·p = {_num(n * p)}; {k} is {'in' if abs(k - n * p) < 1 else 'away from'} the most likely zone.")
    elif modo == "sin_reemplazo":
        total, defectuosas = rng.randint(8, 30), rng.randint(2, 8)
        if defectuosas >= total:
            return None
        valor = Fraction(defectuosas * (defectuosas - 1), total * (total - 1))
        respuesta = redondeo_seguro(valor, 4)
        if respuesta is None:
            return None
        _exigir(valor == Fraction(math.comb(defectuosas, 2), math.comb(total, 2)), "sin reemplazo")
        instruccion = t(idioma, f"En un lote de {total} piezas hay {defectuosas} defectuosas. Se extraen dos al azar sin reemplazo. ¿Cuál es la probabilidad de que ambas sean defectuosas? Redondea a cuatro decimales.", f"A batch of {total} parts contains {defectuosas} defective ones. Two are drawn at random without replacement. What is the probability that both are defective? Round to four decimals.")
        lineas = [f"P({t(idioma, 'primera defectuosa', 'first defective')}) = {defectuosas}/{total}.", f"P({t(idioma, 'segunda defectuosa | primera lo era', 'second defective | first was')}) = {defectuosas - 1}/{total - 1}.", f"{defectuosas}/{total} × {defectuosas - 1}/{total - 1} = {defectuosas * (defectuosas - 1)}/{total * (total - 1)} = {_num(valor)} ≈ {respuesta}."]
        comprobacion = t(idioma, f"por combinaciones: C({defectuosas}, 2) / C({total}, 2) = {math.comb(defectuosas, 2)} / {math.comb(total, 2)}, la misma fracción.", f"by combinations: C({defectuosas}, 2) / C({total}, 2) = {math.comb(defectuosas, 2)} / {math.comb(total, 2)}, the same fraction.")
    else:
        valores = sorted(rng.sample(range(0, 10), rng.randint(3, 4)))
        pesos = [rng.randint(1, 5) for _ in valores]
        total = sum(pesos)
        esperanza = sum(Fraction(w, total) * v for w, v in zip(pesos, valores))
        respuesta = redondeo_seguro(esperanza, 3)
        if respuesta is None:
            return None
        instruccion = t(idioma, f"El número de reintentos de una operación toma los valores {', '.join(map(str, valores))} con probabilidades {', '.join(f'{w}/{total}' for w in pesos)} respectivamente. ¿Cuál es el valor esperado? Redondea a tres decimales.", f"The number of retries of an operation takes the values {', '.join(map(str, valores))} with probabilities {', '.join(f'{w}/{total}' for w in pesos)} respectively. What is the expected value? Round to three decimals.")
        lineas = [f"{v} × {w}/{total} = {_num(Fraction(w * v, total))}" for w, v in zip(pesos, valores)]
        lineas.append(f"E = {' + '.join(_num(Fraction(w * v, total)) for w, v in zip(pesos, valores))} = {_num(esperanza)} ≈ {respuesta}.")
        comprobacion = t(idioma, f"las probabilidades suman {'+'.join(map(str, pesos))} = {total}/{total} = 1 y la esperanza está entre {valores[0]} y {valores[-1]}.", f"the probabilities add up to {'+'.join(map(str, pesos))} = {total}/{total} = 1 and the expectation lies between {valores[0]} and {valores[-1]}.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "probabilidad")


# --- 68. Compresión ----------------------------------------------------------------------------------


def compresion(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("rle", "rle_longitud", "huffman", "ratio", "fija_vs_huffman"))
    if modo in ("rle", "rle_longitud"):
        texto = ""
        anterior = ""
        for _ in range(rng.randint(4, 7)):
            letra = rng.choice([c for c in "abcd" if c != anterior])
            texto += letra * rng.randint(1, 6)
            anterior = letra
        rachas = [m.group() for m in re.finditer(r"(.)\1*", texto)]
        codificado = "".join(f"{r[0]}{len(r)}" for r in rachas)
        _exigir("".join(c * int(n) for c, n in re.findall(r"([a-z])(\d+)", codificado)) == texto, "rle")
        if modo == "rle":
            respuesta = codificado
            instruccion = t(idioma, f"Codifica \"{texto}\" con run-length encoding en el formato <carácter><longitud> por racha (por ejemplo, \"aaab\" → \"a3b1\").", f"Encode \"{texto}\" with run-length encoding in the <character><length> per-run format (e.g. \"aaab\" → \"a3b1\").")
            lineas = [f"{r} → {r[0]}{len(r)}" for r in rachas]
            comprobacion = t(idioma, f"las longitudes suman {'+'.join(str(len(r)) for r in rachas)} = {len(texto)}, la longitud original; descodificar devuelve \"{texto}\".", f"the lengths add up to {'+'.join(str(len(r)) for r in rachas)} = {len(texto)}, the original length; decoding returns \"{texto}\".")
        else:
            respuesta = str(len(codificado))
            instruccion = t(idioma, f"\"{texto}\" se codifica con run-length encoding como <carácter><longitud> por racha (\"aaab\" → \"a3b1\"). ¿Cuántos caracteres tiene el texto codificado?", f"\"{texto}\" is run-length encoded as <character><length> per run (\"aaab\" → \"a3b1\"). How many characters does the encoded text have?")
            lineas = [t(idioma, f"Rachas: {' | '.join(rachas)} → {len(rachas)} rachas.", f"Runs: {' | '.join(rachas)} → {len(rachas)} runs."), t(idioma, f"Cada racha ocupa 2 caracteres (todas las longitudes tienen un dígito): {len(rachas)} × 2 = {len(codificado)}.", f"Each run takes 2 characters (all lengths have one digit): {len(rachas)} × 2 = {len(codificado)}.")]
            comprobacion = t(idioma, f"el codificado es \"{codificado}\"; frente a {len(texto)} caracteres originales {'ahorra' if len(codificado) < len(texto) else 'no ahorra nada, ocupa'} {abs(len(texto) - len(codificado))} {'' if len(codificado) < len(texto) else 'más'}.", f"the encoding is \"{codificado}\"; against {len(texto)} original characters it {'saves' if len(codificado) < len(texto) else 'saves nothing and costs'} {abs(len(texto) - len(codificado))} {'' if len(codificado) < len(texto) else 'extra'}.").replace("  ", " ")
    elif modo == "huffman":
        simbolos = "abcdef"[: rng.randint(4, 6)]
        frecuencias = [rng.randint(1, 40) for _ in simbolos]
        total_bits = _huffman_total(frecuencias)
        monticulo = [(f, i, (s,)) for i, (s, f) in enumerate(zip(simbolos, frecuencias))]
        heapq.heapify(monticulo)
        contador = len(monticulo)
        profundidad = dict.fromkeys(simbolos, 0)
        while len(monticulo) > 1:
            fa, _, hojas_a = heapq.heappop(monticulo)
            fb, _, hojas_b = heapq.heappop(monticulo)
            for s in hojas_a + hojas_b:
                profundidad[s] += 1
            heapq.heappush(monticulo, (fa + fb, contador, hojas_a + hojas_b))
            contador += 1
        _exigir(sum(profundidad[s] * f for s, f in zip(simbolos, frecuencias)) == total_bits, "huffman")
        respuesta = str(total_bits)
        instruccion = t(idioma, f"Un mensaje tiene estas frecuencias de símbolos: {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. ¿Cuántos bits ocupa en total con un código de Huffman óptimo?", f"A message has these symbol frequencies: {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. How many bits does it take in total with an optimal Huffman code?")
        regla = t(idioma, "El coste total de Huffman es la suma de los pesos de los nodos internos: en cada paso uno los dos pesos menores y sumo el resultado al total.", "The total Huffman cost is the sum of the internal node weights: at each step I merge the two smallest weights and add the result to the total.")
        pendientes = sorted(frecuencias)
        lineas, acumulado = [], 0
        while len(pendientes) > 1:
            a, b = pendientes[0], pendientes[1]
            pendientes = sorted(pendientes[2:] + [a + b])
            acumulado += a + b
            lineas.append(f"{a} + {b} = {a + b} ({t(idioma, 'acumulado', 'running total')} {acumulado}); {t(idioma, 'quedan', 'remaining')} {_lista(pendientes)}")
        _exigir(acumulado == total_bits, "huffman: traza")
        comprobacion = t(idioma, f"con las profundidades resultantes ({', '.join(f'{s}: {profundidad[s]}' for s in simbolos)}) se obtiene Σ f·L = {' + '.join(f'{f}×{profundidad[s]}' for s, f in zip(simbolos, frecuencias))} = {total_bits}; un código fijo de {math.ceil(math.log2(len(simbolos)))} bits usaría {sum(frecuencias) * math.ceil(math.log2(len(simbolos)))}.", f"with the resulting depths ({', '.join(f'{s}: {profundidad[s]}' for s in simbolos)}) Σ f·L = {' + '.join(f'{f}×{profundidad[s]}' for s, f in zip(simbolos, frecuencias))} = {total_bits}; a fixed {math.ceil(math.log2(len(simbolos)))}-bit code would use {sum(frecuencias) * math.ceil(math.log2(len(simbolos)))}.")
        pasos = regla + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
        return Problema(instruccion, pasos, respuesta, "compresion")
    elif modo == "ratio":
        original, comprimido = rng.choice((1024, 2048, 4096, 10000, 65536, 100000, 1048576)), None
        factor = rng.choice((Fraction(1, 2), Fraction(2, 5), Fraction(1, 4), Fraction(3, 10), Fraction(1, 8), Fraction(3, 4), Fraction(1, 5)))
        comprimido = original * factor
        if comprimido.denominator != 1:
            return None
        comprimido = int(comprimido)
        pedir_ratio = rng.random() < 0.5
        if pedir_ratio:
            valor = Fraction(original, comprimido)
            respuesta = redondeo_seguro(valor, 2)
            pregunta = t(idioma, "¿Cuál es la relación de compresión (original / comprimido)? Redondea a dos decimales.", "What is the compression ratio (original / compressed)? Round to two decimals.")
        else:
            valor = Fraction(original - comprimido, original) * 100
            respuesta = redondeo_seguro(valor, 1)
            pregunta = t(idioma, "¿Qué porcentaje de espacio se ahorra? Redondea a un decimal.", "What percentage of space is saved? Round to one decimal.")
        if respuesta is None:
            return None
        instruccion = t(idioma, f"Un archivo de {original} bytes se comprime a {comprimido} bytes. {pregunta}", f"A {original}-byte file compresses to {comprimido} bytes. {pregunta}")
        lineas = [f"{original} / {comprimido} = {_num(Fraction(original, comprimido))}" if pedir_ratio else f"({original} − {comprimido}) / {original} = {original - comprimido} / {original} = {_num(Fraction(original - comprimido, original))} → × 100 = {_num(valor)} %"]
        comprobacion = t(idioma, f"el ahorro es del {_num(Fraction(original - comprimido, original) * 100)} % y la relación {_num(Fraction(original, comprimido))}:1; son dos formas de decir lo mismo.", f"the saving is {_num(Fraction(original - comprimido, original) * 100)} % and the ratio {_num(Fraction(original, comprimido))}:1; two ways of saying the same thing.")
    else:
        simbolos = "abcde"[: rng.randint(3, 5)]
        frecuencias = [rng.randint(1, 30) for _ in simbolos]
        bits_fijos = math.ceil(math.log2(len(simbolos)))
        total_fijo = sum(frecuencias) * bits_fijos
        total_huffman = _huffman_total(frecuencias)
        esperado = total_fijo - total_huffman
        if esperado <= 0:
            return None
        respuesta = str(esperado)
        instruccion = t(idioma, f"Frecuencias de símbolos: {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. ¿Cuántos bits ahorra un código de Huffman óptimo frente a un código de longitud fija mínima?", f"Symbol frequencies: {', '.join(f'{s}: {f}' for s, f in zip(simbolos, frecuencias))}. How many bits does an optimal Huffman code save compared with a minimal fixed-length code?")
        lineas = [t(idioma, f"Código fijo: ⌈log₂ {len(simbolos)}⌉ = {bits_fijos} bits × {sum(frecuencias)} símbolos = {total_fijo} bits.", f"Fixed code: ⌈log₂ {len(simbolos)}⌉ = {bits_fijos} bits × {sum(frecuencias)} symbols = {total_fijo} bits."), t(idioma, f"Huffman (suma de los pesos de las fusiones): {total_huffman} bits.", f"Huffman (sum of the merge weights): {total_huffman} bits."), f"{total_fijo} − {total_huffman} = {esperado}."]
        comprobacion = t(idioma, f"el ahorro es del {redondear(Fraction(esperado * 100, total_fijo), 1)} %; Huffman nunca es peor que el código fijo porque este es una de las asignaciones que considera.", f"the saving is {redondear(Fraction(esperado * 100, total_fijo), 1)} %; Huffman is never worse than the fixed code because that is one of the assignments it considers.")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "compresion")


# --- 69. Detectar el paso erróneo de una solución propuesta ----------------------------------------
#
# Metafamilia: toma un problema de cualquier otra familia, altera un número de uno de sus pasos y pide el
# número del primer paso incorrecto. Enseña a verificar una solución ajena en vez de producirla, que es
# lo que hace un revisor de código; la respuesta se conoce por construcción.

RE_PASO_NUMERADO = re.compile(r"^(\d+)\. (.*)$")
RE_ENTERO_SUELTO = re.compile(r"(?<![\w.:\-/^])(\d{1,9})(?![\w.:\-/^])")
MAX_CHARS_BASE = 1800


def _partir_pasos(pasos: str) -> tuple[list[str], list[str], list[str]] | None:
    """Separa `pasos` en preámbulo, pasos numerados 1..n (con sus líneas de continuación) y cierre."""
    preambulo: list[str] = []
    numerados: list[str] = []
    cierre: list[str] = []
    for linea in pasos.split("\n"):
        coincidencia = RE_PASO_NUMERADO.match(linea)
        if coincidencia and not cierre:
            if int(coincidencia.group(1)) != len(numerados) + 1:
                return None
            numerados.append(linea)
        elif not numerados:
            preambulo.append(linea)
        elif cierre or linea.strip() == "" or linea.startswith(("Comprobación", "Check")):
            cierre.append(linea)
        else:
            numerados[-1] += "\n" + linea
    return preambulo, numerados, cierre


def _enteros_alterables(linea: str) -> list[re.Match]:
    """Enteros aislados del paso (ni fechas, ni decimales, ni exponentes) que no estén dentro de código `…`."""
    primera_linea = linea.split("\n", 1)[0]
    return [m for m in RE_ENTERO_SUELTO.finditer(primera_linea) if primera_linea[: m.start()].count("`") % 2 == 0]


def _valor_alterado(rng: random.Random, original: int) -> int:
    opciones = {original + 1, original + 2, original + 3}
    opciones.update(v for v in (original - 1, original - 2, original - 3) if v >= 0)
    if original >= 2:
        opciones.add(original * 2)
    if original >= 10:
        opciones.update((original + 10, original - 10, original // 2))
    opciones.discard(original)
    return rng.choice(sorted(opciones))


def detectar_error(rng: random.Random, idioma: str) -> Problema | None:
    familia_base = rng.choice([f for nombre, f in FAMILIAS.items() if nombre != "detectar_error"])
    base = familia_base(rng, idioma)
    if base is None or len(base.instruccion) + len(base.pasos) > MAX_CHARS_BASE:
        return None
    partes = _partir_pasos(base.pasos)
    if partes is None:
        return None
    preambulo, numerados, _cierre = partes
    if len(numerados) < 3:
        return None
    candidatos = [k for k, linea in enumerate(numerados, 1) if _enteros_alterables(linea)]
    if len(candidatos) >= 2:
        candidatos = [k for k in candidatos if k >= 2] or candidatos
    if not candidatos:
        return None
    k = rng.choice(candidatos)
    linea_original = numerados[k - 1]
    objetivo = rng.choice(_enteros_alterables(linea_original)[-2:])  # el último número suele ser el resultado parcial
    original = int(objetivo.group(1))
    nuevo = _valor_alterado(rng, original)
    linea_alterada = linea_original[: objetivo.start(1)] + str(nuevo) + linea_original[objetivo.end(1) :]
    _exigir(linea_alterada != linea_original and str(nuevo) != str(original), "detectar_error: la alteración no cambia el paso")
    propuesta_lineas = numerados[:]
    propuesta_lineas[k - 1] = linea_alterada
    propuesta = "\n".join(preambulo + propuesta_lineas).strip()
    # Comprobación cruzada: al volver a partir la propuesta, solo el paso k difiere del original.
    repartido = _partir_pasos(propuesta + "\n")
    _exigir(repartido is not None and len(repartido[1]) == len(numerados), "detectar_error: la propuesta no se vuelve a partir igual")
    for indice, (a, b) in enumerate(zip(repartido[1], numerados), 1):
        _exigir((a == b) == (indice != k), f"detectar_error: el paso {indice} difiere cuando no debería (o al revés)")
    usado_despues = any(objetivo.group(1) in linea for linea in numerados[k:])
    instruccion = t(
        idioma,
        f"{base.instruccion}\n\nUn compañero propone la siguiente solución. Contiene exactamente un error de cálculo. "
        f"¿Cuál es el número del primer paso incorrecto? Responde solo con el número.\n\n{propuesta}",
        f"{base.instruccion}\n\nA colleague proposes the following solution. It contains exactly one calculation error. "
        f"What is the number of the first incorrect step? Answer with the number only.\n\n{propuesta}",
    )
    revision = [
        t(
            idioma,
            f"Paso {i}: coherente con el enunciado y con los pasos anteriores.",
            f"Step {i}: consistent with the statement and the previous steps.",
        )
        for i in range(1, k)
    ]
    texto_paso = linea_original.split(". ", 1)[1].split("\n", 1)[0]
    revision.append(
        t(
            idioma,
            f"Paso {k}: escribe {nuevo} donde el cálculo da {original}. Recalculado: «{texto_paso}».",
            f"Step {k}: it writes {nuevo} where the computation gives {original}. Recomputed: “{texto_paso}”.",
        )
    )
    if k < len(numerados):
        revision.append(
            t(
                idioma,
                f"Los pasos {k + 1} a {len(numerados)} " + ("arrastran ese valor" if usado_despues else "no corrigen ese error")
                + f", así que el primer paso incorrecto es el {k}.",
                f"Steps {k + 1} to {len(numerados)} " + ("carry that value forward" if usado_despues else "do not fix that error")
                + f", so the first incorrect step is step {k}.",
            )
        )
    pasos = (
        t(
            idioma,
            "Reviso la propuesta paso a paso contra el enunciado, recalculando cada valor en vez de dar por buenos los números.",
            "I review the proposal step by step against the statement, recomputing each value instead of trusting the numbers.",
        )
        + "\n\n"
        + _enumerar(revision)
        + f"\n\n{_comprobacion(idioma)}: "
        + t(
            idioma,
            f"la solución correcta termina en {base.respuesta}; corregir {nuevo} por {original} en el paso {k} es el único cambio "
            "necesario para llegar a ella.",
            f"the correct solution ends in {base.respuesta}; replacing {nuevo} with {original} in step {k} is the only change "
            "needed to reach it.",
        )
    )
    return Problema(instruccion, pasos, str(k), "detectar_error")


# --- 70. Calendario -------------------------------------------------------------------------------

DIAS_SEMANA = {
    "es": ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"),
    "en": ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"),
}
DIAS_POR_MES = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _es_bisiesto(ano: int) -> bool:
    return ano % 4 == 0 and (ano % 100 != 0 or ano % 400 == 0)


def _bisiestos_hasta(ano: int) -> int:
    """Años bisiestos en [1, ano]."""
    return ano // 4 - ano // 100 + ano // 400


def _fecha_amplia(rng: random.Random) -> dt.date:
    return dt.date(1990, 1, 1) + dt.timedelta(days=rng.randint(0, 70 * 365))


def _zeller(fecha: dt.date) -> tuple[int, dict]:
    """Congruencia de Zeller: devuelve el día (0 = lunes) y los valores intermedios para explicarla."""
    q, m, ano = fecha.day, fecha.month, fecha.year
    if m < 3:
        m += 12
        ano -= 1
    k, j = ano % 100, ano // 100
    termino_mes = (13 * (m + 1)) // 5
    suma = q + termino_mes + k + k // 4 + j // 4 + 5 * j
    h = suma % 7  # 0 = sábado, 1 = domingo, 2 = lunes...
    return (h + 5) % 7, {"q": q, "m": m, "k": k, "j": j, "termino_mes": termino_mes, "suma": suma, "h": h}


def _dia_del_ano(fecha: dt.date) -> tuple[int, list[str]]:
    previos = sum(DIAS_POR_MES[: fecha.month - 1]) + (1 if _es_bisiesto(fecha.year) and fecha.month > 2 else 0)
    sumandos = [str(d) for d in DIAS_POR_MES[: fecha.month - 1]]
    if _es_bisiesto(fecha.year) and fecha.month > 2:
        sumandos[1] = "29"
    return previos + fecha.day, sumandos


def _semanas_del_ano(ano: int) -> int:
    """52 o 53 semanas ISO: 53 si el 1 de enero cae en jueves, o en miércoles en año bisiesto."""
    primero = dt.date(ano, 1, 1).weekday()
    return 53 if primero == 3 or (primero == 2 and _es_bisiesto(ano)) else 52


def _calendario_dia_semana(rng: random.Random, idioma: str) -> Problema:
    fecha = _fecha_amplia(rng)
    indice, z = _zeller(fecha)
    _exigir(indice == fecha.weekday(), "calendario: Zeller discrepa de datetime")
    nombre = DIAS_SEMANA[idioma][indice]
    instruccion = t(
        idioma,
        f"¿Qué día de la semana fue (o será) el {fecha.isoformat()}? Responde con el nombre del día en minúsculas y sin acentos.",
        f"What day of the week was (or will be) {fecha.isoformat()}? Answer with the day name in lowercase.",
    )
    ajuste = t(
        idioma,
        f"Zeller trata enero y febrero como meses 13 y 14 del año anterior: q = {z['q']}, m = {z['m']}, año = {z['j']}{z['k']:02d} "
        f"(K = {z['k']}, J = {z['j']}).",
        f"Zeller treats January and February as months 13 and 14 of the previous year: q = {z['q']}, m = {z['m']}, year = {z['j']}{z['k']:02d} "
        f"(K = {z['k']}, J = {z['j']}).",
    )
    lineas = [
        ajuste,
        t(
            idioma,
            f"Término del mes: ⌊13·(m + 1)/5⌋ = ⌊13·{z['m'] + 1}/5⌋ = {z['termino_mes']}.",
            f"Month term: ⌊13·(m + 1)/5⌋ = ⌊13·{z['m'] + 1}/5⌋ = {z['termino_mes']}.",
        ),
        t(
            idioma,
            f"Suma: q + término + K + ⌊K/4⌋ + ⌊J/4⌋ + 5J = {z['q']} + {z['termino_mes']} + {z['k']} + {z['k'] // 4} + {z['j'] // 4} + {5 * z['j']} = {z['suma']}.",
            f"Sum: q + term + K + ⌊K/4⌋ + ⌊J/4⌋ + 5J = {z['q']} + {z['termino_mes']} + {z['k']} + {z['k'] // 4} + {z['j'] // 4} + {5 * z['j']} = {z['suma']}.",
        ),
        t(
            idioma,
            f"h = {z['suma']} mod 7 = {z['h']}; en Zeller 0 es sábado, 1 domingo, 2 lunes…, así que h = {z['h']} es {nombre}.",
            f"h = {z['suma']} mod 7 = {z['h']}; in Zeller 0 is Saturday, 1 Sunday, 2 Monday…, so h = {z['h']} is {nombre}.",
        ),
    ]
    referencia = dt.date(fecha.year, 1, 1)
    dias = (fecha - referencia).days
    nombre_ref = DIAS_SEMANA[idioma][referencia.weekday()]
    comprobacion = t(
        idioma,
        f"el 1 de enero de {fecha.year} fue {nombre_ref}; {dias} días después, {dias} mod 7 = {dias % 7} posiciones más adelante, cae en {nombre}.",
        f"January 1, {fecha.year} was a {nombre_ref}; {dias} days later, {dias} mod 7 = {dias % 7} positions ahead, lands on {nombre}.",
    )
    _exigir((referencia.weekday() + dias) % 7 == indice, "calendario: el desplazamiento desde el 1 de enero discrepa")
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", nombre, "calendario")


def _calendario_iso_semana(rng: random.Random, idioma: str) -> Problema | None:
    fecha = _fecha_amplia(rng)
    ordinal, _ = _dia_del_ano(fecha)
    dia_iso = fecha.weekday() + 1
    semana = (ordinal - dia_iso + 10) // 7
    ano_iso = fecha.year
    nota = ""
    if semana == 0:
        ano_iso -= 1
        semana = _semanas_del_ano(ano_iso)
        nota = t(idioma, f"Semana 0 significa que pertenece a la última semana del año anterior, que tiene {semana} semanas.", f"Week 0 means it belongs to the last week of the previous year, which has {semana} weeks.")
    elif semana == 53 and _semanas_del_ano(fecha.year) == 52:
        ano_iso += 1
        semana = 1
        nota = t(idioma, f"{fecha.year} solo tiene 52 semanas ISO, así que es la semana 1 del año siguiente.", f"{fecha.year} only has 52 ISO weeks, so it is week 1 of the next year.")
    iso = fecha.isocalendar()
    _exigir((iso[0], iso[1]) == (ano_iso, semana), "calendario: la semana ISO discrepa de isocalendar")
    if rng.random() < 0.6 and not nota:
        return None  # favorece los casos de borde (cambio de año) sin perder los normales
    instruccion = t(
        idioma,
        f"¿En qué número de semana ISO 8601 cae el {fecha.isoformat()}? Responde solo con el número.",
        f"Which ISO 8601 week number does {fecha.isoformat()} fall in? Answer with the number only.",
    )
    lineas = [
        t(idioma, f"Día del año: {ordinal} (el {fecha.day} de {_mes(fecha, idioma)}).", f"Day of the year: {ordinal} ({_mes(fecha, idioma)} {fecha.day})."),
        t(
            idioma,
            f"Día de la semana ISO (lunes = 1): {dia_iso} ({DIAS_SEMANA[idioma][fecha.weekday()]}).",
            f"ISO weekday (Monday = 1): {dia_iso} ({DIAS_SEMANA[idioma][fecha.weekday()]}).",
        ),
        t(
            idioma,
            f"Semana = ⌊(día del año − día ISO + 10) / 7⌋ = ⌊({ordinal} − {dia_iso} + 10) / 7⌋ = {(ordinal - dia_iso + 10) // 7}.",
            f"Week = ⌊(day of year − ISO weekday + 10) / 7⌋ = ⌊({ordinal} − {dia_iso} + 10) / 7⌋ = {(ordinal - dia_iso + 10) // 7}.",
        ),
    ]
    if nota:
        lineas.append(nota)
    jueves = fecha + dt.timedelta(days=4 - dia_iso)
    comprobacion = t(
        idioma,
        f"la semana ISO es la del jueves que la contiene: el jueves de esa semana es el {jueves.isoformat()}, del año {jueves.year}, "
        f"y las semanas se numeran desde la que contiene el 4 de enero.",
        f"the ISO week is the one of its Thursday: that week's Thursday is {jueves.isoformat()}, in year {jueves.year}, "
        f"and weeks are numbered from the one containing January 4.",
    )
    _exigir(jueves.year == ano_iso, "calendario: el año del jueves no es el año ISO")
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(semana), "calendario")


def _calendario_dia_del_ano(rng: random.Random, idioma: str) -> Problema | None:
    fecha = _fecha_amplia(rng)
    if fecha.month < 3:
        return None
    ordinal, sumandos = _dia_del_ano(fecha)
    _exigir(ordinal == fecha.timetuple().tm_yday, "calendario: el día del año discrepa de timetuple")
    bisiesto = _es_bisiesto(fecha.year)
    instruccion = t(
        idioma,
        f"¿Qué número de día del año es el {fecha.isoformat()} (el 1 de enero es el día 1)?",
        f"What day of the year is {fecha.isoformat()} (January 1 is day 1)?",
    )
    lineas = [
        t(
            idioma,
            f"{fecha.year} {'es bisiesto (divisible por 4 y no por 100, o por 400), así que febrero tiene 29 días' if bisiesto else 'no es bisiesto, así que febrero tiene 28 días'}.",
            f"{fecha.year} {'is a leap year (divisible by 4 and not by 100, or by 400), so February has 29 days' if bisiesto else 'is not a leap year, so February has 28 days'}.",
        ),
        t(
            idioma,
            f"Días de los meses completos anteriores: {' + '.join(sumandos)} = {ordinal - fecha.day}.",
            f"Days of the previous full months: {' + '.join(sumandos)} = {ordinal - fecha.day}.",
        ),
        t(idioma, f"Sumo el día del mes: {ordinal - fecha.day} + {fecha.day} = {ordinal}.", f"Add the day of the month: {ordinal - fecha.day} + {fecha.day} = {ordinal}."),
    ]
    total = 366 if bisiesto else 365
    restantes = total - ordinal
    _exigir((dt.date(fecha.year, 12, 31) - fecha).days == restantes, "calendario: los días restantes discrepan")
    comprobacion = t(
        idioma,
        f"quedan {total} − {ordinal} = {restantes} días hasta el 31 de diciembre, y en efecto del {fecha.isoformat()} al {fecha.year}-12-31 van {restantes} días.",
        f"{total} − {ordinal} = {restantes} days remain until December 31, and indeed from {fecha.isoformat()} to {fecha.year}-12-31 there are {restantes} days.",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(ordinal), "calendario")


def _calendario_bisiestos(rng: random.Random, idioma: str) -> Problema | None:
    inicio = rng.randint(1880, 2080)
    fin = inicio + rng.randint(15, 140)
    cuenta = _bisiestos_hasta(fin) - _bisiestos_hasta(inicio - 1)
    por_iteracion = sum(1 for a in range(inicio, fin + 1) if _es_bisiesto(a))
    _exigir(cuenta == por_iteracion, "calendario: el recuento de bisiestos discrepa")
    seculares = [a for a in range(inicio, fin + 1) if a % 100 == 0]
    if not seculares and rng.random() < 0.5:
        return None
    instruccion = t(
        idioma,
        f"¿Cuántos años bisiestos hay entre {inicio} y {fin}, ambos incluidos? Recuerda la regla completa del calendario gregoriano.",
        f"How many leap years are there between {inicio} and {fin}, both inclusive? Remember the full Gregorian rule.",
    )
    multiplos_4 = fin // 4 - (inicio - 1) // 4
    multiplos_100 = fin // 100 - (inicio - 1) // 100
    multiplos_400 = fin // 400 - (inicio - 1) // 400
    lineas = [
        t(
            idioma,
            f"Múltiplos de 4 en el intervalo: ⌊{fin}/4⌋ − ⌊{inicio - 1}/4⌋ = {fin // 4} − {(inicio - 1) // 4} = {multiplos_4}.",
            f"Multiples of 4 in the range: ⌊{fin}/4⌋ − ⌊{inicio - 1}/4⌋ = {fin // 4} − {(inicio - 1) // 4} = {multiplos_4}.",
        ),
        t(
            idioma,
            f"Múltiplos de 100 (no bisiestos salvo excepción): {multiplos_100}" + (f" ({', '.join(map(str, seculares))})." if seculares else "."),
            f"Multiples of 100 (not leap years unless excepted): {multiplos_100}" + (f" ({', '.join(map(str, seculares))})." if seculares else "."),
        ),
        t(
            idioma,
            f"Múltiplos de 400 (vuelven a ser bisiestos): {multiplos_400}.",
            f"Multiples of 400 (leap years again): {multiplos_400}.",
        ),
        t(
            idioma,
            f"Total: {multiplos_4} − {multiplos_100} + {multiplos_400} = {cuenta}.",
            f"Total: {multiplos_4} − {multiplos_100} + {multiplos_400} = {cuenta}.",
        ),
    ]
    primero = next(a for a in range(inicio, fin + 1) if _es_bisiesto(a))
    ultimo = next(a for a in range(fin, inicio - 1, -1) if _es_bisiesto(a))
    comprobacion = t(
        idioma,
        f"el primero es {primero} y el último {ultimo}; recorriendo año a año con la regla (divisible por 4, salvo los seculares no divisibles por 400) también salen {por_iteracion}.",
        f"the first is {primero} and the last {ultimo}; walking year by year with the rule (divisible by 4, except centuries not divisible by 400) also gives {por_iteracion}.",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(cuenta), "calendario")


def _calendario_semana_a_fecha(rng: random.Random, idioma: str) -> Problema:
    ano = rng.randint(1990, 2060)
    semana = rng.randint(1, _semanas_del_ano(ano))
    dia_iso = rng.choice((1, 1, 1, 5, 7))
    cuatro_enero = dt.date(ano, 1, 4)
    lunes_semana_1 = cuatro_enero - dt.timedelta(days=cuatro_enero.weekday())
    fecha = lunes_semana_1 + dt.timedelta(weeks=semana - 1, days=dia_iso - 1)
    _exigir(fecha == dt.date.fromisocalendar(ano, semana, dia_iso), "calendario: fromisocalendar discrepa")
    nombre_dia = DIAS_SEMANA[idioma][dia_iso - 1]
    instruccion = t(
        idioma,
        f"¿Qué fecha (AAAA-MM-DD) es el {nombre_dia} de la semana ISO {semana} del año {ano}?",
        f"What date (YYYY-MM-DD) is the {nombre_dia} of ISO week {semana} of {ano}?",
    )
    lineas = [
        t(
            idioma,
            f"La semana ISO 1 es la que contiene el 4 de enero. El {ano}-01-04 es {DIAS_SEMANA[idioma][cuatro_enero.weekday()]}, "
            f"así que el lunes de la semana 1 es {ano}-01-04 − {cuatro_enero.weekday()} días = {lunes_semana_1.isoformat()}.",
            f"ISO week 1 is the one containing January 4. {ano}-01-04 is a {DIAS_SEMANA[idioma][cuatro_enero.weekday()]}, "
            f"so the Monday of week 1 is {ano}-01-04 − {cuatro_enero.weekday()} days = {lunes_semana_1.isoformat()}.",
        ),
        t(
            idioma,
            f"Avanzo {semana - 1} semanas: {lunes_semana_1.isoformat()} + {7 * (semana - 1)} días = {(lunes_semana_1 + dt.timedelta(weeks=semana - 1)).isoformat()}.",
            f"Move forward {semana - 1} weeks: {lunes_semana_1.isoformat()} + {7 * (semana - 1)} days = {(lunes_semana_1 + dt.timedelta(weeks=semana - 1)).isoformat()}.",
        ),
        t(
            idioma,
            f"El {nombre_dia} es el día ISO {dia_iso}: sumo {dia_iso - 1} días más → {fecha.isoformat()}.",
            f"{nombre_dia.capitalize()} is ISO day {dia_iso}: add {dia_iso - 1} more days → {fecha.isoformat()}.",
        ),
    ]
    iso = fecha.isocalendar()
    comprobacion = t(
        idioma,
        f"la fecha obtenida cae en el año ISO {iso[0]}, semana {iso[1]}, día {iso[2]}, que es justo lo que pedía el enunciado.",
        f"the resulting date falls in ISO year {iso[0]}, week {iso[1]}, day {iso[2]}, exactly what the statement asked for.",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", fecha.isoformat(), "calendario")


def calendario(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("dia_semana", "iso_semana", "dia_del_ano", "bisiestos", "semana_a_fecha"))
    return {
        "dia_semana": _calendario_dia_semana,
        "iso_semana": _calendario_iso_semana,
        "dia_del_ano": _calendario_dia_del_ano,
        "bisiestos": _calendario_bisiestos,
        "semana_a_fecha": _calendario_semana_a_fecha,
    }[modo](rng, idioma)


# --- 71. Teoría de colas (M/M/1) ------------------------------------------------------------------


def teoria_colas(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("utilizacion", "clientes_sistema", "tiempo_sistema", "tiempo_cola", "prob_vacio", "prob_mas_de_n"))
    llegadas = rng.randint(2, 60)
    servicio = rng.randint(llegadas + 1, llegadas + 40)
    rho = Fraction(llegadas, servicio)
    if rho < Fraction(1, 5):
        return None
    clientes = rho / (1 - rho)  # L
    tiempo_sistema_s = Fraction(1, servicio - llegadas)  # W
    tiempo_cola_s = rho / (servicio - llegadas)  # Wq
    clientes_cola = rho * rho / (1 - rho)  # Lq
    _exigir(clientes == llegadas * tiempo_sistema_s, "colas: Little (L = λW) falla")
    _exigir(clientes_cola == llegadas * tiempo_cola_s, "colas: Little (Lq = λWq) falla")
    _exigir(clientes == clientes_cola + rho, "colas: L ≠ Lq + ρ")
    contexto = t(
        idioma,
        f"Un servicio recibe {llegadas} peticiones por segundo (llegadas de Poisson) y las atiende de una en una con tiempos de "
        f"servicio exponenciales a razón de {servicio} por segundo (cola M/M/1 estable).",
        f"A service receives {llegadas} requests per second (Poisson arrivals) and serves them one at a time with exponential "
        f"service times at a rate of {servicio} per second (a stable M/M/1 queue).",
    )
    rho_txt = f"ρ = λ/μ = {llegadas}/{servicio} = {_num(rho)}"
    if modo == "utilizacion":
        respuesta = redondeo_seguro(rho * 100, 1)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuál es la utilización del servidor, en porcentaje con un decimal?", "What is the server utilization, as a percentage with one decimal?")
        lineas = [
            t(idioma, f"La utilización es la fracción de tiempo que el servidor está ocupado: {rho_txt}.", f"Utilization is the fraction of time the server is busy: {rho_txt}."),
            t(idioma, f"En porcentaje: {_num(rho)} × 100 = {_redondeado(rho * 100, respuesta)} %.", f"As a percentage: {_num(rho)} × 100 = {_redondeado(rho * 100, respuesta)} %."),
        ]
        comprobacion = t(
            idioma,
            f"la probabilidad de encontrar el servidor libre es 1 − ρ = {_num(1 - rho)}, y ambas suman 1.",
            f"the probability of finding the server idle is 1 − ρ = {_num(1 - rho)}, and both add up to 1.",
        )
    elif modo == "clientes_sistema":
        respuesta = redondeo_seguro(clientes, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuántas peticiones hay en el sistema en promedio (en cola más en servicio)? Redondea a dos decimales.", "On average, how many requests are in the system (queued plus in service)? Round to two decimals.")
        lineas = [
            t(idioma, f"Primero la utilización: {rho_txt}.", f"First the utilization: {rho_txt}."),
            t(idioma, f"Para M/M/1, L = ρ/(1 − ρ) = {_num(rho)}/{_num(1 - rho)} = {_redondeado(clientes, respuesta)}.", f"For M/M/1, L = ρ/(1 − ρ) = {_num(rho)}/{_num(1 - rho)} = {_redondeado(clientes, respuesta)}."),
        ]
        comprobacion = t(
            idioma,
            f"ley de Little: L = λ·W = {llegadas} × {_num(tiempo_sistema_s)} s = {_num(clientes)}, el mismo valor.",
            f"Little's law: L = λ·W = {llegadas} × {_num(tiempo_sistema_s)} s = {_num(clientes)}, the same value.",
        )
    elif modo == "tiempo_sistema":
        respuesta = redondeo_seguro(tiempo_sistema_s * 1000, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuál es el tiempo medio de respuesta (espera más servicio), en milisegundos con dos decimales?", "What is the mean response time (waiting plus service), in milliseconds with two decimals?")
        lineas = [
            t(idioma, f"Para M/M/1, W = 1/(μ − λ) = 1/({servicio} − {llegadas}) = 1/{servicio - llegadas} s.", f"For M/M/1, W = 1/(μ − λ) = 1/({servicio} − {llegadas}) = 1/{servicio - llegadas} s."),
            t(idioma, f"En milisegundos: 1000/{servicio - llegadas} = {_redondeado(tiempo_sistema_s * 1000, respuesta)} ms.", f"In milliseconds: 1000/{servicio - llegadas} = {_redondeado(tiempo_sistema_s * 1000, respuesta)} ms."),
        ]
        comprobacion = t(
            idioma,
            f"el servicio solo tarda 1/μ = {_num(Fraction(1000, servicio))} ms; el resto, {_num(tiempo_cola_s * 1000)} ms, es espera en cola (Wq = ρ·W), y suman W.",
            f"service alone takes 1/μ = {_num(Fraction(1000, servicio))} ms; the rest, {_num(tiempo_cola_s * 1000)} ms, is queueing (Wq = ρ·W), and they add up to W.",
        )
        _exigir(Fraction(1, servicio) + tiempo_cola_s == tiempo_sistema_s, "colas: 1/μ + Wq ≠ W")
    elif modo == "tiempo_cola":
        respuesta = redondeo_seguro(tiempo_cola_s * 1000, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuánto espera en cola una petición en promedio antes de empezar a ser atendida, en milisegundos con dos decimales?", "How long does a request wait in the queue on average before service starts, in milliseconds with two decimals?")
        lineas = [
            t(idioma, f"Utilización: {rho_txt}.", f"Utilization: {rho_txt}."),
            t(idioma, f"Wq = ρ/(μ − λ) = {_num(rho)}/{servicio - llegadas} s = {_num(tiempo_cola_s)} s = {_redondeado(tiempo_cola_s * 1000, respuesta)} ms.", f"Wq = ρ/(μ − λ) = {_num(rho)}/{servicio - llegadas} s = {_num(tiempo_cola_s)} s = {_redondeado(tiempo_cola_s * 1000, respuesta)} ms."),
        ]
        comprobacion = t(
            idioma,
            f"Little sobre la cola: Lq = λ·Wq = {llegadas} × {_num(tiempo_cola_s)} = {_num(clientes_cola)}, que coincide con ρ²/(1 − ρ) = {_num(clientes_cola)}.",
            f"Little's law on the queue: Lq = λ·Wq = {llegadas} × {_num(tiempo_cola_s)} = {_num(clientes_cola)}, which matches ρ²/(1 − ρ) = {_num(clientes_cola)}.",
        )
    elif modo == "prob_vacio":
        respuesta = redondeo_seguro(1 - rho, 3)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Qué probabilidad hay de que una petición que llega encuentre el sistema vacío? Redondea a tres decimales.", "What is the probability that an arriving request finds the system empty? Round to three decimals.")
        lineas = [
            t(idioma, f"Utilización: {rho_txt}.", f"Utilization: {rho_txt}."),
            t(idioma, f"En M/M/1, P(0 clientes) = 1 − ρ = 1 − {_num(rho)} = {_redondeado(1 - rho, respuesta)} (por PASTA, lo que ve una llegada es la distribución estacionaria).", f"In M/M/1, P(0 customers) = 1 − ρ = 1 − {_num(rho)} = {_redondeado(1 - rho, respuesta)} (by PASTA, an arrival sees the stationary distribution)."),
        ]
        comprobacion = t(
            idioma,
            f"P(n) = (1 − ρ)ρⁿ es geométrica y suma 1: P(0) + P(1) + … = {_num(1 - rho)} × 1/(1 − {_num(rho)}) = 1.",
            f"P(n) = (1 − ρ)ρⁿ is geometric and sums to 1: P(0) + P(1) + … = {_num(1 - rho)} × 1/(1 − {_num(rho)}) = 1.",
        )
    else:
        n = rng.randint(1, 5)
        probabilidad = rho ** (n + 1)
        acumulada = sum((1 - rho) * rho**k for k in range(n + 1))
        _exigir(1 - acumulada == probabilidad, "colas: la cola de la geométrica no coincide")
        respuesta = redondeo_seguro(probabilidad, 4)
        if respuesta is None:
            return None
        pregunta = t(idioma, f"¿Qué probabilidad hay de que haya más de {n} peticiones en el sistema? Redondea a cuatro decimales.", f"What is the probability that there are more than {n} requests in the system? Round to four decimals.")
        lineas = [
            t(idioma, f"Utilización: {rho_txt}.", f"Utilization: {rho_txt}."),
            t(idioma, f"En M/M/1 el número de clientes es geométrico: P(N > n) = ρ^(n+1) = {_num(rho)}^{n + 1} = {_redondeado(probabilidad, respuesta)}.", f"In M/M/1 the number of customers is geometric: P(N > n) = ρ^(n+1) = {_num(rho)}^{n + 1} = {_redondeado(probabilidad, respuesta)}."),
        ]
        comprobacion = t(
            idioma,
            f"sumando P(0) a P({n}) con P(k) = (1 − ρ)ρᵏ sale {_num(acumulada)}, y 1 − {_num(acumulada)} = {_num(probabilidad)}.",
            f"adding P(0) through P({n}) with P(k) = (1 − ρ)ρᵏ gives {_num(acumulada)}, and 1 − {_num(acumulada)} = {_num(probabilidad)}.",
        )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(f"{contexto} {pregunta}", pasos, respuesta, "teoria_colas")


# --- 72. Índices B+ ------------------------------------------------------------------------------


def _niveles_btree(filas: int, por_hoja: int, fanout: int) -> tuple[int, list[int]]:
    """Número de niveles (hojas incluidas) y páginas por nivel desde las hojas hacia la raíz."""
    paginas = [-(-filas // por_hoja)]
    while paginas[-1] > 1:
        paginas.append(-(-paginas[-1] // fanout))
    return len(paginas), paginas


def indices_btree(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("fanout", "altura", "io_busqueda", "paginas_hoja", "escaneo"))
    pagina = rng.choice((4096, 8192, 16384))
    cabecera = rng.choice((32, 64, 96, 128))
    clave = rng.choice((4, 8, 12, 16, 24, 32))
    puntero = rng.choice((4, 6, 8))
    fanout = (pagina - cabecera) // (clave + puntero)
    factor = rng.choice((70, 80, 90, 100))
    por_hoja = fanout * factor // 100
    filas = rng.randint(2, 90) * 10 ** rng.randint(4, 6)
    niveles, por_nivel = _niveles_btree(filas, por_hoja, fanout)
    # Segundo camino para la altura: el menor h con por_hoja · fanout^(h−1) ≥ filas.
    h = 1
    while por_hoja * fanout ** (h - 1) < filas:
        h += 1
    _exigir(h == niveles, "btree: la altura por potencias y por divisiones sucesivas discrepan")
    contexto = t(
        idioma,
        f"Un índice B+ usa páginas de {pagina} bytes con {cabecera} bytes de cabecera; cada entrada ocupa {clave} bytes de clave más "
        f"{puntero} bytes de puntero, tanto en las páginas internas como en las hojas.",
        f"A B+ index uses {pagina}-byte pages with a {cabecera}-byte header; each entry takes {clave} bytes of key plus "
        f"{puntero} bytes of pointer, in internal pages and leaves alike.",
    )
    linea_fanout = t(
        idioma,
        f"Entradas por página: ⌊({pagina} − {cabecera}) / ({clave} + {puntero})⌋ = ⌊{pagina - cabecera}/{clave + puntero}⌋ = {fanout}.",
        f"Entries per page: ⌊({pagina} − {cabecera}) / ({clave} + {puntero})⌋ = ⌊{pagina - cabecera}/{clave + puntero}⌋ = {fanout}.",
    )
    if modo == "fanout":
        pregunta = t(idioma, "¿Cuántas entradas caben como máximo en una página (el fan-out)?", "How many entries fit in one page at most (the fan-out)?")
        lineas = [
            t(idioma, f"Espacio útil: {pagina} − {cabecera} = {pagina - cabecera} bytes.", f"Usable space: {pagina} − {cabecera} = {pagina - cabecera} bytes."),
            t(idioma, f"Cada entrada ocupa {clave} + {puntero} = {clave + puntero} bytes.", f"Each entry takes {clave} + {puntero} = {clave + puntero} bytes."),
            linea_fanout,
        ]
        sobrante = (pagina - cabecera) - fanout * (clave + puntero)
        comprobacion = t(
            idioma,
            f"{fanout} × {clave + puntero} = {fanout * (clave + puntero)} bytes, sobran {sobrante} (menos que una entrada), así que no cabe otra.",
            f"{fanout} × {clave + puntero} = {fanout * (clave + puntero)} bytes, leaving {sobrante} (less than one entry), so no more fit.",
        )
        _exigir(0 <= sobrante < clave + puntero, "btree: el sobrante no es coherente con el fan-out")
        respuesta = fanout
        return Problema(f"{contexto} {pregunta}", _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(respuesta), "indices_btree")
    contexto += " " + t(
        idioma,
        f"La tabla tiene {filas} filas y las hojas se llenan al {factor} %.",
        f"The table has {filas} rows and the leaves are filled to {factor} %.",
    )
    linea_hoja = t(
        idioma,
        f"Entradas reales por hoja: {fanout} × {factor} % = {por_hoja}.",
        f"Actual entries per leaf: {fanout} × {factor} % = {por_hoja}.",
    )
    linea_hojas = t(
        idioma,
        f"Hojas: ⌈{filas}/{por_hoja}⌉ = {por_nivel[0]}.",
        f"Leaves: ⌈{filas}/{por_hoja}⌉ = {por_nivel[0]}.",
    )
    niveles_txt = [
        t(idioma, f"Nivel {i + 1} (encima): ⌈{por_nivel[i]}/{fanout}⌉ = {por_nivel[i + 1]} páginas.", f"Level {i + 1} (above): ⌈{por_nivel[i]}/{fanout}⌉ = {por_nivel[i + 1]} pages.")
        for i in range(len(por_nivel) - 1)
    ]
    if modo == "paginas_hoja":
        pregunta = t(idioma, "¿Cuántas páginas hoja tiene el índice?", "How many leaf pages does the index have?")
        lineas = [linea_fanout, linea_hoja, linea_hojas]
        comprobacion = t(
            idioma,
            f"{por_nivel[0]} hojas × {por_hoja} entradas = {por_nivel[0] * por_hoja} ≥ {filas}, y una hoja menos daría {(por_nivel[0] - 1) * por_hoja} < {filas}.",
            f"{por_nivel[0]} leaves × {por_hoja} entries = {por_nivel[0] * por_hoja} ≥ {filas}, and one leaf fewer would give {(por_nivel[0] - 1) * por_hoja} < {filas}.",
        )
        _exigir((por_nivel[0] - 1) * por_hoja < filas <= por_nivel[0] * por_hoja, "btree: el número de hojas no acota las filas")
        respuesta = por_nivel[0]
    elif modo == "altura":
        pregunta = t(idioma, "¿Cuántos niveles tiene el árbol, contando la raíz y las hojas?", "How many levels does the tree have, counting the root and the leaves?")
        lineas = [linea_fanout, linea_hoja, linea_hojas, *niveles_txt, t(idioma, f"Niveles en total: {niveles}.", f"Total levels: {niveles}.")]
        comprobacion = t(
            idioma,
            f"con {niveles - 1} niveles, el máximo de filas indexables sería {por_hoja} × {fanout}^{niveles - 2} = {por_hoja * fanout ** (niveles - 2)} < {filas}; "
            f"con {niveles}, {por_hoja} × {fanout}^{niveles - 1} = {por_hoja * fanout ** (niveles - 1)} ≥ {filas}.",
            f"with {niveles - 1} levels, the most rows indexable would be {por_hoja} × {fanout}^{niveles - 2} = {por_hoja * fanout ** (niveles - 2)} < {filas}; "
            f"with {niveles}, {por_hoja} × {fanout}^{niveles - 1} = {por_hoja * fanout ** (niveles - 1)} ≥ {filas}.",
        ) if niveles >= 2 else t(idioma, "todas las filas caben en una sola hoja, que hace de raíz.", "all rows fit in a single leaf, which acts as the root.")
        respuesta = niveles
    elif modo == "io_busqueda":
        agrupado = rng.random() < 0.5
        lecturas = niveles + (0 if agrupado else 1)
        tipo = t(idioma, "agrupado (clustered): las hojas contienen las filas", "clustered: the leaves hold the rows") if agrupado else t(idioma, "secundario: cada hoja apunta a la fila en el heap de la tabla", "secondary: each leaf points to the row in the table heap")
        pregunta = t(
            idioma,
            f"El índice es {tipo}. ¿Cuántas lecturas de página hacen falta, en el peor caso sin caché, para localizar una fila por su clave?",
            f"The index is {tipo}. How many page reads are needed, in the worst case with no cache, to locate one row by its key?",
        )
        lineas = [linea_fanout, linea_hoja, linea_hojas, *niveles_txt, t(idioma, f"Bajar de la raíz a la hoja cuesta una lectura por nivel: {niveles}.", f"Descending from the root to the leaf costs one read per level: {niveles}.")]
        if not agrupado:
            lineas.append(t(idioma, f"Más una lectura de la página del heap donde está la fila: {niveles} + 1 = {lecturas}.", f"Plus one read of the heap page holding the row: {niveles} + 1 = {lecturas}."))
        comprobacion = t(
            idioma,
            f"la raíz es 1 página, el nivel inferior tiene {por_nivel[-2] if niveles >= 2 else 1} y las hojas {por_nivel[0]}: cada nivel se visita una vez.",
            f"the root is 1 page, the level below has {por_nivel[-2] if niveles >= 2 else 1} and the leaves {por_nivel[0]}: each level is visited once.",
        )
        respuesta = lecturas
    else:
        fila_bytes = rng.choice((64, 96, 128, 160, 200, 256, 320, 400, 512))
        por_pagina = (pagina - cabecera) // fila_bytes
        paginas_tabla = -(-filas // por_pagina)
        _exigir((paginas_tabla - 1) * por_pagina < filas <= paginas_tabla * por_pagina, "btree: páginas de la tabla incoherentes")
        agrupado = False
        lecturas = niveles + 1
        pregunta = t(
            idioma,
            f"Cada fila de la tabla ocupa {fila_bytes} bytes en páginas de datos del mismo tamaño y cabecera. ¿Cuántas páginas más lee un escaneo completo "
            "de la tabla que una búsqueda puntual por el índice secundario (niveles del árbol más la página del heap)?",
            f"Each table row takes {fila_bytes} bytes in data pages of the same size and header. How many more pages does a full table scan "
            "read than a point lookup through the secondary index (tree levels plus the heap page)?",
        )
        lineas = [
            t(idioma, f"Filas por página de datos: ⌊{pagina - cabecera}/{fila_bytes}⌋ = {por_pagina}.", f"Rows per data page: ⌊{pagina - cabecera}/{fila_bytes}⌋ = {por_pagina}."),
            t(idioma, f"Páginas del escaneo completo: ⌈{filas}/{por_pagina}⌉ = {paginas_tabla}.", f"Full scan pages: ⌈{filas}/{por_pagina}⌉ = {paginas_tabla}."),
            linea_fanout,
            linea_hoja,
            linea_hojas,
            *niveles_txt,
            t(idioma, f"Búsqueda puntual: {niveles} niveles + 1 página del heap = {lecturas} lecturas.", f"Point lookup: {niveles} levels + 1 heap page = {lecturas} reads."),
            t(idioma, f"Diferencia: {paginas_tabla} − {lecturas} = {paginas_tabla - lecturas}.", f"Difference: {paginas_tabla} − {lecturas} = {paginas_tabla - lecturas}."),
        ]
        comprobacion = t(
            idioma,
            f"el escaneo lee {paginas_tabla} × {pagina} = {paginas_tabla * pagina} bytes, unas {paginas_tabla // max(1, lecturas)} veces lo que la búsqueda por índice.",
            f"the scan reads {paginas_tabla} × {pagina} = {paginas_tabla * pagina} bytes, about {paginas_tabla // max(1, lecturas)} times what the index lookup reads.",
        )
        respuesta = paginas_tabla - lecturas
        if respuesta <= 0:
            return None
    return Problema(f"{contexto} {pregunta}", _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(respuesta), "indices_btree")


# --- 73. Planificación de tiempo real (prioridad fija, Rate Monotonic) -------------------------------

PERIODOS_RT = (5, 8, 10, 12, 15, 20, 24, 25, 30, 40, 50, 60, 80, 100, 120)


def _tiempo_respuesta(indice: int, periodos: list[int], costes: list[int]) -> tuple[int | None, list[int]]:
    """Análisis de tiempo de respuesta (Joseph & Pandya) de la tarea `indice`; None si no converge dentro del periodo."""
    r = costes[indice]
    iteraciones = [r]
    while True:
        siguiente = costes[indice] + sum(-(-r // periodos[j]) * costes[j] for j in range(indice))
        if siguiente > periodos[indice]:
            return None, iteraciones
        if siguiente == r:
            return r, iteraciones
        r = siguiente
        iteraciones.append(r)


def _simular_prioridad_fija(indice: int, periodos: list[int], costes: list[int], horizonte: int) -> int | None:
    """Instante en que termina el primer trabajo de la tarea `indice` con todas liberadas en t = 0 (planificador expulsivo)."""
    restante = [0] * len(periodos)
    for tiempo in range(horizonte):
        for j, periodo in enumerate(periodos):
            if tiempo % periodo == 0:
                restante[j] += costes[j]
        for j in range(len(periodos)):
            if restante[j] > 0:
                restante[j] -= 1
                if j == indice and restante[j] == 0:
                    return tiempo + 1
                break
    return None


def planificacion_tiempo_real(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("utilizacion", "hiperperiodo", "instancias", "respuesta", "margen_rms"))
    n = rng.randint(3, 4)
    periodos = sorted(rng.sample(PERIODOS_RT, n))
    costes = [rng.randint(1, max(1, p // 4)) for p in periodos]
    utilizacion = sum(Fraction(c, p) for c, p in zip(costes, periodos))
    if utilizacion > 1 or utilizacion < Fraction(1, 4):
        return None
    hiperperiodo = math.lcm(*periodos)
    tabla = "\n".join(
        t(idioma, f"- τ{i + 1}: periodo {p}, cómputo {c}", f"- τ{i + 1}: period {p}, execution time {c}") for i, (p, c) in enumerate(zip(periodos, costes))
    )
    contexto = t(
        idioma,
        f"Un sistema de tiempo real ejecuta {n} tareas periódicas con plazo igual al periodo, planificadas con prioridad fija Rate Monotonic "
        f"(menor periodo, mayor prioridad), expulsivo, y todas se liberan por primera vez en t = 0. Tiempos en milisegundos:\n{tabla}",
        f"A real-time system runs {n} periodic tasks with deadline equal to period, scheduled with fixed-priority Rate Monotonic "
        f"(shorter period, higher priority), preemptive, and all first released at t = 0. Times in milliseconds:\n{tabla}",
    )
    terminos = " + ".join(f"{c}/{p}" for c, p in zip(costes, periodos))
    if modo == "utilizacion":
        respuesta = redondeo_seguro(utilizacion * 100, 1)
        if respuesta is None:
            return None
        por_hiperperiodo = sum(hiperperiodo // p * c for c, p in zip(costes, periodos))
        _exigir(Fraction(por_hiperperiodo, hiperperiodo) == utilizacion, "rt: la utilización por hiperperiodo discrepa")
        pregunta = t(idioma, "\n\n¿Cuál es la utilización total del procesador, en porcentaje con un decimal?", "\n\nWhat is the total processor utilization, as a percentage with one decimal?")
        lineas = [
            t(idioma, f"U = Σ Cᵢ/Tᵢ = {terminos}.", f"U = Σ Cᵢ/Tᵢ = {terminos}."),
            t(idioma, f"Con denominador común: U = {_num(utilizacion)} → {_num(utilizacion * 100)} % ≈ {respuesta} %.", f"With a common denominator: U = {_num(utilizacion)} → {_num(utilizacion * 100)} % ≈ {respuesta} %."),
        ]
        comprobacion = t(
            idioma,
            f"en un hiperperiodo de {hiperperiodo} ms la CPU trabaja {por_hiperperiodo} ms ({' + '.join(f'{hiperperiodo // p}×{c}' for c, p in zip(costes, periodos))}), y {por_hiperperiodo}/{hiperperiodo} = {_num(utilizacion)}.",
            f"in a hyperperiod of {hiperperiodo} ms the CPU works {por_hiperperiodo} ms ({' + '.join(f'{hiperperiodo // p}×{c}' for c, p in zip(costes, periodos))}), and {por_hiperperiodo}/{hiperperiodo} = {_num(utilizacion)}.",
        )
    elif modo == "hiperperiodo":
        candidato = periodos[-1]
        while any(candidato % p for p in periodos):
            candidato += periodos[-1]
        _exigir(candidato == hiperperiodo, "rt: el mcm por múltiplos discrepa de math.lcm")
        pregunta = t(idioma, "\n\n¿Cuál es el hiperperiodo (en ms), tras el cual el patrón de liberaciones se repite?", "\n\nWhat is the hyperperiod (in ms), after which the release pattern repeats?")
        factores = [f"{p} = {_factorizar(p)}" for p in periodos]
        lineas = [
            t(idioma, f"El hiperperiodo es el mínimo común múltiplo de los periodos. Factorizo: {'; '.join(factores)}.", f"The hyperperiod is the least common multiple of the periods. Factorize: {'; '.join(factores)}."),
            t(idioma, f"Tomo cada primo con su mayor exponente: mcm = {_factorizar(hiperperiodo)} = {hiperperiodo}.", f"Take each prime with its highest exponent: lcm = {_factorizar(hiperperiodo)} = {hiperperiodo}."),
        ]
        comprobacion = t(
            idioma,
            f"{hiperperiodo} es divisible por todos los periodos ({', '.join(f'{hiperperiodo}/{p} = {hiperperiodo // p}' for p in periodos)}) y es el primer múltiplo de {periodos[-1]} que lo cumple.",
            f"{hiperperiodo} is divisible by every period ({', '.join(f'{hiperperiodo}/{p} = {hiperperiodo // p}' for p in periodos)}) and is the first multiple of {periodos[-1]} that is.",
        )
        respuesta = str(hiperperiodo)
    elif modo == "instancias":
        por_tarea = [hiperperiodo // p for p in periodos]
        total = sum(por_tarea)
        liberaciones = sum(1 for p in periodos for tiempo in range(hiperperiodo) if tiempo % p == 0)
        _exigir(liberaciones == total, "rt: el recuento de liberaciones simulado discrepa")
        pregunta = t(idioma, "\n\n¿Cuántos trabajos (instancias de tarea) se liberan en total en un hiperperiodo?", "\n\nHow many jobs (task instances) are released in total during one hyperperiod?")
        lineas = [
            t(idioma, f"Hiperperiodo: mcm({', '.join(map(str, periodos))}) = {hiperperiodo} ms.", f"Hyperperiod: lcm({', '.join(map(str, periodos))}) = {hiperperiodo} ms."),
            t(idioma, f"Trabajos por tarea: {', '.join(f'τ{i + 1}: {hiperperiodo}/{p} = {k}' for i, (p, k) in enumerate(zip(periodos, por_tarea)))}.", f"Jobs per task: {', '.join(f'τ{i + 1}: {hiperperiodo}/{p} = {k}' for i, (p, k) in enumerate(zip(periodos, por_tarea)))}."),
            t(idioma, f"Total: {' + '.join(map(str, por_tarea))} = {total}.", f"Total: {' + '.join(map(str, por_tarea))} = {total}."),
        ]
        comprobacion = t(
            idioma,
            f"la demanda total es {sum(k * c for k, c in zip(por_tarea, costes))} ms de cómputo en {hiperperiodo} ms, es decir U = {_num(utilizacion)}.",
            f"the total demand is {sum(k * c for k, c in zip(por_tarea, costes))} ms of computation in {hiperperiodo} ms, that is U = {_num(utilizacion)}.",
        )
        respuesta = str(total)
    elif modo == "respuesta":
        indice = rng.randint(1, n - 1)
        r, iteraciones = _tiempo_respuesta(indice, periodos, costes)
        if r is None or r == costes[indice]:
            return None
        simulado = _simular_prioridad_fija(indice, periodos, costes, periodos[indice])
        _exigir(simulado == r, f"rt: la simulación ({simulado}) discrepa del análisis ({r})")
        pregunta = t(
            idioma,
            f"\n\n¿Cuál es el tiempo de respuesta en el peor caso de τ{indice + 1} (en ms), según el análisis de tiempo de respuesta?",
            f"\n\nWhat is the worst-case response time of τ{indice + 1} (in ms), according to response-time analysis?",
        )
        lineas = [
            t(
                idioma,
                f"El peor caso de τ{indice + 1} ocurre en el instante crítico t = 0, con todas las tareas de mayor prioridad (τ1…τ{indice}) liberadas a la vez. "
                f"Itero R = C + Σ ⌈R/Tⱼ⌉·Cⱼ sobre las de mayor prioridad, empezando con R₀ = C = {costes[indice]}.",
                f"The worst case for τ{indice + 1} occurs at the critical instant t = 0, with all higher-priority tasks (τ1…τ{indice}) released together. "
                f"Iterate R = C + Σ ⌈R/Tⱼ⌉·Cⱼ over the higher-priority tasks, starting from R₀ = C = {costes[indice]}.",
            )
        ]
        for paso, actual in enumerate(iteraciones):
            interferencia = " + ".join(f"⌈{actual}/{periodos[j]}⌉·{costes[j]}" for j in range(indice))
            valor = costes[indice] + sum(-(-actual // periodos[j]) * costes[j] for j in range(indice))
            lineas.append(f"R{paso + 1} = {costes[indice]} + {interferencia} = {valor}" + ("" if valor != actual else t(idioma, " (converge).", " (converges).")))
        comprobacion = t(
            idioma,
            f"simulando el planificador desde t = 0, τ{indice + 1} termina su primer trabajo en t = {simulado} ms, dentro de su plazo de {periodos[indice]} ms.",
            f"simulating the scheduler from t = 0, τ{indice + 1} finishes its first job at t = {simulado} ms, within its {periodos[indice]} ms deadline.",
        )
        respuesta = str(r)
    else:
        cota = n * (2 ** (1 / n) - 1)
        cota_alt = n * (math.exp(math.log(2) / n) - 1)
        _exigir(abs(cota - cota_alt) < 1e-9, "rt: la cota de Liu y Layland discrepa entre dos cálculos")
        margen = Fraction(cota) * 100 - utilizacion * 100
        respuesta = redondeo_seguro(margen, 2)
        if respuesta is None or abs(margen) < Fraction(1, 2):
            return None
        pregunta = t(
            idioma,
            "\n\nLa cota de utilización de Liu y Layland garantiza la planificabilidad RM si U ≤ n(2^(1/n) − 1). ¿Cuántos puntos porcentuales "
            "quedan entre la cota y la utilización del sistema (cota − U, con dos decimales; negativo si la supera)?",
            "\n\nThe Liu and Layland utilization bound guarantees RM schedulability if U ≤ n(2^(1/n) − 1). How many percentage points "
            "lie between the bound and the system utilization (bound − U, two decimals; negative if U exceeds it)?",
        )
        lineas = [
            t(idioma, f"U = {terminos} = {_num(utilizacion)} = {_num(utilizacion * 100)} %.", f"U = {terminos} = {_num(utilizacion)} = {_num(utilizacion * 100)} %."),
            t(idioma, f"Cota para n = {n}: {n}·(2^(1/{n}) − 1) = {n}·({redondear(Fraction(2 ** (1 / n)), 4)} − 1) = {redondear(Fraction(cota), 4)} = {redondear(Fraction(cota) * 100, 2)} %.", f"Bound for n = {n}: {n}·(2^(1/{n}) − 1) = {n}·({redondear(Fraction(2 ** (1 / n)), 4)} − 1) = {redondear(Fraction(cota), 4)} = {redondear(Fraction(cota) * 100, 2)} %."),
            t(idioma, f"Margen: {redondear(Fraction(cota) * 100, 2)} − {_num(utilizacion * 100)} ≈ {respuesta} puntos.", f"Margin: {redondear(Fraction(cota) * 100, 2)} − {_num(utilizacion * 100)} ≈ {respuesta} points."),
        ]
        comprobacion = t(
            idioma,
            "la cota es suficiente pero no necesaria: superarla no implica perder plazos, solo que hace falta el análisis exacto de tiempo de respuesta."
            if margen < 0
            else f"al estar por debajo de la cota ({_num(utilizacion * 100)} % ≤ {redondear(Fraction(cota) * 100, 2)} %), las {n} tareas cumplen sus plazos sin más análisis.",
            "the bound is sufficient but not necessary: exceeding it does not imply missed deadlines, only that exact response-time analysis is needed."
            if margen < 0
            else f"being below the bound ({_num(utilizacion * 100)} % ≤ {redondear(Fraction(cota) * 100, 2)} %), the {n} tasks meet their deadlines without further analysis.",
        )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(contexto + pregunta, pasos, respuesta, "planificacion_tiempo_real")


def _factorizar(n: int) -> str:
    factores: list[str] = []
    resto, primo = n, 2
    while resto > 1:
        exponente = 0
        while resto % primo == 0:
            resto //= primo
            exponente += 1
        if exponente:
            factores.append(f"{primo}^{exponente}" if exponente > 1 else str(primo))
        primo += 1
    return "·".join(factores) or "1"


# --- 74. Grafos avanzados: árbol de expansión mínimo, ciclos, órdenes topológicos --------------------


def _kruskal(n: int, aristas: list[tuple[int, int, int]]) -> tuple[int, list[tuple[int, int, int]], list[tuple[int, int, int]]]:
    padre = list(range(n))

    def raiz(x: int) -> int:
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    peso, elegidas, rechazadas = 0, [], []
    for u, v, w in sorted(aristas, key=lambda a: (a[2], a[0], a[1])):
        ru, rv = raiz(u), raiz(v)
        if ru == rv:
            rechazadas.append((u, v, w))
        else:
            padre[ru] = rv
            elegidas.append((u, v, w))
            peso += w
    return peso, elegidas, rechazadas


def _prim(n: int, aristas: list[tuple[int, int, int]]) -> int:
    vecinos: dict[int, list[tuple[int, int]]] = {i: [] for i in range(n)}
    for u, v, w in aristas:
        vecinos[u].append((w, v))
        vecinos[v].append((w, u))
    visitados = {0}
    monticulo = sorted(vecinos[0])
    heapq.heapify(monticulo)
    peso = 0
    while monticulo and len(visitados) < n:
        w, v = heapq.heappop(monticulo)
        if v in visitados:
            continue
        visitados.add(v)
        peso += w
        for arista in vecinos[v]:
            if arista[1] not in visitados:
                heapq.heappush(monticulo, arista)
    return peso


def _grafos_mst(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(5, 7)
    aristas = _grafo_conexo(rng, n, rng.randint(3, 5), True)
    peso, elegidas, rechazadas = _kruskal(n, aristas)
    _exigir(peso == _prim(n, aristas), "mst: Kruskal y Prim discrepan")
    if not rechazadas:
        return None
    descripcion = ", ".join(f"{_letra(u)}-{_letra(v)} ({w})" for u, v, w in aristas)
    instruccion = t(
        idioma,
        f"Un grafo no dirigido tiene los nodos {', '.join(_letra(i) for i in range(n))} y estas aristas con su peso: {descripcion}. "
        "¿Cuál es el peso total de su árbol de expansión mínimo?",
        f"An undirected graph has nodes {', '.join(_letra(i) for i in range(n))} and these weighted edges: {descripcion}. "
        "What is the total weight of its minimum spanning tree?",
    )
    orden = sorted(aristas, key=lambda a: (a[2], a[0], a[1]))
    lineas = [
        t(
            idioma,
            f"Kruskal: ordeno las aristas por peso ({', '.join(f'{_letra(u)}-{_letra(v)} {w}' for u, v, w in orden)}) y acepto cada una si no cierra un ciclo.",
            f"Kruskal: sort the edges by weight ({', '.join(f'{_letra(u)}-{_letra(v)} {w}' for u, v, w in orden)}) and accept each one unless it closes a cycle.",
        )
    ]
    acumulado = 0
    for u, v, w in orden:
        if (u, v, w) in elegidas:
            acumulado += w
            lineas.append(t(idioma, f"{_letra(u)}-{_letra(v)} ({w}): une dos componentes, la tomo; acumulado {acumulado}.", f"{_letra(u)}-{_letra(v)} ({w}): joins two components, take it; running total {acumulado}."))
        else:
            lineas.append(t(idioma, f"{_letra(u)}-{_letra(v)} ({w}): cerraría un ciclo, la descarto.", f"{_letra(u)}-{_letra(v)} ({w}): would close a cycle, skip it."))
    lineas.append(t(idioma, f"Con {n - 1} aristas el árbol está completo: peso {peso}.", f"With {n - 1} edges the tree is complete: weight {peso}."))
    comprobacion = t(
        idioma,
        f"Prim desde {_letra(0)}, añadiendo siempre la arista más barata que sale del árbol, también suma {peso}; y el árbol tiene {len(elegidas)} = n − 1 aristas.",
        f"Prim from {_letra(0)}, always adding the cheapest edge leaving the tree, also totals {peso}; and the tree has {len(elegidas)} = n − 1 edges.",
    )
    _exigir(len(elegidas) == n - 1, "mst: el árbol no tiene n − 1 aristas")
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(peso), "grafos_avanzados")


def _grafos_ciclos(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(5, 8)
    aristas = _grafo_conexo(rng, n, rng.randint(2, 6), False)
    m = len(aristas)
    independientes = m - n + 1
    _, _, rechazadas = _kruskal(n, aristas)
    _exigir(len(rechazadas) == independientes, "ciclos: las aristas rechazadas por Kruskal no coinciden con m − n + 1")
    if independientes < 2:
        return None
    descripcion = ", ".join(f"{_letra(u)}-{_letra(v)}" for u, v, _ in aristas)
    instruccion = t(
        idioma,
        f"Un grafo conexo no dirigido tiene {n} nodos ({', '.join(_letra(i) for i in range(n))}) y estas {m} aristas: {descripcion}. "
        "¿Cuántas aristas, como mínimo, hay que quitar para que no quede ningún ciclo (es decir, cuántos ciclos independientes tiene)?",
        f"A connected undirected graph has {n} nodes ({', '.join(_letra(i) for i in range(n))}) and these {m} edges: {descripcion}. "
        "What is the minimum number of edges to remove so that no cycle remains (that is, how many independent cycles does it have)?",
    )
    lineas = [
        t(idioma, f"Un árbol de expansión de {n} nodos tiene exactamente n − 1 = {n - 1} aristas y ningún ciclo.", f"A spanning tree on {n} nodes has exactly n − 1 = {n - 1} edges and no cycles."),
        t(idioma, f"Cada arista de más cierra un ciclo independiente: m − (n − 1) = {m} − {n - 1} = {independientes}.", f"Each extra edge closes one independent cycle: m − (n − 1) = {m} − {n - 1} = {independientes}."),
        t(idioma, f"Quitando esas {independientes} aristas (una por ciclo) queda un árbol; con menos, alguna arista sobrante seguiría cerrando un ciclo.", f"Removing those {independientes} edges (one per cycle) leaves a tree; with fewer, some extra edge would still close a cycle."),
    ]
    comprobacion = t(
        idioma,
        f"Kruskal sobre el grafo descarta exactamente {len(rechazadas)} aristas por cerrar ciclo ({', '.join(f'{_letra(u)}-{_letra(v)}' for u, v, _ in rechazadas)}).",
        f"Kruskal on the graph discards exactly {len(rechazadas)} edges for closing a cycle ({', '.join(f'{_letra(u)}-{_letra(v)}' for u, v, _ in rechazadas)}).",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(independientes), "grafos_avanzados")


def _ordenes_topologicos(n: int, aristas: list[tuple[int, int]]) -> int:
    """Número de extensiones lineales por programación dinámica sobre subconjuntos."""
    predecesores = [0] * n
    for u, v in aristas:
        predecesores[v] |= 1 << u
    formas = {0: 1}
    for mascara in range(1 << n):
        if mascara not in formas:
            continue
        for v in range(n):
            if not mascara >> v & 1 and predecesores[v] & mascara == predecesores[v]:
                formas[mascara | 1 << v] = formas.get(mascara | 1 << v, 0) + formas[mascara]
    return formas.get((1 << n) - 1, 0)


def _grafos_topologico(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(5, 6)
    orden = list(range(n))
    rng.shuffle(orden)
    posibles = [(orden[i], orden[j]) for i in range(n) for j in range(i + 1, n)]
    aristas = rng.sample(posibles, rng.randint(n - 1, n + 2))
    cuenta = _ordenes_topologicos(n, aristas)
    if not 2 <= cuenta <= 60:
        return None
    por_fuerza_bruta = sum(
        1 for permutacion in itertools.permutations(range(n)) if all(permutacion.index(u) < permutacion.index(v) for u, v in aristas)
    )
    _exigir(por_fuerza_bruta == cuenta, "topológico: la fuerza bruta discrepa de la programación dinámica")
    descripcion = ", ".join(f"{_letra(u)} → {_letra(v)}" for u, v in aristas)
    instruccion = t(
        idioma,
        f"Un sistema de construcción tiene {n} tareas ({', '.join(_letra(i) for i in range(n))}) y estas dependencias (X → Y significa que X debe terminar antes de empezar Y): {descripcion}. "
        "¿Cuántos órdenes de ejecución secuencial distintos respetan todas las dependencias?",
        f"A build system has {n} tasks ({', '.join(_letra(i) for i in range(n))}) and these dependencies (X → Y means X must finish before Y starts): {descripcion}. "
        "How many distinct sequential execution orders respect all the dependencies?",
    )
    entrada = [0] * n
    for _, v in aristas:
        entrada[v] += 1
    fuentes = [_letra(v) for v in range(n) if entrada[v] == 0]
    lineas = [
        t(
            idioma,
            f"Cuento las extensiones lineales del DAG: elijo en cada paso una tarea sin dependencias pendientes. Tareas iniciales posibles: {', '.join(fuentes)}.",
            f"Count the linear extensions of the DAG: at each step pick a task with no pending dependencies. Possible first tasks: {', '.join(fuentes)}.",
        ),
        t(
            idioma,
            "Programación dinámica sobre conjuntos de tareas ya ejecutadas: formas(S) = Σ formas(S − {v}) para cada v de S cuyos predecesores están todos en S − {v}; "
            f"formas(∅) = 1 y la respuesta es formas(todas) = {cuenta}.",
            "Dynamic programming over sets of finished tasks: ways(S) = Σ ways(S − {v}) for each v in S whose predecessors are all in S − {v}; "
            f"ways(∅) = 1 and the answer is ways(all) = {cuenta}.",
        ),
    ]
    comprobacion = t(
        idioma,
        f"de las {math.factorial(n)} permutaciones de {n} tareas, exactamente {por_fuerza_bruta} cumplen las {len(aristas)} restricciones al comprobarlas una a una.",
        f"of the {math.factorial(n)} permutations of {n} tasks, exactly {por_fuerza_bruta} satisfy the {len(aristas)} constraints when checked one by one.",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", str(cuenta), "grafos_avanzados")


def _grafos_grado(rng: random.Random, idioma: str) -> Problema | None:
    n = rng.randint(6, 8)
    aristas = _grafo_conexo(rng, n, rng.randint(3, 7), False)
    grados = [0] * n
    for u, v, _ in aristas:
        grados[u] += 1
        grados[v] += 1
    maximo = max(grados)
    candidatos = [v for v in range(n) if grados[v] == maximo]
    if len(candidatos) != 1:
        return None
    _exigir(sum(grados) == 2 * len(aristas), "grado: la suma de grados no es 2m")
    descripcion = ", ".join(f"{_letra(u)}-{_letra(v)}" for u, v, _ in aristas)
    instruccion = t(
        idioma,
        f"Un grafo no dirigido tiene las aristas {descripcion}. ¿Qué nodo tiene mayor grado? Responde con su letra en minúscula.",
        f"An undirected graph has the edges {descripcion}. Which node has the highest degree? Answer with its lowercase letter.",
    )
    lineas = [
        t(idioma, f"Grado de cada nodo (número de aristas incidentes): {', '.join(f'{_letra(v)} = {grados[v]}' for v in range(n))}.", f"Degree of each node (number of incident edges): {', '.join(f'{_letra(v)} = {grados[v]}' for v in range(n))}."),
        t(idioma, f"El máximo es {maximo}, solo en {_letra(candidatos[0])}.", f"The maximum is {maximo}, only at {_letra(candidatos[0])}."),
    ]
    comprobacion = t(
        idioma,
        f"la suma de grados es {sum(grados)} = 2 × {len(aristas)} aristas, como exige el lema del apretón de manos.",
        f"the degrees add up to {sum(grados)} = 2 × {len(aristas)} edges, as the handshake lemma requires.",
    )
    return Problema(instruccion, _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}", _letra(candidatos[0]).lower(), "grafos_avanzados")


def grafos_avanzados(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("mst", "ciclos", "topologico", "grado"))
    return {"mst": _grafos_mst, "ciclos": _grafos_ciclos, "topologico": _grafos_topologico, "grado": _grafos_grado}[modo](rng, idioma)


# --- 75. Presupuesto de error (SLO) -----------------------------------------------------------------

SLOS = ("99", "99.5", "99.9", "99.95", "99.99")
PERIODOS_SLO = {
    "es": ((7, "7 días"), (28, "28 días"), (30, "30 días"), (90, "90 días")),
    "en": ((7, "7 days"), (28, "28 days"), (30, "30 days"), (90, "90 days")),
}


def slo_presupuesto(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("presupuesto_minutos", "restante", "tasa_quemado", "fallos_permitidos"))
    slo_txt = rng.choice(SLOS)
    slo = Fraction(slo_txt) / 100
    permitido = 1 - slo
    indice = rng.randrange(4)
    dias, periodo_txt = PERIODOS_SLO[idioma][indice]
    minutos_periodo = dias * 24 * 60
    presupuesto = permitido * minutos_periodo
    _exigir(presupuesto == Fraction(dias * 86400) * permitido / 60, "slo: el presupuesto en minutos y en segundos discrepan")
    contexto = t(
        idioma,
        f"Un servicio tiene un SLO de disponibilidad del {slo_txt} % medido en ventanas de {periodo_txt}.",
        f"A service has an availability SLO of {slo_txt} % measured over {periodo_txt} windows.",
    )
    linea_permitido = t(
        idioma,
        f"Fracción de indisponibilidad permitida: 100 % − {slo_txt} % = {_num(permitido * 100)} % = {_num(permitido)}.",
        f"Allowed unavailability fraction: 100 % − {slo_txt} % = {_num(permitido * 100)} % = {_num(permitido)}.",
    )
    linea_presupuesto = t(
        idioma,
        f"Minutos de la ventana: {dias} × 24 × 60 = {minutos_periodo}. Presupuesto de error: {minutos_periodo} × {_num(permitido)} = {_num(presupuesto)} min.",
        f"Minutes in the window: {dias} × 24 × 60 = {minutos_periodo}. Error budget: {minutos_periodo} × {_num(permitido)} = {_num(presupuesto)} min.",
    )
    if modo == "presupuesto_minutos":
        respuesta = redondeo_seguro(presupuesto, 2)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuántos minutos de caída total admite el presupuesto de error en una ventana? Redondea a dos decimales.", "How many minutes of total downtime does the error budget allow per window? Round to two decimals.")
        lineas = [linea_permitido, linea_presupuesto]
        comprobacion = t(
            idioma,
            f"en segundos: {dias * 86400} × {_num(permitido)} = {_num(presupuesto * 60)} s, que son {_num(presupuesto)} min; y {_num(presupuesto)}/{minutos_periodo} = {_num(permitido)}.",
            f"in seconds: {dias * 86400} × {_num(permitido)} = {_num(presupuesto * 60)} s, which is {_num(presupuesto)} min; and {_num(presupuesto)}/{minutos_periodo} = {_num(permitido)}.",
        )
    elif modo == "restante":
        incidentes = [rng.randint(3, 60) for _ in range(rng.randint(2, 4))]
        consumido = sum(incidentes)
        restante = presupuesto - consumido
        respuesta = redondeo_seguro(restante, 2)
        if respuesta is None or abs(restante) < Fraction(1, 2):
            return None
        porcentaje = Fraction(consumido) / presupuesto * 100
        pregunta = t(
            idioma,
            f"En la ventana actual ha habido incidentes de {', '.join(map(str, incidentes))} minutos de caída total. ¿Cuántos minutos de presupuesto de error quedan? "
            "Redondea a dos decimales; si se ha agotado, responde con el valor negativo.",
            f"In the current window there were incidents of {', '.join(map(str, incidentes))} minutes of total downtime. How many minutes of error budget remain? "
            "Round to two decimals; if it is exhausted, answer with the negative value.",
        )
        lineas = [
            linea_permitido,
            linea_presupuesto,
            t(idioma, f"Consumido: {' + '.join(map(str, incidentes))} = {consumido} min.", f"Consumed: {' + '.join(map(str, incidentes))} = {consumido} min."),
            t(idioma, f"Restante: {_num(presupuesto)} − {consumido} = {_redondeado(restante, respuesta)} min.", f"Remaining: {_num(presupuesto)} − {consumido} = {_redondeado(restante, respuesta)} min."),
        ]
        comprobacion = t(
            idioma,
            f"se ha gastado el {redondear(porcentaje, 1)} % del presupuesto; " + ("supera el 100 %, coherente con un restante negativo." if restante < 0 else "queda por debajo del 100 %, coherente con un restante positivo."),
            f"{redondear(porcentaje, 1)} % of the budget has been spent; " + ("above 100 %, consistent with a negative remainder." if restante < 0 else "below 100 %, consistent with a positive remainder."),
        )
        _exigir((porcentaje > 100) == (restante < 0), "slo: el porcentaje consumido y el signo del restante no concuerdan")
    elif modo == "tasa_quemado":
        tasa_error = Fraction(rng.choice((1, 2, 3, 5, 8, 10, 15, 20, 25, 40, 50)), 1000)  # fracción de peticiones fallidas
        quemado = tasa_error / permitido
        if quemado < 1 or quemado > 60:
            return None
        horas_agotar = Fraction(dias * 24) / quemado
        respuesta = redondeo_seguro(horas_agotar, 2)
        if respuesta is None:
            return None
        pregunta = t(
            idioma,
            f"Ahora mismo falla el {_num(tasa_error * 100)} % de las peticiones de forma sostenida. Si se mantiene, ¿en cuántas horas se agota el presupuesto de error completo de la ventana? Redondea a dos decimales.",
            f"Right now {_num(tasa_error * 100)} % of requests are failing steadily. If that continues, in how many hours is the window's entire error budget exhausted? Round to two decimals.",
        )
        lineas = [
            linea_permitido,
            t(
                idioma,
                f"Tasa de quemado (burn rate) = error observado / error permitido = {_num(tasa_error)} / {_num(permitido)} = {_num(quemado)}: se consume presupuesto {_num(quemado)} veces más rápido de lo sostenible.",
                f"Burn rate = observed error / allowed error = {_num(tasa_error)} / {_num(permitido)} = {_num(quemado)}: budget is consumed {_num(quemado)} times faster than sustainable.",
            ),
            t(
                idioma,
                f"A ritmo 1 el presupuesto dura toda la ventana ({dias * 24} h); a ritmo {_num(quemado)} dura {dias * 24} / {_num(quemado)} = {_redondeado(horas_agotar, respuesta)} h.",
                f"At rate 1 the budget lasts the whole window ({dias * 24} h); at rate {_num(quemado)} it lasts {dias * 24} / {_num(quemado)} = {_redondeado(horas_agotar, respuesta)} h.",
            ),
        ]
        consumido_min = horas_agotar * 60 * tasa_error
        _exigir(consumido_min == presupuesto, "slo: el presupuesto consumido al agotarse no coincide con el presupuesto")
        comprobacion = t(
            idioma,
            f"en {_num(horas_agotar)} h con un {_num(tasa_error * 100)} % de fallos se acumulan {_num(horas_agotar)} × 60 × {_num(tasa_error)} = {_num(consumido_min)} minutos equivalentes de caída, exactamente el presupuesto de {_num(presupuesto)} min.",
            f"in {_num(horas_agotar)} h with {_num(tasa_error * 100)} % failures, {_num(horas_agotar)} × 60 × {_num(tasa_error)} = {_num(consumido_min)} equivalent minutes of downtime accumulate, exactly the {_num(presupuesto)} min budget.",
        )
    else:
        peticiones = rng.randint(1, 95) * 10 ** rng.randint(4, 6)
        fallos = math.floor(peticiones * permitido)
        if fallos < 1:
            return None
        _exigir(Fraction(peticiones - fallos, peticiones) >= slo > Fraction(peticiones - fallos - 1, peticiones), "slo: el máximo de fallos no acota el SLO")
        respuesta = str(fallos)
        pregunta = t(
            idioma,
            f"Si en la ventana se atienden {peticiones} peticiones, ¿cuántas pueden fallar como máximo sin incumplir el SLO (medido como fracción de peticiones correctas)?",
            f"If {peticiones} requests are served in the window, how many may fail at most without breaching the SLO (measured as the fraction of successful requests)?",
        )
        lineas = [
            linea_permitido,
            t(idioma, f"Fallos permitidos: ⌊{peticiones} × {_num(permitido)}⌋ = ⌊{_num(peticiones * permitido)}⌋ = {fallos}.", f"Allowed failures: ⌊{peticiones} × {_num(permitido)}⌋ = ⌊{_num(peticiones * permitido)}⌋ = {fallos}."),
        ]
        necesarias = math.ceil(peticiones * slo)
        _exigir(peticiones - fallos == necesarias, "slo: correctas necesarias y fallos permitidos no cuadran")
        comprobacion = t(
            idioma,
            f"el SLO exige al menos ⌈{peticiones} × {_num(slo)}⌉ = {necesarias} peticiones correctas; con {fallos} fallos quedan exactamente {necesarias}, y con {fallos + 1} quedarían {necesarias - 1}, una menos de las necesarias.",
            f"the SLO requires at least ⌈{peticiones} × {_num(slo)}⌉ = {necesarias} successful requests; with {fallos} failures exactly {necesarias} remain, and with {fallos + 1} only {necesarias - 1} would, one short.",
        )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(f"{contexto} {pregunta}", pasos, respuesta, "slo_presupuesto")


# --- 76. Recursos en Kubernetes ---------------------------------------------------------------------


def kubernetes_recursos(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("pods_por_nodo", "hpa_replicas", "rolling_update", "cpu_total", "pdb"))
    if modo == "pods_por_nodo":
        cpu_nodo = rng.choice((1900, 3800, 7800, 15800, 31600))
        mem_nodo = rng.choice((3500, 7200, 14800, 30000, 61000))
        cpu_pod = rng.choice((100, 200, 250, 500, 750, 1000, 1500))
        mem_pod = rng.choice((128, 256, 384, 512, 768, 1024, 2048))
        por_cpu, por_mem = cpu_nodo // cpu_pod, mem_nodo // mem_pod
        if por_cpu == por_mem:
            return None
        pods = min(por_cpu, por_mem)
        # Segundo camino: ir añadiendo pods hasta que un recurso no alcance.
        simulados = 0
        while (simulados + 1) * cpu_pod <= cpu_nodo and (simulados + 1) * mem_pod <= mem_nodo:
            simulados += 1
        _exigir(simulados == pods, "k8s: la simulación de pods por nodo discrepa")
        limitante = t(idioma, "la CPU", "CPU") if por_cpu < por_mem else t(idioma, "la memoria", "memory")
        instruccion = t(
            idioma,
            f"Un nodo de Kubernetes tiene {cpu_nodo}m de CPU y {mem_nodo} Mi de memoria asignables. Cada pod de un Deployment pide (requests) {cpu_pod}m de CPU y {mem_pod} Mi de memoria. "
            "¿Cuántos pods de ese Deployment puede programar el scheduler en el nodo como máximo?",
            f"A Kubernetes node has {cpu_nodo}m of CPU and {mem_nodo} Mi of memory allocatable. Each pod of a Deployment requests {cpu_pod}m of CPU and {mem_pod} Mi of memory. "
            "How many pods of that Deployment can the scheduler place on the node at most?",
        )
        lineas = [
            t(idioma, f"Por CPU: ⌊{cpu_nodo}/{cpu_pod}⌋ = {por_cpu} pods.", f"By CPU: ⌊{cpu_nodo}/{cpu_pod}⌋ = {por_cpu} pods."),
            t(idioma, f"Por memoria: ⌊{mem_nodo}/{mem_pod}⌋ = {por_mem} pods.", f"By memory: ⌊{mem_nodo}/{mem_pod}⌋ = {por_mem} pods."),
            t(idioma, f"El scheduler exige que quepan ambas requests: min({por_cpu}, {por_mem}) = {pods}; el recurso limitante es {limitante}.", f"The scheduler requires both requests to fit: min({por_cpu}, {por_mem}) = {pods}; the binding resource is {limitante}."),
        ]
        comprobacion = t(
            idioma,
            f"{pods} pods usan {pods * cpu_pod}m ≤ {cpu_nodo}m y {pods * mem_pod} Mi ≤ {mem_nodo} Mi; el pod {pods + 1} necesitaría {(pods + 1) * cpu_pod}m y {(pods + 1) * mem_pod} Mi, y al menos uno no cabe.",
            f"{pods} pods use {pods * cpu_pod}m ≤ {cpu_nodo}m and {pods * mem_pod} Mi ≤ {mem_nodo} Mi; pod {pods + 1} would need {(pods + 1) * cpu_pod}m and {(pods + 1) * mem_pod} Mi, and at least one does not fit.",
        )
        respuesta = str(pods)
    elif modo == "hpa_replicas":
        actuales = rng.randint(2, 12)
        objetivo = rng.choice((50, 60, 70, 75, 80))
        uso = rng.randint(20, 160)
        minimo, maximo = rng.choice((1, 2, 3)), rng.choice((10, 15, 20, 30))
        if uso == objetivo:
            return None
        bruto = Fraction(actuales * uso, objetivo)
        deseadas_sin_tope = math.ceil(bruto)
        deseadas = max(minimo, min(maximo, deseadas_sin_tope))
        acotado = deseadas != deseadas_sin_tope
        if not acotado:
            _exigir(Fraction(actuales * uso, deseadas) <= objetivo, "hpa: con las réplicas deseadas el uso previsto supera el objetivo")
            _exigir(deseadas == 1 or Fraction(actuales * uso, deseadas - 1) > objetivo, "hpa: con una réplica menos también se cumpliría el objetivo")
        instruccion = t(
            idioma,
            f"Un HorizontalPodAutoscaler apunta a un {objetivo} % de uso medio de CPU, con minReplicas = {minimo} y maxReplicas = {maximo}. El Deployment tiene {actuales} réplicas y el uso medio actual es del {uso} %. "
            "¿Cuántas réplicas pedirá el HPA (deseadas = ⌈actuales × uso/objetivo⌉, acotadas a los límites)?",
            f"A HorizontalPodAutoscaler targets {objetivo} % average CPU utilization, with minReplicas = {minimo} and maxReplicas = {maximo}. The Deployment has {actuales} replicas and the current average utilization is {uso} %. "
            "How many replicas will the HPA request (desired = ⌈current × utilization/target⌉, clamped to the limits)?",
        )
        lineas = [
            t(idioma, f"Cociente: {actuales} × {uso}/{objetivo} = {_num(bruto)}.", f"Ratio: {actuales} × {uso}/{objetivo} = {_num(bruto)}."),
            t(idioma, f"Redondeo hacia arriba: ⌈{_num(bruto)}⌉ = {deseadas_sin_tope}.", f"Round up: ⌈{_num(bruto)}⌉ = {deseadas_sin_tope}."),
            t(
                idioma,
                f"Límites [{minimo}, {maximo}]: " + (f"{deseadas_sin_tope} queda fuera, así que se acota a {deseadas}." if acotado else f"{deseadas_sin_tope} está dentro, se mantiene."),
                f"Limits [{minimo}, {maximo}]: " + (f"{deseadas_sin_tope} falls outside, so it is clamped to {deseadas}." if acotado else f"{deseadas_sin_tope} is within range, it stays."),
            ),
        ]
        previsto = Fraction(actuales * uso, deseadas)
        comprobacion = t(
            idioma,
            f"con {deseadas} réplicas el uso medio previsto sería {actuales} × {uso}/{deseadas} = {redondear(previsto, 1)} %"
            + (", dentro del objetivo; con una menos lo superaría." if not acotado else f"; el tope manda aunque quede {'por encima' if previsto > objetivo else 'por debajo'} del objetivo."),
            f"with {deseadas} replicas the expected average utilization would be {actuales} × {uso}/{deseadas} = {redondear(previsto, 1)} %"
            + (", within target; one fewer would exceed it." if not acotado else f"; the limit wins even though it stays {'above' if previsto > objetivo else 'below'} the target."),
        )
        respuesta = str(deseadas)
    elif modo == "rolling_update":
        replicas = rng.randint(3, 20)
        surge = rng.choice((10, 20, 25, 33, 50))
        indisponibles = rng.choice((0, 10, 20, 25, 33, 50))
        max_pods = replicas + math.ceil(Fraction(replicas * surge, 100))
        min_listos = replicas - math.floor(Fraction(replicas * indisponibles, 100))
        preguntar_max = rng.random() < 0.5
        _exigir(max_pods - replicas == -(-replicas * surge // 100), "rolling: el redondeo de maxSurge discrepa")
        _exigir(replicas - min_listos == replicas * indisponibles // 100, "rolling: el redondeo de maxUnavailable discrepa")
        instruccion = t(
            idioma,
            f"Un Deployment con {replicas} réplicas usa una estrategia RollingUpdate con maxSurge = {surge} % y maxUnavailable = {indisponibles} % (los porcentajes se aplican sobre las réplicas deseadas; maxSurge se redondea hacia arriba y maxUnavailable hacia abajo). "
            + ("¿Cuántos pods puede haber como máximo durante el despliegue?" if preguntar_max else "¿Cuántos pods deben estar disponibles como mínimo en todo momento durante el despliegue?"),
            f"A Deployment with {replicas} replicas uses a RollingUpdate strategy with maxSurge = {surge} % and maxUnavailable = {indisponibles} % (percentages apply to the desired replicas; maxSurge rounds up and maxUnavailable rounds down). "
            + ("What is the maximum number of pods that can exist during the rollout?" if preguntar_max else "What is the minimum number of pods that must be available at all times during the rollout?"),
        )
        lineas = [
            t(idioma, f"maxSurge: ⌈{replicas} × {surge} %⌉ = ⌈{_num(Fraction(replicas * surge, 100))}⌉ = {max_pods - replicas} pods extra → máximo {replicas} + {max_pods - replicas} = {max_pods}.", f"maxSurge: ⌈{replicas} × {surge} %⌉ = ⌈{_num(Fraction(replicas * surge, 100))}⌉ = {max_pods - replicas} extra pods → maximum {replicas} + {max_pods - replicas} = {max_pods}."),
            t(idioma, f"maxUnavailable: ⌊{replicas} × {indisponibles} %⌋ = ⌊{_num(Fraction(replicas * indisponibles, 100))}⌋ = {replicas - min_listos} → mínimo disponible {replicas} − {replicas - min_listos} = {min_listos}.", f"maxUnavailable: ⌊{replicas} × {indisponibles} %⌋ = ⌊{_num(Fraction(replicas * indisponibles, 100))}⌋ = {replicas - min_listos} → minimum available {replicas} − {replicas - min_listos} = {min_listos}."),
        ]
        comprobacion = t(
            idioma,
            f"el despliegue oscila entre {min_listos} pods listos y {max_pods} pods totales; si ambos valores se redondearan a 0, el despliegue no podría avanzar, y aquí {'maxSurge' if max_pods > replicas else 'maxUnavailable'} lo permite.",
            f"the rollout moves between {min_listos} ready pods and {max_pods} total pods; if both rounded to 0 the rollout could not progress, and here {'maxSurge' if max_pods > replicas else 'maxUnavailable'} allows it.",
        )
        respuesta = str(max_pods if preguntar_max else min_listos)
    elif modo == "cpu_total":
        replicas = rng.randint(2, 12)
        contenedores = [rng.choice((50, 100, 150, 200, 250, 300, 500, 750, 1000)) for _ in range(rng.randint(1, 3))]
        por_pod = sum(contenedores)
        total = replicas * por_pod
        cores = Fraction(total, 1000)
        respuesta = redondeo_seguro(cores, 3)
        if respuesta is None:
            return None
        _exigir(sum(replicas * c for c in contenedores) == total, "k8s: la suma de CPU por contenedor discrepa")
        detalle = ", ".join(f"{c}m" for c in contenedores)
        instruccion = t(
            idioma,
            f"Cada pod de un Deployment tiene {len(contenedores)} contenedor(es) con requests de CPU de {detalle}, y el Deployment tiene {replicas} réplicas. "
            "¿Cuántos núcleos de CPU reserva en total (1 núcleo = 1000m)? Responde en núcleos con hasta tres decimales.",
            f"Each pod of a Deployment has {len(contenedores)} container(s) with CPU requests of {detalle}, and the Deployment has {replicas} replicas. "
            "How many CPU cores does it reserve in total (1 core = 1000m)? Answer in cores with up to three decimals.",
        )
        lineas = [
            t(idioma, f"Por pod: {' + '.join(f'{c}m' for c in contenedores)} = {por_pod}m.", f"Per pod: {' + '.join(f'{c}m' for c in contenedores)} = {por_pod}m.")
            if len(contenedores) > 1
            else t(idioma, f"Por pod: {por_pod}m (un solo contenedor).", f"Per pod: {por_pod}m (a single container)."),
            t(idioma, f"Total: {replicas} × {por_pod}m = {total}m.", f"Total: {replicas} × {por_pod}m = {total}m."),
            t(idioma, f"En núcleos: {total}/1000 = {respuesta}.", f"In cores: {total}/1000 = {respuesta}."),
        ]
        comprobacion = t(
            idioma,
            f"sumando por contenedor en todas las réplicas: {' + '.join(f'{replicas}×{c}' for c in contenedores)} = {total}m, el mismo total.",
            f"adding per container across all replicas: {' + '.join(f'{replicas}×{c}' for c in contenedores)} = {total}m, the same total.",
        )
    else:
        replicas = rng.randint(3, 20)
        por_porcentaje = rng.random() < 0.5
        if por_porcentaje:
            minimo_pct = rng.choice((50, 60, 70, 75, 80, 90))
            min_disponibles = math.ceil(Fraction(replicas * minimo_pct, 100))
            texto_min = f"minAvailable = {minimo_pct} %"
        else:
            min_disponibles = rng.randint(1, replicas - 1)
            texto_min = f"minAvailable = {min_disponibles}"
        evictables = replicas - min_disponibles
        if evictables < 1:
            return None
        _exigir(replicas - evictables >= min_disponibles > replicas - evictables - 1, "pdb: el número de desalojables no respeta minAvailable")
        instruccion = t(
            idioma,
            f"Un PodDisruptionBudget con {texto_min} protege un Deployment de {replicas} réplicas, todas listas. ¿Cuántos pods puede desalojar a la vez una operación voluntaria "
            "(por ejemplo, vaciar nodos con drain) sin violar el presupuesto?" + (" Los porcentajes se redondean hacia arriba." if por_porcentaje else ""),
            f"A PodDisruptionBudget with {texto_min} protects a Deployment of {replicas} replicas, all ready. How many pods can a voluntary operation "
            "(for example, draining nodes) evict at the same time without violating the budget?" + (" Percentages round up." if por_porcentaje else ""),
        )
        lineas = []
        if por_porcentaje:
            lineas.append(t(idioma, f"minAvailable en pods: ⌈{replicas} × {minimo_pct} %⌉ = ⌈{_num(Fraction(replicas * minimo_pct, 100))}⌉ = {min_disponibles}.", f"minAvailable in pods: ⌈{replicas} × {minimo_pct} %⌉ = ⌈{_num(Fraction(replicas * minimo_pct, 100))}⌉ = {min_disponibles}."))
        lineas.append(t(idioma, f"Desalojables: {replicas} − {min_disponibles} = {evictables} (disruptionsAllowed).", f"Evictable: {replicas} − {min_disponibles} = {evictables} (disruptionsAllowed)."))
        comprobacion = t(
            idioma,
            f"tras desalojar {evictables} quedan {replicas - evictables} ≥ {min_disponibles} pods disponibles; desalojar {evictables + 1} dejaría {replicas - evictables - 1}, por debajo del mínimo.",
            f"after evicting {evictables}, {replicas - evictables} ≥ {min_disponibles} pods remain available; evicting {evictables + 1} would leave {replicas - evictables - 1}, below the minimum.",
        )
        respuesta = str(evictables)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "kubernetes_recursos")


# --- 77. Vector dinámico (crecimiento amortizado) ---------------------------------------------------


def _simular_vector(n: int, inicial: int, factor_texto: str) -> tuple[list[int], int]:
    """Capacidades alcanzadas al añadir n elementos uno a uno y total de elementos copiados en las realocaciones."""
    capacidades = [inicial]
    copiados = 0
    tamano = 0
    for _ in range(n):
        if tamano == capacidades[-1]:
            copiados += tamano
            nueva = capacidades[-1] * 2 if factor_texto == "2" else capacidades[-1] + capacidades[-1] // 2
            capacidades.append(max(nueva, capacidades[-1] + 1))
        tamano += 1
    return capacidades, copiados


def vector_dinamico(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("realocaciones", "copias", "capacidad_final", "desperdicio", "amortizado"))
    factor_texto = rng.choice(("2", "2", "1.5"))
    inicial = rng.choice((1, 2, 4, 8, 16)) if factor_texto == "2" else rng.choice((4, 8, 10, 16))
    n = rng.randint(inicial + 1, 5000)
    capacidades, copiados = _simular_vector(n, inicial, factor_texto)
    realocaciones = len(capacidades) - 1
    if realocaciones < 3:
        return None
    if factor_texto == "2":
        # Segundo camino: fórmula cerrada para el factor 2.
        k = 0
        while inicial * 2**k < n:
            k += 1
        _exigir(k == realocaciones, "vector: el número de duplicaciones por fórmula discrepa de la simulación")
        _exigir(copiados == inicial * (2**k - 1), "vector: las copias por fórmula discrepan de la simulación")
    else:
        # Segundo camino: recorrer capacidades sin simular elemento a elemento.
        cap, saltos, copias_alt = inicial, 0, 0
        while cap < n:
            copias_alt += cap
            cap += cap // 2
            saltos += 1
        _exigir(saltos == realocaciones and copias_alt == copiados, "vector: el recorrido por capacidades discrepa de la simulación")
    regla = t(
        idioma,
        f"Un vector dinámico empieza con capacidad {inicial} y, cuando está lleno y se añade otro elemento, reserva un bloque nuevo de capacidad "
        + ("doble" if factor_texto == "2" else "igual a la actual más la mitad (redondeando hacia abajo)")
        + f" y copia todos los elementos existentes. Se añaden {n} elementos uno a uno.",
        f"A dynamic array starts with capacity {inicial} and, when it is full and another element is appended, allocates a new block with "
        + ("double the capacity" if factor_texto == "2" else "capacity equal to the current one plus half of it (rounding down)")
        + f" and copies all existing elements. {n} elements are appended one at a time.",
    )
    secuencia = " → ".join(map(str, capacidades))
    linea_secuencia = t(
        idioma,
        f"Capacidades sucesivas (se amplía al intentar añadir el elemento capacidad + 1): {secuencia}; {realocaciones} realocaciones hasta que la capacidad alcanza o supera {n}.",
        f"Successive capacities (growth happens when appending element capacity + 1): {secuencia}; {realocaciones} reallocations until the capacity reaches or exceeds {n}.",
    )
    linea_copias = t(
        idioma,
        f"En cada realocación se copian los elementos que había (la capacidad anterior, que estaba llena): {' + '.join(map(str, capacidades[:-1]))} = {copiados}.",
        f"Each reallocation copies the elements present (the previous capacity, which was full): {' + '.join(map(str, capacidades[:-1]))} = {copiados}.",
    )
    if modo == "realocaciones":
        pregunta = t(idioma, "¿Cuántas realocaciones se producen en total?", "How many reallocations happen in total?")
        lineas = [linea_secuencia]
        comprobacion = t(
            idioma,
            f"la capacidad anterior a la última, {capacidades[-2]}, es menor que {n}, y la final, {capacidades[-1]}, es ≥ {n}: ni una realocación más ni una menos.",
            f"the second-to-last capacity, {capacidades[-2]}, is below {n}, and the final one, {capacidades[-1]}, is ≥ {n}: not one reallocation more or less.",
        )
        respuesta = str(realocaciones)
    elif modo == "copias":
        pregunta = t(idioma, "¿Cuántos elementos se copian en total a lo largo de todas las realocaciones?", "How many elements are copied in total across all reallocations?")
        lineas = [linea_secuencia, linea_copias]
        comprobacion = t(
            idioma,
            (f"con factor 2 la suma es geométrica: {inicial} × (2^{realocaciones} − 1) = {copiados}, menos que {capacidades[-1]}, la capacidad final." if factor_texto == "2" else f"las copias totales ({copiados}) son menos de 3 veces n = {n}: el coste sigue siendo lineal en conjunto."),
            (f"with factor 2 the sum is geometric: {inicial} × (2^{realocaciones} − 1) = {copiados}, less than {capacidades[-1]}, the final capacity." if factor_texto == "2" else f"total copies ({copiados}) are below 3 × n = {n}: the overall cost stays linear."),
        )
        if factor_texto == "1.5":
            _exigir(copiados < 3 * n, "vector: las copias con factor 1.5 superan 3n")
        respuesta = str(copiados)
    elif modo == "capacidad_final":
        pregunta = t(idioma, "¿Cuál es la capacidad reservada al terminar?", "What is the reserved capacity at the end?")
        lineas = [linea_secuencia]
        comprobacion = t(
            idioma,
            f"{capacidades[-1]} ≥ {n} elementos almacenados y la capacidad anterior ({capacidades[-2]}) no bastaba.",
            f"{capacidades[-1]} ≥ {n} stored elements and the previous capacity ({capacidades[-2]}) was not enough.",
        )
        respuesta = str(capacidades[-1])
    elif modo == "desperdicio":
        pregunta = t(idioma, "¿Cuántas posiciones reservadas quedan sin usar al terminar?", "How many reserved slots remain unused at the end?")
        lineas = [linea_secuencia, t(idioma, f"Sin usar: {capacidades[-1]} − {n} = {capacidades[-1] - n}.", f"Unused: {capacidades[-1]} − {n} = {capacidades[-1] - n}.")]
        comprobacion = t(
            idioma,
            f"el desperdicio es el {redondear(Fraction((capacidades[-1] - n) * 100, capacidades[-1]), 1)} % de la capacidad, por debajo del máximo posible ({'50' if factor_texto == '2' else '33.3'} %) para este factor.",
            f"the waste is {redondear(Fraction((capacidades[-1] - n) * 100, capacidades[-1]), 1)} % of the capacity, below the maximum possible ({'50' if factor_texto == '2' else '33.3'} %) for this factor.",
        )
        respuesta = str(capacidades[-1] - n)
    else:
        media = Fraction(copiados, n)
        respuesta = redondeo_seguro(media, 3)
        if respuesta is None:
            return None
        pregunta = t(idioma, "¿Cuántas copias se hacen de media por elemento añadido (coste amortizado de las realocaciones)? Redondea a tres decimales.", "How many copies are made on average per appended element (amortized reallocation cost)? Round to three decimals.")
        lineas = [linea_secuencia, linea_copias, t(idioma, f"Media: {copiados}/{n} = {_redondeado(media, respuesta)}.", f"Average: {copiados}/{n} = {_redondeado(media, respuesta)}.")]
        comprobacion = t(
            idioma,
            f"está por debajo de {'2' if factor_texto == '2' else '3'}, la cota del coste amortizado para este factor (suma geométrica de las copias), aunque la última realocación copie {capacidades[-2]} elementos de golpe.",
            f"it stays below {'2' if factor_texto == '2' else '3'}, the amortized cost bound for this factor (geometric sum of the copies), even though the last reallocation copies {capacidades[-2]} elements at once.",
        )
        _exigir(media < (2 if factor_texto == "2" else 3), "vector: el coste amortizado supera su cota")
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(f"{regla} {pregunta}", pasos, respuesta, "vector_dinamico")


# --- 78. Ensamblador: traza de bucles en una ISA mínima ---------------------------------------------
#
# ISA de juguete: registros r0..r3 de 32 bits sin signo con aritmética exacta (los valores se mantienen
# pequeños), `mov`, `add`, `sub`, `shr`, `cmp`/`jg` y `jnz`. La semántica se describe en el enunciado.

DESCRIPCION_ISA = {
    "es": (
        "Semántica: `mov rX, v` copia v (registro o constante) en rX; `add`/`sub rX, v` suma o resta v a rX; `shr rX, 1` desplaza rX "
        "un bit a la derecha (división entera por 2); `jnz rX, etiqueta` salta si rX ≠ 0; `cmp rX, v` seguido de `jg etiqueta` salta si rX > v. "
        "Los registros empiezan en 0 y el programa termina al llegar a `halt`."
    ),
    "en": (
        "Semantics: `mov rX, v` copies v (register or constant) into rX; `add`/`sub rX, v` adds or subtracts v to rX; `shr rX, 1` shifts rX "
        "one bit to the right (integer division by 2); `jnz rX, label` jumps if rX ≠ 0; `cmp rX, v` followed by `jg label` jumps if rX > v. "
        "Registers start at 0 and the program ends when it reaches `halt`."
    ),
}


def _ejecutar_asm(programa: list[str]) -> tuple[dict[str, int], int]:
    """Ejecuta el programa y devuelve los registros finales y cuántas veces se tomó un salto."""
    etiquetas = {linea[:-1]: i for i, linea in enumerate(programa) if linea.endswith(":")}
    registros = {f"r{i}": 0 for i in range(4)}
    saltos = 0
    pc = 0
    bandera_mayor = False
    pasos = 0

    def valor(operando: str) -> int:
        return registros[operando] if operando in registros else int(operando)

    while True:
        pasos += 1
        _exigir(pasos < 200_000, "asm: el programa no termina")
        linea = programa[pc]
        if linea.endswith(":"):
            pc += 1
            continue
        op, *args = linea.replace(",", " ").split()
        if op == "halt":
            return registros, saltos
        if op == "mov":
            registros[args[0]] = valor(args[1])
        elif op == "add":
            registros[args[0]] += valor(args[1])
        elif op == "sub":
            registros[args[0]] -= valor(args[1])
        elif op == "shr":
            registros[args[0]] >>= 1
        elif op == "cmp":
            bandera_mayor = registros[args[0]] > valor(args[1])
        elif op == "jnz":
            if registros[args[0]] != 0:
                saltos += 1
                pc = etiquetas[args[1]]
                continue
        elif op == "jg":
            if bandera_mayor:
                saltos += 1
                pc = etiquetas[args[0]]
                continue
        else:
            raise GeneracionIncoherente(f"asm: instrucción desconocida {op}")
        pc += 1


def ensamblador(rng: random.Random, idioma: str) -> Problema | None:
    plantilla = rng.choice(("suma", "cuenta_atras", "duplicar", "bits", "producto", "fibonacci"))
    if plantilla == "suma":
        n = rng.randint(5, 60)
        programa = ["mov r0, 0", f"mov r1, {n}", "bucle:", "add r0, r1", "sub r1, 1", "jnz r1, bucle", "halt"]
        esperado = {"r0": n * (n + 1) // 2, "saltos": n - 1}
        registro = "r0"
        explicacion = t(
            idioma,
            f"Cada vuelta suma r1 a r0 y decrementa r1; r1 recorre {n}, {n - 1}, …, 1, así que r0 acumula {n} + {n - 1} + … + 1 = {n}·{n + 1}/2 = {esperado['r0']}. "
            f"El salto se toma mientras r1 ≠ 0 tras decrementar: {n - 1} veces (la última vuelta deja r1 = 0 y cae a `halt`).",
            f"Each iteration adds r1 to r0 and decrements r1; r1 runs through {n}, {n - 1}, …, 1, so r0 accumulates {n} + {n - 1} + … + 1 = {n}·{n + 1}/2 = {esperado['r0']}. "
            f"The jump is taken while r1 ≠ 0 after decrementing: {n - 1} times (the last iteration leaves r1 = 0 and falls through to `halt`).",
        )
    elif plantilla == "cuenta_atras":
        paso = rng.randint(2, 9)
        n = rng.randint(paso * 3 + 1, 200)
        if n % paso == 0:
            return None
        programa = [f"mov r1, {n}", "bucle:", f"sub r1, {paso}", "cmp r1, 0", "jg bucle", "halt"]
        vueltas = -(-n // paso)
        esperado = {"r1": n - paso * vueltas, "saltos": vueltas - 1}
        registro = "r1"
        explicacion = t(
            idioma,
            f"r1 baja de {paso} en {paso} desde {n} y el bucle sigue mientras r1 > 0: tras k restas vale {n} − {paso}k. Sigue siendo positivo para k < {n}/{paso} = {_num(Fraction(n, paso))}, "
            f"así que se ejecutan ⌈{n}/{paso}⌉ = {vueltas} restas y el valor final es {n} − {paso}·{vueltas} = {esperado['r1']} (negativo: no hay comprobación antes de restar). "
            f"El salto se toma {vueltas - 1} veces.",
            f"r1 goes down by {paso} from {n} and the loop continues while r1 > 0: after k subtractions it holds {n} − {paso}k. It stays positive for k < {n}/{paso} = {_num(Fraction(n, paso))}, "
            f"so ⌈{n}/{paso}⌉ = {vueltas} subtractions run and the final value is {n} − {paso}·{vueltas} = {esperado['r1']} (negative: there is no check before subtracting). "
            f"The jump is taken {vueltas - 1} times.",
        )
    elif plantilla == "duplicar":
        k = rng.randint(3, 20)
        programa = ["mov r0, 1", f"mov r1, {k}", "bucle:", "add r0, r0", "sub r1, 1", "jnz r1, bucle", "halt"]
        esperado = {"r0": 2**k, "saltos": k - 1}
        registro = "r0"
        explicacion = t(
            idioma,
            f"`add r0, r0` duplica r0 en cada vuelta y el bucle da {k} vueltas (r1 baja de {k} a 0), así que r0 = 2^{k} = {esperado['r0']}. El salto se toma {k - 1} veces.",
            f"`add r0, r0` doubles r0 every iteration and the loop runs {k} times (r1 goes from {k} down to 0), so r0 = 2^{k} = {esperado['r0']}. The jump is taken {k - 1} times.",
        )
    elif plantilla == "bits":
        n = rng.randint(17, 5000)
        programa = [f"mov r0, {n}", "mov r2, 0", "bucle:", "shr r0, 1", "add r2, 1", "jnz r0, bucle", "halt"]
        esperado = {"r2": n.bit_length(), "saltos": n.bit_length() - 1}
        registro = "r2"
        explicacion = t(
            idioma,
            f"Cada vuelta divide r0 entre 2 (descarta un bit) y cuenta en r2; el bucle acaba cuando r0 llega a 0, es decir, tras tantos desplazamientos como bits tiene {n}: "
            f"{n} = {_binario(n, n.bit_length())} en binario tiene {n.bit_length()} bits, así que r2 = {esperado['r2']} (equivale a ⌊log₂ {n}⌋ + 1). El salto se toma {esperado['saltos']} veces.",
            f"Each iteration halves r0 (dropping one bit) and counts in r2; the loop ends when r0 reaches 0, that is, after as many shifts as {n} has bits: "
            f"{n} = {_binario(n, n.bit_length())} in binary has {n.bit_length()} bits, so r2 = {esperado['r2']} (equal to ⌊log₂ {n}⌋ + 1). The jump is taken {esperado['saltos']} times.",
        )
    elif plantilla == "producto":
        a, b = rng.randint(3, 40), rng.randint(3, 25)
        programa = ["mov r0, 0", f"mov r1, {a}", f"mov r2, {b}", "bucle:", "add r0, r1", "sub r2, 1", "jnz r2, bucle", "halt"]
        esperado = {"r0": a * b, "saltos": b - 1}
        registro = "r0"
        explicacion = t(
            idioma,
            f"El bucle suma r1 = {a} a r0 una vez por vuelta y da {b} vueltas (r2 cuenta de {b} a 0): r0 = {a} × {b} = {a * b}, la multiplicación por sumas repetidas. El salto se toma {b - 1} veces.",
            f"The loop adds r1 = {a} to r0 once per iteration and runs {b} times (r2 counts from {b} down to 0): r0 = {a} × {b} = {a * b}, multiplication by repeated addition. The jump is taken {b - 1} times.",
        )
    else:
        n = rng.randint(4, 25)
        programa = ["mov r0, 0", "mov r1, 1", f"mov r2, {n}", "bucle:", "mov r3, r1", "add r1, r0", "mov r0, r3", "sub r2, 1", "jnz r2, bucle", "halt"]
        fib = [0, 1]
        for _ in range(n):
            fib.append(fib[-1] + fib[-2])
        esperado = {"r0": fib[n], "r1": fib[n + 1], "saltos": n - 1}
        registro = rng.choice(("r0", "r1"))
        explicacion = t(
            idioma,
            f"Cada vuelta hace (r0, r1) ← (r1, r0 + r1): es la recurrencia de Fibonacci. Partiendo de (0, 1), tras k vueltas r0 = F(k) y r1 = F(k+1). "
            f"Con {n} vueltas: r0 = F({n}) = {fib[n]} y r1 = F({n + 1}) = {fib[n + 1]}. El salto se toma {n - 1} veces.",
            f"Each iteration does (r0, r1) ← (r1, r0 + r1): the Fibonacci recurrence. Starting from (0, 1), after k iterations r0 = F(k) and r1 = F(k+1). "
            f"With {n} iterations: r0 = F({n}) = {fib[n]} and r1 = F({n + 1}) = {fib[n + 1]}. The jump is taken {n - 1} times.",
        )
    registros, saltos = _ejecutar_asm(programa)
    for nombre, valor_esperado in esperado.items():
        real = saltos if nombre == "saltos" else registros[nombre]
        _exigir(real == valor_esperado, f"asm {plantilla}: {nombre} simulado {real} ≠ previsto {valor_esperado}")
    preguntar_saltos = rng.random() < 0.3
    respuesta = str(saltos if preguntar_saltos else registros[registro])
    pregunta = t(
        idioma,
        "¿Cuántas veces se toma el salto condicional?" if preguntar_saltos else f"¿Qué valor tiene {registro} al llegar a `halt`?",
        "How many times is the conditional jump taken?" if preguntar_saltos else f"What is the value of {registro} when `halt` is reached?",
    )
    codigo = "\n".join(("    " + linea if not linea.endswith(":") else linea) for linea in programa)
    instruccion = f"{DESCRIPCION_ISA[idioma]}\n\n{_bloque(codigo, 'asm')}\n\n{pregunta}"
    primeras = []
    registros_traza = {f"r{i}": 0 for i in range(4)}
    # Traza de las dos primeras vueltas para los pasos (misma semántica, limitada).
    pc, vueltas, etiquetas = 0, 0, {linea[:-1]: i for i, linea in enumerate(programa) if linea.endswith(":")}
    bandera = False
    while vueltas < 2:
        linea = programa[pc]
        if linea.endswith(":"):
            pc += 1
            continue
        op, *args = linea.replace(",", " ").split()
        if op == "halt":
            break
        if op in ("jnz", "jg"):
            salta = registros_traza[args[0]] != 0 if op == "jnz" else bandera
            if salta:
                vueltas += 1
                estado = ", ".join(f"{r} = {v}" for r, v in registros_traza.items() if v or r == registro)
                primeras.append(t(idioma, f"Fin de la vuelta {vueltas}: {estado}.", f"End of iteration {vueltas}: {estado}."))
                pc = etiquetas[args[-1]]
                continue
            break
        val = (lambda o: registros_traza[o] if o in registros_traza else int(o))(args[1]) if len(args) > 1 else 0
        if op == "mov":
            registros_traza[args[0]] = val
        elif op == "add":
            registros_traza[args[0]] += val
        elif op == "sub":
            registros_traza[args[0]] -= val
        elif op == "shr":
            registros_traza[args[0]] >>= 1
        elif op == "cmp":
            bandera = registros_traza[args[0]] > val
        pc += 1
    lineas = [explicacion] + primeras
    comprobacion = t(
        idioma,
        f"simulando instrucción a instrucción hasta `halt`: {', '.join(f'{r} = {v}' for r, v in registros.items())}; saltos tomados: {saltos}.",
        f"simulating instruction by instruction until `halt`: {', '.join(f'{r} = {v}' for r, v in registros.items())}; jumps taken: {saltos}.",
    )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "ensamblador")


# --- 79. Códigos detectores y correctores de errores -------------------------------------------------


def _hamming74_codificar(datos: str) -> str:
    """Hamming(7,4) con paridad par; posiciones 1..7, paridades en 1, 2 y 4; datos en 3, 5, 6, 7."""
    d = [int(b) for b in datos]
    palabra = [0] * 8  # índice 1..7
    palabra[3], palabra[5], palabra[6], palabra[7] = d
    palabra[1] = palabra[3] ^ palabra[5] ^ palabra[7]
    palabra[2] = palabra[3] ^ palabra[6] ^ palabra[7]
    palabra[4] = palabra[5] ^ palabra[6] ^ palabra[7]
    return "".join(str(b) for b in palabra[1:])


def _sindrome74(palabra: str) -> int:
    bits = [0] + [int(b) for b in palabra]
    s1 = bits[1] ^ bits[3] ^ bits[5] ^ bits[7]
    s2 = bits[2] ^ bits[3] ^ bits[6] ^ bits[7]
    s4 = bits[4] ^ bits[5] ^ bits[6] ^ bits[7]
    return s1 + 2 * s2 + 4 * s4


def codigos_error(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("distancia", "capacidad", "paridad", "hamming_codificar", "hamming_corregir"))
    if modo == "distancia":
        longitud = rng.choice((8, 10, 12))
        a = rng.getrandbits(longitud)
        b = rng.getrandbits(longitud)
        if a == b:
            return None
        distancia = (a ^ b).bit_count()
        por_comparacion = sum(1 for x, y in zip(_binario(a, longitud), _binario(b, longitud)) if x != y)
        _exigir(distancia == por_comparacion, "hamming: popcount del XOR y comparación bit a bit discrepan")
        posiciones = [i + 1 for i, (x, y) in enumerate(zip(_binario(a, longitud), _binario(b, longitud))) if x != y]
        instruccion = t(
            idioma,
            f"¿Cuál es la distancia de Hamming entre las palabras binarias {_binario(a, longitud)} y {_binario(b, longitud)}?",
            f"What is the Hamming distance between the binary words {_binario(a, longitud)} and {_binario(b, longitud)}?",
        )
        lineas = [
            t(idioma, "La distancia de Hamming es el número de posiciones en que difieren.", "The Hamming distance is the number of positions where they differ."),
            t(idioma, f"XOR de ambas: {_binario(a ^ b, longitud)}; cada 1 marca una diferencia.", f"XOR of both: {_binario(a ^ b, longitud)}; each 1 marks a difference."),
            t(idioma, f"Unos en el XOR: {distancia} (posiciones {', '.join(map(str, posiciones))}, contando desde la izquierda).", f"Ones in the XOR: {distancia} (positions {', '.join(map(str, posiciones))}, counting from the left)."),
        ]
        comprobacion = t(
            idioma,
            f"comparando columna a columna se encuentran las mismas {por_comparacion} diferencias; las otras {longitud - distancia} posiciones coinciden.",
            f"comparing column by column finds the same {por_comparacion} differences; the other {longitud - distancia} positions match.",
        )
        respuesta = str(distancia)
    elif modo == "capacidad":
        d = rng.randint(3, 9)
        detecta, corrige = d - 1, (d - 1) // 2
        _exigir(2 * corrige + 1 <= d and 2 * (corrige + 1) + 1 > d, "códigos: la capacidad de corrección no es la máxima")
        pedir_correccion = rng.random() < 0.6
        instruccion = t(
            idioma,
            f"Un código de bloque tiene distancia mínima {d} entre palabras válidas. ¿Cuántos errores de bit por palabra puede {'corregir' if pedir_correccion else 'detectar'} con garantía?",
            f"A block code has minimum distance {d} between valid codewords. How many bit errors per word can it {'correct' if pedir_correccion else 'detect'} with certainty?",
        )
        lineas = [
            t(idioma, f"Detección: {d - 1} errores no pueden convertir una palabra válida en otra válida (haría falta cambiar al menos {d} bits), así que detecta hasta d − 1 = {detecta}.", f"Detection: {d - 1} errors cannot turn a valid word into another valid one (at least {d} bits would have to change), so it detects up to d − 1 = {detecta}."),
            t(idioma, f"Corrección: las esferas de radio t alrededor de las palabras válidas no deben solaparse, 2t + 1 ≤ d, luego t = ⌊(d − 1)/2⌋ = ⌊{d - 1}/2⌋ = {corrige}.", f"Correction: the radius-t spheres around valid words must not overlap, 2t + 1 ≤ d, hence t = ⌊(d − 1)/2⌋ = ⌊{d - 1}/2⌋ = {corrige}."),
        ]
        comprobacion = t(
            idioma,
            f"con t = {corrige + 1} errores, 2·{corrige + 1} + 1 = {2 * corrige + 3} > {d}: una palabra con {corrige + 1} errores podría estar igual de cerca de otra palabra válida.",
            f"with t = {corrige + 1} errors, 2·{corrige + 1} + 1 = {2 * corrige + 3} > {d}: a word with {corrige + 1} errors could be just as close to another valid word.",
        )
        respuesta = str(corrige if pedir_correccion else detecta)
    elif modo == "paridad":
        byte = rng.getrandbits(8)
        unos = byte.bit_count()
        par = rng.random() < 0.6
        bit = (unos % 2) if par else 1 - (unos % 2)
        _exigir((unos + bit) % 2 == (0 if par else 1), "paridad: el bit calculado no deja la paridad pedida")
        instruccion = t(
            idioma,
            f"¿Qué bit de paridad {'par' if par else 'impar'} hay que añadir al byte {_binario(byte, 8)} (0x{byte:02x})?",
            f"Which {'even' if par else 'odd'} parity bit must be appended to the byte {_binario(byte, 8)} (0x{byte:02x})?",
        )
        lineas = [
            t(idioma, f"Cuento los unos del byte: {unos}.", f"Count the ones in the byte: {unos}."),
            t(
                idioma,
                f"Paridad {'par' if par else 'impar'}: el total de unos (byte + bit) debe ser {'par' if par else 'impar'}; con {unos} unos el bit debe ser {bit}.",
                f"{'Even' if par else 'Odd'} parity: the total number of ones (byte + bit) must be {'even' if par else 'odd'}; with {unos} ones the bit must be {bit}.",
            ),
        ]
        comprobacion = t(
            idioma,
            f"{unos} + {bit} = {unos + bit}, que es {'par' if (unos + bit) % 2 == 0 else 'impar'}, como exige la paridad {'par' if par else 'impar'}.",
            f"{unos} + {bit} = {unos + bit}, which is {'even' if (unos + bit) % 2 == 0 else 'odd'}, as {'even' if par else 'odd'} parity requires.",
        )
        respuesta = str(bit)
    elif modo == "hamming_codificar":
        datos = _binario(rng.getrandbits(4), 4)
        palabra = _hamming74_codificar(datos)
        _exigir(_sindrome74(palabra) == 0, "hamming74: la palabra codificada tiene síndrome distinto de 0")
        _exigir(palabra[2] + palabra[4:] == datos, "hamming74: los bits de datos no están en 3, 5, 6, 7")
        d = datos
        instruccion = t(
            idioma,
            f"Codifica los 4 bits de datos {datos} con Hamming(7,4) de paridad par: los bits de datos van en las posiciones 3, 5, 6 y 7 (en ese orden) y los de paridad en 1, 2 y 4, "
            "donde p1 cubre las posiciones 3, 5, 7; p2 cubre 3, 6, 7; y p4 cubre 5, 6, 7. Escribe la palabra de 7 bits de la posición 1 a la 7.",
            f"Encode the 4 data bits {datos} with even-parity Hamming(7,4): data bits go in positions 3, 5, 6 and 7 (in that order) and parity bits in 1, 2 and 4, "
            "where p1 covers positions 3, 5, 7; p2 covers 3, 6, 7; and p4 covers 5, 6, 7. Write the 7-bit word from position 1 to 7.",
        )
        lineas = [
            t(idioma, f"Coloco los datos: d3 = {d[0]}, d5 = {d[1]}, d6 = {d[2]}, d7 = {d[3]}.", f"Place the data: d3 = {d[0]}, d5 = {d[1]}, d6 = {d[2]}, d7 = {d[3]}."),
            t(idioma, f"p1 = d3 ⊕ d5 ⊕ d7 = {d[0]} ⊕ {d[1]} ⊕ {d[3]} = {palabra[0]}.", f"p1 = d3 ⊕ d5 ⊕ d7 = {d[0]} ⊕ {d[1]} ⊕ {d[3]} = {palabra[0]}."),
            t(idioma, f"p2 = d3 ⊕ d6 ⊕ d7 = {d[0]} ⊕ {d[2]} ⊕ {d[3]} = {palabra[1]}.", f"p2 = d3 ⊕ d6 ⊕ d7 = {d[0]} ⊕ {d[2]} ⊕ {d[3]} = {palabra[1]}."),
            t(idioma, f"p4 = d5 ⊕ d6 ⊕ d7 = {d[1]} ⊕ {d[2]} ⊕ {d[3]} = {palabra[3]}.", f"p4 = d5 ⊕ d6 ⊕ d7 = {d[1]} ⊕ {d[2]} ⊕ {d[3]} = {palabra[3]}."),
            t(idioma, f"Palabra (posiciones 1-7): p1 p2 d3 p4 d5 d6 d7 = {palabra}.", f"Word (positions 1-7): p1 p2 d3 p4 d5 d6 d7 = {palabra}."),
        ]
        comprobacion = t(
            idioma,
            "los tres grupos de paridad (1,3,5,7), (2,3,6,7) y (4,5,6,7) tienen un número par de unos, así que el síndrome es 000.",
            "the three parity groups (1,3,5,7), (2,3,6,7) and (4,5,6,7) each have an even number of ones, so the syndrome is 000.",
        )
        respuesta = palabra
    else:
        datos = _binario(rng.getrandbits(4), 4)
        correcta = _hamming74_codificar(datos)
        posicion = rng.randint(1, 7)
        bits = list(correcta)
        bits[posicion - 1] = "1" if bits[posicion - 1] == "0" else "0"
        recibida = "".join(bits)
        sindrome = _sindrome74(recibida)
        _exigir(sindrome == posicion, f"hamming74: el síndrome {sindrome} no señala la posición alterada {posicion}")
        bits_corregidos = list(recibida)
        bits_corregidos[sindrome - 1] = "1" if bits_corregidos[sindrome - 1] == "0" else "0"
        _exigir("".join(bits_corregidos) == correcta, "hamming74: corregir el bit señalado no recupera la palabra original")
        b = [0] + [int(x) for x in recibida]
        s1, s2, s4 = b[1] ^ b[3] ^ b[5] ^ b[7], b[2] ^ b[3] ^ b[6] ^ b[7], b[4] ^ b[5] ^ b[6] ^ b[7]
        instruccion = t(
            idioma,
            f"Se recibe la palabra Hamming(7,4) de paridad par {recibida} (posiciones 1 a 7; paridades en 1, 2 y 4 cubriendo {{3,5,7}}, {{3,6,7}} y {{5,6,7}} respectivamente) con exactamente un bit erróneo. "
            "¿En qué posición está el error?",
            f"The even-parity Hamming(7,4) word {recibida} is received (positions 1 to 7; parity bits at 1, 2 and 4 covering {{3,5,7}}, {{3,6,7}} and {{5,6,7}} respectively) with exactly one bit in error. "
            "Which position holds the error?",
        )
        lineas = [
            t(idioma, f"s1 = b1 ⊕ b3 ⊕ b5 ⊕ b7 = {b[1]} ⊕ {b[3]} ⊕ {b[5]} ⊕ {b[7]} = {s1}.", f"s1 = b1 ⊕ b3 ⊕ b5 ⊕ b7 = {b[1]} ⊕ {b[3]} ⊕ {b[5]} ⊕ {b[7]} = {s1}."),
            t(idioma, f"s2 = b2 ⊕ b3 ⊕ b6 ⊕ b7 = {b[2]} ⊕ {b[3]} ⊕ {b[6]} ⊕ {b[7]} = {s2}.", f"s2 = b2 ⊕ b3 ⊕ b6 ⊕ b7 = {b[2]} ⊕ {b[3]} ⊕ {b[6]} ⊕ {b[7]} = {s2}."),
            t(idioma, f"s4 = b4 ⊕ b5 ⊕ b6 ⊕ b7 = {b[4]} ⊕ {b[5]} ⊕ {b[6]} ⊕ {b[7]} = {s4}.", f"s4 = b4 ⊕ b5 ⊕ b6 ⊕ b7 = {b[4]} ⊕ {b[5]} ⊕ {b[6]} ⊕ {b[7]} = {s4}."),
            t(idioma, f"Síndrome = s4 s2 s1 = {s4}{s2}{s1} en binario = {sindrome}: la posición del bit erróneo.", f"Syndrome = s4 s2 s1 = {s4}{s2}{s1} in binary = {sindrome}: the position of the wrong bit."),
        ]
        comprobacion = t(
            idioma,
            f"invirtiendo el bit {sindrome} queda {correcta}, cuyos tres grupos de paridad son pares (síndrome 000); los datos recuperados son {datos}.",
            f"flipping bit {sindrome} gives {correcta}, whose three parity groups are even (syndrome 000); the recovered data bits are {datos}.",
        )
        respuesta = str(posicion)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "codigos_error")


# --- 80. Colas de mensajes (particiones, consumidores, lag, retención) ---------------------------------


def colas_mensajes(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("reparto", "ociosos", "recuperacion", "retencion", "particiones_necesarias"))
    if modo == "reparto":
        particiones = rng.randint(5, 48)
        consumidores = rng.randint(2, particiones - 1)
        if particiones % consumidores == 0:
            return None
        maximo, minimo = -(-particiones // consumidores), particiones // consumidores
        con_extra = particiones % consumidores
        # Segundo camino: asignación round-robin real.
        asignadas = [0] * consumidores
        for p in range(particiones):
            asignadas[p % consumidores] += 1
        _exigir(max(asignadas) == maximo and min(asignadas) == minimo and asignadas.count(maximo) == con_extra, "kafka: el reparto round-robin discrepa")
        pedir = rng.choice(("maximo", "minimo", "con_extra"))
        pregunta = {
            "maximo": t(idioma, "¿Cuántas particiones consume el consumidor más cargado?", "How many partitions does the busiest consumer handle?"),
            "minimo": t(idioma, "¿Cuántas particiones consume el consumidor menos cargado?", "How many partitions does the least loaded consumer handle?"),
            "con_extra": t(idioma, "¿Cuántos consumidores reciben una partición más que los demás?", "How many consumers receive one partition more than the others?"),
        }[pedir]
        instruccion = t(
            idioma,
            f"Un topic tiene {particiones} particiones y un grupo de consumidores con {consumidores} miembros; el asignador reparte las particiones lo más equitativamente posible (cada partición a un solo consumidor). {pregunta}",
            f"A topic has {particiones} partitions and a consumer group with {consumidores} members; the assignor distributes partitions as evenly as possible (each partition to exactly one consumer). {pregunta}",
        )
        lineas = [
            t(idioma, f"División: {particiones} = {consumidores} × {minimo} + {con_extra}.", f"Division: {particiones} = {consumidores} × {minimo} + {con_extra}."),
            t(idioma, f"Todos reciben al menos {minimo}; las {con_extra} particiones sobrantes van una a cada uno de {con_extra} consumidores, que quedan con {maximo}.", f"Everyone gets at least {minimo}; the {con_extra} leftover partitions go one each to {con_extra} consumers, who end up with {maximo}."),
        ]
        comprobacion = t(
            idioma,
            f"{con_extra} × {maximo} + {consumidores - con_extra} × {minimo} = {con_extra * maximo + (consumidores - con_extra) * minimo} = {particiones} particiones, todas asignadas.",
            f"{con_extra} × {maximo} + {consumidores - con_extra} × {minimo} = {con_extra * maximo + (consumidores - con_extra) * minimo} = {particiones} partitions, all assigned.",
        )
        respuesta = str({"maximo": maximo, "minimo": minimo, "con_extra": con_extra}[pedir])
    elif modo == "ociosos":
        particiones = rng.randint(2, 24)
        consumidores = particiones + rng.randint(1, 12)
        ociosos = consumidores - particiones
        asignadas = [0] * consumidores
        for p in range(particiones):
            asignadas[p % consumidores] += 1
        _exigir(asignadas.count(0) == ociosos, "kafka: los consumidores sin partición discrepan")
        instruccion = t(
            idioma,
            f"Un topic tiene {particiones} particiones y el grupo de consumidores crece hasta {consumidores} instancias. ¿Cuántas instancias quedan sin ninguna partición asignada (ociosas)?",
            f"A topic has {particiones} partitions and the consumer group grows to {consumidores} instances. How many instances end up with no partition assigned (idle)?",
        )
        lineas = [
            t(idioma, "Una partición solo puede ser leída por un consumidor del grupo a la vez, así que el paralelismo máximo es el número de particiones.", "A partition can be read by only one consumer of the group at a time, so the maximum parallelism is the number of partitions."),
            t(idioma, f"Consumidores con trabajo: {particiones}; ociosos: {consumidores} − {particiones} = {ociosos}.", f"Consumers with work: {particiones}; idle: {consumidores} − {particiones} = {ociosos}."),
        ]
        comprobacion = t(
            idioma,
            f"añadir consumidores por encima de {particiones} no aumenta el caudal; habría que crear más particiones para aprovechar las {ociosos} instancias.",
            f"adding consumers beyond {particiones} does not increase throughput; more partitions would be needed to use the {ociosos} instances.",
        )
        respuesta = str(ociosos)
    elif modo == "recuperacion":
        produccion = rng.randint(200, 5000)
        consumo = produccion + rng.randint(100, 4000)
        lag = rng.randint(50, 900) * 1000
        segundos = Fraction(lag, consumo - produccion)
        respuesta = redondeo_seguro(segundos / 60, 2)
        if respuesta is None:
            return None
        _exigir(lag + produccion * segundos - consumo * segundos == 0, "kafka: el lag no se anula en el tiempo calculado")
        instruccion = t(
            idioma,
            f"Un grupo de consumidores acumula un retraso (lag) de {lag} mensajes. Los productores escriben {produccion} mensajes/s de forma sostenida y el grupo, ya recuperado, procesa como máximo {consumo} mensajes/s. "
            "¿Cuántos minutos tarda en eliminar el retraso? Redondea a dos decimales.",
            f"A consumer group has a lag of {lag} messages. Producers write {produccion} messages/s steadily and the group, now healthy, processes at most {consumo} messages/s. "
            "How many minutes does it take to clear the lag? Round to two decimals.",
        )
        lineas = [
            t(idioma, f"El lag baja a ritmo neto consumo − producción = {consumo} − {produccion} = {consumo - produccion} mensajes/s.", f"The lag shrinks at the net rate consume − produce = {consumo} − {produccion} = {consumo - produccion} messages/s."),
            t(idioma, f"Tiempo: {lag} / {consumo - produccion} = {_num(segundos)} s = {_redondeado(segundos / 60, respuesta)} min.", f"Time: {lag} / {consumo - produccion} = {_num(segundos)} s = {_redondeado(segundos / 60, respuesta)} min."),
        ]
        comprobacion = t(
            idioma,
            f"en {_num(segundos)} s llegan {produccion} × {_num(segundos)} = {_num(produccion * segundos)} mensajes nuevos y se procesan {consumo} × {_num(segundos)} = {_num(consumo * segundos)}: la diferencia es exactamente el lag inicial de {lag}.",
            f"in {_num(segundos)} s, {produccion} × {_num(segundos)} = {_num(produccion * segundos)} new messages arrive and {consumo} × {_num(segundos)} = {_num(consumo * segundos)} are processed: the difference is exactly the initial lag of {lag}.",
        )
    elif modo == "retencion":
        mensajes = rng.randint(50, 4000)
        tamano = rng.choice((200, 256, 512, 800, 1024, 1500, 2048))
        dias = rng.choice((1, 3, 7, 14, 30))
        bytes_dia = mensajes * tamano * 86400
        total = bytes_dia * dias
        gb = Fraction(total, 10**9)
        respuesta = redondeo_seguro(gb, 2)
        if respuesta is None:
            return None
        _exigir(total == mensajes * tamano * 86400 * dias, "kafka: el total de retención no cuadra")
        plazo = t(idioma, f"{dias} día" if dias == 1 else f"{dias} días", f"{dias} day" if dias == 1 else f"{dias} days")
        instruccion = t(
            idioma,
            f"Un topic recibe de media {mensajes} mensajes/s de {tamano} bytes cada uno (sin compresión ni réplicas) y conserva los datos {plazo}. "
            "¿Cuántos GB (10⁹ bytes) de disco ocupa como máximo la retención? Redondea a dos decimales.",
            f"A topic receives on average {mensajes} messages/s of {tamano} bytes each (no compression or replicas) and retains data for {plazo}. "
            "How many GB (10⁹ bytes) of disk does the retention occupy at most? Round to two decimals.",
        )
        lineas = [
            t(idioma, f"Bytes por segundo: {mensajes} × {tamano} = {mensajes * tamano}.", f"Bytes per second: {mensajes} × {tamano} = {mensajes * tamano}."),
            t(idioma, f"Por día: {mensajes * tamano} × 86400 = {bytes_dia} bytes.", f"Per day: {mensajes * tamano} × 86400 = {bytes_dia} bytes."),
            t(idioma, f"Retención de {dias} días: {bytes_dia} × {dias} = {total} bytes = {_redondeado(gb, respuesta)} GB.", f"{dias}-day retention: {bytes_dia} × {dias} = {total} bytes = {_redondeado(gb, respuesta)} GB."),
        ]
        comprobacion = t(
            idioma,
            f"son {_num(Fraction(total, 2**30))} GiB; con factor de réplica 3 el clúster necesitaría el triple, {_num(gb * 3)} GB.",
            f"that is {_num(Fraction(total, 2**30))} GiB; with replication factor 3 the cluster would need three times as much, {_num(gb * 3)} GB.",
        )
    else:
        objetivo = rng.randint(20, 400) * 1000
        por_particion = rng.choice((5000, 8000, 10000, 12000, 15000, 20000, 25000))
        replicas = rng.choice((1, 2, 3))
        particiones = -(-objetivo // por_particion)
        if objetivo % por_particion == 0:
            return None
        total = particiones * replicas
        _exigir((particiones - 1) * por_particion < objetivo <= particiones * por_particion, "kafka: las particiones no acotan el caudal")
        pedir_total = replicas > 1 and rng.random() < 0.5
        instruccion = t(
            idioma,
            f"Hay que absorber {objetivo} mensajes/s en un topic cuyas particiones admiten como máximo {por_particion} mensajes/s cada una, con factor de réplica {replicas}. "
            + ("¿Cuántas réplicas de partición (líderes más seguidores) habrá en total en el clúster?" if pedir_total else "¿Cuántas particiones hacen falta como mínimo?"),
            f"A topic must absorb {objetivo} messages/s and each partition sustains at most {por_particion} messages/s, with replication factor {replicas}. "
            + ("How many partition replicas (leaders plus followers) will exist in total in the cluster?" if pedir_total else "What is the minimum number of partitions needed?"),
        )
        lineas = [
            t(idioma, f"Particiones: ⌈{objetivo}/{por_particion}⌉ = ⌈{_num(Fraction(objetivo, por_particion))}⌉ = {particiones}.", f"Partitions: ⌈{objetivo}/{por_particion}⌉ = ⌈{_num(Fraction(objetivo, por_particion))}⌉ = {particiones}."),
        ]
        if pedir_total:
            lineas.append(t(idioma, f"Cada partición se replica {replicas} veces: {particiones} × {replicas} = {total} réplicas en total.", f"Each partition is replicated {replicas} times: {particiones} × {replicas} = {total} replicas in total."))
        comprobacion = t(
            idioma,
            f"{particiones} particiones absorben hasta {particiones * por_particion} mensajes/s ≥ {objetivo}, mientras que {particiones - 1} solo llegarían a {(particiones - 1) * por_particion}.",
            f"{particiones} partitions absorb up to {particiones * por_particion} messages/s ≥ {objetivo}, whereas {particiones - 1} would only reach {(particiones - 1) * por_particion}.",
        )
        respuesta = str(total if pedir_total else particiones)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "colas_mensajes")


# --- 81. Precedencia de operadores -------------------------------------------------------------------

PRECEDENCIA_C = {"*": 5, "/": 5, "%": 5, "+": 4, "-": 4, "<<": 3, ">>": 3, "&": 2, "^": 1, "|": 0}
NOMBRE_OPERADOR = {
    "es": {"*": "multiplicación", "/": "división entera", "%": "módulo", "+": "suma", "-": "resta", "<<": "desplazamiento a la izquierda", ">>": "desplazamiento a la derecha", "&": "AND", "^": "XOR", "|": "OR"},
    "en": {"*": "multiplication", "/": "integer division", "%": "modulo", "+": "addition", "-": "subtraction", "<<": "left shift", ">>": "right shift", "&": "AND", "^": "XOR", "|": "OR"},
}


LIMITE_C = 1 << 31  # los valores intermedios se mantienen lejos del desbordamiento de 32 bits


def _aplicar(op: str, a: int, b: int) -> int:
    """Aplica el operador con semántica de C sobre enteros sin signo; ValueError si la instancia no es segura."""
    if a < 0 or b < 0 or (op in ("/", "%") and b == 0) or (op in ("<<", ">>") and b > 31):
        raise ValueError("operación fuera del dominio seguro")
    if op == "*":
        resultado = a * b
    elif op == "/":
        resultado = a // b
    elif op == "%":
        resultado = a % b
    elif op == "+":
        resultado = a + b
    elif op == "-":
        resultado = a - b
    elif op == "<<":
        resultado = a << b
    elif op == ">>":
        resultado = a >> b
    elif op == "&":
        resultado = a & b
    elif op == "^":
        resultado = a ^ b
    else:
        resultado = a | b
    if not 0 <= resultado < LIMITE_C:
        raise ValueError("resultado intermedio fuera de rango")
    return resultado


def _reducir_por_precedencia(operandos: list[int], operadores: list[str]) -> tuple[int, list[tuple[str, int, int, int, str]]]:
    """Evalúa izquierda a derecha dentro de cada nivel de precedencia y registra cada reducción (op, a, b, resultado, expresión restante)."""
    valores = list(operandos)
    ops = list(operadores)
    reducciones = []
    while ops:
        nivel = max(PRECEDENCIA_C[o] for o in ops)
        indice = next(i for i, o in enumerate(ops) if PRECEDENCIA_C[o] == nivel)
        a, b, op = valores[indice], valores[indice + 1], ops[indice]
        resultado = _aplicar(op, a, b)
        valores[indice : indice + 2] = [resultado]
        del ops[indice]
        restante = " ".join(str(v) if i % 2 == 0 else ops[i // 2] for i, v in enumerate([x for par in zip(valores, ops + [""]) for x in par][:-1]))
        reducciones.append((op, a, b, resultado, restante))
    return valores[0], reducciones


def precedencia_operadores(rng: random.Random, idioma: str) -> Problema | None:
    n_ops = rng.randint(3, 5)
    operadores = [rng.choice(tuple(PRECEDENCIA_C)) for _ in range(n_ops)]
    if len({PRECEDENCIA_C[o] for o in operadores}) < 2:
        return None
    operandos = []
    for i in range(n_ops + 1):
        anterior = operadores[i - 1] if i else None
        if anterior in ("<<", ">>"):
            operandos.append(rng.randint(1, 4))
        elif anterior in ("/", "%"):
            operandos.append(rng.randint(2, 9))
        else:
            operandos.append(rng.randint(1, 40))
    try:
        resultado, reducciones = _reducir_por_precedencia(operandos, operadores)
        izquierda_a_derecha = operandos[0]
        for op, b in zip(operadores, operandos[1:]):
            izquierda_a_derecha = _aplicar(op, izquierda_a_derecha, b)
    except ValueError:
        return None
    if resultado > 10**6:
        return None
    expresion = " ".join(str(v) if i % 2 == 0 else operadores[i // 2] for i, v in enumerate([x for par in zip(operandos, operadores + [""]) for x in par][:-1]))
    # Segundo camino: Python comparte precedencia y asociatividad con C para estos operadores sobre enteros no negativos.
    comprobado = eval(expresion.replace("/", "//"), {"__builtins__": {}})  # noqa: S307 - expresión generada por este módulo
    _exigir(comprobado == resultado, f"precedencia: {expresion} → {resultado} ≠ eval {comprobado}")
    if izquierda_a_derecha == resultado:
        return None
    instruccion = t(
        idioma,
        f"En C, con enteros sin signo, ¿cuánto vale la expresión `{expresion}`? Aplica la precedencia y la asociatividad del lenguaje (la división es entera).",
        f"In C, with unsigned integers, what is the value of the expression `{expresion}`? Apply the language's precedence and associativity (division is integer division).",
    )
    niveles_presentes = sorted({PRECEDENCIA_C[o] for o in operadores}, reverse=True)
    orden = " > ".join(", ".join(sorted({o for o in operadores if PRECEDENCIA_C[o] == n})) for n in niveles_presentes)
    lineas = [
        t(
            idioma,
            f"Precedencia de mayor a menor entre los operadores presentes: {orden} (multiplicativos > aditivos > desplazamientos > & > ^ > |); a igual nivel se evalúa de izquierda a derecha.",
            f"Precedence from highest to lowest among the operators present: {orden} (multiplicative > additive > shifts > & > ^ > |); at the same level, evaluate left to right.",
        )
    ]
    for op, a, b, valor, restante in reducciones:
        lineas.append(t(idioma, f"{NOMBRE_OPERADOR['es'][op]}: {a} {op} {b} = {valor} → `{restante}`.", f"{NOMBRE_OPERADOR['en'][op]}: {a} {op} {b} = {valor} → `{restante}`."))
    comprobacion = t(
        idioma,
        f"evaluar ingenuamente de izquierda a derecha daría {izquierda_a_derecha}, distinto de {resultado}: la precedencia cambia el resultado.",
        f"naively evaluating left to right would give {izquierda_a_derecha}, different from {resultado}: precedence changes the result.",
    )
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(resultado), "precedencia_operadores")


# --- 82. Autómatas finitos deterministas ------------------------------------------------------------


def _dfa_aleatorio(rng: random.Random, estados: int) -> tuple[dict[tuple[int, str], int], set[int]]:
    transiciones = {(q, s): rng.randrange(estados) for q in range(estados) for s in "ab"}
    aceptacion = set(rng.sample(range(estados), rng.randint(1, estados - 1)))
    return transiciones, aceptacion


def _dfa_ejecutar(transiciones: dict[tuple[int, str], int], cadena: str, inicio: int = 0) -> list[int]:
    camino = [inicio]
    for simbolo in cadena:
        camino.append(transiciones[(camino[-1], simbolo)])
    return camino


def _dfa_alcanzables(transiciones: dict[tuple[int, str], int], estados: int) -> set[int]:
    vistos, pendientes = {0}, [0]
    while pendientes:
        q = pendientes.pop()
        for s in "ab":
            destino = transiciones[(q, s)]
            if destino not in vistos:
                vistos.add(destino)
                pendientes.append(destino)
    return vistos


def _dfa_descripcion(transiciones: dict[tuple[int, str], int], aceptacion: set[int], estados: int, idioma: str) -> str:
    tabla = "; ".join(f"q{q} —{s}→ q{transiciones[(q, s)]}" for q in range(estados) for s in "ab")
    return t(
        idioma,
        f"Un autómata finito determinista tiene los estados q0…q{estados - 1}, alfabeto {{a, b}}, estado inicial q0 y estados de aceptación "
        f"{{{', '.join(f'q{q}' for q in sorted(aceptacion))}}}. Transiciones: {tabla}.",
        f"A deterministic finite automaton has states q0…q{estados - 1}, alphabet {{a, b}}, start state q0 and accepting states "
        f"{{{', '.join(f'q{q}' for q in sorted(aceptacion))}}}. Transitions: {tabla}.",
    )


def automatas(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("estado_final", "cuantas_acepta", "mas_corta", "alcanzables"))
    estados = rng.randint(3, 5) if modo != "alcanzables" else rng.randint(4, 6)
    transiciones, aceptacion = _dfa_aleatorio(rng, estados)
    alcanzables = _dfa_alcanzables(transiciones, estados)
    if modo == "mas_corta":
        # Para que la respuesta no sea trivial, los estados de aceptación se eligen entre los que están a distancia ≥ 2 de q0.
        distancia_bfs = {0: 0}
        pendientes = [0]
        while pendientes:
            q = pendientes.pop(0)
            for s in "ab":
                destino = transiciones[(q, s)]
                if destino not in distancia_bfs:
                    distancia_bfs[destino] = distancia_bfs[q] + 1
                    pendientes.append(destino)
        lejanos = [q for q, d in distancia_bfs.items() if d >= 2]
        if not lejanos:
            return None
        aceptacion = set(rng.sample(lejanos, rng.randint(1, len(lejanos))))
    descripcion = _dfa_descripcion(transiciones, aceptacion, estados, idioma)
    if modo == "estado_final":
        cadena = "".join(rng.choice("ab") for _ in range(rng.randint(6, 12)))
        camino = _dfa_ejecutar(transiciones, cadena)
        mitad = len(cadena) // 2
        compuesto = _dfa_ejecutar(transiciones, cadena[mitad:], _dfa_ejecutar(transiciones, cadena[:mitad])[-1])[-1]
        _exigir(compuesto == camino[-1], "dfa: componer las dos mitades no da el mismo estado")
        instruccion = descripcion + " " + t(
            idioma,
            f"¿En qué estado termina tras leer la cadena {cadena}? Responde con el nombre del estado (por ejemplo, q2).",
            f"Which state is it in after reading the string {cadena}? Answer with the state name (for example, q2).",
        )
        lineas = [t(idioma, f"Leo {simbolo}: q{camino[i]} → q{camino[i + 1]}.", f"Read {simbolo}: q{camino[i]} → q{camino[i + 1]}.") for i, simbolo in enumerate(cadena)]
        acepta = camino[-1] in aceptacion
        comprobacion = t(
            idioma,
            f"procesando primero {cadena[:mitad]} (termina en q{camino[mitad]}) y después {cadena[mitad:]} desde ahí se llega al mismo q{camino[-1]}, que {'es' if acepta else 'no es'} de aceptación: la cadena {'se acepta' if acepta else 'se rechaza'}.",
            f"processing {cadena[:mitad]} first (ending in q{camino[mitad]}) and then {cadena[mitad:]} from there reaches the same q{camino[-1]}, which {'is' if acepta else 'is not'} accepting: the string is {'accepted' if acepta else 'rejected'}.",
        )
        respuesta = f"q{camino[-1]}"
    elif modo == "cuantas_acepta":
        n = rng.randint(4, 7)
        # Programación dinámica: número de cadenas de longitud i que llevan a cada estado.
        cuenta = {q: 0 for q in range(estados)}
        cuenta[0] = 1
        filas_dp = []
        for _ in range(n):
            siguiente = {q: 0 for q in range(estados)}
            for q, c in cuenta.items():
                for s in "ab":
                    siguiente[transiciones[(q, s)]] += c
            cuenta = siguiente
            filas_dp.append(dict(cuenta))
        aceptadas = sum(cuenta[q] for q in aceptacion)
        if aceptadas == 0 or aceptadas == 2**n:
            return None
        fuerza_bruta = sum(1 for letras in itertools.product("ab", repeat=n) if _dfa_ejecutar(transiciones, "".join(letras))[-1] in aceptacion)
        _exigir(fuerza_bruta == aceptadas, "dfa: la fuerza bruta discrepa de la programación dinámica")
        instruccion = descripcion + " " + t(
            idioma,
            f"¿Cuántas cadenas de longitud exactamente {n} acepta?",
            f"How many strings of length exactly {n} does it accept?",
        )
        lineas = [
            t(
                idioma,
                "Cuento, por longitud, cuántas cadenas llevan a cada estado: con longitud 0 solo la cadena vacía, en q0. Cada paso reparte el recuento de cada estado entre sus dos transiciones.",
                "Count, by length, how many strings lead to each state: at length 0 only the empty string, in q0. Each step distributes every state's count along its two transitions.",
            )
        ]
        for i, fila in enumerate(filas_dp, 1):
            lineas.append(t(idioma, f"Longitud {i}: ", f"Length {i}: ") + ", ".join(f"q{q} = {c}" for q, c in fila.items()) + ".")
        lineas.append(t(idioma, f"Sumo los estados de aceptación: {' + '.join(f'q{q} = {cuenta[q]}' for q in sorted(aceptacion))} → {aceptadas}.", f"Add the accepting states: {' + '.join(f'q{q} = {cuenta[q]}' for q in sorted(aceptacion))} → {aceptadas}."))
        comprobacion = t(
            idioma,
            f"los recuentos de cada longitud suman 2^{n} = {2**n} cadenas en total, y enumerar las {2**n} cadenas y simularlas una a una también da {fuerza_bruta} aceptadas.",
            f"the counts at each length add up to 2^{n} = {2**n} strings in total, and enumerating all {2**n} strings and simulating each one also gives {fuerza_bruta} accepted.",
        )
        _exigir(sum(cuenta.values()) == 2**n, "dfa: los recuentos no suman 2^n")
        respuesta = str(aceptadas)
    elif modo == "mas_corta":
        # BFS desde q0, guardando una cadena de ejemplo por estado.
        distancia = {0: 0}
        ejemplo = {0: ""}
        cola = [0]
        while cola:
            q = cola.pop(0)
            for s in "ab":
                destino = transiciones[(q, s)]
                if destino not in distancia:
                    distancia[destino] = distancia[q] + 1
                    ejemplo[destino] = ejemplo[q] + s
                    cola.append(destino)
        objetivo = min((q for q in aceptacion if q in distancia), key=lambda q: (distancia[q], q), default=None)
        if objetivo is None or distancia[objetivo] < 2:
            return None
        longitud = distancia[objetivo]
        # Fuerza bruta por longitudes crecientes.
        minima = next(k for k in range(1, 8) if any(_dfa_ejecutar(transiciones, "".join(c))[-1] in aceptacion for c in itertools.product("ab", repeat=k)))
        _exigir(minima == longitud, "dfa: la longitud mínima por BFS y por fuerza bruta discrepan")
        instruccion = descripcion + " " + t(
            idioma,
            "¿Cuál es la longitud de la cadena más corta que acepta?",
            "What is the length of the shortest string it accepts?",
        )
        niveles: dict[int, list[int]] = {}
        for q, d in distancia.items():
            niveles.setdefault(d, []).append(q)
        lineas = [t(idioma, "Búsqueda en anchura desde q0: la distancia de cada estado es la longitud mínima de una cadena que llega a él.", "Breadth-first search from q0: each state's distance is the minimum length of a string reaching it.")]
        for d in sorted(niveles):
            lineas.append(t(idioma, f"Distancia {d}: {', '.join(f'q{q}' for q in sorted(niveles[d]))}.", f"Distance {d}: {', '.join(f'q{q}' for q in sorted(niveles[d]))}."))
        lineas.append(t(idioma, f"El primer estado de aceptación alcanzado es q{objetivo}, a distancia {longitud}; por ejemplo con la cadena {ejemplo[objetivo]}.", f"The first accepting state reached is q{objetivo}, at distance {longitud}; for example with the string {ejemplo[objetivo]}."))
        comprobacion = t(
            idioma,
            f"ninguna de las {sum(2**k for k in range(1, longitud))} cadenas de longitud 1 a {longitud - 1} termina en un estado de aceptación, y {ejemplo[objetivo]} sí.",
            f"none of the {sum(2**k for k in range(1, longitud))} strings of length 1 to {longitud - 1} ends in an accepting state, and {ejemplo[objetivo]} does.",
        )
        respuesta = str(longitud)
    else:
        if len(alcanzables) == estados or len(alcanzables) < 2:
            return None
        # Segundo camino: cierre por iteración de conjuntos.
        cierre = {0}
        while True:
            nuevo = cierre | {transiciones[(q, s)] for q in cierre for s in "ab"}
            if nuevo == cierre:
                break
            cierre = nuevo
        _exigir(cierre == alcanzables, "dfa: los alcanzables por DFS y por cierre discrepan")
        instruccion = descripcion + " " + t(
            idioma,
            "¿Cuántos estados son alcanzables desde q0 (incluido q0)? Los demás podrían eliminarse al minimizar el autómata.",
            "How many states are reachable from q0 (including q0)? The others could be removed when minimizing the automaton.",
        )
        orden = sorted(alcanzables)
        lineas = [t(idioma, "Parto de q0 y añado los destinos de cada transición de los estados ya alcanzados hasta que no aparezca ninguno nuevo.", "Start from q0 and add the targets of every transition from already reached states until nothing new appears.")]
        frontera, vistos = [0], {0}
        while frontera:
            nuevos = sorted({transiciones[(q, s)] for q in frontera for s in "ab"} - vistos)
            if not nuevos:
                break
            lineas.append(t(idioma, f"Desde {', '.join(f'q{q}' for q in frontera)} se alcanzan nuevos: {', '.join(f'q{q}' for q in nuevos)}.", f"From {', '.join(f'q{q}' for q in frontera)} new states are reached: {', '.join(f'q{q}' for q in nuevos)}."))
            vistos |= set(nuevos)
            frontera = nuevos
        lineas.append(t(idioma, f"Alcanzables: {', '.join(f'q{q}' for q in orden)} → {len(orden)}.", f"Reachable: {', '.join(f'q{q}' for q in orden)} → {len(orden)}."))
        no_alcanzables = sorted(set(range(estados)) - alcanzables)
        comprobacion = t(
            idioma,
            f"ninguna transición desde un estado alcanzable apunta a {', '.join(f'q{q}' for q in no_alcanzables)}, así que esos {len(no_alcanzables)} estados nunca se visitan.",
            f"no transition from a reachable state points to {', '.join(f'q{q}' for q in no_alcanzables)}, so those {len(no_alcanzables)} states are never visited.",
        )
        respuesta = str(len(alcanzables))
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "automatas")


# --- 83. Filtros de Bloom ---------------------------------------------------------------------------

LN2 = math.log(2)


def _bloom_fp(m: int, n: int, k: int) -> float:
    return (1 - math.exp(-k * n / m)) ** k


def filtro_bloom(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("tasa_fp", "k_optimo", "memoria", "elementos_maximos"))
    formula = t(
        idioma,
        "Usa la aproximación habitual: tasa de falsos positivos p ≈ (1 − e^(−kn/m))^k para m bits, n elementos y k funciones hash.",
        "Use the usual approximation: false-positive rate p ≈ (1 − e^(−kn/m))^k for m bits, n elements and k hash functions.",
    )
    if modo == "tasa_fp":
        n = rng.randint(1, 50) * 1000
        bits_por_elemento = rng.choice((4, 6, 8, 10, 12, 16))
        m = n * bits_por_elemento
        k = rng.randint(2, 8)
        p = _bloom_fp(m, n, k)
        alternativa = math.exp(k * math.log1p(-math.exp(-k * n / m)))
        _exigir(abs(p - alternativa) < 1e-12, "bloom: dos evaluaciones de la fórmula discrepan")
        respuesta = redondeo_seguro(Fraction(p * 100), 2)
        if respuesta is None or p * 100 < 0.05:
            return None
        instruccion = t(
            idioma,
            f"Un filtro de Bloom tiene m = {m} bits, guarda n = {n} elementos y usa k = {k} funciones hash. {formula} ¿Cuál es la tasa de falsos positivos, en porcentaje con dos decimales?",
            f"A Bloom filter has m = {m} bits, stores n = {n} elements and uses k = {k} hash functions. {formula} What is the false-positive rate, as a percentage with two decimals?",
        )
        exponente = Fraction(k * n, m)
        lineas = [
            t(idioma, f"kn/m = {k} × {n} / {m} = {_num(exponente)}.", f"kn/m = {k} × {n} / {m} = {_num(exponente)}."),
            t(idioma, f"Probabilidad de que un bit siga a 0 tras las inserciones: e^(−{_num(exponente)}) ≈ {redondear(Fraction(math.exp(-k * n / m)), 4)}; de que esté a 1: 1 − eso ≈ {redondear(Fraction(1 - math.exp(-k * n / m)), 4)}.", f"Probability that a bit is still 0 after the insertions: e^(−{_num(exponente)}) ≈ {redondear(Fraction(math.exp(-k * n / m)), 4)}; that it is 1: 1 − that ≈ {redondear(Fraction(1 - math.exp(-k * n / m)), 4)}."),
            t(idioma, f"Los k = {k} bits consultados deben estar todos a 1: {redondear(Fraction(1 - math.exp(-k * n / m)), 4)}^{k} ≈ {redondear(Fraction(p), 6)} = {respuesta} %.", f"All k = {k} probed bits must be 1: {redondear(Fraction(1 - math.exp(-k * n / m)), 4)}^{k} ≈ {redondear(Fraction(p), 6)} = {respuesta} %."),
        ]
        k_opt = max(1, round(m / n * LN2))
        comprobacion = t(
            idioma,
            f"con {bits_por_elemento} bits por elemento el k óptimo sería ≈ {_num(Fraction(bits_por_elemento))}·ln 2 ≈ {redondear(Fraction(bits_por_elemento * LN2), 2)} → {k_opt}, con tasa {redondear(Fraction(_bloom_fp(m, n, k_opt) * 100), 2)} %"
            + ("; coincide con el k dado." if k_opt == k else f", {'menor' if _bloom_fp(m, n, k_opt) < p else 'igual'} que la calculada."),
            f"with {bits_por_elemento} bits per element the optimal k would be ≈ {_num(Fraction(bits_por_elemento))}·ln 2 ≈ {redondear(Fraction(bits_por_elemento * LN2), 2)} → {k_opt}, with rate {redondear(Fraction(_bloom_fp(m, n, k_opt) * 100), 2)} %"
            + ("; it matches the given k." if k_opt == k else f", {'lower than' if _bloom_fp(m, n, k_opt) < p else 'equal to'} the one computed."),
        )
        _exigir(_bloom_fp(m, n, k_opt) <= p + 1e-12, "bloom: el k óptimo no minimiza la tasa")
    elif modo == "k_optimo":
        n = rng.randint(1, 90) * 10000
        m = n * rng.choice((5, 7, 9, 11, 13, 15, 18, 20, 24))
        k_real = m / n * LN2
        k = round(k_real)
        if abs(k_real - k) < 0.02 or abs(k_real - k) > 0.45:
            return None
        tasas = {j: _bloom_fp(m, n, j) for j in range(1, 30)}
        mejor = min(tasas, key=tasas.get)
        _exigir(mejor == k, f"bloom: el mínimo numérico ({mejor}) no coincide con round(m/n·ln2) = {k}")
        instruccion = t(
            idioma,
            f"Un filtro de Bloom de m = {m} bits va a guardar n = {n} elementos. {formula} ¿Cuántas funciones hash k minimizan la tasa de falsos positivos (redondeando k = (m/n)·ln 2 al entero más cercano)?",
            f"A Bloom filter with m = {m} bits will store n = {n} elements. {formula} How many hash functions k minimize the false-positive rate (rounding k = (m/n)·ln 2 to the nearest integer)?",
        )
        lineas = [
            t(idioma, f"Bits por elemento: m/n = {m}/{n} = {m // n}.", f"Bits per element: m/n = {m}/{n} = {m // n}."),
            t(idioma, f"k = (m/n)·ln 2 = {m // n} × 0.6931 ≈ {redondear(Fraction(k_real), 3)} → redondeado, {k}.", f"k = (m/n)·ln 2 = {m // n} × 0.6931 ≈ {redondear(Fraction(k_real), 3)} → rounded, {k}."),
        ]
        comprobacion = t(
            idioma,
            f"tasas con k = {k - 1}, {k}, {k + 1}: {redondear(Fraction(tasas[k - 1] * 100), 3)} %, {redondear(Fraction(tasas[k] * 100), 3)} %, {redondear(Fraction(tasas[k + 1] * 100), 3)} %; la del medio es la menor." if k > 1 else f"tasas con k = 1 y 2: {redondear(Fraction(tasas[1] * 100), 3)} % y {redondear(Fraction(tasas[2] * 100), 3)} %; la primera es menor.",
            f"rates with k = {k - 1}, {k}, {k + 1}: {redondear(Fraction(tasas[k - 1] * 100), 3)} %, {redondear(Fraction(tasas[k] * 100), 3)} %, {redondear(Fraction(tasas[k + 1] * 100), 3)} %; the middle one is the lowest." if k > 1 else f"rates with k = 1 and 2: {redondear(Fraction(tasas[1] * 100), 3)} % and {redondear(Fraction(tasas[2] * 100), 3)} %; the first is lower.",
        )
        respuesta = str(k)
    elif modo == "memoria":
        n = rng.randint(1, 500) * 10000
        p_txt = rng.choice(("0.1", "0.5", "1", "2", "5"))
        p = float(p_txt) / 100
        m = -n * math.log(p) / LN2**2
        kib = Fraction(m) / 8192
        respuesta = redondeo_seguro(kib, 1)
        if respuesta is None:
            return None
        k_opt = round(m / n * LN2)
        p_real = _bloom_fp(math.ceil(m), n, k_opt)
        _exigir(abs(p_real - p) < p * 0.02, "bloom: con el m calculado y el k óptimo la tasa no es la pedida")
        instruccion = t(
            idioma,
            f"Se quiere un filtro de Bloom para n = {n} elementos con una tasa de falsos positivos del {p_txt} %, usando el número óptimo de funciones hash. "
            f"Con la fórmula m = −n·ln p / (ln 2)², ¿cuántos KiB ocupa el vector de bits? Redondea a un decimal.",
            f"A Bloom filter is wanted for n = {n} elements with a {p_txt} % false-positive rate, using the optimal number of hash functions. "
            f"With the formula m = −n·ln p / (ln 2)², how many KiB does the bit array take? Round to one decimal.",
        )
        bits_elemento = -math.log(p) / LN2**2
        lineas = [
            t(idioma, f"Bits por elemento: −ln({_num(Fraction(p_txt) / 100)}) / (ln 2)² = {redondear(Fraction(-math.log(p)), 4)} / {redondear(Fraction(LN2**2), 4)} ≈ {redondear(Fraction(bits_elemento), 3)}.", f"Bits per element: −ln({_num(Fraction(p_txt) / 100)}) / (ln 2)² = {redondear(Fraction(-math.log(p)), 4)} / {redondear(Fraction(LN2**2), 4)} ≈ {redondear(Fraction(bits_elemento), 3)}."),
            t(idioma, f"m = {n} × {redondear(Fraction(bits_elemento), 3)} ≈ {redondear(Fraction(m), 0)} bits.", f"m = {n} × {redondear(Fraction(bits_elemento), 3)} ≈ {redondear(Fraction(m), 0)} bits."),
            t(idioma, f"En KiB: {redondear(Fraction(m), 0)} / 8192 ≈ {respuesta} KiB.", f"In KiB: {redondear(Fraction(m), 0)} / 8192 ≈ {respuesta} KiB."),
        ]
        comprobacion = t(
            idioma,
            f"con k = {k_opt} funciones hash (el óptimo para {redondear(Fraction(bits_elemento), 2)} bits por elemento) la tasa recalculada es {redondear(Fraction(p_real * 100), 3)} %, la pedida; frente a los {redondear(Fraction(n * 8 * 32, 8192), 1)} KiB que ocuparían {n} claves de 32 bytes sin filtro.",
            f"with k = {k_opt} hash functions (optimal for {redondear(Fraction(bits_elemento), 2)} bits per element) the recomputed rate is {redondear(Fraction(p_real * 100), 3)} %, as requested; compared with the {redondear(Fraction(n * 8 * 32, 8192), 1)} KiB that {n} 32-byte keys would take without a filter.",
        )
    else:
        m = rng.choice((2**16, 2**18, 2**20, 2**22, 2**24))
        k = rng.randint(3, 8)
        p_txt = rng.choice(("0.1", "0.5", "1", "2", "5"))
        p = float(p_txt) / 100
        n_max = math.floor(-m * math.log(1 - p ** (1 / k)) / k)
        if n_max < 10:
            return None
        _exigir(_bloom_fp(m, n_max, k) <= p + 1e-12 < _bloom_fp(m, n_max + 1, k) + 1e-12, "bloom: n_max no acota la tasa pedida")
        instruccion = t(
            idioma,
            f"Un filtro de Bloom tiene m = {m} bits y k = {k} funciones hash. {formula} ¿Cuántos elementos como máximo puede contener sin que la tasa de falsos positivos supere el {p_txt} %? Responde con el entero (redondeando hacia abajo).",
            f"A Bloom filter has m = {m} bits and k = {k} hash functions. {formula} How many elements at most can it hold without the false-positive rate exceeding {p_txt} %? Answer with the integer (rounding down).",
        )
        raiz = p ** (1 / k)
        lineas = [
            t(idioma, "Despejo n de p = (1 − e^(−kn/m))^k: e^(−kn/m) = 1 − p^(1/k), luego n = −(m/k)·ln(1 − p^(1/k)).", "Solve p = (1 − e^(−kn/m))^k for n: e^(−kn/m) = 1 − p^(1/k), hence n = −(m/k)·ln(1 − p^(1/k))."),
            t(idioma, f"p^(1/k) = {_num(Fraction(p_txt) / 100)}^(1/{k}) ≈ {redondear(Fraction(raiz), 5)}; 1 − eso ≈ {redondear(Fraction(1 - raiz), 5)}; ln ≈ {redondear(Fraction(math.log(1 - raiz)), 5)}.", f"p^(1/k) = {_num(Fraction(p_txt) / 100)}^(1/{k}) ≈ {redondear(Fraction(raiz), 5)}; 1 − that ≈ {redondear(Fraction(1 - raiz), 5)}; ln ≈ {redondear(Fraction(math.log(1 - raiz)), 5)}."),
            t(idioma, f"n = −({m}/{k}) × {redondear(Fraction(math.log(1 - raiz)), 5)} ≈ {redondear(Fraction(-m * math.log(1 - raiz) / k), 1)} → ⌊·⌋ = {n_max}.", f"n = −({m}/{k}) × {redondear(Fraction(math.log(1 - raiz)), 5)} ≈ {redondear(Fraction(-m * math.log(1 - raiz) / k), 1)} → ⌊·⌋ = {n_max}."),
        ]
        comprobacion = t(
            idioma,
            f"con n = {n_max} la tasa es {redondear(Fraction(_bloom_fp(m, n_max, k) * 100), 4)} % ≤ {p_txt} %, y con {n_max + 1} sube a {redondear(Fraction(_bloom_fp(m, n_max + 1, k) * 100), 4)} %.",
            f"with n = {n_max} the rate is {redondear(Fraction(_bloom_fp(m, n_max, k) * 100), 4)} % ≤ {p_txt} %, and with {n_max + 1} it rises to {redondear(Fraction(_bloom_fp(m, n_max + 1, k) * 100), 4)} %.",
        )
        respuesta = str(n_max)
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "filtro_bloom")


# --- 84. Cobertura de ramas -------------------------------------------------------------------------


def _funcion_con_ramas(rng: random.Random) -> tuple[str, list[tuple[str, Callable[[int, int], bool]]], str]:
    """Devuelve el código fuente, las ramas (etiqueta, predicado sobre (x, y)) en orden y el nombre de la función."""
    a, b, c, d = rng.randint(5, 40), rng.choice((2, 3, 4, 5)), rng.randint(10, 60), rng.randint(3, 30)
    nombre = rng.choice(("clasificar", "evaluar", "puntuar", "etiquetar"))
    codigo = (
        f"def {nombre}(x, y):\n"
        f"    if x > {a}:\n"
        f"        base = x - {a}\n"
        f"    else:\n"
        f"        base = {a} - x\n"
        f"    if y % {b} == 0 and x < {c}:\n"
        f"        return base * 2\n"
        f"    elif y > {d}:\n"
        f"        return base + y\n"
        f"    else:\n"
        f"        return base\n"
    )
    ramas = [
        (f"if x > {a}", lambda x, y: x > a),
        (f"else (x <= {a})", lambda x, y: x <= a),
        (f"if y % {b} == 0 and x < {c}", lambda x, y: y % b == 0 and x < c),
        (f"elif y > {d}", lambda x, y: not (y % b == 0 and x < c) and y > d),
        (f"else (y % {b} != 0 o x >= {c}, y <= {d})", lambda x, y: not (y % b == 0 and x < c) and y <= d),
    ]
    return codigo, ramas, nombre


def _instrumentar(codigo: str) -> str:
    """Inserta un registro de rama tras cada cabecera if/elif/else del código generado."""
    lineas = []
    indice = 0
    for linea in codigo.split("\n"):
        lineas.append(linea)
        if linea.strip().endswith(":") and not linea.startswith("def"):
            sangria = " " * (len(linea) - len(linea.lstrip()) + 4)
            lineas.append(f"{sangria}_cubiertas.add({indice})")
            indice += 1
    return "\n".join(lineas)


def cobertura_ramas(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("cubiertas", "sin_cubrir", "casos_minimos"))
    codigo, ramas, nombre = _funcion_con_ramas(rng)
    casos = [(rng.randint(0, 70), rng.randint(0, 40)) for _ in range(rng.randint(3, 5))]
    if len(set(casos)) < len(casos):
        return None
    por_caso = [{i for i, (_, predicado) in enumerate(ramas) if predicado(x, y)} for x, y in casos]
    _exigir(all(len(c) == 2 for c in por_caso), "cobertura: cada caso debe tomar exactamente una rama de cada if")
    cubiertas = set().union(*por_caso)
    # Segundo camino: ejecutar el código instrumentado.
    espacio: dict = {"_cubiertas": set()}
    exec(_instrumentar(codigo), espacio)  # noqa: S102 - código generado por este módulo
    ejecutadas = set()
    for x, y in casos:
        espacio["_cubiertas"].clear()
        espacio[nombre](x, y)
        _exigir(espacio["_cubiertas"] == por_caso[casos.index((x, y))], f"cobertura: la ejecución de {nombre}({x}, {y}) no coincide con los predicados")
        ejecutadas |= espacio["_cubiertas"]
    _exigir(ejecutadas == cubiertas, "cobertura: la ejecución instrumentada discrepa del análisis")
    if modo != "casos_minimos" and (len(cubiertas) == len(ramas) or len(cubiertas) <= 2):
        return None
    lista_casos = ", ".join(f"({x}, {y})" for x, y in casos)
    contexto = t(
        idioma,
        f"Se mide la cobertura de ramas de esta función con los casos de prueba (x, y) = {lista_casos}. Cada `if`/`elif`/`else` cuenta como una rama distinta (hay {len(ramas)} en total).",
        f"Branch coverage of this function is measured with the test cases (x, y) = {lista_casos}. Each `if`/`elif`/`else` arm counts as a distinct branch ({len(ramas)} in total).",
    )
    lineas = []
    for (x, y), tomadas in zip(casos, por_caso):
        nombres = " ; ".join(ramas[i][0] for i in sorted(tomadas))
        lineas.append(t(idioma, f"({x}, {y}): entra en {nombres}.", f"({x}, {y}): takes {nombres}."))
    if modo == "casos_minimos":
        minimo = None
        for tamano in range(1, len(casos) + 1):
            if any(set().union(*(por_caso[i] for i in combinacion)) == set(range(len(ramas))) for combinacion in itertools.combinations(range(len(casos)), tamano)):
                minimo = tamano
                break
        if minimo is None or minimo < 2:
            return None
        pregunta = t(
            idioma,
            "¿Cuál es el menor número de esos casos que, juntos, cubren las cinco ramas?",
            "What is the smallest number of those cases that together cover all five branches?",
        )
        lineas.append(t(idioma, f"Hacen falta al menos {minimo} casos: ninguna combinación de {minimo - 1} cubre las {len(ramas)} ramas y alguna de {minimo} sí.", f"At least {minimo} cases are needed: no combination of {minimo - 1} covers all {len(ramas)} branches and some combination of {minimo} does."))
        comprobacion = t(
            idioma,
            f"cada caso cubre exactamente 2 ramas (una por cada `if`), así que con {minimo - 1} casos se cubren como mucho {2 * (minimo - 1)} y hacen falta 3 brazos distintos en el segundo `if`.",
            f"each case covers exactly 2 branches (one per `if`), so {minimo - 1} cases cover at most {2 * (minimo - 1)}, and the second `if` needs 3 distinct arms.",
        )
        respuesta = str(minimo)
    else:
        sin_cubrir = sorted(set(range(len(ramas))) - cubiertas)
        lineas.append(t(idioma, f"Ramas cubiertas: {len(cubiertas)} de {len(ramas)}; sin cubrir: {', '.join(ramas[i][0] for i in sin_cubrir)}.", f"Branches covered: {len(cubiertas)} of {len(ramas)}; uncovered: {', '.join(ramas[i][0] for i in sin_cubrir)}."))
        pregunta = t(
            idioma,
            "¿Cuántas ramas quedan sin cubrir?" if modo == "sin_cubrir" else "¿Cuántas ramas distintas cubren esos casos?",
            "How many branches remain uncovered?" if modo == "sin_cubrir" else "How many distinct branches do those cases cover?",
        )
        comprobacion = t(
            idioma,
            f"ejecutando la función instrumentada con los {len(casos)} casos se registran exactamente las ramas {', '.join(str(i + 1) for i in sorted(cubiertas))} (numeradas en orden de aparición); {len(cubiertas)} + {len(sin_cubrir)} = {len(ramas)}.",
            f"running the instrumented function with the {len(casos)} cases records exactly branches {', '.join(str(i + 1) for i in sorted(cubiertas))} (numbered in order of appearance); {len(cubiertas)} + {len(sin_cubrir)} = {len(ramas)}.",
        )
        respuesta = str(len(sin_cubrir) if modo == "sin_cubrir" else len(cubiertas))
    instruccion = f"{contexto}\n\n{_bloque(codigo.rstrip())}\n\n{pregunta}"
    pasos = _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "cobertura_ramas")


# --- 85. Grafo de commits de git ------------------------------------------------------------------

RAMAS_GIT_EXTRA = ("feature", "hotfix")
ACCIONES_GIT = ("commit", "commit", "merge", "merge", "merge", "rebase", "rebase", "cherry", "cherry", "reset")
MODOS_GIT = ("alcanzables", "adelante", "detras", "merge_base", "padres", "head_tras_reset", "total_refs")


@dataclass(frozen=True)
class _CommitGit:
    mensaje: str
    nombre: str
    padres: tuple[int, ...]
    ancestros: frozenset[int]
    profundidad: int


def _ancestros_dfs(commits: list[_CommitGit], inicio: int) -> set[int]:
    """Ancestros (incluido el propio commit) recorriendo los padres desde cero, sin usar el conjunto incremental."""
    vistos: set[int] = set()
    pila = [inicio]
    while pila:
        actual = pila.pop()
        if actual not in vistos:
            vistos.add(actual)
            pila.extend(commits[actual].padres)
    return vistos


class _RepoGit:
    """Repositorio simulado: commits inmutables, ramas como punteros y HEAD siempre en una rama.

    Cada commit guarda su conjunto de ancestros (incluido él mismo), calculado de forma incremental al crearlo, y la
    longitud de su cadena de primeros padres. Las órdenes que en git no tendrían efecto (merge ya al día, rebase sin
    divergencia) o que crearían un commit con los mismos padres y mensaje que otro existente (git podría producir el
    mismo hash si coincide el segundo) se rechazan devolviendo False, así el bloque se reproduce tal cual con git real.
    """

    def __init__(self, idioma: str) -> None:
        self.idioma = idioma
        self.commits: list[_CommitGit] = []
        self.ramas: dict[str, int] = {}
        self.actual = "main"
        self.siguiente = 1
        self.ordenes = ["git init -q -b main"]
        self.eventos: list[str] = []
        self.tipos: list[str] = []
        self.ultimo_merge: tuple[int, int] = (0, 0)
        self.ultimo_reset: tuple[int, int] = (0, 0)

    def nombre(self, indice: int) -> str:
        return self.commits[indice].nombre

    def nombres(self, indices) -> str:
        return ", ".join(self.nombre(i) for i in sorted(indices))

    def cabeza(self) -> int:
        return self.ramas[self.actual]

    def primer_padre(self, indice: int, saltos: int) -> int:
        for _ in range(saltos):
            indice = self.commits[indice].padres[0]
        return indice

    def _evento(self, es: str, en: str) -> None:
        self.eventos.append(t(self.idioma, es, en))

    def _mensaje_nuevo(self) -> str:
        mensaje = f"c{self.siguiente}"
        self.siguiente += 1
        return mensaje

    def _repetiria_commit(self, mensaje: str, padres: tuple[int, ...]) -> bool:
        return any(c.mensaje == mensaje and c.padres == padres for c in self.commits)

    def _crear(self, mensaje: str, padres: tuple[int, ...]) -> int:
        indice = len(self.commits)
        copias = sum(1 for c in self.commits if c.mensaje == mensaje)
        ancestros = frozenset({indice}).union(*(self.commits[p].ancestros for p in padres))
        profundidad = 1 + (self.commits[padres[0]].profundidad if padres else 0)
        self.commits.append(_CommitGit(mensaje, mensaje + "'" * copias, padres, ancestros, profundidad))
        return indice

    def commit(self) -> bool:
        mensaje = self._mensaje_nuevo()
        padres = (self.cabeza(),) if self.ramas else ()
        nuevo = self._crear(mensaje, padres)
        self.ramas[self.actual] = nuevo
        self.ordenes.append(f'git commit -q --allow-empty -m "{mensaje}"')
        if padres:
            padre = self.nombre(padres[0])
            self._evento(
                f"commit → {mensaje} (padre {padre}); {self.actual} apunta a {mensaje}.",
                f"commit → {mensaje} (parent {padre}); {self.actual} points to {mensaje}.",
            )
        else:
            self._evento(
                f"commit → {mensaje}, el commit raíz; main apunta a {mensaje}.",
                f"commit → {mensaje}, the root commit; main points to {mensaje}.",
            )
        self.tipos.append("commit")
        return True

    def crear_rama(self, rama: str) -> bool:
        if rama in self.ramas:
            return False
        self.ramas[rama] = self.cabeza()
        self.actual = rama
        self.ordenes.append(f"git switch -q -c {rama}")
        punta = self.nombre(self.cabeza())
        self._evento(
            f"switch -c {rama} → {rama} nace en {punta} y HEAD pasa a {rama}.",
            f"switch -c {rama} → {rama} is created at {punta} and HEAD moves to {rama}.",
        )
        self.tipos.append("rama")
        return True

    def cambiar(self, rama: str) -> bool:
        if rama == self.actual or rama not in self.ramas:
            return False
        self.actual = rama
        self.ordenes.append(f"git switch -q {rama}")
        punta = self.nombre(self.cabeza())
        self._evento(f"switch {rama} → HEAD pasa a {rama} ({punta}).", f"switch {rama} → HEAD moves to {rama} ({punta}).")
        self.tipos.append("cambiar")
        return True

    def merge(self, rama: str) -> bool:
        if rama == self.actual or rama not in self.ramas:
            return False
        cabeza, otro = self.cabeza(), self.ramas[rama]
        if otro in self.commits[cabeza].ancestros:
            return False
        mensaje = self._mensaje_nuevo()
        self.ordenes.append(f'git merge -q --no-edit -m "{mensaje}" {rama}')
        self.ultimo_merge = (cabeza, otro)
        antes, destino = self.nombre(cabeza), self.nombre(otro)
        if cabeza in self.commits[otro].ancestros:
            self.ramas[self.actual] = otro
            self._evento(
                f"merge {rama}: {antes} es ancestro de {destino} → fast-forward, {self.actual} avanza "
                f"a {destino}; no se crea commit y el mensaje {mensaje} no se usa.",
                f"merge {rama}: {antes} is an ancestor of {destino} → fast-forward, {self.actual} moves "
                f"to {destino}; no commit is created and the message {mensaje} is unused.",
            )
        else:
            self.ramas[self.actual] = self._crear(mensaje, (cabeza, otro))
            self._evento(
                f"merge {rama}: las historias divergen → commit de merge {mensaje} con padres {antes} (primero) y {destino}.",
                f"merge {rama}: the histories diverge → merge commit {mensaje} with parents {antes} (first) and {destino}.",
            )
        self.tipos.append("merge")
        return True

    def rebase(self, rama: str) -> bool:
        if rama == self.actual or rama not in self.ramas:
            return False
        cabeza, base = self.cabeza(), self.ramas[rama]
        de_base = self.commits[base].ancestros
        if base in self.commits[cabeza].ancestros or cabeza in de_base:
            return False
        cadena: list[int] = []
        actual = cabeza
        while actual not in de_base:
            if len(self.commits[actual].padres) != 1:
                return False
            cadena.append(actual)
            actual = self.commits[actual].padres[0]
        if set(cadena) != self.commits[cabeza].ancestros - de_base:
            return False
        cadena.reverse()
        if self._repetiria_commit(self.commits[cadena[0]].mensaje, (base,)):
            return False
        padre = base
        copias = []
        for original in cadena:
            padre = self._crear(self.commits[original].mensaje, (padre,))
            copias.append(padre)
        self.ramas[self.actual] = padre
        self.ordenes.append(f"git rebase -q {rama}")
        originales, nuevas, sobre = self.nombres(cadena), self.nombres(copias), self.nombre(base)
        self._evento(
            f"rebase {rama}: los commits propios ({originales}) se copian sobre {sobre} → {nuevas}; {self.actual} "
            f"apunta a {self.nombre(padre)} y los originales dejan de estar en {self.actual}.",
            f"rebase {rama}: the branch's own commits ({originales}) are copied onto {sobre} → {nuevas}; "
            f"{self.actual} points to {self.nombre(padre)} and the originals are no longer on {self.actual}.",
        )
        self.tipos.append("rebase")
        return True

    def reset(self, saltos: int) -> bool:
        cabeza = self.cabeza()
        if self.commits[cabeza].profundidad <= saltos:
            return False
        destino = self.primer_padre(cabeza, saltos)
        self.ramas[self.actual] = destino
        self.ultimo_reset = (cabeza, saltos)
        self.ordenes.append(f"git reset -q --hard HEAD~{saltos}")
        antes, despues = self.nombre(cabeza), self.nombre(destino)
        self._evento(
            f"reset --hard HEAD~{saltos} → {self.actual} retrocede {saltos} primer(os) padre(s): de {antes} a {despues}.",
            f"reset --hard HEAD~{saltos} → {self.actual} moves back {saltos} first parent(s): from {antes} to {despues}.",
        )
        self.tipos.append("reset")
        return True

    def cherry_pick(self, rama: str, saltos: int) -> bool:
        if rama == self.actual or rama not in self.ramas:
            return False
        punta = self.ramas[rama]
        if self.commits[punta].profundidad <= saltos:
            return False
        objetivo = self.primer_padre(punta, saltos)
        cabeza = self.cabeza()
        if len(self.commits[objetivo].padres) != 1 or objetivo in self.commits[cabeza].ancestros:
            return False
        mensaje = self.commits[objetivo].mensaje
        if self._repetiria_commit(mensaje, (cabeza,)):
            return False
        nuevo = self._crear(mensaje, (cabeza,))
        self.ramas[self.actual] = nuevo
        referencia = rama if saltos == 0 else f"{rama}~{saltos}"
        self.ordenes.append(f"git cherry-pick --allow-empty {referencia}")
        elegido, copia, sobre = self.nombre(objetivo), self.nombre(nuevo), self.nombre(cabeza)
        self._evento(
            f"cherry-pick {referencia} ({elegido}) → copia {copia} sobre {sobre}; {self.actual} apunta a {copia}.",
            f"cherry-pick {referencia} ({elegido}) → copy {copia} on top of {sobre}; {self.actual} points to {copia}.",
        )
        self.tipos.append("cherry")
        return True


def _integrar_git(repo: _RepoGit, rng: random.Random, accion: str) -> bool:
    """Ejecuta una orden de integración desde una rama elegida al azar; si no aplica, deshace el `switch` previo."""
    rama = rng.choice(sorted(repo.ramas))
    otras = [r for r in sorted(repo.ramas) if r != rama]
    previa, n_ordenes, n_eventos, n_tipos = repo.actual, len(repo.ordenes), len(repo.eventos), len(repo.tipos)
    if rama != previa:
        repo.cambiar(rama)
    if accion == "merge":
        hecho = repo.merge(rng.choice(otras))
    elif accion == "rebase":
        hecho = repo.rebase(rng.choice(otras))
    elif accion == "cherry":
        hecho = repo.cherry_pick(rng.choice(otras), rng.choice((0, 0, 1)))
    elif accion == "reset":
        hecho = repo.reset(rng.randint(1, 3))
    else:
        hecho = repo.commit()
    if not hecho:
        repo.actual = previa
        del repo.ordenes[n_ordenes:], repo.eventos[n_eventos:], repo.tipos[n_tipos:]
    return hecho


def _repo_git_aleatorio(rng: random.Random, idioma: str, modo: str) -> _RepoGit | None:
    repo = _RepoGit(idioma)
    for _ in range(rng.randint(1, 2)):
        repo.commit()
    repo.crear_rama("feature")
    for _ in range(rng.randint(1, 3)):
        repo.commit()
    repo.cambiar("main")
    for _ in range(rng.randint(0, 2)):
        repo.commit()
    if rng.random() < 0.4:
        repo.crear_rama("hotfix")
        for _ in range(rng.randint(1, 2)):
            repo.commit()
    integraciones, deseadas = 0, rng.randint(2, 4)
    for _ in range(12):
        if integraciones >= deseadas:
            break
        accion = rng.choice(ACCIONES_GIT)
        if _integrar_git(repo, rng, accion) and accion != "commit":
            integraciones += 1
    if not {"merge", "rebase", "cherry"} & set(repo.tipos):
        return None
    final = {"padres": "merge", "head_tras_reset": "reset"}.get(modo)
    if final and not any(_integrar_git(repo, rng, final) for _ in range(6)):
        return None
    return repo


def git_estado(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(MODOS_GIT)
    repo = _repo_git_aleatorio(rng, idioma, modo)
    if repo is None:
        return None
    commits, ramas = repo.commits, repo.ramas
    otra = rng.choice([r for r in sorted(ramas) if r != "main"])
    if modo == "alcanzables":
        rama = rng.choice(sorted(ramas))
        punta = ramas[rama]
        alcanzables = commits[punta].ancestros
        _exigir(set(alcanzables) == _ancestros_dfs(commits, punta), "git alcanzables: DFS ≠ conjunto incremental")
        respuesta = len(alcanzables)
        cadena = [repo.primer_padre(punta, i) for i in range(commits[punta].profundidad)]
        _exigir(set(cadena) <= alcanzables, "git alcanzables: la cadena de primeros padres no está dentro")
        consulta = f"git rev-list --count {rama}"
        final = t(
            idioma,
            f"Alcanzables desde {rama} ({repo.nombre(punta)}) siguiendo todos los padres: {repo.nombres(alcanzables)} → {respuesta}.",
            f"Reachable from {rama} ({repo.nombre(punta)}) following every parent: {repo.nombres(alcanzables)} → {respuesta}.",
        )
        fuera = respuesta - len(cadena)
        comprobacion = t(
            idioma,
            f"por primeros padres hay {len(cadena)} commits ({' → '.join(repo.nombre(c) for c in cadena)}) "
            f"y los otros {fuera} entran por el segundo padre de algún merge: {len(cadena)} + {fuera} "
            f"= {respuesta}.",
            f"along first parents there are {len(cadena)} commits ({' → '.join(repo.nombre(c) for c in cadena)}) "
            f"and the other {fuera} come in through a merge's second parent: {len(cadena)} + {fuera} "
            f"= {respuesta}.",
        )
    elif modo in ("adelante", "detras"):
        desde, hasta = ("main", otra) if modo == "adelante" else (otra, "main")
        de_hasta, de_desde = commits[ramas[hasta]].ancestros, commits[ramas[desde]].ancestros
        solo = de_hasta - de_desde
        _exigir(solo == _ancestros_dfs(commits, ramas[hasta]) - _ancestros_dfs(commits, ramas[desde]), "git rango: DFS ≠ incremental")
        if not solo:
            return None
        respuesta = len(solo)
        consulta = f"git rev-list --count {desde}..{hasta}"
        final = t(
            idioma,
            f"{desde}..{hasta} = alcanzables desde {hasta} ({repo.nombre(ramas[hasta])}) pero no desde "
            f"{desde} ({repo.nombre(ramas[desde])}): {repo.nombres(solo)} → {respuesta}.",
            f"{desde}..{hasta} = reachable from {hasta} ({repo.nombre(ramas[hasta])}) but not from {desde} "
            f"({repo.nombre(ramas[desde])}): {repo.nombres(solo)} → {respuesta}.",
        )
        comunes = len(de_hasta & de_desde)
        comprobacion = t(
            idioma,
            f"{hasta} alcanza {len(de_hasta)} commits, de los que {comunes} también alcanza {desde}: "
            f"{len(de_hasta)} − {comunes} = {respuesta}.",
            f"{hasta} reaches {len(de_hasta)} commits, {comunes} of which {desde} also reaches: "
            f"{len(de_hasta)} − {comunes} = {respuesta}.",
        )
    elif modo == "merge_base":
        a, b = ramas["main"], ramas[otra]
        comunes = commits[a].ancestros & commits[b].ancestros
        maximales = [c for c in sorted(comunes) if not any(d != c and c in commits[d].ancestros for d in comunes)]
        if len(maximales) != 1:
            return None
        base = maximales[0]
        comunes_dfs = _ancestros_dfs(commits, a) & _ancestros_dfs(commits, b)
        candidatos = [c for c in sorted(comunes_dfs) if _ancestros_dfs(commits, c) == comunes_dfs]
        _exigir(candidatos == maximales, "git merge-base: métodos distintos")
        if base in (a, b) and rng.random() < 0.6:
            return None
        respuesta = commits[base].mensaje
        consulta = f"git merge-base main {otra}"
        final = t(
            idioma,
            f"Ancestros comunes de main ({repo.nombre(a)}) y {otra} ({repo.nombre(b)}): {repo.nombres(comunes)}. "
            f"El mejor es el único que no tiene descendientes entre ellos: {repo.nombre(base)}, cuyo "
            f"mensaje es {respuesta}.",
            f"Common ancestors of main ({repo.nombre(a)}) and {otra} ({repo.nombre(b)}): {repo.nombres(comunes)}. "
            f"The best one is the only one with no descendant among them: {repo.nombre(base)}, whose "
            f"message is {respuesta}.",
        )
        comprobacion = t(
            idioma,
            f"los {len(comunes)} ancestros comunes son exactamente los ancestros de {repo.nombre(base)} "
            "(incluido él), así que no hay otro candidato.",
            f"the {len(comunes)} common ancestors are exactly the ancestors of {repo.nombre(base)} (itself "
            "included), so there is no other candidate.",
        )
    elif modo == "padres":
        antes, otro = repo.ultimo_merge
        cabeza = repo.cabeza()
        respuesta = len(commits[cabeza].padres)
        avance = antes in _ancestros_dfs(commits, otro)
        _exigir(respuesta == (len(commits[otro].padres) if avance else 2), "git padres: fast-forward mal clasificado")
        consulta = "git log -1 --format=%p"
        padres_txt = ", ".join(repo.nombre(p) for p in commits[cabeza].padres)
        final = t(
            idioma,
            f"HEAD apunta a {repo.nombre(cabeza)}, cuyos padres son {padres_txt} → {respuesta}.",
            f"HEAD points to {repo.nombre(cabeza)}, whose parents are {padres_txt} → {respuesta}.",
        )
        comprobacion = t(
            idioma,
            f"antes del último merge, {repo.nombre(antes)} {'era' if avance else 'no era'} ancestro de {repo.nombre(otro)}: "
            + ("fast-forward, HEAD hereda los padres de ese commit." if avance
               else "hacía falta un commit de merge, que siempre tiene dos padres."),
            f"before the last merge, {repo.nombre(antes)} {'was' if avance else 'was not'} an ancestor of {repo.nombre(otro)}: "
            + ("fast-forward, HEAD inherits that commit's parents." if avance
               else "a merge commit was needed, and it always has two parents."),
        )
    elif modo == "head_tras_reset":
        antes, saltos = repo.ultimo_reset
        cabeza = repo.cabeza()
        recorrido = [antes]
        for _ in range(saltos):
            recorrido.append(commits[recorrido[-1]].padres[0])
        _exigir(recorrido[-1] == cabeza and cabeza in commits[antes].ancestros, "git reset: recorrido distinto")
        _exigir(commits[cabeza].profundidad == commits[antes].profundidad - saltos, "git reset: profundidad")
        respuesta = commits[cabeza].mensaje
        consulta = "git log -1 --format=%s"
        final = t(
            idioma,
            f"HEAD~{saltos} sigue el primer padre {saltos} vez/veces: {' → '.join(repo.nombre(c) for c in recorrido)}; "
            f"HEAD queda en {repo.nombre(cabeza)}, cuyo mensaje es {respuesta}.",
            f"HEAD~{saltos} follows the first parent {saltos} time(s): {' → '.join(repo.nombre(c) for c in recorrido)}; "
            f"HEAD ends at {repo.nombre(cabeza)}, whose message is {respuesta}.",
        )
        comprobacion = t(
            idioma,
            f"en la cadena de primeros padres {repo.nombre(antes)} ocupa la posición {commits[antes].profundidad} "
            f"desde la raíz y {repo.nombre(cabeza)} la {commits[cabeza].profundidad} = {commits[antes].profundidad} "
            f"− {saltos}.",
            f"on the first-parent chain {repo.nombre(antes)} is at position {commits[antes].profundidad} "
            f"from the root and {repo.nombre(cabeza)} at {commits[cabeza].profundidad} = {commits[antes].profundidad} "
            f"− {saltos}.",
        )
    else:
        alcanzables = frozenset().union(*(commits[p].ancestros for p in ramas.values()))
        _exigir(set(alcanzables) == set().union(*(_ancestros_dfs(commits, p) for p in ramas.values())), "git --all: DFS ≠ incremental")
        perdidos = set(range(len(commits))) - alcanzables
        if not perdidos and rng.random() < 0.7:
            return None
        respuesta = len(alcanzables)
        consulta = "git rev-list --all --count"
        puntas = ", ".join(f"{r} → {repo.nombre(ramas[r])}" for r in sorted(ramas))
        final = t(
            idioma,
            f"Unión de lo alcanzable desde todas las ramas ({puntas}): {repo.nombres(alcanzables)} → {respuesta}.",
            f"Union of what every branch reaches ({puntas}): {repo.nombres(alcanzables)} → {respuesta}.",
        )
        detalle = t(
            idioma,
            f" ({repo.nombres(perdidos)}, sustituidos o descartados)",
            f" ({repo.nombres(perdidos)}, replaced or discarded)",
        ) if perdidos else ""
        comprobacion = t(
            idioma,
            f"se crearon {len(commits)} commits y {len(perdidos)} quedaron inalcanzables{detalle}: {len(commits)} "
            f"− {len(perdidos)} = {respuesta}.",
            f"{len(commits)} commits were created and {len(perdidos)} became unreachable{detalle}: {len(commits)} "
            f"− {len(perdidos)} = {respuesta}.",
        )
    preguntas = {
        "merge_base": t(
            idioma,
            f"¿Cuál es el mensaje del commit cuyo hash imprime al final `{consulta}`? Responde solo con el mensaje (por ejemplo, c4).",
            f"What is the message of the commit whose hash `{consulta}` prints at the end? Answer with the message only (for example, c4).",
        ),
        "padres": t(
            idioma,
            f"Al final, ¿cuántos padres tiene el commit al que apunta HEAD (cuántos hashes imprime `{consulta}`)?",
            f"At the end, how many parents does the commit HEAD points to have (how many hashes does `{consulta}` print)?",
        ),
        "head_tras_reset": t(
            idioma,
            f"¿Qué imprime al final `{consulta}` (el mensaje del commit al que apunta HEAD)?",
            f"What does `{consulta}` print at the end (the message of the commit HEAD points to)?",
        ),
    }
    pregunta = preguntas.get(modo, t(
        idioma,
        f"¿Qué número imprime al final `{consulta}`?",
        f"What number does `{consulta}` print at the end?",
    ))
    bloque = _bloque("\n".join(repo.ordenes), "bash")
    instruccion = t(
        idioma,
        "Se ejecutan estas órdenes en una carpeta vacía (todos los commits están vacíos y su mensaje "
        f"sirve de nombre):\n\n{bloque}\n\n{pregunta}",
        f"These commands run in an empty folder (every commit is empty and its message serves as its name):\n\n{bloque}\n\n{pregunta}",
    )
    metodo = t(
        idioma,
        "Recorro las órdenes manteniendo el grafo: cada commit guarda sus padres y cada rama es solo "
        "un puntero a un commit. Rebase y cherry-pick crean commits nuevos con el mismo mensaje; los "
        "marco con ' para distinguirlos del original.",
        "I replay the commands while keeping the graph: every commit stores its parents and a branch "
        "is just a pointer to a commit. Rebase and cherry-pick create new commits with the same message; "
        "I mark them with ' to tell them apart from the original.",
    )
    pasos = metodo + "\n\n" + _enumerar(repo.eventos + [final]) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "git_estado")


# --- 86. Sistemas de construcción: make, caché de Docker, dependencias y CI -------------------------

MODULOS_C = ("util", "net", "parser", "log", "db", "io")
CABECERAS_C = ("util.h", "net.h", "config.h", "log.h")
PAQUETES = ("core", "utils", "log", "json", "http", "tls", "crypto", "zlib", "yaml", "cli", "auth", "db", "orm", "cache", "net", "cfg")
JOBS_CI = ("lint", "typecheck", "build", "unit", "security", "docs", "integration", "migrate", "package", "e2e", "deploy", "smoke")


def _hora_min(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def _reglas_make(rng: random.Random) -> dict[str, list[str]]:
    modulos = rng.sample(MODULOS_C, rng.randint(2, 4))
    cabeceras = rng.sample(CABECERAS_C, rng.randint(2, 3))
    reglas: dict[str, list[str]] = {}
    if rng.random() < 0.6:
        en_lib = sorted(rng.sample(modulos, rng.randint(2, len(modulos))))
        reglas["app"] = ["main.o", *(f"{m}.o" for m in modulos if m not in en_lib), "libcore.a"]
        reglas["tests"] = ["test.o", "libcore.a"]
        reglas["libcore.a"] = [f"{m}.o" for m in en_lib]
    else:
        reglas["app"] = ["main.o", *(f"{m}.o" for m in modulos)]
        reglas["tests"] = ["test.o", f"{rng.choice(modulos)}.o"]
    reglas["main.o"] = ["main.c", *sorted(rng.sample(cabeceras, rng.randint(1, 2)))]
    for modulo in modulos:
        reglas[f"{modulo}.o"] = [f"{modulo}.c", *sorted(rng.sample(cabeceras, rng.randint(0, 2)))]
    reglas["test.o"] = ["test.c", rng.choice(cabeceras)]
    return reglas


def _receta_make(objetivo: str, prerrequisitos: list[str]) -> str:
    if objetivo.endswith(".o"):
        return f"cc -c {prerrequisitos[0]} -o {objetivo}"
    if objetivo.endswith(".a"):
        return f"ar rcs {objetivo} {' '.join(prerrequisitos)}"
    return f"cc -o {objetivo} {' '.join(prerrequisitos)}"


def _make_recursivo(reglas: dict[str, list[str]], tiempo: dict[str, int], meta: str) -> dict[str, bool]:
    """Algoritmo de make: primero se resuelven los prerrequisitos y luego se compara con ellos."""
    rehacer: dict[str, bool] = {}

    def visitar(objetivo: str) -> bool:
        if objetivo not in reglas:
            return False
        if objetivo not in rehacer:
            hijos = [visitar(p) for p in reglas[objetivo]]
            rehacer[objetivo] = any(h or tiempo[p] > tiempo[objetivo] for h, p in zip(hijos, reglas[objetivo]))
        return rehacer[objetivo]

    visitar(meta)
    return rehacer


def _make_punto_fijo(reglas: dict[str, list[str]], tiempo: dict[str, int], meta: str) -> set[str]:
    """Segundo camino: cierre de la meta y propagación iterativa desde los objetivos con un prerrequisito más nuevo."""
    cierre, pendientes = set(), [meta]
    while pendientes:
        objetivo = pendientes.pop()
        if objetivo in reglas and objetivo not in cierre:
            cierre.add(objetivo)
            pendientes.extend(reglas[objetivo])
    sucios = {o for o in cierre if any(tiempo[p] > tiempo[o] for p in reglas[o])}
    while True:
        nuevos = {o for o in cierre if o not in sucios and any(p in sucios for p in reglas[o])}
        if not nuevos:
            return sucios
        sucios |= nuevos


def _make_reconstruir(rng: random.Random, idioma: str) -> tuple[str, str, str, int] | None:
    reglas = _reglas_make(rng)
    fuentes = sorted({p for pre in reglas.values() for p in pre if p not in reglas})
    tiempo: dict[str, int] = {}
    reloj = 9 * 60 + rng.randint(0, 90)
    for fuente in rng.sample(fuentes, len(fuentes)):
        reloj += rng.randint(1, 5)
        tiempo[fuente] = reloj
    binarios = ["app", "tests"]
    rng.shuffle(binarios)
    for objetivo in [o for o in reglas if o.endswith(".o")] + [o for o in reglas if o.endswith(".a")] + binarios:
        reloj += rng.randint(1, 3)
        tiempo[objetivo] = reloj
    editados = sorted(rng.sample(fuentes, rng.randint(1, 2)))
    for fuente in rng.sample(editados, len(editados)):
        reloj += rng.randint(2, 9)
        tiempo[fuente] = reloj
    rehacer = _make_recursivo(reglas, tiempo, "app")
    rehechos = {o for o, r in rehacer.items() if r}
    _exigir(rehechos == _make_punto_fijo(reglas, tiempo, "app"), "make: recursivo ≠ punto fijo")
    afectados = set(editados)
    for objetivo in [o for o in reglas if o.endswith(".o")] + [o for o in reglas if o.endswith(".a")] + binarios:
        if any(p in afectados for p in reglas[objetivo]):
            afectados.add(objetivo)
    _exigir(rehechos == afectados & set(rehacer), "make: propagación hacia delante distinta")
    respuesta = len(rehechos)
    if respuesta == 0 and rng.random() < 0.7:
        return None
    makefile = "\n\n".join(f"{o}: {' '.join(p)}\n\t{_receta_make(o, p)}" for o, p in reglas.items())
    horas = "\n".join(f"{nombre:<10} {_hora_min(tiempo[nombre])}" for nombre in sorted(tiempo))
    instruccion = t(
        idioma,
        f"Este es el `Makefile` de un proyecto en C:\n\n{_bloque(makefile, 'makefile')}\n\nHoras de "
        "última modificación de los archivos (todos existen):\n\n"
        f"{_bloque(horas, 'text')}\n\n¿Cuántos objetivos reconstruye `make app`, es decir, cuántas recetas ejecuta?",
        f"This is the `Makefile` of a C project:\n\n{_bloque(makefile, 'makefile')}\n\nLast modification "
        "times of the files (all of them exist):\n\n"
        f"{_bloque(horas, 'text')}\n\nHow many targets does `make app` rebuild, that is, how many recipes does it run?",
    )
    lineas = []
    for objetivo in [o for o in rehacer if o.endswith(".o")] + [o for o in rehacer if not o.endswith(".o")]:
        nuevos = [p for p in reglas[objetivo] if tiempo[p] > tiempo[objetivo]]
        rehechos_previos = [p for p in reglas[objetivo] if rehacer.get(p)]
        cabecera = f"{objetivo} ({_hora_min(tiempo[objetivo])}): "
        if nuevos:
            lista = ", ".join(f"{p} ({_hora_min(tiempo[p])})" for p in nuevos)
            lineas.append(cabecera + t(
                idioma,
                f"prerrequisito(s) más nuevo(s): {lista} → se reconstruye.",
                f"newer prerequisite(s): {lista} → rebuilt.",
            ))
        elif rehechos_previos:
            lineas.append(cabecera + t(
                idioma,
                f"prerrequisito(s) recién reconstruido(s): {', '.join(rehechos_previos)} → se reconstruye.",
                f"just-rebuilt prerequisite(s): {', '.join(rehechos_previos)} → rebuilt.",
            ))
        else:
            lineas.append(cabecera + t(
                idioma,
                "todos sus prerrequisitos son más antiguos → al día.",
                "all its prerequisites are older → up to date.",
            ))
    rehechos_txt = ", ".join(sorted(rehechos)) or t(idioma, "ninguna", "none")
    objetivos_txt = ", ".join(sorted(rehechos)) or t(idioma, "ninguno", "none")
    lineas.append(t(idioma, f"Recetas ejecutadas: {rehechos_txt} → {respuesta}.", f"Recipes run: {rehechos_txt} → {respuesta}."))
    metodo = t(
        idioma,
        "make parte de app y resuelve primero los prerrequisitos en profundidad: un objetivo se rehace "
        "si algún prerrequisito es más nuevo que él o si se acaba de rehacer (su hora pasa a ser ahora). "
        "tests no se pide, así que no se mira.",
        "make starts from app and resolves the prerequisites depth-first: a target is remade if any "
        "prerequisite is newer than it or was just remade (its time becomes now). tests is not requested, "
        "so it is not looked at.",
    )
    fuera = sorted((afectados - set(editados)) - rehechos)
    nota = t(
        idioma,
        f" (también afectados, pero app no los necesita: {', '.join(fuera)})",
        f" (also affected, but not needed by app: {', '.join(fuera)})",
    ) if fuera else ""
    comprobacion = t(
        idioma,
        f"editados después de la última compilación: {', '.join(editados)}; propagando hacia delante, "
        f"los objetivos de app que dependen de ellos son {objetivos_txt}: {respuesta}{nota}.",
        f"edited after the last build: {', '.join(editados)}; propagating forward, the targets of app "
        f"that depend on them are {objetivos_txt}: {respuesta}{nota}.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, respuesta


def _ignorado_docker(archivo: str, patrones: list[str]) -> bool:
    for patron in patrones:
        if patron.endswith("/"):
            coincide = archivo.startswith(patron)
        elif patron.startswith("*"):
            coincide = archivo.endswith(patron[1:])
        else:
            coincide = archivo == patron
        if coincide:
            return True
    return False


def _copia_incluye(fuentes: tuple[str, ...], archivo: str) -> bool:
    return any(f == "." or (archivo.startswith(f) if f.endswith("/") else archivo == f) for f in fuentes)


def _dockerfile_aleatorio(rng: random.Random) -> tuple[str, list[tuple[str, tuple[str, ...]]], list[str], list[str]]:
    if rng.random() < 0.5:
        base, manifiestos = "python:3.12-slim", ("requirements.txt",)
        instalar, construir = "pip install --no-cache-dir -r requirements.txt", "python -m compileall -q src"
        archivos = ["requirements.txt", "src/app.py", "src/utils/helpers.py", "config/settings.yaml", "README.md", "tests/test_app.py"]
        extra, ignorables, entorno = "config/", ["tests/", "*.md"], "ENV PYTHONUNBUFFERED=1"
    else:
        base, manifiestos, instalar, construir = "node:20-alpine", ("package.json", "package-lock.json"), "npm ci", "npm run build"
        archivos = [
                "package.json", "package-lock.json", "src/index.js", "src/components/boton.js",
            "public/index.html", "README.md", "test/app.test.js",
        ]
        extra, ignorables, entorno = "public/", ["test/", "*.md"], "ENV NODE_ENV=production"
    pasos: list[tuple[str, tuple[str, ...]]] = [("WORKDIR /app", ())]
    if rng.random() < 0.5:
        pasos.append((entorno, ()))
    if rng.random() < 0.65:
        pasos += [(f"COPY {' '.join(manifiestos)} ./", manifiestos), (f"RUN {instalar}", ())]
        if rng.random() < 0.6:
            pasos.append((f"COPY {extra} ./{extra}", (extra,)))
        pasos.append(("COPY . .", (".",)) if rng.random() < 0.5 else ("COPY src/ ./src/", ("src/",)))
    else:
        pasos += [("COPY . .", (".",)), (f"RUN {instalar}", ())]
    if rng.random() < 0.6:
        pasos.append((f"RUN {construir}", ()))
    patrones = sorted(rng.sample(ignorables, rng.randint(0, 2)))
    return base, pasos, patrones, archivos


def _docker_capas(rng: random.Random, idioma: str) -> tuple[str, str, str, int] | None:
    base, pasos_df, patrones, archivos = _dockerfile_aleatorio(rng)
    archivo = rng.choice(archivos)
    ignorado = _ignorado_docker(archivo, patrones)
    total = len(pasos_df)
    primero = next((i for i, (_, fuentes) in enumerate(pasos_df) if not ignorado and _copia_incluye(fuentes, archivo)), total)
    rehechos_formula = total - primero
    cache_valida, reutilizados, rehechos, lineas = True, 0, 0, []
    for numero, (texto, fuentes) in enumerate(pasos_df, 2):
        cambia = bool(fuentes) and not ignorado and _copia_incluye(fuentes, archivo)
        if cache_valida and not cambia:
            reutilizados += 1
            motivo = t(
                idioma,
                "copia los mismos archivos → caché.",
                "copies the same files → cache.",
            ) if fuentes else t(idioma, "misma instrucción → caché.", "same instruction → cache.")
            lineas.append(f"{numero}. `{texto}`: {motivo}")
            continue
        motivo = t(
            idioma,
            f"copia {archivo}, que cambió → se rehace.",
            f"copies {archivo}, which changed → rebuilt.",
        ) if cache_valida else t(
            idioma,
            "un paso anterior ya falló la caché → se rehace.",
            "an earlier step already missed the cache → rebuilt.",
        )
        cache_valida = False
        rehechos += 1
        lineas.append(f"{numero}. `{texto}`: {motivo}")
    _exigir(rehechos == rehechos_formula and reutilizados + rehechos == total, "docker: simulación ≠ fórmula")
    preguntar_rehechos = rng.random() < 0.6
    if rehechos == 0 and not preguntar_rehechos:
        return None
    respuesta = rehechos if preguntar_rehechos else reutilizados
    bloque_df = _bloque("\n".join([f"FROM {base}"] + [texto for texto, _ in pasos_df]), "dockerfile")
    bloque_ignore = _bloque("\n".join(patrones), "text")
    ignore = t(
        idioma,
        f"El `.dockerignore` contiene:\n\n{bloque_ignore}",
        f"The `.dockerignore` contains:\n\n{bloque_ignore}",
    ) if patrones else t(idioma, "No hay `.dockerignore`.", "There is no `.dockerignore`.")
    que = t(
        idioma,
        "se reconstruyen",
        "are rebuilt",
    ) if preguntar_rehechos else t(idioma, "se reutilizan de la caché", "are reused from the cache")
    instruccion = t(
        idioma,
        f"Este `Dockerfile` ya se construyó una vez y la caché de capas está completa:\n\n{bloque_df}\n\n{ignore}\n\n"
        f"Ahora solo cambia el contenido de `{archivo}` y se vuelve a ejecutar `docker build`. Contando "
        f"como paso cada instrucción posterior a FROM, ¿cuántos pasos {que}?",
        f"This `Dockerfile` was already built once and the layer cache is complete:\n\n{bloque_df}\n\n{ignore}\n\n"
        f"Now only the contents of `{archivo}` change and `docker build` runs again. Counting every "
        f"instruction after FROM as a step, how many steps {que}?",
    )
    metodo = t(
        idioma,
        "La caché se recorre en orden: un paso se reutiliza si su instrucción es la misma y, en un "
        "COPY, si los archivos copiados no cambiaron. En cuanto un paso falla la caché, todos los siguientes "
        "se rehacen."
        + (f" {archivo} está excluido por el .dockerignore, así que no entra en el contexto de construcción." if ignorado else ""),
        "The cache is walked in order: a step is reused if its instruction is the same and, for a COPY, "
        "if the copied files did not change. As soon as one step misses the cache, every later step "
        "is rebuilt."
        + (f" {archivo} is excluded by .dockerignore, so it is not part of the build context." if ignorado else ""),
    )
    lineas.append(t(idioma, f"Reutilizados: {reutilizados}; reconstruidos: {rehechos}.", f"Reused: {reutilizados}; rebuilt: {rehechos}."))
    if primero < total:
        comprobacion = t(
            idioma,
            f"el primer paso que copia {archivo} es el {primero + 2} (contando FROM como 1); se rehacen "
            f"los {total} − {primero} = {rehechos_formula} pasos desde ahí y se reutilizan los {primero} "
            f"anteriores ({reutilizados} + {rehechos} = {total}).",
            f"the first step that copies {archivo} is number {primero + 2} (counting FROM as 1); the "
            f"{total} − {primero} = {rehechos_formula} steps from there are rebuilt and the {primero} "
            f"before it are reused ({reutilizados} + {rehechos} = {total}).",
        )
    else:
        comprobacion = t(
            idioma,
            f"ningún COPY llega a ver el cambio de {archivo}, así que los {total} pasos salen de la caché.",
            f"no COPY ever sees the change to {archivo}, so all {total} steps come from the cache.",
        )
    return instruccion, metodo + "\n\n" + "\n".join(lineas), comprobacion, respuesta


def _cierre_bfs(dependencias: dict[str, list[str]], raiz: str) -> list[str]:
    orden, cola, i = [raiz], [raiz], 0
    while i < len(cola):
        for dep in dependencias[cola[i]]:
            if dep not in orden:
                orden.append(dep)
                cola.append(dep)
        i += 1
    return orden


def _cierre_iterativo(dependencias: dict[str, list[str]], raiz: str) -> tuple[set[str], list[int]]:
    conjunto, tamanos = {raiz}, [1]
    while True:
        nuevo = conjunto | {d for p in conjunto for d in dependencias[p]}
        if nuevo == conjunto:
            return conjunto, tamanos
        conjunto = nuevo
        tamanos.append(len(conjunto))


def _deps_transitivas(rng: random.Random, idioma: str) -> tuple[str, str, str, int] | None:
    nombres = rng.sample(PAQUETES, rng.randint(8, 11))
    dependencias = {n: sorted(rng.sample(nombres[:i], min(i, rng.choice((0, 1, 1, 2, 2, 3))))) for i, n in enumerate(nombres)}
    objetivo = rng.choice(nombres[len(nombres) // 2 :])
    orden = _cierre_bfs(dependencias, objetivo)
    conjunto, tamanos = _cierre_iterativo(dependencias, objetivo)
    _exigir(set(orden) == conjunto and len(orden) == len(conjunto), "deps: BFS ≠ cierre iterativo")
    if len(orden) < 4:
        return None
    instalados: set[str] = set()
    previo = None
    if rng.random() < 0.4:
        previo = rng.choice([n for n in nombres if n != objetivo and n not in dependencias[objetivo]])
        instalados = set(_cierre_bfs(dependencias, previo))
        if not instalados & conjunto or conjunto <= instalados:
            return None
    nuevos = [p for p in orden if p not in instalados]
    respuesta = len(nuevos)
    listado = "\n".join(f"{n}: {', '.join(dependencias[n]) or t(idioma, '(ninguna)', '(none)')}" for n in sorted(nombres))
    contexto = t(
        idioma,
        f" Ya está instalado `{previo}` con todas sus dependencias." if previo else " El entorno está vacío.",
        f" `{previo}` is already installed with all its dependencies." if previo else " The environment is empty.",
    )
    instruccion = t(
        idioma,
        f"Dependencias directas de cada paquete de un registro privado:\n\n{_bloque(listado, 'text')}\n\n{contexto.strip()} "
        f"¿Cuántos paquetes en total instala `instalar {objetivo}` (contando {objetivo})? Cada paquete "
        "se instala una sola vez.",
        f"Direct dependencies of each package in a private registry:\n\n{_bloque(listado, 'text')}\n\n{contexto.strip()} "
        f"How many packages in total does `install {objetivo}` install (counting {objetivo})? Each package "
        "is installed only once.",
    )
    lineas = []
    for paquete in orden:
        hijos = [d for d in dependencias[paquete]]
        lineas.append(t(
            idioma,
            f"{paquete} → {', '.join(hijos) or 'sin dependencias'}",
            f"{paquete} → {', '.join(hijos) or 'no dependencies'}",
        ))
    lineas.append(t(
        idioma,
        f"Cierre de {objetivo} (sin repetir los compartidos): {', '.join(orden)} → {len(orden)}.",
        f"Closure of {objetivo} (shared ones counted once): {', '.join(orden)} → {len(orden)}.",
    ))
    if previo:
        ya = [p for p in orden if p in instalados]
        lineas.append(t(
            idioma,
            f"Ya presentes por {previo}: {', '.join(ya)}; faltan {len(orden)} − {len(ya)} = {respuesta}.",
            f"Already present through {previo}: {', '.join(ya)}; {len(orden)} − {len(ya)} = {respuesta} are missing.",
        ))
    metodo = t(
        idioma,
        "Recorro el grafo en anchura desde el paquete pedido y marco cada paquete al verlo por primera "
        "vez, así una dependencia compartida (un diamante) solo cuenta una vez.",
        "I walk the graph breadth-first from the requested package and mark each package the first "
        "time I see it, so a shared dependency (a diamond) counts only once.",
    )
    rondas = " → ".join(map(str, tamanos))
    comprobacion = t(
        idioma,
        f"cierre por rondas (añadir las dependencias de todo lo que ya está): {rondas}, estable en {len(conjunto)} "
        "paquetes" + (f"; quitando {len(conjunto) - respuesta} ya instalado(s) quedan {respuesta}." if previo else "."),
        f"closure by rounds (add the dependencies of everything already in): {rondas}, stable at {len(conjunto)} "
        "packages" + (f"; removing {len(conjunto) - respuesta} already installed leaves {respuesta}." if previo else "."),
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, respuesta


def _caminos_ci(necesita: dict[str, list[str]], job: str) -> list[list[str]]:
    if not necesita[job]:
        return [[job]]
    return [camino + [job] for previo in necesita[job] for camino in _caminos_ci(necesita, previo)]


def _etapas_ci(rng: random.Random, idioma: str) -> tuple[str, str, str, int] | None:
    jobs = sorted(rng.sample(JOBS_CI, rng.randint(6, 9)), key=JOBS_CI.index)
    duracion = {j: rng.randint(1, 15) for j in jobs}
    raices = rng.randint(1, 2)
    necesita = {j: (sorted(rng.sample(jobs[:i], min(i, rng.choice((1, 1, 2, 2, 3))))) if i >= raices else []) for i, j in enumerate(jobs)}
    medir_tiempo = rng.random() < 0.6
    peso = (lambda j: duracion[j]) if medir_tiempo else (lambda j: 1)
    mejor: dict[str, int] = {}
    previo_de: dict[str, str] = {}
    lineas = []
    for job in jobs:
        anteriores = necesita[job]
        base = max((mejor[p] for p in anteriores), default=0)
        mejor[job] = base + peso(job)
        if anteriores:
            elegido = max(anteriores, key=lambda p: (mejor[p], -jobs.index(p)))
            previo_de[job] = elegido
            lineas.append(f"{job}: max({', '.join(f'{p} = {mejor[p]}' for p in anteriores)}) + {peso(job)} = {mejor[job]}")
        else:
            lineas.append(f"{job}: " + t(idioma, f"sin needs → {mejor[job]}", f"no needs → {mejor[job]}"))
    respuesta = max(mejor.values())
    caminos = [c for j in jobs for c in _caminos_ci(necesita, j)]
    _exigir(respuesta == max(sum(peso(j) for j in c) for c in caminos), "ci: DP ≠ fuerza bruta")
    final = max(jobs, key=lambda j: (mejor[j], -jobs.index(j)))
    critico = [final]
    while critico[-1] in previo_de:
        critico.append(previo_de[critico[-1]])
    critico.reverse()
    _exigir(sum(peso(j) for j in critico) == respuesta, "ci: camino crítico reconstruido")
    bloques_job = []
    for job in jobs:
        needs = f"\n    needs: [{', '.join(necesita[job])}]" if necesita[job] else ""
        bloques_job.append(f"  {job}:  # {duracion[job]} min{needs}\n    runs-on: ubuntu-latest")
    bloque_yaml = _bloque("jobs:\n" + "\n".join(bloques_job), "yaml")
    if medir_tiempo:
        pregunta = t(
            idioma,
            "Con ejecutores ilimitados y sin esperas de cola, ¿cuántos minutos tarda como mínimo el pipeline completo?",
            "With unlimited runners and no queueing, how many minutes does the whole pipeline take at minimum?",
        )
    else:
        pregunta = t(
            idioma,
            "Ignorando las duraciones, ¿cuál es el número mínimo de etapas secuenciales (oleadas de jobs en paralelo) "
            "necesarias para ejecutar todo el pipeline?",
            "Ignoring the durations, what is the minimum number of sequential stages (waves of parallel jobs) "
            "needed to run the whole pipeline?",
        )
    instruccion = t(
        idioma,
        f"Un workflow de CI (estilo GitHub Actions; el comentario indica la duración de cada job):\n\n{bloque_yaml}\n\n{pregunta}",
        f"A CI workflow (GitHub Actions style; the comment gives each job's duration):\n\n{bloque_yaml}\n\n{pregunta}",
    )
    metodo = t(
        idioma,
        "Un job empieza cuando terminan todos sus needs, así que el pipeline dura lo que su camino "
        "más largo. Programación dinámica en orden topológico: valor(job) = max(valor de sus needs) + "
        + ("su duración." if medir_tiempo else "1 (una etapa más)."),
        "A job starts when all its needs finish, so the pipeline lasts as long as its longest path. "
        "Dynamic programming in topological order: value(job) = max(value of its needs) + "
        + ("its duration." if medir_tiempo else "1 (one more stage)."),
    )
    lineas.append(t(idioma, f"Máximo: {respuesta}, por {' → '.join(critico)}.", f"Maximum: {respuesta}, along {' → '.join(critico)}."))
    suma = " + ".join(str(peso(j)) for j in critico)
    comprobacion = t(
        idioma,
        f"enumerando los {len(caminos)} caminos que parten de un job sin needs, el más largo es {' → '.join(critico)} "
        f"= {suma} = {respuesta}.",
        f"enumerating the {len(caminos)} paths that start at a job without needs, the longest is {' → '.join(critico)} "
        f"= {suma} = {respuesta}.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, respuesta


def sistema_construccion(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("make_reconstruir", "docker_capas", "deps_transitivas", "etapas_ci"))
    generador = {
        "make_reconstruir": _make_reconstruir,
        "docker_capas": _docker_capas,
        "deps_transitivas": _deps_transitivas,
        "etapas_ci": _etapas_ci,
    }[modo]
    resultado = generador(rng, idioma)
    if resultado is None:
        return None
    instruccion, desarrollo, comprobacion, respuesta = resultado
    pasos = desarrollo + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "sistema_construccion")


# --- 87. Hashing consistente en un anillo -----------------------------------------------------------


def _dueno_bisect(posiciones: list[tuple[int, str]], punto: int) -> str:
    """Primer nodo en sentido horario (posición ≥ punto), con vuelta al principio del anillo."""

    indice = bisect.bisect_left([p for p, _ in posiciones], punto)
    return posiciones[indice % len(posiciones)][1]


def _dueno_fuerza_bruta(posiciones: list[tuple[int, str]], punto: int, tamano: int) -> str:
    return min(posiciones, key=lambda par: ((par[0] - punto) % tamano, par[0]))[1]


def _posiciones_distintas(rng: random.Random, tamano: int, cuantas: int, ocupadas: set[int]) -> list[int]:
    libres = [p for p in range(tamano) if p not in ocupadas]
    return rng.sample(libres, cuantas)


def hashing_consistente(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("propietario", "mover_al_anadir", "mover_al_quitar", "por_nodo", "virtuales"))
    tamano = rng.choice((360, 1000))
    n_fisicos = rng.randint(3, 5) if modo != "virtuales" else rng.randint(2, 3)
    replicas = rng.randint(2, 3) if modo == "virtuales" else 1
    nodos = [f"n{i}" for i in range(1, n_fisicos + 1)]
    puntos = _posiciones_distintas(rng, tamano, n_fisicos * replicas, set())
    posiciones = sorted((puntos[i], nodos[i % n_fisicos]) for i in range(len(puntos)))
    n_claves = rng.randint(6, 10)
    claves = {f"k{i}": p for i, p in enumerate(_posiciones_distintas(rng, tamano, n_claves, set(puntos)), 1)}
    duenos = {k: _dueno_bisect(posiciones, p) for k, p in claves.items()}
    _exigir(all(duenos[k] == _dueno_fuerza_bruta(posiciones, p, tamano) for k, p in claves.items()), "hashing: bisect ≠ fuerza bruta")
    if modo == "virtuales":
        texto_nodos = "; ".join(f"{n} → {', '.join(str(p) for p, m in posiciones if m == n)}" for n in nodos)
        texto_nodos = t(
            idioma,
            f"Cada nodo físico tiene {replicas} nodos virtuales en estas posiciones: {texto_nodos}.",
            f"Each physical node has {replicas} virtual nodes at these positions: {texto_nodos}.",
        )
    else:
        texto_nodos = t(
            idioma,
            "Nodos: ",
            "Nodes: ",
        ) + ", ".join(f"{n} {t(idioma, 'en', 'at')} {p}" for p, n in sorted(posiciones, key=lambda par: par[1])) + "."
    texto_claves = t(idioma, "Claves: ", "Keys: ") + ", ".join(f"{k} {t(idioma, 'en', 'at')} {p}" for k, p in claves.items()) + "."
    regla = t(
        idioma,
        f"Un anillo de hashing consistente tiene las posiciones 0 a {tamano - 1}. Cada clave la sirve "
        "el primer nodo que se encuentra avanzando en sentido horario (posición mayor o igual que la "
        f"de la clave; tras {tamano - 1} se vuelve a 0).",
        f"A consistent hashing ring has positions 0 to {tamano - 1}. Each key is served by the first "
        f"node found moving clockwise (position greater than or equal to the key's; after {tamano - 1} "
        "it wraps to 0).",
    )
    orden_anillo = ", ".join(f"{p} ({n})" for p, n in posiciones)
    lineas = [t(idioma, f"Nodos ordenados por posición: {orden_anillo}.", f"Nodes sorted by position: {orden_anillo}.")]
    if modo == "propietario" or (modo == "virtuales" and rng.random() < 0.4):
        clave = rng.choice(sorted(claves))
        punto = claves[clave]
        respuesta = duenos[clave]
        siguientes = [par for par in posiciones if par[0] >= punto]
        if siguientes:
            lineas.append(t(
                idioma,
                f"{clave} está en {punto}; la primera posición ≥ {punto} es {siguientes[0][0]} ({respuesta}).",
                f"{clave} is at {punto}; the first position ≥ {punto} is {siguientes[0][0]} ({respuesta}).",
            ))
        else:
            lineas.append(t(
                idioma,
                f"{clave} está en {punto}; no hay ninguna posición ≥ {punto}, así que se da la vuelta: "
                f"{posiciones[0][0]} ({respuesta}).",
                f"{clave} is at {punto}; no position is ≥ {punto}, so it wraps around: {posiciones[0][0]} ({respuesta}).",
            ))
        pregunta = t(
            idioma,
            f"¿Qué nodo físico sirve la clave {clave}? Responde con su nombre (por ejemplo, n2).",
            f"Which physical node serves key {clave}? Answer with its name (for example, n2).",
        )
        distancias = ", ".join(f"{n}@{p} = {(p - punto) % tamano}" for p, n in posiciones)
        comprobacion = t(
            idioma,
            f"distancias en sentido horario desde {punto}: {distancias}; la mínima es la de {respuesta}.",
            f"clockwise distances from {punto}: {distancias}; the smallest belongs to {respuesta}.",
        )
    elif modo in ("por_nodo", "virtuales"):
        nodo = rng.choice(nodos)
        suyas = sorted((k for k in claves if duenos[k] == nodo), key=lambda k: claves[k])
        respuesta = len(suyas)
        for p, n in posiciones:
            if n != nodo:
                continue
            anterior = posiciones[posiciones.index((p, n)) - 1][0]
            en_arco = [k for k in claves if (claves[k] - anterior - 1) % tamano < (p - anterior) % tamano]
            lineas.append(t(
                idioma,
                f"{nodo} en {p} cubre el arco ({anterior}, {p}]: {', '.join(en_arco) or 'ninguna clave'}.",
                f"{nodo} at {p} covers the arc ({anterior}, {p}]: {', '.join(en_arco) or 'no keys'}.",
            ))
        lineas.append(t(idioma, f"Total de {nodo}: {respuesta}.", f"Total for {nodo}: {respuesta}."))
        pregunta = t(idioma, f"¿Cuántas de las {n_claves} claves sirve {nodo}?", f"How many of the {n_claves} keys does {nodo} serve?")
        reparto = ", ".join(f"{n} = {sum(1 for k in claves if duenos[k] == n)}" for n in nodos)
        comprobacion = t(
            idioma,
            f"asignando cada clave por separado: {reparto}; suman {n_claves}.",
            f"assigning each key separately: {reparto}; they add up to {n_claves}.",
        )
        _exigir(sum(1 for k in claves if duenos[k] == nodo) == respuesta, "hashing: recuento por nodo")
    elif modo == "mover_al_anadir":
        nuevo = f"n{n_fisicos + 1}"
        punto_nuevo = _posiciones_distintas(rng, tamano, 1, set(puntos) | set(claves.values()))[0]
        despues = sorted(posiciones + [(punto_nuevo, nuevo)])
        movidas = [k for k in claves if _dueno_bisect(despues, claves[k]) != duenos[k]]
        _exigir(movidas == [k for k in claves if _dueno_fuerza_bruta(despues, claves[k], tamano) != duenos[k]], "hashing: añadir")
        anterior = despues[despues.index((punto_nuevo, nuevo)) - 1][0]
        en_arco = [k for k in claves if (claves[k] - anterior - 1) % tamano < (punto_nuevo - anterior) % tamano]
        _exigir(en_arco == movidas, "hashing: el arco del nodo nuevo no coincide con las claves movidas")
        if not movidas and rng.random() < 0.7:
            return None
        respuesta = len(movidas)
        cedente = _dueno_bisect(posiciones, punto_nuevo)
        lineas.append(t(
            idioma,
            f"{nuevo} en {punto_nuevo} queda entre la posición {anterior} y la siguiente, que es de {cedente}: solo "
            f"cambian las claves del arco ({anterior}, {punto_nuevo}].",
            f"{nuevo} at {punto_nuevo} sits between position {anterior} and the next one, which belongs to {cedente}: only "
            f"keys in the arc ({anterior}, {punto_nuevo}] change.",
        ))
        lineas.append(t(
            idioma,
            f"Claves en ese arco: {', '.join(f'{k} ({claves[k]})' for k in movidas) or 'ninguna'} → {respuesta}.",
            f"Keys in that arc: {', '.join(f'{k} ({claves[k]})' for k in movidas) or 'none'} → {respuesta}.",
        ))
        pregunta = t(
            idioma,
            f"Se añade un nodo {nuevo} en la posición {punto_nuevo}. ¿Cuántas de las {n_claves} claves cambian de nodo?",
            f"A node {nuevo} is added at position {punto_nuevo}. How many of the {n_claves} keys move to a different node?",
        )
        comprobacion = t(
            idioma,
            f"recalculando el dueño de las {n_claves} claves con y sin {nuevo}, cambian {respuesta}, "
            f"y todas pasan de {cedente} a {nuevo}.",
            f"recomputing the owner of all {n_claves} keys with and without {nuevo}, {respuesta} change, "
            f"all of them from {cedente} to {nuevo}.",
        )
        _exigir(all(duenos[k] == cedente for k in movidas), "hashing: las claves movidas no venían del sucesor")
    else:
        quitado = rng.choice(nodos)
        despues = [par for par in posiciones if par[1] != quitado]
        movidas = [k for k in claves if _dueno_bisect(despues, claves[k]) != duenos[k]]
        _exigir(movidas == [k for k in claves if duenos[k] == quitado], "hashing: quitar")
        if not movidas and rng.random() < 0.7:
            return None
        respuesta = len(movidas)
        heredero = _dueno_bisect(despues, {n: p for p, n in posiciones}[quitado])
        lineas.append(t(
            idioma,
            f"Al quitar {quitado} solo se mueven sus claves; las demás siguen encontrando el mismo nodo.",
            f"Removing {quitado} only moves its own keys; the rest still find the same node.",
        ))
        lineas.append(t(
            idioma,
            f"Claves de {quitado}: {', '.join(f'{k} ({claves[k]})' for k in movidas)} → {respuesta}; pasan a {heredero}."
            if movidas else f"{quitado} no sirve ninguna clave → 0.",
            f"Keys of {quitado}: {', '.join(f'{k} ({claves[k]})' for k in movidas)} → {respuesta}; they go to {heredero}."
            if movidas else f"{quitado} serves no key → 0.",
        ))
        pregunta = t(
            idioma,
            f"Se retira el nodo {quitado}. ¿Cuántas de las {n_claves} claves cambian de nodo?",
            f"Node {quitado} is removed. How many of the {n_claves} keys move to a different node?",
        )
        comprobacion = t(
            idioma,
            f"recalculando el dueño de cada clave sin {quitado} por distancia mínima en sentido horario, "
            f"cambian exactamente {respuesta}.",
            f"recomputing each key's owner without {quitado} by minimum clockwise distance, exactly {respuesta} change.",
        )
        cambian = sum(1 for k in claves if _dueno_fuerza_bruta(despues, claves[k], tamano) != duenos[k])
        _exigir(cambian == respuesta, "hashing: quitar (fuerza bruta)")
    instruccion = f"{regla} {texto_nodos} {texto_claves} {pregunta}"
    metodo = t(
        idioma,
        "Ordeno las posiciones de los nodos y, para cada clave, busco la primera posición mayor o igual "
        "(búsqueda binaria), con vuelta al principio si no la hay.",
        "I sort the node positions and, for each key, look for the first position greater than or equal "
        "to it (binary search), wrapping to the start if there is none.",
    )
    pasos = metodo + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "hashing_consistente")


# --- 88. Relojes lógicos de Lamport y vectoriales ---------------------------------------------------

LETRAS_PROCESO = ("a", "b", "c")


@dataclass(frozen=True)
class _EventoDistribuido:
    nombre: str
    proceso: int
    tipo: str
    mensaje: str
    otro: int


def _historia_distribuida(rng: random.Random) -> list[_EventoDistribuido] | None:
    """Intercala eventos de P1..P3; cada recepción corresponde a un envío anterior y al final se entregan los pendientes."""
    eventos: list[_EventoDistribuido] = []
    cuenta = [0, 0, 0]
    pendientes: list[tuple[str, int, int]] = []
    objetivo, n_mensajes = rng.randint(8, 11), 0

    def anadir(proceso: int, tipo: str, mensaje: str = "", otro: int = -1) -> None:
        cuenta[proceso] += 1
        eventos.append(_EventoDistribuido(f"{LETRAS_PROCESO[proceso]}{cuenta[proceso]}", proceso, tipo, mensaje, otro))

    while len(eventos) < objetivo or pendientes:
        if len(eventos) >= objetivo:
            mensaje, origen, destino = pendientes.pop(0)
            anadir(destino, "recibe", mensaje, origen)
            continue
        proceso = rng.randrange(3)
        mios = [m for m in pendientes if m[2] == proceso]
        azar = rng.random()
        if mios and azar < 0.5:
            elegido = rng.choice(mios)
            pendientes.remove(elegido)
            anadir(proceso, "recibe", elegido[0], elegido[1])
        elif azar < 0.8 and len(pendientes) < 3:
            n_mensajes += 1
            destino = rng.choice([q for q in range(3) if q != proceso])
            pendientes.append((f"m{n_mensajes}", proceso, destino))
            anadir(proceso, "envia", f"m{n_mensajes}", destino)
        else:
            anadir(proceso, "local")
    if n_mensajes < 2 or min(cuenta) < 2:
        return None
    return eventos


def _relojes_simulados(
    eventos: list[_EventoDistribuido],
) -> tuple[dict[str, int], dict[str, tuple[int, ...]], dict[str, tuple[int, list[int]]]]:
    lamport_proceso, vector_proceso = [0, 0, 0], [[0, 0, 0] for _ in range(3)]
    marcas: dict[str, tuple[int, list[int]]] = {}
    lamport, vector, recibido = {}, {}, {}
    for e in eventos:
        p = e.proceso
        if e.tipo == "recibe":
            marca_l, marca_v = marcas[e.mensaje]
            recibido[e.nombre] = (marca_l, list(marca_v))
            lamport_proceso[p] = max(lamport_proceso[p], marca_l)
            vector_proceso[p] = [max(x, y) for x, y in zip(vector_proceso[p], marca_v)]
        lamport_proceso[p] += 1
        vector_proceso[p][p] += 1
        lamport[e.nombre] = lamport_proceso[p]
        vector[e.nombre] = tuple(vector_proceso[p])
        if e.tipo == "envia":
            marcas[e.mensaje] = (lamport_proceso[p], list(vector_proceso[p]))
    return lamport, vector, recibido


def _pasado_causal(eventos: list[_EventoDistribuido]) -> tuple[dict[str, set[str]], dict[str, int], dict[str, str]]:
    """Segundo recorrido, sobre el grafo de causalidad: predecesores inmediatos (local anterior y envío del mensaje)."""
    predecesores: dict[str, list[str]] = {}
    ultimo = ["", "", ""]
    envio = {e.mensaje: e.nombre for e in eventos if e.tipo == "envia"}
    for e in eventos:
        predecesores[e.nombre] = [x for x in (ultimo[e.proceso], envio.get(e.mensaje, "") if e.tipo == "recibe" else "") if x]
        ultimo[e.proceso] = e.nombre
    pasado: dict[str, set[str]] = {}
    cadena: dict[str, int] = {}
    previo: dict[str, str] = {}

    def visitar(nombre: str) -> None:
        if nombre in pasado:
            return
        conjunto, mejor = {nombre}, 0
        for p in predecesores[nombre]:
            visitar(p)
            conjunto |= pasado[p]
            if cadena[p] > mejor:
                mejor, previo[nombre] = cadena[p], p
        pasado[nombre], cadena[nombre] = conjunto, mejor + 1

    for e in eventos:
        visitar(e.nombre)
    return pasado, cadena, previo


def _vector_menor_igual(a, b) -> bool:
    return all(x <= y for x, y in zip(a, b))


def _vector_txt(v) -> str:
    return "[" + ", ".join(map(str, v)) + "]"


def relojes_logicos(rng: random.Random, idioma: str) -> Problema | None:
    eventos = _historia_distribuida(rng)
    if eventos is None:
        return None
    lamport, vector, recibido = _relojes_simulados(eventos)
    pasado, cadena, previo = _pasado_causal(eventos)
    proceso_de = {e.nombre: e.proceso for e in eventos}
    for e in eventos:
        _exigir(cadena[e.nombre] == lamport[e.nombre], "relojes: Lamport ≠ cadena causal más larga")
        por_proceso = [sum(1 for x in pasado[e.nombre] if proceso_de[x] == j) for j in range(3)]
        _exigir(list(vector[e.nombre]) == por_proceso, "relojes: vector ≠ pasado causal")
    for a in eventos:
        for b in eventos:
            antes = a.nombre != b.nombre and _vector_menor_igual(vector[a.nombre], vector[b.nombre])
            _exigir(antes == (a.nombre in pasado[b.nombre] and a.nombre != b.nombre), "relojes: orden vectorial ≠ alcanzabilidad")
            _exigir(not antes or lamport[a.nombre] < lamport[b.nombre], "relojes: a→b sin L(a) < L(b)")
    modo = rng.choice(("lamport", "vector", "concurrentes", "orden_total"))
    candidatos = [e.nombre for e in eventos if len(pasado[e.nombre]) > int(e.nombre[1:]) or modo == "concurrentes"]
    if not candidatos:
        return None
    objetivo = rng.choice(candidatos)
    lineas = []
    for e in eventos:
        texto = f"{e.nombre}: L = {lamport[e.nombre]}, V = {_vector_txt(vector[e.nombre])}"
        if e.tipo == "recibe":
            marca_l, marca_v = recibido[e.nombre]
            texto += t(
                idioma,
                f" (recibe {e.mensaje} con L = {marca_l} y V = {_vector_txt(marca_v)}: máximo y +1)",
                f" (receives {e.mensaje} with L = {marca_l} and V = {_vector_txt(marca_v)}: maximum and +1)",
            )
        lineas.append(texto)
    if modo == "lamport":
        respuesta = lamport[objetivo]
        pregunta = t(idioma, f"¿Qué marca de Lamport tiene el evento {objetivo}?", f"What Lamport timestamp does event {objetivo} get?")
        camino = [objetivo]
        while camino[-1] in previo:
            camino.append(previo[camino[-1]])
        comprobacion = t(
            idioma,
            f"la cadena causal más larga que termina en {objetivo} tiene {respuesta} eventos: {' → '.join(reversed(camino))}.",
            f"the longest causal chain ending at {objetivo} has {respuesta} events: {' → '.join(reversed(camino))}.",
        )
        _exigir(len(camino) == respuesta, "relojes: camino de Lamport")
    elif modo == "vector":
        if rng.random() < 0.5:
            componente = rng.randrange(3)
            respuesta = vector[objetivo][componente]
            pregunta = t(
                idioma,
                f"¿Cuánto vale la componente de P{componente + 1} en el reloj vectorial del evento {objetivo}?",
                f"What is the P{componente + 1} component of the vector clock of event {objetivo}?",
            )
            suyos = sorted((x for x in pasado[objetivo] if proceso_de[x] == componente), key=lambda x: int(x[1:]))
            comprobacion = t(
                idioma,
                f"eventos de P{componente + 1} en el pasado causal de {objetivo} (incluido él si es suyo): "
                f"{', '.join(suyos) or 'ninguno'} → {respuesta}.",
                f"P{componente + 1} events in the causal past of {objetivo} (itself included if it belongs "
                f"to it): {', '.join(suyos) or 'none'} → {respuesta}.",
            )
        else:
            respuesta = sum(vector[objetivo])
            pregunta = t(
                idioma,
                f"¿Cuánto suman las tres componentes del reloj vectorial del evento {objetivo}?",
                f"What is the sum of the three components of the vector clock of event {objetivo}?",
            )
            comprobacion = t(
                idioma,
                f"la suma cuenta los eventos del pasado causal de {objetivo}, incluido él: {', '.join(sorted(pasado[objetivo]))} "
                f"→ {len(pasado[objetivo])}.",
                f"the sum counts the events in the causal past of {objetivo}, itself included: {', '.join(sorted(pasado[objetivo]))} "
                f"→ {len(pasado[objetivo])}.",
            )
            _exigir(respuesta == len(pasado[objetivo]), "relojes: suma vectorial")
    elif modo == "concurrentes":
        v_objetivo = vector[objetivo]
        concurrentes = [
            e.nombre for e in eventos
            if not _vector_menor_igual(vector[e.nombre], v_objetivo) and not _vector_menor_igual(v_objetivo, vector[e.nombre])
        ]
        respuesta = len(concurrentes)
        antes = len(pasado[objetivo]) - 1
        despues = sum(1 for e in eventos if objetivo in pasado[e.nombre] and e.nombre != objetivo)
        _exigir(respuesta == len(eventos) - 1 - antes - despues, "relojes: concurrentes")
        pregunta = t(
            idioma,
            f"Según los relojes vectoriales, ¿cuántos eventos son concurrentes con {objetivo} (ni ocurren antes ni después)?",
            f"According to vector clocks, how many events are concurrent with {objetivo} (neither happen before nor after it)?",
        )
        lineas.append(t(
            idioma,
            f"Concurrentes con {objetivo} (ningún vector ≤ el otro): {', '.join(concurrentes) or 'ninguno'} → {respuesta}.",
            f"Concurrent with {objetivo} (neither vector ≤ the other): {', '.join(concurrentes) or 'none'} → {respuesta}.",
        ))
        comprobacion = t(
            idioma,
            f"de los {len(eventos) - 1} otros eventos, {antes} están en su pasado causal y {despues} "
            f"en su futuro: {len(eventos) - 1} − {antes} − {despues} = {respuesta}.",
            f"of the {len(eventos) - 1} other events, {antes} are in its causal past and {despues} in "
            f"its future: {len(eventos) - 1} − {antes} − {despues} = {respuesta}.",
        )
    else:
        orden = sorted(eventos, key=lambda e: (lamport[e.nombre], e.proceso))
        respuesta = [e.nombre for e in orden].index(objetivo) + 1
        menores = sum(1 for e in eventos if (lamport[e.nombre], e.proceso) < (lamport[objetivo], proceso_de[objetivo]))
        _exigir(menores + 1 == respuesta, "relojes: orden total")
        pregunta = t(
            idioma,
            "Se ordenan todos los eventos por (marca de Lamport, número de proceso), desempatando por "
            f"el proceso de menor número. ¿En qué posición (1 = primero) queda {objetivo}?",
            "All events are ordered by (Lamport timestamp, process number), breaking ties by the lower "
            f"process number. In which position (1 = first) does {objetivo} end up?",
        )
        lineas.append(t(
            idioma,
            f"Orden total: {', '.join(f'{e.nombre}({lamport[e.nombre]})' for e in orden)}; {objetivo} es el {respuesta}.º.",
            f"Total order: {', '.join(f'{e.nombre}({lamport[e.nombre]})' for e in orden)}; {objetivo} is number {respuesta}.",
        ))
        comprobacion = t(
            idioma,
            f"{menores} eventos tienen (L, proceso) menor que ({lamport[objetivo]}, P{proceso_de[objetivo] + 1}), "
            f"así que {objetivo} va en la posición {menores} + 1 = {respuesta}.",
            f"{menores} events have a smaller (L, process) than ({lamport[objetivo]}, P{proceso_de[objetivo] + 1}), "
            f"so {objetivo} goes in position {menores} + 1 = {respuesta}.",
        )
    descripcion = []
    for proceso in range(3):
        partes = []
        for e in (x for x in eventos if x.proceso == proceso):
            if e.tipo == "local":
                partes.append(t(idioma, f"{e.nombre} evento local", f"{e.nombre} local event"))
            elif e.tipo == "envia":
                partes.append(t(idioma, f"{e.nombre} envía {e.mensaje} a P{e.otro + 1}", f"{e.nombre} sends {e.mensaje} to P{e.otro + 1}"))
            else:
                partes.append(t(idioma, f"{e.nombre} recibe {e.mensaje}", f"{e.nombre} receives {e.mensaje}"))
        descripcion.append(f"P{proceso + 1}: " + "; ".join(partes))
    reglas = t(
        idioma,
        "Todos los relojes empiezan a 0. Lamport: cada evento suma 1 a su reloj; al recibir, el reloj "
        "pasa a max(propio, marca del mensaje) + 1. Vectorial: cada evento suma 1 a su componente; "
        "al recibir, se toma el máximo componente a componente y luego se suma 1 a la propia.",
        "All clocks start at 0. Lamport: every event adds 1 to its clock; on receive, the clock becomes "
        "max(own, message timestamp) + 1. Vector: every event adds 1 to its own component; on receive, "
        "take the component-wise maximum and then add 1 to its own.",
    )
    bloque = _bloque("\n".join(descripcion), "text")
    instruccion = t(
        idioma,
        f"Tres procesos intercambian mensajes; los eventos de cada uno, en orden:\n\n{bloque}\n\n{reglas} {pregunta}",
        f"Three processes exchange messages; each one's events, in order:\n\n{bloque}\n\n{reglas} {pregunta}",
    )
    metodo = t(
        idioma,
        "Calculo los relojes en un orden compatible con la causalidad (cada recepción después de su envío):",
        "I compute the clocks in an order consistent with causality (every receive after its send):",
    )
    pasos = metodo + "\n\n" + _enumerar(lineas) + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, str(respuesta), "relojes_logicos")


# --- 89. TCP, HTTP y DNS: transferencia y protocolo --------------------------------------------------

MODULO_SEQ = 2**32


def _texto_trozo(rng: random.Random, longitud: int) -> str:
    palabras: list[str] = []
    while len("-".join(palabras)) < longitud:
        palabras.append(rng.choice(PALABRAS))
    return "-".join(palabras)[:longitud]


def _decodificar_chunked(crudo: bytes) -> bytes:
    """Decodificador independiente: lee la línea de tamaño, los datos y exige el CRLF tras cada trozo."""
    cuerpo, posicion = b"", 0
    while True:
        fin_linea = crudo.index(b"\r\n", posicion)
        tamano = int(crudo[posicion:fin_linea], 16)
        posicion = fin_linea + 2
        if tamano == 0:
            _exigir(crudo[posicion:] == b"\r\n", "chunked: falta el CRLF final")
            return cuerpo
        cuerpo += crudo[posicion : posicion + tamano]
        _exigir(crudo[posicion + tamano : posicion + tamano + 2] == b"\r\n", "chunked: trozo sin CRLF")
        posicion += tamano + 2


def _chunked(rng: random.Random, idioma: str) -> tuple[str, str, str, str] | None:
    tamanos = [rng.randint(5, 60) for _ in range(rng.randint(2, 4))]
    if max(tamanos) < 16:
        return None
    mayusculas = rng.random() < 0.3
    hexas = [f"{n:X}" if mayusculas else f"{n:x}" for n in tamanos]
    trozos = [_texto_trozo(rng, n) for n in tamanos]
    crudo = b"".join(f"{h}\r\n".encode("ascii") + d.encode("ascii") + b"\r\n" for h, d in zip(hexas, trozos)) + b"0\r\n\r\n"
    decodificado = _decodificar_chunked(crudo)
    _exigir(len(decodificado) == sum(tamanos) and decodificado == "".join(trozos).encode("ascii"), "chunked: decodificación")
    en_red = rng.random() < 0.4
    respuesta = len(crudo) if en_red else sum(tamanos)
    lineas_cuerpo = [x for h, d in zip(hexas, trozos) for x in (h, d)] + ["0", ""]
    mensaje = "\n".join(["HTTP/1.1 200 OK", "Content-Type: text/plain", "Transfer-Encoding: chunked", ""] + lineas_cuerpo)
    pregunta = (
        t(
            idioma,
            "¿Cuántos bytes ocupa en la conexión el cuerpo codificado (desde la primera línea de tamaño "
            "hasta el CRLF final incluido)?",
            "How many bytes does the encoded body take on the connection (from the first size line up to and including the final CRLF)?",
        )
        if en_red
        else t(idioma, "¿Cuántos bytes tiene el cuerpo una vez decodificado?", "How many bytes does the body have once decoded?")
    )
    instruccion = t(
        idioma,
        f"Una respuesta HTTP/1.1 llega así (cada línea termina en CRLF, sin trailers):\n\n{_bloque(mensaje, 'http')}\n\n{pregunta}",
        f"An HTTP/1.1 response arrives like this (every line ends in CRLF, no trailers):\n\n{_bloque(mensaje, 'http')}\n\n{pregunta}",
    )
    lineas = [t(
        idioma,
        f"Trozo {i}: tamaño 0x{h} = {n} bytes.",
        f"Chunk {i}: size 0x{h} = {n} bytes.",
    ) for i, (h, n) in enumerate(zip(hexas, tamanos), 1)]
    lineas.append(t(
        idioma,
        f"Datos: {' + '.join(map(str, tamanos))} = {sum(tamanos)} bytes; el trozo 0 marca el final.",
        f"Data: {' + '.join(map(str, tamanos))} = {sum(tamanos)} bytes; the 0 chunk marks the end.",
    ))
    if en_red:
        extra = " + ".join(f"({len(h)} + 2 + 2)" for h in hexas)
        lineas.append(t(
            idioma,
            f"Cada trozo añade su línea de tamaño, su CRLF y el CRLF tras los datos: {extra} = {len(crudo) - sum(tamanos) - 5} "
            "bytes; el cierre «0» + CRLF + CRLF suma 5.",
            f"Each chunk adds its size line, its CRLF and the CRLF after the data: {extra} = {len(crudo) - sum(tamanos) - 5} "
            "bytes; the closing \"0\" + CRLF + CRLF adds 5.",
        ))
        lineas.append(f"{sum(tamanos)} + {len(crudo) - sum(tamanos) - 5} + 5 = {len(crudo)}.")
    metodo = t(
        idioma,
        "En chunked cada trozo va precedido por su tamaño en hexadecimal; el tamaño cuenta solo los datos, no los CRLF.",
        "In chunked encoding each chunk is preceded by its size in hexadecimal; the size counts only the data, not the CRLFs.",
    )
    comprobacion = t(
        idioma,
        f"construyendo los bytes reales y decodificándolos se obtienen {len(decodificado)} bytes de "
        f"cuerpo a partir de {len(crudo)} bytes en la conexión.",
        f"building the real bytes and decoding them yields {len(decodificado)} body bytes out of {len(crudo)} bytes on the connection.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)


def _seq_final(rng: random.Random, idioma: str) -> tuple[str, str, str, str]:
    isn = MODULO_SEQ - rng.randint(1, 60000) if rng.random() < 0.4 else rng.randrange(MODULO_SEQ)
    segmentos, tamano = rng.randint(2, 12), rng.choice((536, 1000, 1200, 1448, 1460))
    preguntar_ack = rng.random() < 0.6
    con_fin = preguntar_ack and rng.random() < 0.5
    secuencia = (isn + 1) % MODULO_SEQ
    for _ in range(segmentos - (0 if preguntar_ack else 1)):
        secuencia = (secuencia + tamano) % MODULO_SEQ
    if con_fin:
        secuencia = (secuencia + 1) % MODULO_SEQ
    consumido = 1 + (segmentos if preguntar_ack else segmentos - 1) * tamano + (1 if con_fin else 0)
    _exigir(secuencia == (isn + consumido) % MODULO_SEQ, "seq: paso a paso ≠ fórmula")
    respuesta = secuencia
    if preguntar_ack:
        pregunta = t(
            idioma,
            f"¿Qué número de reconocimiento (ACK) envía el servidor después de recibir todo{' y el FIN' if con_fin else ''}?",
            f"What acknowledgement number (ACK) does the server send after receiving everything{' and the FIN' if con_fin else ''}?",
        )
    else:
        pregunta = t(
            idioma,
            "¿Qué número de secuencia lleva el último segmento de datos?",
            "What sequence number does the last data segment carry?",
        )
    instruccion = t(
        idioma,
        f"Un cliente TCP elige ISN = {isn}. Tras el handshake envía {segmentos} segmentos de {tamano} "
        f"bytes de datos cada uno{', y después un FIN' if con_fin else ''}. Los números de secuencia "
        f"son módulo 2^32. {pregunta} Responde en decimal.",
        f"A TCP client picks ISN = {isn}. After the handshake it sends {segmentos} segments of {tamano} "
        f"data bytes each{', and then a FIN' if con_fin else ''}. Sequence numbers are modulo 2^32. "
        f"{pregunta} Answer in decimal.",
    )
    lineas = [t(
        idioma,
        f"El SYN consume un número: el primer byte de datos lleva ISN + 1 = {(isn + 1) % MODULO_SEQ}.",
        f"The SYN consumes one number: the first data byte carries ISN + 1 = {(isn + 1) % MODULO_SEQ}.",
    )]
    if preguntar_ack:
        lineas.append(t(
            idioma,
            f"Los datos ocupan {segmentos} × {tamano} = {segmentos * tamano} números.",
            f"The data take {segmentos} × {tamano} = {segmentos * tamano} numbers.",
        ))
        if con_fin:
            lineas.append(t(idioma, "El FIN también consume un número.", "The FIN also consumes one number."))
        lineas.append(t(
            idioma,
            f"ACK = siguiente byte esperado = ISN + {consumido} = {isn + consumido}",
            f"ACK = next expected byte = ISN + {consumido} = {isn + consumido}",
        ))
    else:
        lineas.append(t(
            idioma,
            f"El último segmento empieza tras {segmentos - 1} segmentos completos: ISN + 1 + {segmentos - 1} "
            f"× {tamano} = ISN + {consumido} = {isn + consumido}",
            f"The last segment starts after {segmentos - 1} full segments: ISN + 1 + {segmentos - 1} "
            f"× {tamano} = ISN + {consumido} = {isn + consumido}",
        ))
    if isn + consumido >= MODULO_SEQ:
        lineas[-1] += t(
            idioma,
            f", que supera 2^32: {isn + consumido} − {MODULO_SEQ} = {respuesta}.",
            f", which exceeds 2^32: {isn + consumido} − {MODULO_SEQ} = {respuesta}.",
        )
    else:
        lineas[-1] += "."
    metodo = t(
        idioma,
        "Cada byte de datos consume un número de secuencia, y también el SYN y el FIN.",
        "Every data byte consumes one sequence number, and so do SYN and FIN.",
    )
    comprobacion = t(
        idioma,
        f"({respuesta} − {isn}) mod 2^32 = {(respuesta - isn) % MODULO_SEQ}, exactamente los {consumido} números consumidos.",
        f"({respuesta} − {isn}) mod 2^32 = {(respuesta - isn) % MODULO_SEQ}, exactly the {consumido} numbers consumed.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)


def _flujo_conexion(tls: str, idioma: str) -> list[str]:
    flujo = ["→ SYN", "← SYN-ACK"]
    if tls == "1.2":
        flujo += [
            "→ ACK + ClientHello",
            "← ServerHello, Certificate, ServerHelloDone",
            "→ ClientKeyExchange, ChangeCipherSpec, Finished",
            "← ChangeCipherSpec, Finished",
        ]
    elif tls == "1.3":
        flujo += ["→ ACK + ClientHello", "← ServerHello … Finished"]
    return flujo + [t(
        idioma,
        "→ petición GET",
        "→ GET request",
    ), t(idioma, "← primer byte de la respuesta", "← first byte of the response")]


def _rtts(rng: random.Random, idioma: str) -> tuple[str, str, str, str] | None:
    tls = rng.choice(("sin", "1.2", "1.3"))
    peticiones = rng.randint(1, 5)
    reutiliza = peticiones > 1 and rng.random() < 0.5
    rtt = rng.choice((10, 20, 25, 40, 50, 80, 100, 150))
    preparacion = 1 + {"sin": 0, "1.2": 2, "1.3": 1}[tls]
    total_rtt = preparacion + peticiones if reutiliza else peticiones * (preparacion + 1)
    flujo = _flujo_conexion(tls, idioma)
    viajes = (len(flujo) - 2 + 2 * peticiones) if reutiliza else peticiones * len(flujo)
    _exigir(viajes == 2 * total_rtt, "rtts: viajes de ida ≠ 2 × RTT")
    en_ms = rng.random() < 0.5
    respuesta = total_rtt * rtt if en_ms else total_rtt
    capa = {"sin": t(idioma, "HTTP sin cifrar", "plain HTTP"), "1.2": "HTTPS (TLS 1.2)", "1.3": "HTTPS (TLS 1.3)"}[tls]
    if peticiones == 1:
        escenario = t(
            idioma,
            f"Un cliente hace una petición {capa} a un servidor con RTT de {rtt} ms.",
            f"A client makes one {capa} request to a server with a {rtt} ms RTT.",
        )
    elif reutiliza:
        escenario = t(
            idioma,
            f"Un cliente hace {peticiones} peticiones {capa} secuenciales (cada una espera a la respuesta anterior) a un servidor "
            f"con RTT de {rtt} ms, reutilizando la misma conexión (keep-alive).",
            f"A client makes {peticiones} sequential {capa} requests (each waits for the previous response) to a server "
            f"with a {rtt} ms RTT, reusing the same connection (keep-alive).",
        )
    else:
        escenario = t(
            idioma,
            f"Un cliente hace {peticiones} peticiones {capa} secuenciales (cada una espera a la respuesta anterior) a un servidor "
            f"con RTT de {rtt} ms, abriendo una conexión nueva para cada una (sin keep-alive).",
            f"A client makes {peticiones} sequential {capa} requests (each waits for the previous response) to a server "
            f"with a {rtt} ms RTT, opening a new connection for each one (no keep-alive).",
        )
    unidad = t(
        idioma,
        "¿cuántos milisegundos pasan",
        "how many milliseconds pass",
    ) if en_ms else t(idioma, "¿cuántos RTT pasan", "how many RTTs pass")
    ultima = t(idioma, "la última respuesta", "the last response") if peticiones > 1 else t(idioma, "la respuesta", "the response")
    instruccion = t(
        idioma,
        f"{escenario} Con handshakes completos (sin reanudación de sesión, 0-RTT ni TCP Fast Open) e ignorando tiempos "
        f"de transmisión y de proceso, {unidad} desde el primer SYN hasta que llega el primer byte de {ultima}?",
        f"{escenario} With full handshakes (no session resumption, 0-RTT or TCP Fast Open) and ignoring transmission "
        f"and processing times, {unidad} from the first SYN until the first byte of {ultima} arrives?",
    )
    lineas = [t(
        idioma,
        f"Una conexión completa: {' | '.join(flujo)} = {len(flujo)} viajes de ida = {len(flujo) // 2} RTT.",
        f"One full connection: {' | '.join(flujo)} = {len(flujo)} one-way trips = {len(flujo) // 2} RTT.",
    )]
    lineas.append(t(
        idioma,
        f"Preparación (TCP{'' if tls == 'sin' else ' + TLS ' + tls}): {preparacion} RTT; cada petición/respuesta: 1 RTT.",
        f"Setup (TCP{'' if tls == 'sin' else ' + TLS ' + tls}): {preparacion} RTT; each request/response: 1 RTT.",
    ))
    if peticiones == 1:
        lineas.append(t(
            idioma,
            f"Una sola petición: {preparacion} + 1 = {total_rtt} RTT.",
            f"A single request: {preparacion} + 1 = {total_rtt} RTT.",
        ))
    elif reutiliza:
        lineas.append(t(
            idioma,
            f"Con keep-alive la preparación se paga una vez: {preparacion} + {peticiones} × 1 = {total_rtt} RTT.",
            f"With keep-alive the setup is paid once: {preparacion} + {peticiones} × 1 = {total_rtt} RTT.",
        ))
    else:
        lineas.append(t(
            idioma,
            f"Sin reutilizar, cada petición paga todo: {peticiones} × ({preparacion} + 1) = {total_rtt} RTT.",
            f"Without reuse, every request pays everything: {peticiones} × ({preparacion} + 1) = {total_rtt} RTT.",
        ))
    if en_ms:
        lineas.append(f"{total_rtt} × {rtt} ms = {respuesta} ms.")
    metodo = t(
        idioma,
        "Cuento los viajes de ida que tienen que esperar al anterior; dos viajes forman un RTT.",
        "I count the one-way trips that must wait for the previous one; two trips make one RTT.",
    )
    comprobacion = t(
        idioma,
        f"enumerando todos los mensajes del cronograma salen {viajes} viajes de ida = {viajes // 2} RTT.",
        f"listing every message on the timeline gives {viajes} one-way trips = {viajes // 2} RTT.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)


def _cwnd_simulada(cwnd: int, umbral: int, rtts: int) -> list[int]:
    valores = [cwnd]
    for _ in range(rtts):
        cwnd = min(2 * cwnd, umbral) if cwnd < umbral else cwnd + 1
        valores.append(cwnd)
    return valores


def _duplicaciones_hasta(cwnd: int, umbral: int) -> int:
    """Menor d con cwnd · 2^d ≥ umbral, sin bucles: longitud en bits de ⌈umbral / cwnd⌉ − 1."""
    return max(0, (-(-umbral // cwnd) - 1).bit_length())


def _cwnd_formula(cwnd: int, umbral: int, rtts: int) -> int:
    duplicaciones = _duplicaciones_hasta(cwnd, umbral)
    return min(cwnd * 2**rtts, umbral) if rtts <= duplicaciones else umbral + rtts - duplicaciones


def _slow_start(rng: random.Random, idioma: str) -> tuple[str, str, str, str] | None:
    inicial, umbral = rng.choice((1, 2, 4, 10)), rng.choice((8, 12, 16, 20, 24, 32, 48, 64))
    if umbral <= inicial:
        return None
    rtts = rng.randint(2, 9)
    perdida = rng.choice(("ninguna", "ninguna", "triple_ack", "timeout"))
    tramo = _cwnd_simulada(inicial, umbral, rtts)
    _exigir(tramo[-1] == _cwnd_formula(inicial, umbral, rtts), "slow start: simulación ≠ fórmula")
    evitacion = t(idioma, "evitación de congestión", "congestion avoidance")
    lineas = [f"RTT {i}: cwnd = {c} ({'slow start' if tramo[i - 1] < umbral else evitacion})" for i, c in enumerate(tramo[1:], 1)]
    regla_perdida, extra = "", 0
    respuesta = tramo[-1]
    if perdida != "ninguna":
        extra = rng.randint(2, 6)
        nuevo_umbral = max(tramo[-1] // 2, 2)
        reinicio = nuevo_umbral if perdida == "triple_ack" else 1
        segundo = _cwnd_simulada(reinicio, nuevo_umbral, extra)
        _exigir(segundo[-1] == _cwnd_formula(reinicio, nuevo_umbral, extra), "slow start: tras la pérdida")
        respuesta = segundo[-1]
        if perdida == "triple_ack":
            causa = t(
                idioma,
                "tres ACK duplicados (Reno: ssthresh = cwnd/2 redondeado hacia abajo, mínimo 2, y cwnd = ssthresh)",
                "three duplicate ACKs (Reno: ssthresh = cwnd/2 rounded down, minimum 2, and cwnd = ssthresh)",
            )
        else:
            causa = t(
                idioma,
                "timeout (ssthresh = cwnd/2 redondeado hacia abajo, mínimo 2, y cwnd = 1)",
                "a timeout (ssthresh = cwnd/2 rounded down, minimum 2, and cwnd = 1)",
            )
        regla_perdida = t(
            idioma,
            f" Justo después se detecta una pérdida por {causa} y pasan {extra} RTT más sin pérdidas.",
            f" Right after that a loss is detected through {causa} and {extra} more loss-free RTTs pass.",
        )
        lineas.append(t(
            idioma,
            f"Pérdida: ssthresh = max({tramo[-1]} // 2, 2) = {nuevo_umbral}; cwnd = {reinicio}.",
            f"Loss: ssthresh = max({tramo[-1]} // 2, 2) = {nuevo_umbral}; cwnd = {reinicio}.",
        ))
        lineas += [f"RTT {rtts}+{i}: cwnd = {c}" for i, c in enumerate(segundo[1:], 1)]
        comprobacion = t(
            idioma,
            f"por fórmula, antes de la pérdida cwnd = {_cwnd_formula(inicial, umbral, rtts)}; después, "
            f"partiendo de {reinicio} con ssthresh {nuevo_umbral}, {extra} RTT dan {_cwnd_formula(reinicio, nuevo_umbral, extra)}.",
            f"by formula, before the loss cwnd = {_cwnd_formula(inicial, umbral, rtts)}; afterwards, "
            f"starting from {reinicio} with ssthresh {nuevo_umbral}, {extra} RTTs give {_cwnd_formula(reinicio, nuevo_umbral, extra)}.",
        )
    else:
        duplicaciones = _duplicaciones_hasta(inicial, umbral)
        lineales = rtts - duplicaciones
        if lineales > 0:
            cierre = t(
                idioma,
                f"con {rtts} RTT quedan {lineales} de crecimiento lineal: {umbral} + {lineales} = {respuesta}.",
                f"with {rtts} RTTs that leaves {lineales} of linear growth: {umbral} + {lineales} = {respuesta}.",
            )
        else:
            cierre = t(
                idioma,
                f"con {rtts} RTT solo hay duplicaciones: min({inicial} × 2^{rtts}, {umbral}) = {respuesta}.",
                f"with {rtts} RTTs there is only doubling: min({inicial} × 2^{rtts}, {umbral}) = {respuesta}.",
            )
        comprobacion = t(
            idioma,
            f"llegar a ssthresh = {umbral} desde {inicial} cuesta {duplicaciones} RTT duplicando; {cierre}",
            f"reaching ssthresh = {umbral} from {inicial} takes {duplicaciones} RTTs of doubling; {cierre}",
        )
    instruccion = t(
        idioma,
        f"Una conexión TCP empieza con cwnd = {inicial} segmentos y ssthresh = {umbral}. Por cada RTT "
        "sin pérdidas, mientras cwnd < ssthresh la ventana se duplica sin pasar de ssthresh (slow start); "
        f"a partir de ssthresh crece 1 segmento por RTT. Pasan {rtts} RTT sin pérdidas.{regla_perdida} "
        "¿Cuántos segmentos vale cwnd al final?",
        f"A TCP connection starts with cwnd = {inicial} segments and ssthresh = {umbral}. For each loss-free "
        "RTT, while cwnd < ssthresh the window doubles without exceeding ssthresh (slow start); from "
        f"ssthresh on it grows by 1 segment per RTT. {rtts} loss-free RTTs pass.{regla_perdida} How "
        "many segments is cwnd at the end?",
    )
    metodo = t(idioma, "Aplico la regla RTT a RTT:", "I apply the rule one RTT at a time:")
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)


def _dns_ttl(rng: random.Random, idioma: str) -> tuple[str, str, str, str]:
    guardado = dt.datetime(2026, 3, 1, rng.randint(0, 20), rng.randint(0, 59), rng.randint(0, 59))
    segundos_dia = guardado.hour * 3600 + guardado.minute * 60 + guardado.second
    submodo = rng.choice(("restante", "hasta", "cadena"))
    if submodo == "cadena":
        ttls = [rng.choice((300, 600, 1800, 3600, 7200)), rng.choice((60, 120, 300, 600, 3600)), rng.choice((20, 30, 60, 120, 300))]
        nombres = ["www.example.com", "cdn.example.net", "edge.example.net"]
        if rng.random() < 0.4:
            ttls, nombres = [ttls[0], ttls[2]], [nombres[0], nombres[2]]
        rng.shuffle(ttls)
        pasado = rng.randint(1, min(ttls) - 1)
        restantes = [x - pasado for x in ttls]
        respuesta = min(ttls) - pasado
        _exigir(respuesta == min(restantes) and respuesta > 0, "dns: cadena")
        registros = [f"{nombres[i]}. {ttls[i]} IN CNAME {nombres[i + 1]}." for i in range(len(nombres) - 1)]
        registros.append(f"{nombres[-1]}. {ttls[-1]} IN A 203.0.113.{rng.randint(1, 254)}")
        bloque = _bloque("\n".join(registros), "text")
        instruccion = t(
            idioma,
            "Un resolutor guarda en caché, en el mismo instante, esta cadena de respuesta (la segunda "
            f"columna es el TTL en segundos):\n\n{bloque}\n\nHan pasado {pasado} s. ¿Durante cuántos "
            f"segundos más puede resolver {nombres[0]} hasta la dirección IP usando solo la caché?",
            "A resolver caches, at the same instant, this response chain (the second column is the TTL "
            f"in seconds):\n\n{bloque}\n\n{pasado} s have passed. For how many more seconds can it resolve "
            f"{nombres[0]} all the way to the IP address using only the cache?",
        )
        lineas = [t(
            idioma,
            f"{nombres[i]}: quedan {ttls[i]} − {pasado} = {restantes[i]} s.",
            f"{nombres[i]}: {ttls[i]} − {pasado} = {restantes[i]} s left.",
        ) for i in range(len(nombres))]
        lineas.append(t(
            idioma,
            f"La cadena se rompe cuando caduca el primer eslabón: min = {respuesta} s.",
            f"The chain breaks when the first link expires: min = {respuesta} s.",
        ))
        metodo = t(
            idioma,
            "Cada registro caduca por separado y hacen falta todos para llegar a la IP.",
            "Each record expires separately and all of them are needed to reach the IP.",
        )
        comprobacion = t(
            idioma,
            f"el TTL más corto es {min(ttls)} s; {min(ttls)} − {pasado} = {respuesta}.",
            f"the shortest TTL is {min(ttls)} s; {min(ttls)} − {pasado} = {respuesta}.",
        )
        return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)
    ttl = rng.choice((60, 120, 300, 600, 900, 1800, 3600, 7200, 10800))
    caduca = guardado + dt.timedelta(seconds=ttl)
    _exigir(caduca.day == guardado.day and caduca.hour * 3600 + caduca.minute * 60 + caduca.second == segundos_dia + ttl, "dns: caducidad")
    registro = f"api.example.com. {ttl} IN A 198.51.100.{rng.randint(1, 254)}"
    if submodo == "hasta":
        respuesta = caduca.strftime("%H:%M:%S")
        instruccion = t(
            idioma,
            f"A las {guardado.strftime('%H:%M:%S')} un resolutor guarda en caché la respuesta `{registro}` "
            "(TTL en segundos). ¿Hasta qué hora (HH:MM:SS) puede servirla desde la caché?",
            f"At {guardado.strftime('%H:%M:%S')} a resolver caches the answer `{registro}` (TTL in seconds). "
            "Until what time (HH:MM:SS) can it serve it from the cache?",
        )
        lineas = [
            f"TTL = {ttl} s = {ttl // 3600} h {ttl % 3600 // 60} min {ttl % 60} s.",
            f"{guardado.strftime('%H:%M:%S')} + {ttl} s = {respuesta}.",
        ]
        comprobacion = t(
            idioma,
            f"en segundos desde medianoche: {segundos_dia} + {ttl} = {segundos_dia + ttl} = {respuesta}.",
            f"in seconds since midnight: {segundos_dia} + {ttl} = {segundos_dia + ttl} = {respuesta}.",
        )
        metodo = t(
            idioma,
            "El TTL cuenta desde que el resolutor guardó la respuesta.",
            "The TTL counts from when the resolver stored the answer.",
        )
        return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, respuesta
    pasado = rng.randint(1, ttl - 1)
    consulta = guardado + dt.timedelta(seconds=pasado)
    respuesta = ttl - pasado
    _exigir((caduca - consulta).total_seconds() == respuesta, "dns: restante")
    instruccion = t(
        idioma,
        f"A las {guardado.strftime('%H:%M:%S')} un resolutor guarda en caché la respuesta `{registro}` "
        f"(TTL en segundos). A las {consulta.strftime('%H:%M:%S')} un cliente pregunta por el mismo "
        "nombre. ¿Qué TTL, en segundos, lleva la respuesta servida desde la caché?",
        f"At {guardado.strftime('%H:%M:%S')} a resolver caches the answer `{registro}` (TTL in seconds). "
        f"At {consulta.strftime('%H:%M:%S')} a client asks for the same name. What TTL, in seconds, "
        "does the answer served from the cache carry?",
    )
    lineas = [
        t(
            idioma,
            f"Tiempo en caché: {consulta.strftime('%H:%M:%S')} − {guardado.strftime('%H:%M:%S')} = {pasado} s.",
            f"Time in cache: {consulta.strftime('%H:%M:%S')} − {guardado.strftime('%H:%M:%S')} = {pasado} s.",
        ),
        t(
            idioma,
            f"El resolutor descuenta ese tiempo: {ttl} − {pasado} = {respuesta} s.",
            f"The resolver subtracts that time: {ttl} − {pasado} = {respuesta} s.",
        ),
    ]
    metodo = t(
        idioma,
        "Un resolutor no devuelve el TTL original, sino lo que le queda a su copia.",
        "A resolver does not return the original TTL but what is left of its copy.",
    )
    comprobacion = t(
        idioma,
        f"la copia caduca a las {caduca.strftime('%H:%M:%S')}; de {consulta.strftime('%H:%M:%S')} a esa hora hay {respuesta} s.",
        f"the copy expires at {caduca.strftime('%H:%M:%S')}; from {consulta.strftime('%H:%M:%S')} to then there are {respuesta} s.",
    )
    return instruccion, metodo + "\n\n" + _enumerar(lineas), comprobacion, str(respuesta)


def tcp_http(rng: random.Random, idioma: str) -> Problema | None:
    modo = rng.choice(("chunked", "seq_final", "rtts", "slow_start", "dns_ttl"))
    generador = {"chunked": _chunked, "seq_final": _seq_final, "rtts": _rtts, "slow_start": _slow_start, "dns_ttl": _dns_ttl}[modo]
    resultado = generador(rng, idioma)
    if resultado is None:
        return None
    instruccion, desarrollo, comprobacion, respuesta = resultado
    pasos = desarrollo + f"\n\n{_comprobacion(idioma)}: {comprobacion}"
    return Problema(instruccion, pasos, respuesta, "tcp_http")


# --- Registro y orquestación -----------------------------------------------------------------------

FAMILIAS: dict[str, Generador] = {
    "conversion_base": conversion_base,
    "operacion_bits": operacion_bits,
    "desbordamiento_entero": desbordamiento_entero,
    "iteraciones_bucle": iteraciones_bucle,
    "traza_codigo": traza_codigo,
    "offset_matriz": offset_matriz,
    "relleno_struct": relleno_struct,
    "paginacion": paginacion,
    "fechas": fechas,
    "permisos_unix": permisos_unix,
    "cidr": cidr,
    "capacidad": capacidad,
    "rendimiento": rendimiento,
    "amdahl": amdahl,
    "combinatoria": combinatoria,
    "sql_cardinalidad": sql_cardinalidad,
    "regex_coincidencias": regex_coincidencias,
    "semantica_division": semantica_division,
    "semver": semver,
    "cache_fallos": cache_fallos,
    "planificacion_cpu": planificacion_cpu,
    "grafos": grafos,
    "arbol_bst": arbol_bst,
    "checksums": checksums,
    "memoria": memoria,
    "electronica": electronica,
    "microcontrolador": microcontrolador,
    "codificacion": codificacion,
    "logica_booleana": logica_booleana,
    "hash_tabla": hash_tabla,
    "recursion": recursion,
    "red_rendimiento": red_rendimiento,
    "disponibilidad": disponibilidad,
    "sql_ejecutado": sql_ejecutado,
    "json_datos": json_datos,
    "cron": cron,
    "ieee754": ieee754,
    "programacion_dinamica": programacion_dinamica,
    "ordenacion_conteo": ordenacion_conteo,
    "heap_rpn_pila": heap_rpn_pila,
    "modular": modular,
    "vectores_matrices": vectores_matrices,
    "estadistica": estadistica,
    "metricas_ml": metricas_ml,
    "redes_neuronales": redes_neuronales,
    "llm_memoria": llm_memoria,
    "limitador_tasa": limitador_tasa,
    "backoff": backoff,
    "sharding_quorum": sharding_quorum,
    "shell_pipeline": shell_pipeline,
    "ipv6": ipv6,
    "cache_http": cache_http,
    "endianness": endianness,
    "registros_hardware": registros_hardware,
    "punto_fijo": punto_fijo,
    "mapa_memoria": mapa_memoria,
    "logica_digital": logica_digital,
    "baterias": baterias,
    "multimedia": multimedia,
    "almacenamiento_io": almacenamiento_io,
    "tiempo_cpu": tiempo_cpu,
    "entropia": entropia,
    "cadenas": cadenas,
    "conjuntos": conjuntos,
    "zonas_horarias": zonas_horarias,
    "costes_nube": costes_nube,
    "probabilidad": probabilidad,
    "compresion": compresion,
    "detectar_error": detectar_error,
    "calendario": calendario,
    "teoria_colas": teoria_colas,
    "indices_btree": indices_btree,
    "planificacion_tiempo_real": planificacion_tiempo_real,
    "grafos_avanzados": grafos_avanzados,
    "slo_presupuesto": slo_presupuesto,
    "kubernetes_recursos": kubernetes_recursos,
    "vector_dinamico": vector_dinamico,
    "ensamblador": ensamblador,
    "codigos_error": codigos_error,
    "colas_mensajes": colas_mensajes,
    "precedencia_operadores": precedencia_operadores,
    "automatas": automatas,
    "filtro_bloom": filtro_bloom,
    "cobertura_ramas": cobertura_ramas,
    "git_estado": git_estado,
    "sistema_construccion": sistema_construccion,
    "hashing_consistente": hashing_consistente,
    "relojes_logicos": relojes_logicos,
    "tcp_http": tcp_http,
}
INTENTOS_POR_HUECO = 60


def _clave(instruccion: str) -> str:
    return " ".join(instruccion.split()).lower()


def generar_problemas(n: int, semilla: int) -> list[Problema]:
    """Reparte `n` problemas entre las familias por turnos, sin enunciados repetidos, y los baraja."""
    rng = random.Random(semilla)
    familias = list(FAMILIAS.items())
    vistos: set[str] = set()
    problemas: list[Problema] = []
    fallos_seguidos = 0
    turno = 0
    while len(problemas) < n:
        nombre, familia = familias[turno % len(familias)]
        turno += 1
        idioma = "en" if rng.random() < FRACCION_INGLES else "es"
        for _ in range(INTENTOS_POR_HUECO):
            candidato = familia(rng, idioma)
            if candidato is None or _clave(candidato.instruccion) in vistos:
                continue
            vistos.add(_clave(candidato.instruccion))
            _exigir(candidato.familia == nombre, f"la familia {nombre} etiqueta sus problemas como {candidato.familia}")
            if rng.random() < PROBABILIDAD_PREAMBULO:
                candidato = Problema(
                    rng.choice(PREAMBULOS[idioma]) + candidato.instruccion, candidato.pasos, candidato.respuesta, nombre
                )
            problemas.append(candidato)
            fallos_seguidos = 0
            break
        else:
            fallos_seguidos += 1
            _exigir(fallos_seguidos < len(familias), f"ninguna familia produce enunciados nuevos tras {len(problemas)} problemas")
    rng.shuffle(problemas)
    return problemas


def a_fila(problema: Problema) -> dict:
    return {"instruction": problema.instruccion, "input": "", "output": f"{problema.pasos}\n\n#### {problema.respuesta}"}


def generar_filas(n: int, semilla: int) -> list[dict]:
    return [a_fila(problema) for problema in generar_problemas(n, semilla)]
