# Plan: reentrenar NVIDIA Nemotron 3.5 Bolt E4B en un portátil con 8 GB de VRAM

Última revisión: 2026-12-10.

## 1. Objetivo y expectativa honesta

El objetivo pedido es un modelo que razone en profundidad, programe en casi cualquier lenguaje
y framework, depure, administre sistemas y cubra las ramas de la ingeniería informática
(micro, macro, electrónica), con la mayor capacidad que la legalidad y el hardware permitan.

Lo que este plan consigue de verdad:

- Un ajuste fino (LoRA) de un modelo de 4B parámetros efectivos (7,9B contando embeddings)
  sobre un corpus propio, cuidado, en español, que fija **idioma, estilo, estructura, método de
  trabajo y cobertura temática**. Eso cambia de forma visible cómo responde el modelo.
- Un flujo reproducible de un solo comando, con reanudación, evaluación verificable y fusión
  final a un checkpoint estándar de Hugging Face.

Lo que no consigue, y conviene saberlo antes de arrancar:

- Un LoRA sobre ~1.500 filas no sube el «cociente intelectual» de un modelo ni lo pone por
  encima de un modelo frontera. El conocimiento y la capacidad de razonamiento vienen casi
  por completo del preentrenamiento y del post-entrenamiento de NVIDIA. Aquí se afinan la forma
  y la cobertura; la mejora de fondo es modesta y se mide, no se presume.
- No existe ninguna métrica de «CI» aplicable a un modelo. La métrica de este proyecto es la
  pérdida de validación en una partición no vista más una evaluación verificable de
  razonamiento (respuestas numéricas exactas) antes y después.

## 2. Qué modelo se entrena y con qué licencia

- El enlace dado (`nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB`) es un GGUF cuantizado a Q4_K_M:
  un artefacto de inferencia que no se puede entrenar. Se entrena su hermano con pesos
  completos, **`nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16`** (público, sin registro, 16,1 GB
  en safetensors, arquitectura `gemma4`, texto + visión + audio). Al final se puede volver a
  exportar a GGUF.
- Licencia **OpenMDW-1.1**: permite el ajuste fino, los derivados y la redistribución. Si se
  redistribuye el resultado hay que conservar el texto de la licencia y los avisos de origen.
  No impone restricciones sobre las salidas del modelo. La ficha indica que NVIDIA lo
  post-entrenó desde Gemma-4-E4B-it (Apache-2.0). Todo lo que hace este plan está dentro de lo
  permitido; el flujo copia la licencia y un aviso de origen junto al modelo fusionado.

## 3. Por qué un motor propio y no `soup train`

Hechos comprobados sobre el checkpoint real (cabecera de los safetensors y `config.json`):

| Pieza | Parámetros | Notas |
|---|---|---|
| 42 capas del decodificador | 3.946 M | las únicas que se cuantizan y se adaptan con LoRA |
| `embed_tokens_per_layer` (PLE) | 2.819 M | tabla 262144 × 10752; es un `Embedding`, no se cuantiza (5,6 GB en bf16) |
| `embed_tokens` = `lm_head` (atados) | 671 M | 262144 × 2560 |
| torre de audio + torre de visión | 453 M | no intervienen en texto; se dejan en CPU |

- Soup no incluye `gemma4` en las familias con *streaming* de capas, y su ruta residente sube
  los embeddings a fp32 (unos 14 GB): no cabe en 8 GB. Su `llama.cpp` fijado (b5270) tampoco
  convierte Gemma 4.
- Trampa comprobada: `Gemma4ForCausalLM.from_pretrained` sobre este checkpoint multimodal no
  da error pero deja **todos** los pesos sin cargar (aleatorios). Hay que cargar con
  `AutoModelForCausalLM` (→ `Gemma4ForConditionalGeneration`) y entrenar
  `model.language_model` + `lm_head` directamente. Está verificado que llamar al decodificador
  y aplicar `tanh(lm_head(h)/30)·30` reproduce los logits del wrapper con diferencia 0,0.

