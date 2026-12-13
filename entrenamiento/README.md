# entrenamiento/ — ajuste fino de NVIDIA Nemotron 3.5 Bolt E4B en 8 GB de VRAM

Un solo comando, desde esta carpeta:

```bash
python iniciar.py
```

Eso descarga las herramientas, crea el entorno virtual `.venv/` aquí mismo, instala las
dependencias (PyTorch con CUDA si hay GPU NVIDIA), comprueba el motor con un modelo diminuto,
descarga el modelo base (≈16 GB), valida los datos, entrena el adaptador LoRA, lo evalúa, lo
fusiona en un checkpoint estándar de Hugging Face y, si está activado, lo exporta a GGUF.
Se puede interrumpir en cualquier momento: al volver a ejecutarlo continúa donde se quedó.

Lee `PLAN.md` antes de arrancar: explica qué modelo se entrena de verdad, qué se puede esperar
del resultado y qué partes no se han podido verificar en una máquina sin GPU.

## Requisitos

- GPU NVIDIA con 8 GB de VRAM o más (el diseño está hecho para una RTX 4060 de portátil) y un
  driver reciente (`nvidia-smi` debe funcionar). Sin GPU el motor corre en CPU, pero solo tiene
  sentido para el autotest y los tests.
- 16 GB de RAM (la tabla de embeddings por capa, 5,6 GB, vive en RAM si no cabe en la GPU).
- 40 GB de disco libres: 16 GB del modelo base, 16 GB del fusionado, entorno y checkpoints.
- Python 3.8 o posterior en el sistema solo para lanzar `iniciar.py`; el entrenamiento usa un
  Python 3.12 propio que `uv` descarga en `.herramientas/python/`.
- Linux, Windows o macOS. En macOS no hay `bitsandbytes`: el motor entrena en bf16 sin cuantizar
  y necesita bastante más memoria unificada.

## Qué hay en la carpeta

| Ruta | Qué es |
|---|---|
| `iniciar.py` | El único comando. Solo biblioteca estándar. Acepta subórdenes del motor (`python iniciar.py charlar`). |
| `entrenamiento.toml` | Hiperparámetros y rutas. Es lo único que hay que tocar para cambiar el entrenamiento. |
| `requirements.txt` | Dependencias con versiones fijadas. |
| `motor/` | El entrenador: carga en streaming con NF4, PLE en CPU, LoRA, pérdida troceada, checkpoints, fusión, evaluación, chat; además el ejecutor aislado de código, los bancos externos, la descontaminación y el bucle de rechazo. |
| `tests/` | Tests unitarios del motor (CPU, modelo diminuto con el tokenizador real). |
| `PLAN.md` | Plan, decisiones de diseño, expectativas y estado de verificación. |
| `GUIA_DE_ESTILO.md` | Reglas de redacción y formato de los datos de entrenamiento. |
| `_fuentes/` | Fuentes Python (`ROWS = [...]`) de los datasets y `generar.py`, que las valida y convierte a JSONL; `07_datos_abiertos/_preparar.py` y `_reparaciones.py` filtran y derivan los datasets públicos; `08_autogenerado/_preparar_problemas.py` prepara los bancos de problemas del bucle de rechazo. |
| `01_espanol/` … `08_autogenerado/` | Los JSONL que se entrenan (una mezcla barajada de todas las categorías). `08_autogenerado/` lo llena la orden `rechazo`. |
| `_replay/` | Reservado para datos de repaso; vacío. |
| `modelos/`, `salida/`, `.venv/`, `.herramientas/` | Los crea el propio comando; están en `.gitignore`. |

## Qué produce

Todo cae en `salida/`:

- `adaptador/` y `adaptador_mejor/`: el LoRA final y el de menor pérdida de validación.
- `checkpoints/ultimo/`: adaptador + optimizador + posición; de aquí se reanuda.
- `evaluacion_antes.json` y `evaluacion_despues.json`: exactitud en 10 problemas verificables
  (respuesta exacta) con el modelo base y con el afinado; la pérdida de validación queda en
  `registro.jsonl`.
- `fusionado/`: checkpoint completo (config, tokenizador, safetensors) con el LoRA integrado,
  `AVISO_DE_ORIGEN.md` y la licencia. Se carga con `transformers` como cualquier modelo.
- `gguf/` (opcional): exportación con llama.cpp; se activa en `entrenamiento.toml`.
- `banco_<etiqueta>.json`: exactitud en los bancos externos (`python iniciar.py banco`).
- `contaminacion.json`: filas de entrenamiento que comparten 8-gramas con los bancos; `entrenar` las excluye.
- `rechazo/ronda_<k>/`: muestras verificadas del bucle de rechazo (reanudable) y sus estadísticas.

