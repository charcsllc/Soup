import json
from pathlib import Path

import pytest
import torch

from motor.configuracion import ConfigLora, ConfigModelo
from motor.entrenar import guardar_adaptador
from motor.fusionar import cargar_parches, fusionar, leer_cabecera, parchear_safetensors

CPU = torch.device("cpu")


@pytest.fixture(scope="module")
def adaptador_aleatorio(modelo_diminuto: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Un adaptador LoRA con pesos aleatorios distintos de cero (B no nulo) guardado como lo hace el motor."""
    from motor.modelo import cargar_modelo

    modelo = cargar_modelo(
        modelo_diminuto,
        ConfigModelo(carpeta=modelo_diminuto, cuantizar_4bit=False),
        ConfigLora(r=4, alpha=8, dropout=0.0),
        CPU,
    )
    torch.manual_seed(1)
    with torch.no_grad():
        for p in modelo.parametros_entrenables():
            p.normal_(0, 0.05)
    destino = tmp_path_factory.mktemp("adaptador")
    guardar_adaptador(modelo, destino)
    return destino


def test_cargar_parches_mapea_las_claves_de_peft_al_checkpoint_base(adaptador_aleatorio: Path):
    parches, config = cargar_parches(adaptador_aleatorio)
    assert config["r"] == 4 and config["lora_alpha"] == 8
    assert all(c.startswith("model.language_model.layers.") and c.endswith(".weight") for c in parches)
    assert len(parches) == 38
    parche = parches["model.language_model.layers.0.self_attn.q_proj.weight"]
    assert parche.escala == 2.0 and parche.a.shape[0] == 4 and parche.b.shape[1] == 4


def test_parchear_safetensors_cambia_solo_los_tensores_afectados(
    modelo_diminuto: Path, adaptador_aleatorio: Path, tmp_path: Path
):
    from safetensors.torch import load_file

    origen = modelo_diminuto / "model.safetensors"
    parches, _ = cargar_parches(adaptador_aleatorio)
    destino = tmp_path / "salida.safetensors"
    n = parchear_safetensors(origen, destino, parches)
    assert n == 38
    cabecera_a, _ = leer_cabecera(origen)
    cabecera_b, _ = leer_cabecera(destino)
    assert cabecera_a == cabecera_b  # misma cabecera, mismos offsets, mismo dtype
    antes, despues = load_file(str(origen)), load_file(str(destino))
    for clave in antes:
        if clave in parches:
            esperado = (
                antes[clave].float() + parches[clave].escala * (parches[clave].b.float() @ parches[clave].a.float())
            ).to(antes[clave].dtype)
            assert torch.equal(despues[clave], esperado), clave
        else:
            assert torch.equal(despues[clave], antes[clave]), clave


def test_fusionar_produce_un_checkpoint_cargable_equivalente_a_base_mas_adaptador(
    modelo_diminuto: Path, adaptador_aleatorio: Path, tmp_path: Path
):
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    informe = fusionar(modelo_diminuto, adaptador_aleatorio, tmp_path / "fusionado", repo_id="org/modelo")
    assert informe.tensores_parcheados == 38 and not informe.claves_sin_destino
    assert (tmp_path / "fusionado" / "AVISO_DE_ORIGEN.md").read_text(encoding="utf-8").startswith("# Aviso de origen")
    assert "org/modelo" in (tmp_path / "fusionado" / "AVISO_DE_ORIGEN.md").read_text(encoding="utf-8")
    assert (tmp_path / "fusionado" / "tokenizer.json").is_file() and (tmp_path / "fusionado" / "config.json").is_file()
    fusionado = AutoModelForCausalLM.from_pretrained(str(tmp_path / "fusionado"), dtype=torch.float32)
    referencia = PeftModel.from_pretrained(
        AutoModelForCausalLM.from_pretrained(str(modelo_diminuto), dtype=torch.float32), str(adaptador_aleatorio)
    )
    ids = torch.tensor([[2, 105, 2364, 107, 9259, 106, 107, 105, 4368, 107]])
    with torch.no_grad():
        a, b = fusionado(input_ids=ids).logits, referencia(input_ids=ids).logits
    assert (a - b).abs().max().item() < 0.05  # una única redondeo a bf16 al escribir los pesos fusionados
    sin_lora = AutoModelForCausalLM.from_pretrained(str(modelo_diminuto), dtype=torch.float32)
    with torch.no_grad():
        c = sin_lora(input_ids=ids).logits
    assert (a - c).abs().max().item() > 0.05  # y de verdad cambia algo respecto al base


def test_fusionar_falla_si_el_adaptador_no_encaja(modelo_diminuto: Path, adaptador_aleatorio: Path, tmp_path: Path):
    from safetensors.torch import load_file, save_file

    roto = tmp_path / "roto"
    roto.mkdir()
    (roto / "adapter_config.json").write_text(
        (adaptador_aleatorio / "adapter_config.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    pesos = load_file(str(adaptador_aleatorio / "adapter_model.safetensors"))
    pesos = {k.replace("layers.0.", "layers.99."): v for k, v in pesos.items()}
    save_file(pesos, str(roto / "adapter_model.safetensors"))
    with pytest.raises(ValueError, match="no existen en el modelo base"):
        fusionar(modelo_diminuto, roto, tmp_path / "f2")


def test_cabecera_safetensors(modelo_diminuto: Path):
    cabecera, base = leer_cabecera(modelo_diminuto / "model.safetensors")
    assert base > 8 and "model.language_model.embed_tokens.weight" in cabecera
    assert json.dumps(cabecera)  # serializable
