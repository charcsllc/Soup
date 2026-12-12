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

import contextlib
import datetime as dt
import io
import ipaddress
import itertools
import math
import random
import re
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
