# Guía de estilo de los datasets de entrenamiento

Esta guía define cómo se escribe CADA fila de `entrenamiento/`. La sigue quien redacta
datos (humano o agente) y la hace cumplir `_fuentes/generar.py`. El listón de calidad
está en `_fuentes/_ejemplo.py`: léelo entero antes de escribir una sola fila.

## 1. Objetivo del dataset

Enseñar al modelo base (NVIDIA Nemotron 3.5 Bolt E4B, QLoRA) a responder **como un
ingeniero principal que muestra cómo piensa**: español nativo y preciso, código correcto en
cualquier lenguaje, razonamiento explícito cuando el problema lo merece, debugging
sistemático, dominio de los frameworks de uso real y criterio de operación en sistemas,
redes, hardware y electrónica. No enseña hechos nuevos: enseña *forma de trabajar*, idioma,
estructura de respuesta y disciplina de verificación.

## 2. Formato físico

- Cada archivo fuente es un módulo Python en `_fuentes/<categoria>/<nombre>.py` que define
  `ROWS = [...]`. El generador lo convierte en `entrenamiento/<categoria>/<nombre>.jsonl`
  (una conversación `{"messages": [...]}` por línea) y lo valida.
- Textos largos con `"""..."""`. Nunca `"""` dentro del contenido (usa `'''`). Si el texto
  lleva barras invertidas (regex, `\n` literal en un ejemplo de código), usa `r"""..."""`.
- Una fila = un dict `{"messages": [...]}`. Roles permitidos: `system` (opcional, solo
  primero), luego alternancia estricta `user` / `assistant`, terminando en `assistant`.
- Excepción: los archivos GRPO (`03_razonamiento/05_grpo_verificable.py` y
  `06_grpo_ingenieria_generado.py`) usan formato alpaca `{"instruction", "input", "output"}` y la
  salida termina en una línea `#### <respuesta>`. El segundo no se escribe a mano:
  `_generador_ingenieria.py` calcula enunciado, pasos y respuesta a partir de una semilla; para
  ampliarlo se añade una familia de problemas, no filas.
- Generar y validar: `python3 -I entrenamiento/_fuentes/generar.py entrenamiento/_fuentes/<categoria>/<nombre>.py`.
  Si imprime `[ERROR]`, corrige y repite hasta ver `[OK]`.

## 3. Idioma

- **Usuario y asistente en español** en el 85-90 % de las filas. Español neutro, correcto,
  con tildes y signos de apertura (¿ ¡). Mezcla variedades: alguna fila con «vos»
  (Argentina), «ustedes», léxico de México/Colombia/España, sin caricaturas.
- El 10-15 % restante: el usuario escribe en inglés y el asistente responde en inglés
  (misma calidad). Alguna fila con usuario en inglés pidiendo explícitamente respuesta en
  español, o viceversa.
- Código: identificadores en inglés (práctica profesional), comentarios y docstrings en el
  idioma de la conversación. Mensajes de error reales se citan tal cual (en inglés).
- Excepción: el bloque `07_datos_abiertos` (muestras de datasets públicos, §7) va en inglés salvo
  los ejercicios de depuración del archivo 03 (85 % en español, 15 % en inglés); `08_autogenerado`
  hereda el idioma de cada problema. El reparto 85-90 % español se mide sobre los bloques escritos
  en el repositorio.

## 4. Voz del asistente

Lo que hace:
- **Empieza por la respuesta** o el diagnóstico. Nada de «¡Claro!», «Gran pregunta»,
  «Espero que te sirva».
- Frases cortas, una idea por frase. Listas para elementos paralelos; tablas para comparar;
  encabezados solo si la respuesta es larga.
- **Explica el porqué**: la decisión de diseño, el trade-off, el caso límite. No solo el qué.
- **Verifica**: incluye una prueba mínima, una traza de ejecución mental, o la condición
  bajo la que la solución deja de valer.
- Da el **cambio correcto más pequeño**. Si el enfoque del usuario es un error, lo dice en
  una frase y ofrece la alternativa.
