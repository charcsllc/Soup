"""Filtros del bloque 07 (datos abiertos) con filas sintéticas, y comprobaciones sobre los JSONL si existen."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
RUTA_PREPARAR = RAIZ / "_fuentes" / "07_datos_abiertos" / "_preparar.py"
RUTA_GENERAR = RAIZ / "_fuentes" / "generar.py"


def _cargar(ruta: Path):
    spec = importlib.util.spec_from_file_location(ruta.stem.lstrip("_"), ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


preparar = _cargar(RUTA_PREPARAR)
generar = _cargar(RUTA_GENERAR)


def _mates(**cambios: object) -> dict:
    fila = {
        "problem_type": "has_answer_extracted",
        "problem": "How many positive divisors does 360 have?",
        "expected_answer": "24",
        "generated_solution": (
            "<think>\nOkay, 360 = 2^3 · 3^2 · 5. Hmm, (3+1)(2+1)(1+1)...\n</think>\n\n"
            "Factor 360 = 2^3 · 3^2 · 5^1. A positive divisor of 360 picks an exponent for each prime: 0 to 3 for 2, "
            "0 to 2 for 3 and 0 to 1 for 5, so the number of positive divisors is (3+1)(2+1)(1+1) = 4 · 3 · 2 = 24, "
            "because the choices are independent.\n\n\\[\n\\boxed{24}\n\\]"
        ),
        "pass_rate_72b_tir": "0.9",
    }
    fila.update(cambios)
    return fila


JUEZ_CON_LOGICA_FLOJA = json.dumps({"logical_correctness": {"score": 4}, "requirement_conformance": {"score": 5}})


def _codigo(**cambios: object) -> dict:
    fila = {
        "input": "Write a function `suma(a, b)` that returns the sum of two integers.",
        "output": "```python\ndef suma(a, b):\n    \"\"\"Return the sum of a and b.\"\"\"\n    return a + b\n```\n"
        "The function adds both arguments and returns the result.",
        "domain": "generic",
        "llm_judgement": json.dumps(
            {
                "requirement_conformance": {"score": 5},
                "logical_correctness": {"score": 5},
                "edge_case_consideration": {"score": 4},
            }
        ),
        "unit_tests": json.dumps(["assert suma(1, 2) == 3", "assert suma(-1, 1) == 0", "assert suma(0, 0) == 0"]),
        "tests_execution_status": json.dumps(["pass", "pass", "pass"]),
        "average_test_score": 1.0,
    }
    fila.update(cambios)
    return fila


@pytest.mark.parametrize(
    "bruta, esperada",
    [
        ("24", "24"),
        (" \\( -3.5 \\) ", "-3.5"),
        ("\\(\\frac{25}{24}\\)", "25/24"),
        ("-\\dfrac{7}{2}", "-7/2"),
        ("$7/4$", "7/4"),
        ("+12.", "12"),
        ("\\( 1 + \\sqrt{2} \\)", None),
        ("(0, 3)", None),
        ("\\frac{1}{0}", None),
        ("x > 2", None),
    ],
)
def test_respuesta_sencilla(bruta: str, esperada: str | None):
    assert preparar.respuesta_sencilla(bruta) == esperada


def test_ultimo_boxed_respeta_llaves_anidadas():
    assert preparar.ultimo_boxed("so \\boxed{\\frac{1}{2}} and then \\boxed{\\dfrac{3}{4}}.") == "\\dfrac{3}{4}"
    assert preparar.ultimo_boxed("sin caja") is None
    assert preparar.ultimo_boxed("\\boxed{abierta") is None


def test_solucion_visible_quita_el_pensamiento_y_exige_que_este_cerrado():
    assert preparar.solucion_visible("<think>\nmmm\n</think>\n\nFinal: \\boxed{3}") == "Final: \\boxed{3}"
    assert preparar.solucion_visible("sin bloque \\boxed{3}") is None
    assert preparar.solucion_visible("<think>abierto \\boxed{3}") is None
    assert preparar.solucion_visible("<think>a</think>\n<think>b</think>") is None
    assert preparar.solucion_visible("<think>a</think>\n\n") is None


def test_fila_matematica_valida_produce_grpo_con_la_linea_final():
    fila, motivo = preparar.fila_matematica(_mates())
    assert motivo == "ok" and fila is not None
    assert fila["instruction"].startswith("How many positive divisors")
    assert "<think>" not in fila["output"] and fila["output"].endswith("\n\n#### 24")
    assert fila["output"].startswith("Factor 360")
    quejas = [e for e in generar.validar_filas([fila] * 30, True) if "duplicado" not in e]
    assert not quejas  # el validador del repositorio la acepta


@pytest.mark.parametrize(
    "cambios, motivo",
    [
        ({"problem_type": "converted_proof"}, "sin respuesta extraída"),
        ({"problem": "In the figure below, find the area."}, "enunciado vacío o con figura"),
        ({"expected_answer": "\\( 2\\sqrt{3} \\)"}, "respuesta no numérica"),
        ({"generated_solution": "<think>sin cerrar \\boxed{24}"}, "sin bloque de pensamiento cerrado"),
        ({"generated_solution": "<think>x</think>\n\\boxed{24}"}, "solución demasiado corta"),
        ({"expected_answer": "25"}, "boxed distinto de la respuesta esperada"),
    ],
)
def test_fila_matematica_descarta_con_motivo(cambios: dict, motivo: str):
    fila, razon = preparar.fila_matematica(_mates(**cambios))
    assert fila is None and razon == motivo


PENSAMIENTO_LARGO = "Okay, 360 = 2^3 · 3^2 · 5. " + "Each divisor picks one exponent per prime. " * 6


def test_fila_matematica_razonada_lleva_el_pensamiento_al_campo_reasoning():
    corta = "Okay, 360 = 2^3 · 3^2 · 5. Hmm, (3+1)(2+1)(1+1)..."
    bruta = _mates(generated_solution=_mates()["generated_solution"].replace(corta, PENSAMIENTO_LARGO))
    fila, motivo = preparar.fila_matematica_razonada(bruta)
    assert motivo == "ok" and fila is not None
    assert fila["reasoning"].startswith("Okay, 360") and "<think>" not in fila["reasoning"]
    assert "<think>" not in fila["output"] and fila["output"].endswith("\n\n#### 24")
    assert not [e for e in generar.validar_filas([fila] * 30, True) if "duplicado" not in e]
    assert preparar.texto_de(fila) == fila["instruction"] + "\n" + fila["reasoning"] + "\n" + fila["output"]
    suelta = preparar.pensamiento_de("<think>\n" + PENSAMIENTO_LARGO + " <think> otra vez\n</think>\nresto")
    assert suelta is not None and "<think>" not in suelta and suelta.endswith("otra vez")


@pytest.mark.parametrize(
    "solucion, motivo",
    [
        (_mates()["generated_solution"], "pensamiento corto o con etiquetas sueltas"),  # pensamiento de 50 caracteres
        ("<think>abierto \\boxed{24}", "sin bloque de pensamiento cerrado"),
    ],
)
def test_fila_matematica_razonada_descarta_con_motivo(solucion: str, motivo: str):
    fila, razon = preparar.fila_matematica_razonada(_mates(generated_solution=solucion))
    assert fila is None and razon == motivo


def test_fila_codigo_valida_produce_una_conversacion():
    fila, motivo = preparar.fila_codigo(_codigo())
    assert motivo == "ok" and fila is not None
    assert [m["role"] for m in fila["messages"]] == ["user", "assistant"]
    assert "```python" in fila["messages"][1]["content"]
    assert not [e for e in generar.validar_filas([fila] * 20, False) if "duplicado" not in e]


@pytest.mark.parametrize(
    "cambios, motivo",
    [
        ({"average_test_score": 0.9}, "algún test falló"),
        (
            {"unit_tests": json.dumps(["assert True"]), "tests_execution_status": json.dumps(["pass"])},
            "menos de 3 tests o estados incompletos",
        ),
        ({"tests_execution_status": json.dumps(["pass", "pass", "fail"])}, "menos de 3 tests o estados incompletos"),
        ({"llm_judgement": JUEZ_CON_LOGICA_FLOJA}, "nota del juez insuficiente"),
        ({"llm_judgement": "no es json"}, "nota del juez insuficiente"),
        ({"output": "def suma(a, b): return a + b"}, "sin bloque de código o demasiado corto"),
        (
            {"output": "```python\n# TODO: terminar\ndef suma(a, b):\n    return a + b\n```\n" + "x" * 100},
            "think o TODO en el texto",
        ),
    ],
)
def test_fila_codigo_descarta_con_motivo(cambios: dict, motivo: str):
    fila, razon = preparar.fila_codigo(_codigo(**cambios))
    assert fila is None and razon == motivo


def test_seleccionar_es_determinista_y_deja_enteras_al_final():
    candidatas = [
        {"instruction": f"p{i}", "input": "", "output": f"s\n\n#### {i}" + ("/2" if i % 5 == 0 else "")}
        for i in range(50)
    ]
    a = preparar.seleccionar(candidatas, 20, 1, enteras_al_final=10)
    b = preparar.seleccionar(candidatas, 20, 1, enteras_al_final=10)
    assert a == b and len(a) == 20 and len({f["instruction"] for f in a}) == 20
    assert all(re.search(r"^#### -?\d+$", f["output"], flags=re.M) for f in a[-10:])
    assert preparar.seleccionar(candidatas, 20, 2, enteras_al_final=10) != a
    with pytest.raises(ValueError, match="respuesta entera"):
        preparar.seleccionar([c for c in candidatas if "/2" in c["output"]], 20, 1, enteras_al_final=10)


def test_filtrar_con_validador_quita_solo_las_filas_senaladas():
    buenas = [
        {"messages": [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": "a"}]} for i in range(25)
    ]
    mala = {"messages": [{"role": "user", "content": "q mala"}, {"role": "assistant", "content": "<think>x</think>a"}]}
    filas, quitadas = preparar.filtrar_con_validador(generar, buenas[:12] + [mala] + buenas[12:], False)
    assert quitadas == 1 and filas == buenas


JSONL_MATES = RAIZ / "07_datos_abiertos" / "01_grpo_matematicas_openmathreasoning.jsonl"
JSONL_CODIGO = RAIZ / "07_datos_abiertos" / "02_programacion_opencodeinstruct.jsonl"


@pytest.mark.skipif(not (JSONL_MATES.is_file() and JSONL_CODIGO.is_file()), reason="el bloque 07 no está generado")
def test_los_jsonl_del_bloque_07_cumplen_las_reglas():
    mates = [json.loads(linea) for linea in JSONL_MATES.read_text(encoding="utf-8").splitlines() if linea.strip()]
    codigo = [json.loads(linea) for linea in JSONL_CODIGO.read_text(encoding="utf-8").splitlines() if linea.strip()]
    assert not generar.validar_filas(mates, True) and not generar.validar_filas(codigo, False)
    assert all("<think>" not in f["output"] and "\\boxed{" in f["output"] for f in mates)
    assert all(re.search(r"^#### -?\d+$", f["output"], flags=re.M) for f in mates[-10:])
    for fila in mates:
        caja = preparar.respuesta_sencilla(preparar.ultimo_boxed(fila["output"]))
        assert caja == fila["output"].rsplit("#### ", 1)[1].strip()
    assert all("```python" in f["messages"][-1]["content"] for f in codigo)
    manifiesto = json.loads((RAIZ / "_fuentes" / "07_datos_abiertos" / "manifiesto.json").read_text(encoding="utf-8"))
    assert manifiesto["fuentes"]["mates"]["filas"] == len(mates)
    assert manifiesto["fuentes"]["codigo"]["filas"] == len(codigo)
    assert all(f["licencia"] == "CC-BY-4.0" for f in manifiesto["fuentes"].values())


JSONL_REPARACION = RAIZ / "07_datos_abiertos" / "03_reparacion_opencodeinstruct.jsonl"
JSONL_RAZONADAS = RAIZ / "07_datos_abiertos" / "04_grpo_matematicas_razonadas_openmathreasoning.jsonl"


def _leer(ruta: Path) -> list[dict]:
    return [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines() if linea.strip()]


@pytest.mark.skipif(not JSONL_REPARACION.is_file(), reason="las reparaciones del bloque 07 no están generadas")
def test_las_reparaciones_del_bloque_07_son_ejercicios_completos():
    filas = _leer(JSONL_REPARACION)
    assert not generar.validar_filas(filas, False)
    for fila in filas:
        usuario, asistente = fila["messages"][0]["content"], fila["messages"][1]["content"]
        assert usuario.count("```python") >= 2 and "assert " in usuario  # código roto + tests (+ los del enunciado)
        assert asistente.count("```python") == 1 and asistente.rstrip().endswith("```")
        assert "línea" in asistente.lower() or "line" in asistente.lower()
    manifiesto = json.loads((RAIZ / "_fuentes" / "07_datos_abiertos" / "manifiesto.json").read_text(encoding="utf-8"))
    assert manifiesto["fuentes"]["reparaciones"]["filas"] == len(filas)
    assert manifiesto["fuentes"]["reparaciones"]["licencia"] == "CC-BY-4.0"


@pytest.mark.skipif(not JSONL_RAZONADAS.is_file(), reason="las filas razonadas del bloque 07 no están generadas")
def test_las_filas_razonadas_del_bloque_07_usan_el_canal_nativo():
    filas = _leer(JSONL_RAZONADAS)
    assert not generar.validar_filas(filas, True)
    assert all(f["reasoning"] and "<think>" not in f["reasoning"] and "<think>" not in f["output"] for f in filas)
    assert all(re.search(r"^#### -?\d+$", f["output"], flags=re.M) for f in filas[-10:])
    for fila in filas:
        caja = preparar.respuesta_sencilla(preparar.ultimo_boxed(fila["output"]))
        assert caja == fila["output"].rsplit("#### ", 1)[1].strip()
    enunciados_01 = {preparar.clave_de_duplicado(f) for f in _leer(JSONL_MATES)} if JSONL_MATES.is_file() else set()
    assert not enunciados_01 & {preparar.clave_de_duplicado(f) for f in filas}  # problemas distintos del archivo 01
    manifiesto = json.loads((RAIZ / "_fuentes" / "07_datos_abiertos" / "manifiesto.json").read_text(encoding="utf-8"))
    assert manifiesto["fuentes"]["mates_razonadas"]["filas"] == len(filas)
