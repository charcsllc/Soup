import math
from pathlib import Path

import pytest
import torch

from motor.configuracion import ConfigDatos, ConfigEntrenamiento, ConfigLora, ConfigModelo, Configuracion
from motor.datos import Fila, preparar_ejemplos
from motor.entrenar import (
    Estado,
    cargar_checkpoint,
    crear_optimizador,
    crear_planificador,
    entrenar,
    guardar_checkpoint,
    pasos_totales,
    perdida_de_validacion,
)
from motor.modelo import cargar_modelo, cargar_tokenizador
from motor.registro import Registro

CPU = torch.device("cpu")


def _filas(n: int) -> list[Fila]:
    return [
        Fila(
            (
                {"role": "user", "content": f"Pregunta número {i}: ¿cuánto es {i} más {i}?"},
                {"role": "assistant", "content": f"Es {2 * i}."},
            ),
            f"f{i}",
        )
        for i in range(n)
    ]


def _configuracion(base: Path, salida: Path, epocas: int = 2, guardar_cada: int = 2) -> Configuracion:
    return Configuracion(
        modelo=ConfigModelo(carpeta=base, cuantizar_4bit=False),
        datos=ConfigDatos(longitudes_candidatas=(128,)),
        lora=ConfigLora(r=2, alpha=4, dropout=0.0),
        entrenamiento=ConfigEntrenamiento(
            epocas=epocas, acumulacion=2, guardar_cada=guardar_cada, trozo_cabeza=32, tasa_aprendizaje=1e-3
        ),
        salida=salida,
    )


def test_pasos_totales():
    assert pasos_totales(10, 4, 3) == 9
    assert pasos_totales(8, 4, 1) == 2


def test_planificador_calienta_y_decae_en_coseno():
    parametro = torch.nn.Parameter(torch.zeros(1))
    optimizador = torch.optim.AdamW([parametro], lr=1.0)
    planificador = crear_planificador(optimizador, pasos_totales=20, calentamiento=0.1)
    tasas = []
    for _ in range(20):
        tasas.append(optimizador.param_groups[0]["lr"])
        optimizador.step()
        planificador.step()
    assert tasas[0] == pytest.approx(0.5) and tasas[1] == pytest.approx(1.0)
    assert all(a >= b for a, b in zip(tasas[1:], tasas[2:]))
    assert tasas[-1] > 0.1  # nunca baja del 10 % de la tasa base


def test_entrena_guarda_checkpoint_y_reanuda_sin_repetir_pasos(modelo_diminuto: Path, tmp_path: Path):
    cfg = _configuracion(modelo_diminuto, tmp_path / "salida")
    modelo = cargar_modelo(modelo_diminuto, cfg.modelo, cfg.lora, CPU)
    tokenizador = cargar_tokenizador(modelo_diminuto)
    ejemplos, _ = preparar_ejemplos(tokenizador, _filas(5), 128, "truncar")
    validacion, _ = preparar_ejemplos(tokenizador, _filas(2), 128, "truncar")
    registro = Registro(ruta=cfg.registro)

    antes = perdida_de_validacion(modelo, validacion, 32)
    entrenar(cfg, modelo, ejemplos, validacion, 128, registro)
    despues = perdida_de_validacion(modelo, validacion, 32)
    assert math.isfinite(antes) and math.isfinite(despues) and despues != antes
    assert (cfg.carpeta_adaptador / "adapter_model.safetensors").is_file()
    assert (cfg.carpeta_checkpoints / "ultimo" / "estado.pt").is_file()
    assert (cfg.salida / "adaptador_mejor" / "adapter_config.json").is_file()
    lineas = cfg.registro.read_text(encoding="utf-8").splitlines()
    assert sum('"evento": "paso"' in linea for linea in lineas) == pasos_totales(5, 2, 2) == 6

    # Reanudar con una época más: exactamente 3 pasos nuevos y el estado apunta al final.
    cfg_mas = _configuracion(modelo_diminuto, tmp_path / "salida", epocas=3)
    entrenar(cfg_mas, modelo, ejemplos, validacion, 128, registro)
    lineas = cfg.registro.read_text(encoding="utf-8").splitlines()
    assert sum('"evento": "paso"' in linea for linea in lineas) == 9
    optimizador = crear_optimizador(modelo, cfg_mas)
    planificador = crear_planificador(optimizador, 9, 0.05)
    estado = cargar_checkpoint(modelo, optimizador, planificador, cfg.carpeta_checkpoints / "ultimo")
    assert estado == Estado(
        epoca=3,
        posicion=0,
        paso=9,
        mejor_validacion=estado.mejor_validacion,
        max_longitud=128,
        tokens_vistos=estado.tokens_vistos,
    )
    assert estado.tokens_vistos == 3 * sum(len(e.input_ids) for e in ejemplos)


def test_guardar_y_cargar_checkpoint_restaura_optimizador_y_adaptador(modelo_diminuto: Path, tmp_path: Path):
    cfg = _configuracion(modelo_diminuto, tmp_path / "salida")
    modelo = cargar_modelo(modelo_diminuto, cfg.modelo, cfg.lora, CPU)
    optimizador = crear_optimizador(modelo, cfg)
    planificador = crear_planificador(optimizador, 10, 0.1)
    with torch.no_grad():
        for p in modelo.parametros_entrenables():
            p.normal_()
            p.grad = torch.ones_like(p)
    optimizador.step()
    planificador.step()
    estado = Estado(epoca=1, posicion=3, paso=4, mejor_validacion=1.5, max_longitud=128, tokens_vistos=99)
    carpeta = tmp_path / "ck"
    guardar_checkpoint(modelo, optimizador, planificador, estado, carpeta)
    guardar_checkpoint(modelo, optimizador, planificador, estado, carpeta)  # sobrescribir también funciona
    valores = [p.detach().clone() for p in modelo.parametros_entrenables()]

    otro = cargar_modelo(modelo_diminuto, cfg.modelo, cfg.lora, CPU)
    opt2 = crear_optimizador(otro, cfg)
    plan2 = crear_planificador(opt2, 10, 0.1)
    recuperado = cargar_checkpoint(otro, opt2, plan2, carpeta)
    assert recuperado == estado
    assert all(torch.equal(a, b) for a, b in zip(valores, otro.parametros_entrenables()))
    assert opt2.state_dict()["state"][0]["step"] == optimizador.state_dict()["state"][0]["step"]
    assert plan2.last_epoch == planificador.last_epoch
    assert not (carpeta.with_name("ck.tmp")).exists() and not (carpeta.with_name("ck.anterior")).exists()


def test_entrenar_sin_ejemplos_falla():
    with pytest.raises(ValueError, match="no hay ejemplos"):
        entrenar(_configuracion(Path("."), Path(".")), None, [], [], 128, Registro())  # type: ignore[arg-type]