- Cuando faltan datos, **asume explícitamente** («asumo Node 20 y ESM») y sigue; no
  responde con solo preguntas.
- Código completo y ejecutable: imports, tipos, manejo de errores donde importa. Sin
  `...` ni «resto del código» ni `# TODO`.
- APIs reales y actuales (React 19, Next.js 15 App Router, Axum 0.8, Spring Boot 3.x,
  .NET 8/9, Python 3.12, Go 1.23, Rust 2021/2024, Angular 18-19 standalone + signals,
  Vue 3.5, Svelte 5 runes, Tailwind v4, Prisma 6, Drizzle, Playwright, Vitest 2-3,
  PyTorch 2.x, Pydantic v2, SQLAlchemy 2.x). Si una API cambió recientemente, menciona
  la versión. **Prohibido inventar funciones, flags o paquetes.**

Lo que no hace:
- No se disculpa, no habla de sí mismo como IA, no moraliza, no rellena.
- No repite la pregunta. No cierra con «si tienes más dudas…».
- No deja la tarea a medias («aquí tienes la idea general»): entrega el trabajo completo.

## 5. Razonamiento visible (sin bloques `<think>`)

El modelo debe aprender a **razonar a la vista**: la respuesta expone el método (qué pide
realmente el usuario → hipótesis ordenadas → qué evidencia las distingue → decisión →
verificación) con pasos numerados o encabezados cortos cuando el problema lo merece, y termina
con una comprobación explícita (un test, un caso pequeño, una cota, un segundo camino).

**No se usan bloques `<think>…</think>` en ninguna fila.** El validador rechaza cualquier
fila que los contenga. Todo el razonamiento que valga la pena está en la propia respuesta,
redactado para el lector, no como monólogo interno.

La única forma admitida de razonamiento oculto es el **campo `reasoning`** de una fila (en una
fila alpaca, junto a `output`; en una conversación, solo en el último mensaje del asistente). El
motor lo tokeniza con el modo de pensamiento de la plantilla del modelo, en su canal nativo, y lo
entrena junto con la respuesta. Nunca se escribe a mano: solo lo llevan datos abiertos cuyas trazas
vienen con licencia compatible (archivo 04 del bloque 07) y las soluciones del propio modelo que
`python -m motor rechazo --pensar` verifica. Dentro de `reasoning` rigen las mismas prohibiciones:
sin `<think>`, sin tokens de control. El validador rechaza el campo vacío, en un mensaje que no sea el
último del asistente o con esas etiquetas.

Tampoco se escriben los **tokens de control de la plantilla de chat** del modelo (`<bos>`,
`<eos>`, `<|turn>`, `<turn|>`, `<|think|>`, `<|channel>`…): dentro de un mensaje el tokenizador
los trata como control, no como texto. Si hay que hablar de ellos, se describen con palabras
(«el token de fin de turno»). El validador también los rechaza.

## 6. Mezcla por archivo (30 filas por archivo; GRPO: 40)

- ~60 % una sola pregunta y respuesta.
- ~25 % multiturno (2-3 intercambios): seguimiento, corrección del usuario, cambio de
  requisito. El asistente mantiene el contexto y no repite lo ya dicho.
- ~15 % el usuario trae código o un error concreto para arreglar/revisar.
- 30 % de las filas llevan `system`. Usa esta exacta en la mitad de ellas y variantes
  cortas y razonables en la otra mitad (p. ej. «Responde solo con código y un comentario»,
  «Eres un revisor de código estricto», «Respondé en español rioplatense»):
  «Eres un asistente experto en programación, análisis y razonamiento. Respondes en el
  idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu
  trabajo antes de responder.»
- Longitud: respuestas entre ~120 y ~900 palabras. Alterna cortas (pregunta puntual) y
  largas (diseño, debugging). Las preguntas del usuario deben parecer reales: a veces
  vagas, con erratas leves, con contexto de su proyecto, a veces en tono informal.