Para probarlo: `python iniciar.py charlar` (usa el fusionado si existe; si no, base + adaptador);
con `--pensar` se activa el canal de razonamiento nativo del modelo y se imprime lo que piensa.

## Subórdenes del motor

```bash
python iniciar.py --solo-entorno      # prepara .venv y nada más
python iniciar.py diagnostico         # GPU, versiones, bitsandbytes
python iniciar.py autotest            # flujo completo con un modelo diminuto (CPU, < 1 min)
python iniciar.py validar-datos       # reglas de GUIA_DE_ESTILO + tokens reales por archivo
python iniciar.py entrenar            # entrena o reanuda
python iniciar.py evaluar             # pérdida de validación + verificables con el mejor adaptador
python iniciar.py fusionar            # fusiona el mejor adaptador en una copia del base
python iniciar.py gguf                # exporta el fusionado (si [gguf].activado = true)
python iniciar.py charlar [--base] [--pensar]              # chat por consola
python iniciar.py banco [--bancos humaneval,gsm8k] [--limite N] [--intentos K] [--muestras M]
                                      # HumanEval, MBPP, GSM8K y MATH-500 corregidos de verdad
python iniciar.py descontaminar       # filas que comparten 8-gramas con los bancos → salida/contaminacion.json
python iniciar.py rechazo --ronda 1   # muestrea, verifica y guarda las soluciones correctas en 08_autogenerado/
python iniciar.py resolver "enunciado" [--tests tests.txt] [--muestras 5] [--intentos 3]
```

`banco`, `rechazo` y `resolver` aceptan `--base`, `--adaptador <carpeta>` y `--pensar`; por defecto usan el
mejor adaptador entrenado. Ver «Bucle de verificación» más abajo.

Dentro del entorno, lo mismo es `python -m motor <orden>`. Para reentrenar desde cero, borra
`salida/` (o solo `salida/checkpoints/` y `salida/adaptador/` para conservar las evaluaciones).

## Cómo está hecho el entrenamiento (resumen; detalle en PLAN.md)

- Base: `nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16` (gemma4, 42 capas, vocabulario 262.144,
  embeddings por capa de 2,8 B parámetros, torres de visión y audio que no se usan).
- Las 42 capas se cuantizan a NF4 al cargarlas (≈2 GB); los embeddings y la cabeza (atados)
  van en bf16 a la GPU; la tabla PLE se queda en RAM y se consulta desde CPU; las torres
  multimodales se quedan en CPU congeladas.
- LoRA r=32, alpha 64, sobre `q,k,v,o,gate,up,down` de las capas (≈72 M parámetros; r=16 se
  quedaba corto para 12 M tokens de razonamiento largo y código).
- Pérdida solo sobre los tokens del asistente y su `<turn|>` de cierre; la cabeza de 262.144
  clases se evalúa por trozos con gradientes exactos.
- Las filas con campo `reasoning` (archivo 04 del bloque 07 y las que produzca `rechazo --pensar`)
  se tokenizan con el modo de pensamiento de la plantilla: el razonamiento va en el canal nativo del
  modelo (`<|channel>thought … <channel|>`) y entra en la pérdida como parte del turno del asistente.
  Una fila nunca se trunca dentro del canal: si no cabe, se descarta.
- Una sonda real de VRAM elige la longitud máxima (2816 → … → 1024) e imprime la ETA. Las filas
  razonadas miden hasta 2000 tokens: con menos de 2048 se quedan fuera.
- 3 épocas de una mezcla barajada de todas las categorías; 10 % de validación por archivo; las 10
  últimas filas del GRPO verificable quedan fuera del entrenamiento para medir antes/después.
- Fusión sin cargar el modelo: se copian los safetensors y se parchean en sitio los tensores
  afectados.

## Datos

Las fuentes viven en `_fuentes/<categoria>/<nombre>.py` con `ROWS = [...]`; `generar.py` las
valida (formato, alternancia de turnos, sin `<think>`, sin tokens de control, sin relleno, mínimo
de filas) y escribe el JSONL espejo en `<categoria>/<nombre>.jsonl`:

```bash
python3 -I _fuentes/generar.py --todo                       # regenera y valida todo
python3 -I _fuentes/generar.py _fuentes/02_programacion/02_python.py
python iniciar.py validar-datos                             # además mide tokens con el tokenizador real
```