Por eso `entrenamiento/motor/` es un entrenador dedicado y pequeño, con dependencias de borde
(torch, transformers, peft, bitsandbytes) importadas de forma perezosa.

## 4. Diseño del motor (`entrenamiento/motor/`)

1. **Carga ("opción M")**. Se carga el modelo entero en CPU en bf16. Cada `nn.Linear` de las
   42 capas se sustituye por `bnb.nn.Linear4bit` (NF4, doble cuantización, cómputo bf16) al
   moverlo a la GPU (≈2,0 GB). `embed_tokens`/`lm_head`, normas, rotatorios y proyecciones van
   a la GPU en bf16 (≈1,4 GB). La PLE se queda en RAM del host detrás de un wrapper que hace la
   búsqueda en CPU y devuelve el resultado en el dispositivo de los ids (si la GPU tiene VRAM de
   sobra, se sube entera). Las torres de visión y audio se quedan en CPU y congeladas.
2. **LoRA** con PEFT, r=16, alpha=32, dropout 0,05, sobre `q,k,v,o,gate,up,down` solo de
   `language_model.layers.*` (≈36 M parámetros entrenables, ≈0,6 GB con optimizador).
3. **Pérdida** solo sobre los tokens del asistente y su `<turn|>` de cierre. La máscara se
   construye por diferencia de prefijos con la plantilla de chat real (comprobado: 0
   violaciones de prefijo en las 1.140 filas). La cabeza de 262.144 clases se evalúa por trozos
   dentro de una `autograd.Function` que recalcula los logits en el `backward`: gradientes
   exactos, memoria acotada (los logits completos de 2048 tokens costarían 3,7 GB).
4. **Checkpointing de activaciones** no reentrante (comprobado: pérdida y gradientes idénticos
   con las 18 capas de KV compartido).
5. **Sonda de VRAM** antes de entrenar: prueba longitudes 2816 → 2560 → 2304 → 2048 → 1792 →
   1536 → 1280 → 1024 con un forward+backward real y se queda con la mayor que cabe; informa
   del pico y del tiempo por paso, y de ahí la ETA. Pico estimado a 2048 tokens: ≈6,1 GB.
6. **Datos**: una sola pasada mezclada de todas las categorías (3 épocas, barajado por semilla),
   90 % entrenamiento / 10 % validación por archivo. Las 40 filas GRPO (`#### respuesta`) se
   reparten: 30 al entrenamiento como filas normales, 10 reservadas para la evaluación
   verificable. Las filas que superan la longitud elegida se truncan (a 2048 tokens afecta al
   3 % de las filas) y se informa de cuántas.
7. **Reanudación**: cada N pasos se guarda adaptador + optimizador + planificador + posición en
   la época + RNG; al arrancar, si hay un checkpoint, continúa desde ahí. Se conserva aparte el
   adaptador con mejor pérdida de validación.
8. **Fusión** sin cargar el modelo entero en GPU: se copian los safetensors originales y se
   parchean en sitio solo los tensores afectados (`W' = W + (alpha/r)·B·A`, guardados en bf16).
   El resultado es un checkpoint HF normal, cargable con `transformers` y convertible a GGUF.
9. **Evaluación**: pérdida de validación + exactitud en las 10 filas verificables (antes y
   después del entrenamiento), con generación real.
10. **Exportación GGUF** opcional con `llama.cpp` en la etiqueta que usa la ficha del modelo
    (b11459). No se ha podido verificar en esta máquina; queda desactivada por defecto y
    marcada como no verificada.

## 5. Un solo comando: `iniciar.py`

`python iniciar.py` (solo biblioteca estándar) hace, de forma idempotente y reanudable:

1. Descarga `uv` fijado (0.13.13, suma SHA-256 comprobada) a `.herramientas/uv/`; si falla,
   recurre a `python -m venv` + `pip`.
2. Crea `entrenamiento/.venv` con un Python 3.12 gestionado por `uv`
   (`.herramientas/python/`), sin tocar el Python del sistema.
3. Instala `requirements.txt` eligiendo la variante de PyTorch según la GPU detectada
   (`--torch-backend auto`: CUDA en Linux/Windows con driver NVIDIA, CPU en el resto).
