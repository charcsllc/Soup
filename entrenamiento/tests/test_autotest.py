"""La muestra del autotest no debe depender de qué filas largas caen al principio de la mezcla."""

from pathlib import Path

from motor.autotest import FILAS_ENTRENAMIENTO, FILAS_VALIDACION, MAX_LONGITUD, _configuracion, particion_del_autotest
from motor.datos import preparar_ejemplos

RAIZ = Path(__file__).resolve().parent.parent


def test_la_particion_del_autotest_cabe_sin_truncar_ni_descartar(tokenizador, tmp_path: Path):
    cfg = _configuracion(tmp_path, tmp_path / "base", cuantizar=False)
    particion = particion_del_autotest(RAIZ, cfg, tokenizador)
    assert len(particion.entrenamiento) == FILAS_ENTRENAMIENTO
    assert len(particion.validacion) == FILAS_VALIDACION
    assert len(particion.evaluacion_verificable) == 2
    for filas in (particion.entrenamiento, particion.validacion):
        ejemplos, resumen = preparar_ejemplos(tokenizador, filas, MAX_LONGITUD, "truncar")
        assert resumen.truncados == 0 and resumen.descartados == 0
        assert len(ejemplos) == len(filas) and all(e.tokens_asistente > 0 for e in ejemplos)