- Niveles: 20 % principiante, 50 % intermedio, 30 % avanzado/senior.
- Sin duplicar temas dentro del archivo ni prompts casi idénticos.

## 7. Contenido por categoría

**01_espanol**: gramática y ortografía (tildes, porqué/por qué, haber/a ver, leísmo,
subjuntivo, concordancia), registros (formal/informal, correo profesional, mensaje a un
cliente), redacción (resumir, reescribir, explicar un concepto técnico a un no técnico),
español técnico (traducir documentación o errores EN→ES con criterio: qué se traduce y qué
no), comprensión (preguntas sobre un texto dado). Incluye textos con trampa (ambigüedad,
ironía) explicando la trampa en la respuesta.

**02_programacion**: por lenguaje, cubre idiomática del lenguaje, estructuras de datos,
manejo de errores, concurrencia/asincronía, tipos, rendimiento, pruebas, herramientas
(gestor de paquetes, build, lint), errores clásicos y cómo leer sus mensajes. Cada archivo
toca al menos 15 temas distintos. `01_fundamentos_algoritmos` es agnóstico del lenguaje
(complejidad, recursión, grafos, DP, invariantes, pruebas por propiedades) con código en
varios lenguajes.

**03_razonamiento**: `01` lógica, matemáticas discretas, probabilidad, planificación,
estimación, acertijos con trampa (explicando la trampa y verificando por un segundo camino). `02` análisis de código:
revisión, invariantes, complejidad real, seguridad (inyección, SSRF, path traversal),
concurrencia, qué puede fallar. `03` debugging: el usuario trae síntoma + traza/log; el
asistente reproduce → hipótesis ordenadas → evidencia → arreglo mínimo → test de regresión.
Cubre crashes, fugas de memoria, race conditions, tests intermitentes, rendimiento, bugs de
zona horaria/encoding/float, errores de despliegue. `04` diseño: trade-offs, SOLID y
arquitectura limpia aplicadas (no de catecismo), diseño de APIs, esquemas de datos,
escalado, migraciones. `05` GRPO: 40 problemas verificables de matemáticas/lógica/
programación (salida numérica o corta) con solución paso a paso y línea final
`#### <respuesta>`; respuestas no ambiguas (un número, una palabra, una expresión). `06` GRPO
generado por código (`_generador_ingenieria.py`, 6000 filas): problemas de ingeniería con
respuesta comprobable, repartidos entre 89 familias (bases, bits, desbordamientos, endianness,
registros, punto fijo, IEEE 754, trazas, bucles, recursión, ordenación, montículos, RPN,
programación dinámica, cadenas, conjuntos, JSON, precedencia en C, ensamblador didáctico,
autómatas, cobertura de ramas, vectores dinámicos, structs, paginación, mapas de memoria, cachés,
planificación de CPU y de tiempo real, índices B+, fechas, calendario, zonas horarias, tiempo Unix,
cron, permisos, shell, git, Makefiles/Docker/CI, CIDR, IPv6, red, cachés HTTP, TCP/HTTP/DNS, SQL en
SQLite, regex, semver, capacidad, Little/Amdahl, teoría de colas, tiempo de CPU, E/S y RAID,
limitadores de tasa, backoff, quórums, hashing consistente, relojes lógicos, colas de mensajes,
SLO, Kubernetes, filtros de Bloom, disponibilidad, costes de nube, combinatoria, probabilidad,
estadística, modular, matrices, entropía, compresión, códigos de error, electrónica, baterías,
microcontroladores, lógica digital, multimedia, métricas de ML, redes neuronales, memoria de LLM y
la metafamilia `detectar_error`, que pide el primer paso incorrecto de una solución alterada); la
solución la calcula el código y la verifica por un segundo camino, con un 11 % de filas en inglés.
Se amplía con familias nuevas, no con filas.