4. Relanza dentro del entorno `python -m motor todo`, que encadena: diagnóstico de GPU →
   autotest con un modelo diminuto → descarga del modelo BF16 → validación de los datos →
   entrenamiento → evaluación → fusión → (GGUF si está activado).

Cada etapa deja un marcador; volver a ejecutar el comando continúa donde se quedó. Los
hiperparámetros están en `entrenamiento.toml` y se pueden cambiar sin tocar código.

## 6. Datos

- Existentes y validados: `01_espanol` (120), `02_programacion` (360), `03_razonamiento`
  (120 + 40 verificables escritos a mano + 6000 verificables generados), `04_frameworks` (540),
  `05_sistemas` (240), `07_datos_abiertos` (4500 problemas de matemáticas verificables + 7000 de
  programación con tests superados + 1500 ejercicios de depuración verificados + 500 problemas con
  razonamiento nativo; CC-BY-4.0). Total 20 920 filas y ≈12,2 M tokens; mediana 453 tokens, máximo
  3.546 (sin los bloques grandes: 1420 filas con mediana 983).
- Datos abiertos (`_fuentes/07_datos_abiertos/_preparar.py`): muestras de `nvidia/OpenMathReasoning`
  (solución final visible, sin bloque de pensamiento, con `\boxed{}` igual a la respuesta esperada y
  línea `####`) y de `nvidia/OpenCodeInstruct` (solo soluciones con el 100 % de sus tests unitarios
  superados y nota máxima del juez). Fragmentos parquet con revisión fijada, filtros y recuentos en
  `manifiesto.json`; atribución en `ATRIBUCION.md`. El archivo 04 (500 filas, hasta 2000 tokens)
  conserva el bloque de pensamiento de la solución en el campo `reasoning`: entrena el canal de
  razonamiento nativo del modelo con trazas de licencia compatible, no escritas aquí.
- Depuración verificada (`_fuentes/07_datos_abiertos/_reparaciones.py`, archivo 03, 1500 filas): a una
  solución que pasa sus tests se le aplica una mutación mecánica de un token (`_mutaciones.py`), se
  ejecutan los tests contra el mutante en el ejecutor aislado y, si fallan, la fila pide localizar y
  corregir el error a partir del traceback real. Enseña la mitad del trabajo que los demás datos no
  cubren: leer un fallo y volver al código. 15 % en inglés, el resto en español.
- Bloque `08_autogenerado`: vacío hasta la primera ronda de `rechazo` en la máquina con GPU. Sus
  problemas de partida (`_fuentes/08_autogenerado/problemas/`, 15 020: 3000 de OpenMathReasoning,
  3000 de AceReason-Math, 3000 de OpenCodeInstruct y los 6020 verificables propios sin las filas de
  evaluación) están preparados y excluyen lo ya usado en el bloque 07. El inglés es ahora el 63 % de
  las filas; el español lo sostienen los 7420 ejemplos escritos y generados en el repositorio más las
  1275 reparaciones en español.
- GRPO generado por código (`_fuentes/03_razonamiento/_generador_ingenieria.py`): 89 familias
  de problemas de ingeniería parametrizados; el código construye enunciado, solución paso a paso
  y respuesta, y verifica la respuesta por un segundo camino. Se regenera con `generar.py` y se
  amplía añadiendo familias o subiendo `N_FILAS`, sin escribir filas a mano.
- Nuevo bloque `05_sistemas` (12 archivos definidos en `GUIA_DE_ESTILO.md` §05): Linux,
  Windows Server/AD, redes, internos de SO, arquitectura/ensamblador, microinformática,
  electrónica digital/HDL, analógica y potencia, microcontroladores/RTOS, seguridad defensiva,
  almacenamiento/BD/backups, macroinformática. Las fuentes son módulos Python en
  `_fuentes/05_sistemas/` que `generar.py` valida y convierte a JSONL. Estado en `README.md`.

## 7. Verificación

