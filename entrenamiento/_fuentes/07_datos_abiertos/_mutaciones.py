"""Mutaciones mecánicas de código Python para fabricar ejercicios de depuración verificables.

Cada mutación cambia un único token del programa (un operador, una constante, `break`/`continue`,
`max`/`min`) empalmando el texto original con las posiciones que da `ast`, de modo que el resto del
archivo (comentarios, formato, docstrings) queda intacto. El resultado se vuelve a analizar: si no es
Python válido o no cambia nada, la mutación se descarta. Solo biblioteca estándar; sin ejecutar nada.
"""

import ast
from dataclasses import dataclass

OPERADORES_COMPARACION = {
    ast.Lt: ("<", "<="),
    ast.LtE: ("<=", "<"),
    ast.Gt: (">", ">="),
    ast.GtE: (">=", ">"),
    ast.Eq: ("==", "!="),
    ast.NotEq: ("!=", "=="),
    ast.Is: ("is", "is not"),
    ast.IsNot: ("is not", "is"),
    ast.In: ("in", "not in"),
    ast.NotIn: ("not in", "in"),
}
OPERADORES_BINARIOS = {
    ast.Add: ("+", "-"),
    ast.Sub: ("-", "+"),
    ast.FloorDiv: ("//", "/"),
    ast.Div: ("/", "//"),
    ast.Mult: ("*", "+"),
}
OPERADORES_LOGICOS = {ast.And: ("and", "or"), ast.Or: ("or", "and")}
NOMBRES_ESPEJO = {"max": "min", "min": "max", "True": "False", "False": "True"}
LIMITE_CONSTANTE = 1000


@dataclass(frozen=True)
class Mutacion:
    linea: int
    original: str  # texto que había
    mutado: str  # texto que lo sustituye
    inicio: int  # desplazamiento en bytes UTF-8 dentro del código
    fin: int
    clase: str  # comparacion, aritmetica, logica, constante, salto, nombre


def _desplazamientos_de_linea(fuente: bytes) -> list[int]:
    inicios = [0]
    for indice, byte in enumerate(fuente):
        if byte == 0x0A:
            inicios.append(indice + 1)
    return inicios


def _posicion(inicios: list[int], linea: int, columna: int) -> int:
    return inicios[linea - 1] + columna


def _entre(fuente: bytes, inicios: list[int], izquierda: ast.AST, derecha: ast.AST) -> tuple[int, int] | None:
    """Rango de bytes del texto que hay entre dos nodos consecutivos (donde vive un operador)."""
    if izquierda.end_lineno is None or derecha.lineno is None:
        return None
    inicio = _posicion(inicios, izquierda.end_lineno, izquierda.end_col_offset)
    fin = _posicion(inicios, derecha.lineno, derecha.col_offset)
    return (inicio, fin) if inicio < fin else None


def _mutacion_de_operador(fuente, inicios, izquierda, derecha, tabla, operador, clase) -> Mutacion | None:
    pareja = tabla.get(type(operador))
    rango = _entre(fuente, inicios, izquierda, derecha)
    if pareja is None or rango is None:
        return None
    texto = fuente[rango[0] : rango[1]].decode("utf-8")
    simbolo, sustituto = pareja
    if " ".join(texto.split()) != simbolo:
        return None
    desplazamiento = texto.find(simbolo.split()[0])
    inicio = rango[0] + len(texto[:desplazamiento].encode("utf-8"))
    return Mutacion(izquierda.end_lineno, simbolo, sustituto, inicio, inicio + len(simbolo.encode("utf-8")), clase)


def _nodos_dentro_de_cadenas_formateadas(arbol: ast.AST) -> set[int]:
    dentro: set[int] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.JoinedStr):
            dentro.update(id(hijo) for hijo in ast.walk(nodo))
    return dentro