Estado de las categorías (el contenido previsto de cada archivo está en `GUIA_DE_ESTILO.md` §7):

| Categoría | Archivos | Filas | Estado |
|---|---|---|---|
| `01_espanol` | 4 | 120 | completo |
| `02_programacion` | 12 | 360 | completo |
| `03_razonamiento` | 4 + 2 GRPO | 120 + 40 + 6000 | completo; `06_grpo_ingenieria_generado` lo produce código (`_generador_ingenieria.py`, 89 familias); de cada GRPO las 10 últimas filas se evalúan, el resto se entrena |
| `04_frameworks` | 18 | 540 | completo |
| `05_sistemas` | 12 | 240 | completo (20 filas por archivo; 1 multiturno y 1 en inglés por archivo) |
| `06_razonamiento_aplicado` | 0 de 12 | 0 | planificado: temas por archivo en `_fuentes/06_razonamiento_aplicado/PLAN_DEL_BLOQUE.md`; al añadir fuentes, incluir la carpeta en `[datos].carpetas` |
| `07_datos_abiertos` | 4 (2 GRPO) | 4500 + 7000 + 1500 + 500 | completo; muestras verificadas de `nvidia/OpenMathReasoning` y `nvidia/OpenCodeInstruct` (CC-BY-4.0, en inglés) que producen `_fuentes/07_datos_abiertos/_preparar.py` y `_reparaciones.py`; ver abajo |
| `08_autogenerado` | 0 | 0 | lo llena `python iniciar.py rechazo --ronda N` con soluciones del propio modelo verificadas; los 15 020 problemas de partida están en `_fuentes/08_autogenerado/problemas/` |

Total: 20 920 filas, ≈12,2 M tokens con el tokenizador real (mediana 453 tokens por fila, máximo
3546; sin el GRPO generado ni los datos abiertos, 1420 filas con mediana 983). Las filas que superen la longitud que elija la sonda de VRAM se tratan según
`filas_largas` en `entrenamiento.toml` (`truncar` por defecto), salvo las razonadas, que se descartan.

Las filas se escriben con el método a la vista (sin bloques de pensamiento), en español, con
código completo y verificable, y la seguridad se trata solo desde el lado defensivo.

El GRPO generado (`03_razonamiento/06_grpo_ingenieria_generado.jsonl`, 6000 filas, mediana 231
tokens, máximo 1024) es la excepción: no lo escribe nadie a mano.
`_fuentes/03_razonamiento/_generador_ingenieria.py` define 89 familias de problemas de ingeniería con
una única respuesta comprobable, repartidas por turnos (unas 67 filas por familia): cambios de base,
bits, desbordamientos, orden de bytes, registros de hardware, punto fijo e IEEE 754; trazas de
programas, bucles, recursión, ordenación, montículos, pilas/RPN, programación dinámica, cadenas,
conjuntos y JSON; precedencia de operadores en C, un ensamblador didáctico, autómatas finitos,
cobertura de ramas y vectores dinámicos amortizados; structs, paginación, mapas de memoria, cachés
LRU/FIFO, planificación de CPU y de tiempo real (RMS, tiempo de respuesta), índices B+;
fechas, calendario (ISO, bisiestos, día de la semana), zonas horarias, tiempo Unix y cron; permisos
Unix y tuberías de shell; estado de repositorios git, Makefiles y reconstrucción, capas Docker y
etapas de CI; CIDR, IPv6, red, cachés HTTP, TCP/HTTP/DNS (chunked, números de secuencia, RTT,
slow start, TTL); SQL (cardinalidad y consultas ejecutadas de verdad en SQLite), regex y semver;
capacidad, Little y Amdahl, teoría de colas M/M/1, tiempo de CPU y AMAT, E/S y RAID, limitadores de
tasa, reintentos con backoff, quórums y sharding, hashing consistente, relojes de Lamport y
vectoriales, colas de mensajes y particiones, presupuestos de error SLO, recursos de Kubernetes,
filtros de Bloom, disponibilidad y costes de nube/API; combinatoria, probabilidad, estadística,
aritmética modular, matrices, entropía y compresión, códigos de error (paridad, Hamming, distancia);
electrónica, baterías, microcontroladores, lógica digital, multimedia, métricas de clasificación,
tamaño de redes neuronales y memoria de modelos de lenguaje; y una metafamilia (`detectar_error`)
que toma la solución de otra familia, altera un paso y pide el número del primer paso incorrecto.
Para cada instancia aleatoria el código construye el enunciado, la solución paso a paso y la
respuesta, y la comprueba por un segundo camino (ejecutar el programa, `ipaddress`, `sqlite3`,
`struct`, la identidad a = qb + r, Bellman-Ford frente a Dijkstra, Prim frente a Kruskal…);
`tests/test_generador_ingenieria.py` repite esas comprobaciones con implementaciones independientes
(incluidas la shell, `git` y `make` reales cuando están disponibles). Alrededor de un 11 % de las
filas va en inglés.
Para ampliarlo se añade una familia al diccionario `FAMILIAS` (una función
`f(rng, idioma) -> Problema | None`) o se sube `N_FILAS` en `06_grpo_ingenieria_generado.py`;
cambiar la semilla cambia el dataset entero.