- Verificado en esta máquina (VM sin GPU, CPU): carga multimodal correcta en streaming (logits
  idénticos al wrapper de `transformers`, diferencia 0,0), equivalencia del decodificador directo,
  checkpointing con KV compartido, cuantización NF4 en CPU, gradientes exactos de la pérdida
  troceada, máscara por prefijos sobre los datos reales, checkpoint y reanudación, fusión en sitio
  equivalente a base + adaptador, generación, y los tests de `entrenamiento/tests/` sobre un
  modelo Gemma 4 diminuto con el tokenizador real.
- Verificado también (2026-12-13): el ejecutor aislado (límites de tiempo y memoria, lista de
  rechazo, sin entrada estándar), los verificadores de respuesta y código, el bucle de corrección
  por tests y la votación con un generador guionizado, la generación por lotes con el modelo
  diminuto (incluido el canal de pensamiento), la tokenización de filas con `reasoning` con la
  plantilla real (el canal queda dentro de la pérdida y nunca se trunca por dentro), la descarga y
  lectura de los cuatro bancos externos, la descontaminación por 8-gramas, y las 1500 reparaciones
  ejecutadas de verdad (el original pasa, el mutante falla).
- No verificable aquí: la ejecución en GPU (pico de VRAM real, velocidad, ETA), la descarga de
  16 GB, la exportación GGUF, la exactitud del modelo real en los bancos y el rendimiento de una
  ronda de rechazo. El motor está escrito para informar de cada una de esas cosas en la primera
  ejecución real y para fallar pronto con un mensaje accionable si algo no cabe.

## 8. Estimación de tiempo

Con ≈12,2 M tokens por época (20 920 filas, incluidos el GRPO generado y los datos abiertos) y 2
épocas, en una RTX 4060 de 8 GB con NF4 + LoRA + checkpointing la velocidad esperada está entre 300 y
800 tokens/s (un modelo de 4B efectivos recalcula las activaciones y descuantiza NF4 en cada paso):
entre 8 y 23 horas de entrenamiento, más la descarga de 16 GB. La sonda inicial imprime la cifra real
y la ETA antes de empezar; cada paso vuelve a imprimirla con el ritmo medido. Una ronda de `rechazo`
es generación, no entrenamiento: con 1500 problemas × 4 muestras y respuestas de 400 a 1500 tokens
son varias horas más; por eso la primera ronda se recomienda con `--limite 300`.

## 9. Bucle de verificación y razonamiento nativo (añadido 2026-12-13)

Más filas escritas ya no mueven la aguja: el límite de un modelo de 4B afinado con SFT es que solo
imita soluciones ajenas. Lo que sí mueve el razonamiento complejo, según la literatura de 2024-2025
(STaR, ReST-EM, el ajuste por muestreo de rechazo de los informes de Llama 3 y Qwen2.5-Math), es
entrenar al modelo con **sus propias soluciones verificadas**: generar varias por problema, comprobar
cada una con un verificador exacto y quedarse con las correctas. Es lo máximo que cabe en 8 GB sin RL
con gradientes de política. Piezas:

- `motor/ejecutor.py` + `arnes_ejecucion.py`: ejecuta código del modelo en un proceso aparte
  (`python -I -S`, directorio vacío, sin stdin, límites de tiempo, memoria y archivo, lista estática de
  módulos y nombres prohibidos). No bloquea la red: es un ejecutor para un modelo propio en la propia
  máquina, no un sandbox para código hostil.
- `motor/verificadores.py`: respuesta final (`####` o último `\boxed{}`), equivalencia numérica y de
  fracciones, extracción del último bloque de código.
- `motor/generacion.py`: generación por lotes con `transformers`, varias muestras por problema, el
  modo de pensamiento de la plantilla y la separación del canal de pensamiento de la respuesta.
- `motor/resolver.py`: bucle de corrección (el fallo de los tests vuelve como turno del usuario) y
  votación por mayoría sobre la respuesta canónica.
- `motor/banco.py` + `descontaminar.py`: HumanEval, MBPP, GSM8K y MATH-500 con revisión fijada, nunca
  entrenados; exclusión de filas de entrenamiento que compartan 8-gramas con sus enunciados.