def mutaciones_posibles(codigo: str) -> list[Mutacion]:
    """Todas las mutaciones de un token que dejan el código sintácticamente válido, en orden de aparición."""
    try:
        arbol = ast.parse(codigo)
    except (SyntaxError, ValueError):
        return []
    fuente = codigo.encode("utf-8")
    inicios = _desplazamientos_de_linea(fuente)
    excluidos = _nodos_dentro_de_cadenas_formateadas(arbol)
    candidatas: list[Mutacion] = []
    for nodo in ast.walk(arbol):
        if id(nodo) in excluidos or getattr(nodo, "lineno", None) is None:
            continue
        if isinstance(nodo, ast.Compare):
            operandos = [nodo.left, *nodo.comparators]
            for operador, izquierda, derecha in zip(nodo.ops, operandos, operandos[1:]):
                m = _mutacion_de_operador(
                    fuente, inicios, izquierda, derecha, OPERADORES_COMPARACION, operador, "comparacion"
                )
                if m:
                    candidatas.append(m)
        elif isinstance(nodo, ast.BinOp):
            m = _mutacion_de_operador(
                fuente, inicios, nodo.left, nodo.right, OPERADORES_BINARIOS, nodo.op, "aritmetica"
            )
            if m:
                candidatas.append(m)
        elif isinstance(nodo, ast.BoolOp):
            for izquierda, derecha in zip(nodo.values, nodo.values[1:]):
                m = _mutacion_de_operador(fuente, inicios, izquierda, derecha, OPERADORES_LOGICOS, nodo.op, "logica")
                if m:
                    candidatas.append(m)
        elif isinstance(nodo, ast.Constant) and type(nodo.value) is int and abs(nodo.value) <= LIMITE_CONSTANTE:
            candidatas.append(_mutacion_de_nodo(fuente, inicios, nodo, str(nodo.value + 1), "constante"))
        elif isinstance(nodo, ast.Constant) and type(nodo.value) is bool:
            candidatas.append(_mutacion_de_nodo(fuente, inicios, nodo, NOMBRES_ESPEJO[str(nodo.value)], "constante"))
        elif isinstance(nodo, (ast.Break, ast.Continue)):
            sustituto = "continue" if isinstance(nodo, ast.Break) else "break"
            candidatas.append(_mutacion_de_nodo(fuente, inicios, nodo, sustituto, "salto"))
        elif isinstance(nodo, ast.Name) and nodo.id in ("max", "min"):
            candidatas.append(_mutacion_de_nodo(fuente, inicios, nodo, NOMBRES_ESPEJO[nodo.id], "nombre"))
    validas = [m for m in candidatas if m is not None and _es_valida(codigo, m)]
    return sorted(validas, key=lambda m: (m.inicio, m.fin))


def _mutacion_de_nodo(fuente: bytes, inicios: list[int], nodo: ast.AST, sustituto: str, clase: str) -> Mutacion | None:
    if nodo.end_lineno is None:
        return None
    inicio = _posicion(inicios, nodo.lineno, nodo.col_offset)
    fin = _posicion(inicios, nodo.end_lineno, nodo.end_col_offset)
    original = fuente[inicio:fin].decode("utf-8")
    if original == sustituto or not original.strip():
        return None
    if clase == "constante" and not original.lstrip("-").isdigit() and original not in ("True", "False"):
        return None  # constantes escritas de otra forma (0x1F, 1_000) se dejan en paz
    return Mutacion(nodo.lineno, original, sustituto, inicio, fin, clase)


def aplicar(codigo: str, mutacion: Mutacion) -> str:
    fuente = codigo.encode("utf-8")
    return (fuente[: mutacion.inicio] + mutacion.mutado.encode("utf-8") + fuente[mutacion.fin :]).decode("utf-8")


def _es_valida(codigo: str, mutacion: Mutacion) -> bool:
    mutado = aplicar(codigo, mutacion)
    if mutado == codigo:
        return False
    try:
        ast.parse(mutado)
    except (SyntaxError, ValueError):
        return False
    return True


def linea_de(codigo: str, numero: int) -> str:
    return codigo.splitlines()[numero - 1] if 0 < numero <= len(codigo.splitlines()) else ""