El bloque `07_datos_abiertos` tampoco se escribe a mano: `_fuentes/07_datos_abiertos/_preparar.py`
descarga fragmentos parquet con revisión fijada de dos datasets de NVIDIA con licencia CC-BY-4.0 y se
queda solo con lo verificable. De `nvidia/OpenMathReasoning` toma problemas de olimpiada y universidad
con respuesta numérica o fraccionaria, conserva únicamente la solución final visible (el bloque de
pensamiento del modelo que la generó se descarta), exige que su `\boxed{}` coincida con la respuesta
esperada y añade la línea `#### <respuesta>`, de modo que es un GRPO verificable más (sus 10 últimas
filas, de respuesta entera, se evalúan). De `nvidia/OpenCodeInstruct` toma problemas de programación
en Python cuya solución superó el 100 % de sus tests unitarios (al menos 3) con la nota máxima de
corrección del juez, como conversaciones de dos turnos. Ambos van en inglés: son el 61 % de las filas
y aportan razonamiento largo y código probado; el español lo sostienen los otros 7420 ejemplos. Los
filtros, descartes y recuentos quedan en `_fuentes/07_datos_abiertos/manifiesto.json` y la atribución
en `ATRIBUCION.md`.

Los otros dos archivos del bloque derivan de las mismas fuentes. `03_reparacion_opencodeinstruct`
(1500 filas) son ejercicios de depuración que nadie escribe: `_reparaciones.py` toma una solución que
pasa sus tests, le aplica una mutación mecánica de un token (`_mutaciones.py`: `<` por `<=`, `+` por
`-`, `max` por `min`, una constante ±1, `break` por `continue`…), ejecuta los tests contra el código
mutado en el ejecutor aislado y, solo si fallan, construye la conversación: el usuario trae el código
roto, los tests y el fallo real; el asistente señala la línea y el cambio exacto y devuelve el código
original. `04_grpo_matematicas_razonadas_openmathreasoning` (500 filas, hasta 2000 tokens) son
problemas distintos de los del archivo 01 que conservan el bloque de pensamiento de la solución en el
campo `reasoning`: es la única parte del dataset que entrena el canal de razonamiento nativo, con
trazas de DeepSeek-R1 y QwQ (MIT y Apache-2.0, redistribuidas por NVIDIA bajo CC-BY-4.0). Para
regenerar el bloque hace falta el tokenizador local (`pyarrow` ya está en `requirements.txt`):

```bash
.venv/bin/python -I _fuentes/07_datos_abiertos/_preparar.py        # ~1 GB de parquet en .herramientas/, ~3 min
.venv/bin/python -I _fuentes/07_datos_abiertos/_reparaciones.py    # ejecuta tests en paralelo, ~3 min con 16 núcleos
```

## Bucle de verificación: bancos, descontaminación, rechazo y resolver

La mejora de razonamiento que no se puede comprar con más filas escritas viene de verificar lo que el
modelo produce y entrenar solo con lo que supera la verificación. Cuatro órdenes lo cubren; todas
corren con el modelo real y por tanto necesitan la GPU:

1. `python iniciar.py banco` descarga, con revisión fijada, HumanEval (MIT), MBPP «sanitized»
   (CC-BY-4.0), GSM8K (MIT) y MATH-500 (MIT; solo las respuestas numéricas o fraccionarias) a
   `.herramientas/bancos/`, genera una solución por problema y la corrige de verdad: el código se
   ejecuta contra los tests en el ejecutor aislado, la respuesta de matemáticas se compara con la
   esperada (fracciones y decimales equivalentes cuentan). `--intentos 3` activa el bucle de
   corrección (el fallo de los tests vuelve al modelo como turno del usuario) y `--muestras 5` la
   votación por mayoría en matemáticas; con `--base` se mide el modelo sin afinar. El informe queda
   en `salida/banco_<etiqueta>.json`. Estos bancos nunca se entrenan.