- `motor/rechazo.py` + `flujo.etapa_rechazo`: la ronda completa, reanudable, que escribe en
  `08_autogenerado/` solo soluciones correctas y distintas de problemas que el modelo acierta a
  veces (tasa entre 0 y 1): los que nunca acierta no aportan nada; los que siempre acierta ya los
  sabe (`incluir_dominados = false`).
- Razonamiento nativo: la plantilla del modelo tiene un modo de pensamiento (`<|think|>` en el
  sistema; canal `<|channel>thought … <channel|>` antes de la respuesta). El campo `reasoning` de una
  fila entra por ese canal, con máscara de pérdida incluida, y `--pensar` lo activa en `charlar`,
  `banco`, `rechazo` y `resolver`. Las trazas vienen solo de datos abiertos con licencia compatible o
  del propio modelo; aquí no se escribe ninguna.
- Hiperparámetros: LoRA pasa de r=16 a r=32 (alpha 64, misma escala): con 12 M tokens de
  razonamiento largo y código, r=16 limita la capacidad del adaptador más que la memoria.

Decisiones tomadas y descartadas: `nvidia/Nemotron-Post-Training-Dataset-v2` (con split en español)
está restringido en Hugging Face y queda fuera salvo que se inicie sesión; la variante `tir` de
OpenMathReasoning (código ejecutado dentro de la solución) se deja para cuando el ejecutor se use en
inferencia; no se limita el número de filas por familia del GRPO generado (son el 14 % de los tokens);
los bancos externos son MIT y CC-BY-4.0 y no se mezclan jamás con el entrenamiento.

Orden recomendado en la máquina con GPU: `python iniciar.py` (entrena con los 20 920 ejemplos) →
`python iniciar.py banco --base` y `banco` (medir antes/después) → `descontaminar` → `rechazo --ronda 1
--limite 300` → borrar `salida/checkpoints/` y `salida/adaptador/` y volver a `entrenar` → `banco` de
nuevo → `rechazo --ronda 2`.

## 10. Estado al cerrar la sesión de 2026-12-13

Hecho y verificado en CPU: motor completo (`motor/`, incluidos ejecutor, verificadores, generación,
resolver, bancos, descontaminación y rechazo), 239 tests, autotest de extremo a extremo,
`iniciar.py` probado desde cero en una copia limpia con el Python 3.14 del sistema (descarga uv
con suma comprobada → Python 3.12 gestionado → `.venv` → dependencias con `--torch-backend auto`
→ relanzado del motor), README y configuración.

Datos completos: 52 archivos fuente (50 de conversación y 2 GRPO verificables) más los 4 archivos de
datos abiertos del bloque 07: 20 920 filas (≈12,2 M tokens), todos validados con `generar.py` con
avisos tratados como errores; 15 020 problemas preparados para el bucle de rechazo. El segundo
GRPO (`03_razonamiento/06_grpo_ingenieria_generado`, 6000 filas) lo produce
`_generador_ingenieria.py`: 89 familias de problemas de ingeniería cuya solución paso a paso y
respuesta calcula código y comprueba por un segundo camino, con 45 tests propios que repiten las
comprobaciones con implementaciones independientes (`sqlite3`, `ipaddress`, `struct`, `datetime`,
la shell real, `git` y `make` reales…). El bloque `06_razonamiento_aplicado` (12 archivos: comprensión de código, lectura de
errores, requisitos, planificación, matemáticas aplicadas, invariantes, rendimiento, criterio,
algoritmos paso a paso, GRPO de ingeniería, semántica de lenguajes, concurrencia razonada) está
planificado tema a tema en `_fuentes/06_razonamiento_aplicado/PLAN_DEL_BLOQUE.md` y descrito en
`GUIA_DE_ESTILO.md` §7, pero aún no tiene fuentes.

Pendiente de la primera ejecución en la máquina con GPU: la cifra real de VRAM y velocidad, la
descarga del modelo, la exactitud en los bancos externos antes y después, la primera ronda de
rechazo (y con ella el primer contenido de `08_autogenerado/`) y, si se activa, el GGUF.
