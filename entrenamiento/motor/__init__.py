"""Motor de ajuste fino (LoRA + NF4) para NVIDIA Nemotron 3.5 Bolt E4B (arquitectura gemma4).

Los módulos centrales (`configuracion`, `datos`, `registro`) solo usan la biblioteca estándar.
Los que tocan torch/transformers/peft/bitsandbytes los importan de forma perezosa dentro de
las funciones que los necesitan.
"""

VERSION = "1.0.0"