2. `python iniciar.py descontaminar` busca filas de entrenamiento que compartan 8-gramas de palabras
   con algún enunciado de los bancos y las anota en `salida/contaminacion.json`; `entrenar` y
   `evaluar` las excluyen. Hazlo antes de entrenar si quieres que las cifras de `banco` sean limpias.
3. `python iniciar.py rechazo --ronda 1` es el bucle de rechazo (RFT / ReST-EM): para cada problema
   de `_fuentes/08_autogenerado/problemas/` (3000 de OpenMathReasoning y 3000 de AceReason-Math,
   ambos CC-BY-4.0, 3000 de OpenCodeInstruct y los 6020 verificables propios del repositorio) genera
   `[rechazo].muestras` soluciones, verifica cada una ejecutando sus tests o comparando la respuesta
   y conserva hasta `max_por_problema` soluciones correctas y distintas de los problemas
   «aprendibles» (los que el modelo acierta a veces, no siempre ni nunca). Las escribe como JSONL
   en `08_autogenerado/`, de donde la siguiente `entrenar` las toma. El muestreo es reanudable
   (`salida/rechazo/ronda_<k>/muestras.jsonl`); `--limite 300` acota la ronda. Con `--pensar` las
   muestras llevan el razonamiento en el campo `reasoning` y entrenan el canal nativo. Una ronda
   completa de 1500 problemas × 4 muestras son varias horas de generación en una RTX 4060: empieza
   con `--limite 300`, entrena, mide con `banco` y repite con `--ronda 2`.
4. `python iniciar.py resolver "<enunciado>" --tests tests.txt` resuelve un problema con el bucle de
   corrección por tests; sin `--tests`, con `--muestras 5`, responde por votación. Es la misma
   inferencia que usan `banco` y `rechazo`, expuesta para probar el modelo a mano.

El ejecutor (`motor/ejecutor.py`) corre el código del modelo en un proceso `python -I -S` aparte, en
un directorio temporal vacío, sin entrada estándar, con límite de tiempo, de memoria y de tamaño de
archivo, y rechaza por análisis estático los módulos y nombres peligrosos (`os`, `subprocess`,
`socket`, `open`, `eval`, `__import__`…). No es un sandbox completo: no bloquea la red. Para un modelo
propio evaluado en tu propia máquina basta; para código de terceros, usa un contenedor.

## Tests y verificación

```bash
.venv/bin/python -m pytest tests/        # 239 tests, ~55 s en CPU
.venv/bin/python -m motor autotest       # flujo completo con el modelo diminuto
.venv/bin/ruff check motor/ tests/ iniciar.py _fuentes/generar.py _fuentes/07_datos_abiertos/ _fuentes/08_autogenerado/
.venv/bin/ruff check --ignore E501 _fuentes/03_razonamiento/_generador_ingenieria.py
```

Verificado en una máquina sin GPU: `iniciar.py` desde cero (descarga de uv con suma SHA-256,
Python 3.12 gestionado, `.venv`, dependencias), carga en streaming equivalente al wrapper de
`transformers` (diferencia de logits 0,0), NF4 en CPU, gradientes exactos de la pérdida troceada,
checkpoint y reanudación, fusión equivalente a base + adaptador, generación; el ejecutor aislado
(tiempo, memoria, lista de rechazo, sin entrada estándar), los verificadores, el bucle de corrección
y la votación con un generador guionizado, la generación por lotes con el modelo diminuto, la lectura
de los cuatro bancos descargados (164, 257, 1319 y 500 problemas) y la descontaminación, y las 1500
reparaciones ejecutadas de verdad (original pasa, mutante falla). No verificado por falta de GPU:
pico de VRAM real, velocidad, descarga de 16 GB, exportación GGUF, y la exactitud del modelo real en
los bancos y en una ronda de rechazo; el motor informa de cada una de esas cosas en la primera
ejecución real y falla pronto con un mensaje accionable si algo no cabe.

## Licencia del modelo

OpenMDW-1.1 (permisiva). Al redistribuir el modelo afinado hay que conservar el texto de la
licencia y los avisos de origen; la fusión copia la licencia del base y añade `AVISO_DE_ORIGEN.md`.
Los archivos de configuración de Soup para Qwen3-8B que había antes en esta carpeta siguen en el
historial de git (commit `cd57b4b6`).