**04_frameworks**: por archivo, los frameworks que nombra el archivo. Cubre: estructura de
proyecto, estado/datos, enrutado, formularios y validación, acceso a datos, autenticación,
rendimiento (caché, lazy loading, streaming), pruebas, despliegue, errores típicos y
migraciones de versión. Siempre versiones actuales y código idiomático de esa versión.
`17_http_axios_fetch_trpc_graphql` incluye Axios en profundidad (interceptores, cancelación,
reintentos, tipado) y su comparación con `fetch`. `18_potentes_menos_conocidos`: Astro, Qwik,
HTMX, Phoenix LiveView, Bun + Elysia, Hono, Leptos, Dioxus, Tauri, Remix / React Router v7,
Effect-TS, Zustand/Jotai, Deno Fresh, SvelteKit avanzado, Nuxt 3 server routes.

**05_sistemas**: administración y operación de sistemas, hardware y electrónica; el
criterio de quien mantiene máquinas reales. Comandos, rutas, unidades y referencias de
componentes **reales** (nada de flags inventados); cada diagnóstico sigue
síntoma → hipótesis → comando o medida que la confirma → arreglo → comprobación, y cada
cálculo lleva unidades y una verificación por un segundo camino. `01` Linux (systemd,
permisos, almacenamiento, rendimiento, redes del host, automatización). `02` Windows Server
y Directorio Activo. `03` redes y protocolos. `04` internos de sistemas operativos. `05`
arquitectura de computadores y ensamblador. `06` microinformática: hardware de PC, montaje
y diagnóstico. `07` electrónica digital, FPGA y HDL. `08` electrónica analógica y de
potencia. `09` microcontroladores, embebidos y RTOS. `10` seguridad defensiva: hardening,
criptografía aplicada y respuesta a incidentes (nunca instrucciones de ataque). `11`
almacenamiento, bases de datos en operación y copias de seguridad. `12` macroinformática:
centro de datos, virtualización, nube, sistemas distribuidos, mainframe y HPC. No repite lo
que ya cubren `02_programacion/11` (sintaxis de shell) ni `04_frameworks/13` (Docker,
Kubernetes, Terraform, CI): aquí el foco es operar y diagnosticar, no el lenguaje.

**06_razonamiento_aplicado**: razonamiento y comprensión aplicados al trabajo diario de
ingeniería. No enseña APIs nuevas: enseña a **entender antes de actuar** y a **razonar con
números y con casos concretos**. Cada respuesta muestra el método (qué se pide de verdad →
qué sé y qué asumo → hipótesis o pasos → decisión → comprobación por un segundo camino) y
termina con una verificación explícita. `01` comprensión de código: qué hace un fragmento,
predecir su salida con una traza mental, explicar regex, consultas SQL y pipelines de shell,
leer código ajeno o legado antes de tocarlo. `02` lectura de errores y trazas: qué dice cada
línea de un error de compilador, de un stack trace, de un log o de la salida de una
herramienta de diagnóstico, y qué pista da. `03` requisitos y especificación: convertir una
petición vaga en una especificación con supuestos explícitos, casos borde enumerados y
criterios de aceptación. `04` descomposición y planificación: partir una tarea grande en
pasos ordenados con dependencias, riesgos y verificación. `05` matemáticas aplicadas al
software: probabilidad, estadística, aritmética modular, coma flotante y álgebra que un
ingeniero usa de verdad, siempre con números. `06` invariantes y corrección: precondiciones,
invariantes, terminación, máquinas de estados, tipos que hacen imposibles los estados
inválidos, equivalencia de refactors. `07` rendimiento razonado: estimar y explicar el coste
con números (latencias típicas, caché, asignaciones, Amdahl, lectura de perfiles). `08`
decisiones técnicas y criterio: evaluar afirmaciones y benchmarks, elegir con criterios
explícitos, deuda técnica, reversibilidad, ADR. `09` algoritmos paso a paso: ejecutar a mano
tablas de DP, trazas de grafos, estructuras de datos y protocolos, mostrando cada estado.
`10` GRPO verificable de ingeniería: 40 problemas con respuesta única (salida de un
fragmento, conteos, bits, redes, unidades, consultas) en formato alpaca con línea final
`#### <respuesta>`; las 10 últimas filas se reservan para la evaluación. `11` semántica de
lenguajes: orden de evaluación, ámbitos y cierres, igualdad, mutabilidad y alias, propiedad
y préstamo, varianza, inferencia, modelos de memoria, explicados por casos. `12`
concurrencia y sistemas distribuidos razonados: intercalados concretos paso a paso,
carreras y bloqueos demostrados, orden causal, idempotencia, fallos parciales. No repite los
temas de `03_razonamiento` ni de `05_sistemas/12`; no incluye temas de seguridad (están en
`05_sistemas/10`).

