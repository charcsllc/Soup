"""Arnés que corre dentro del proceso aislado de `ejecutor.py`. No importarlo: se lanza con `python -I -S`.

Lee `carga.json` (código, tests, límites), fija los límites del proceso, ejecuta el código en un espacio
de nombres limpio y después cada test; escribe `resultado.json` con el estado, los tests superados y el
primer fallo. Toda la salida estándar del código ejecutado se descarta.
"""

import json
import sys


def _limitar(memoria_mb: int) -> None:
    try:
        import resource
    except ImportError:  # Windows: solo el tiempo máximo del proceso padre
        return
    for recurso, limite in (
        (resource.RLIMIT_AS, memoria_mb * 1024 * 1024),
        (resource.RLIMIT_FSIZE, 1024 * 1024),
        (resource.RLIMIT_CPU, 60),
    ):
        try:
            resource.setrlimit(recurso, (limite, limite))
        except (ValueError, OSError):
            pass


def _describir(exc: BaseException, limite: int) -> str:
    texto = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return texto[:limite]


class _Sumidero:
    def write(self, _texto):
        return 0

    def flush(self):
        pass


def main(ruta_carga: str, ruta_resultado: str) -> int:
    with open(ruta_carga, encoding="utf-8") as archivo:
        carga = json.load(archivo)
    _limitar(int(carga["memoria_mb"]))
    limite = int(carga["limite_detalle"])
    salida_real = sys.stdout
    sys.stdout = _Sumidero()
    sys.stderr = _Sumidero()
    espacio = {"__name__": "__main__"}
    resultado = {"estado": "ok", "superados": 0, "detalle": ""}
    try:
        exec(compile(carga["codigo"], "<solucion>", "exec"), espacio)
    except BaseException as exc:  # noqa: BLE001 - cualquier fallo del código es un resultado, no un error del arnés
        resultado = {"estado": "error", "superados": 0, "detalle": "al cargar el código: " + _describir(exc, limite)}
    else:
        for indice, test in enumerate(carga["tests"]):
            try:
                exec(compile(test, f"<test {indice + 1}>", "exec"), dict(espacio))
            except BaseException as exc:  # noqa: BLE001
                resultado["estado"] = "falla"
                resultado["detalle"] = f"test {indice + 1} ({test.strip()[:limite]}) -> {_describir(exc, limite)}"
                break
            resultado["superados"] += 1
    sys.stdout = salida_real
    with open(ruta_resultado, "w", encoding="utf-8") as archivo:
        json.dump(resultado, archivo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