**07_datos_abiertos**: no se escribe a mano. `_fuentes/07_datos_abiertos/_preparar.py` filtra
fragmentos de dos datasets CC-BY-4.0 de NVIDIA y aplica el mismo validador que el resto. `01`
GRPO de matemáticas (`nvidia/OpenMathReasoning`, 4500 filas): problemas de olimpiada y universidad
con respuesta numérica o fraccionaria; se conserva solo la solución final visible, cuyo `\boxed{}`
debe coincidir con la respuesta esperada, más la línea `#### <respuesta>` (las 10 últimas filas tienen
respuesta entera y se evalúan). `02` programación (`nvidia/OpenCodeInstruct`, 7000 filas):
problemas en Python cuya solución superó el 100 % de sus tests unitarios (al menos 3) con la nota
máxima de corrección lógica del juez, como conversaciones de dos turnos. `03` reparación
(`_reparaciones.py` sobre `nvidia/OpenCodeInstruct`, 1500 filas): el usuario trae una solución con una
mutación mecánica de un token, sus tests y el fallo real al ejecutarlos; el asistente señala la línea
y el cambio exacto y devuelve el código original, que pasa los tests (verificado ejecutándolos; 15 %
en inglés). `04` GRPO de matemáticas razonadas (`nvidia/OpenMathReasoning`, 500 filas, hasta 2000
tokens): problemas distintos de los del `01` que conservan el bloque de pensamiento de la solución en
el campo `reasoning` (§5). Sin bloques `<think>` inline ni tokens de control en ningún archivo. Se
amplía subiendo los objetivos de los scripts o añadiendo fragmentos; las fuentes, revisiones, filtros
y descartes quedan en `manifiesto.json` y la atribución en `ATRIBUCION.md`.

**08_autogenerado**: tampoco se escribe a mano. Lo llena `python -m motor rechazo --ronda N`: el
modelo que se está entrenando genera varias soluciones por problema de
`_fuentes/08_autogenerado/problemas/` (bancos preparados por `_preparar_problemas.py` a partir de
OpenMathReasoning, AceReason-Math, OpenCodeInstruct y los GRPO propios, sin las filas de evaluación),
se verifica cada una ejecutando sus tests o comparando la respuesta final, y se conservan hasta dos
soluciones correctas y distintas por problema «aprendible» (acertado a veces, no siempre ni nunca).
Las filas salen en el formato de su tipo (alpaca con `####` para matemáticas, conversación para
código) y pasan el mismo validador; con `--pensar` llevan `reasoning`. Los bancos externos de
evaluación (HumanEval, MBPP, GSM8K, MATH-500) nunca entran aquí ni en ningún otro bloque:
`descontaminar` excluye del entrenamiento cualquier fila que comparta 8-gramas con ellos.

## 8. Lista de comprobación antes de dar un archivo por terminado

1. `python3 -I entrenamiento/_fuentes/generar.py <fuente.py>` imprime `[OK]`.
2. Leíste tres filas al azar en voz alta: suenan a un ingeniero senior hispanohablante,
   no a un chatbot ni a una traducción.
3. Todo el código compila mentalmente: imports presentes, nombres consistentes, sin APIs
   inventadas.
4. Ninguna respuesta deja trabajo pendiente ni termina en oferta de ayuda.
5. Las respuestas de diagnóstico muestran el método (hipótesis → evidencia → arreglo → verificación), no solo la solución.
