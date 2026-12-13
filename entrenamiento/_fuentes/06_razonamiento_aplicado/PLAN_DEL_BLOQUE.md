# Bloque `06_razonamiento_aplicado`: plan de los 12 archivos

Estado: planificado, sin fuentes todavía. Las reglas de formato, mezcla y voz son las de
`GUIA_DE_ESTILO.md` (su §7 describe este bloque). Cada archivo lleva 30 filas (el GRPO, 40),
se escribe como `ROWS = [...]` en esta carpeta y se valida con:

```bash
cd /home/jb/Documentos/Soup && python3 -W error -I entrenamiento/_fuentes/generar.py entrenamiento/_fuentes/06_razonamiento_aplicado/<archivo>.py
```

Cuando exista el primer JSONL, hay que añadir `"06_razonamiento_aplicado"` a `[datos].carpetas`
en `entrenamiento.toml` (y al valor por defecto de `ConfigDatos.carpetas` en
`motor/configuracion.py`). El archivo GRPO reserva automáticamente sus 10 últimas filas para
la evaluación, igual que `03_razonamiento/05_grpo_verificable`.

Nota (2026-12-12): ya existe `03_razonamiento/06_grpo_ingenieria_generado` (6000 filas generadas
por `_generador_ingenieria.py`, 89 familias) con problemas numéricos de bits, structs, CIDR, IPv6,
cachés, planificación, grafos, checksums, SQL, shell, cron, probabilidad, electrónica, git,
Makefiles, autómatas, códigos de error, teoría de colas, relojes lógicos, etc. El
`10_grpo_verificable_ingenieria` de este
bloque debe complementarlo, no repetirlo: problemas con enunciado largo, varios pasos de
modelado y datos del usuario (logs, tablas, código), que un generador de plantillas no produce.

Objetivo del bloque: entender antes de actuar y razonar con números y casos concretos. Cada
respuesta expone el método para el lector (qué se pide de verdad → qué se sabe y qué se asume →
pasos o hipótesis → decisión → comprobación por un segundo camino) y termina con una
verificación explícita. No incluye temas de seguridad (están en `05_sistemas/10`). Vecinos
que no se repiten: `03_razonamiento/*`, `02_programacion/01`, `05_sistemas/11` y `05_sistemas/12`
(listar sus temas con `grep -n "^    # [0-9]" <archivo>`).

Mezcla por archivo: 9 filas con `system` (5 con la exacta de la guía, 4 variantes cortas),
7-8 multiturno, 3-4 en inglés, 4-5 con código, error, log o datos del usuario, 1-2 con «vos»
y 1-2 con léxico de México o Colombia; niveles 6 / 15 / 9 (principiante / intermedio / avanzado).
Toda salida predicha, traza o cifra se comprueba ejecutándola antes de escribirla.

## 01_comprension_de_codigo

Qué hace un fragmento, qué devuelve y por qué; traza con valores concretos; termina con una
variante mínima o un caso límite. Temas: argumento mutable por defecto y alias (traza de tres
llamadas); recursiva críptica (aplanar) explicada y reescrita; regex real pieza a pieza con
cinco cadenas de prueba; SQL JOIN + GROUP BY + HAVING fila a fila; pipeline ps/awk/sort/uniq;
Java herencia y campos ocultos (dispatch); Go goroutines + WaitGroup + canal y orden no
garantizado (multiturno); C aritmética de punteros con una línea de comportamiento indefinido;
Rust cadena de iteradores; trucos de bits (`x & (x - 1)`, `x & -x`); one-liner JS ofuscado
desenredado; Makefile pequeño (orden y qué pasa al tocar un .h); Dockerfile multi-stage (qué
queda en la imagen final); jq/awk sobre datos dados; generadores con `yield from` (orden de
prints); algoritmo sin nombre deducido por casos (Boyer-Moore de mayoría); cierres en bucle en
JS; tipo resultante de un tipo mapeado/condicional en TypeScript; funciones de ventana sobre
6 filas; datetime naive vs aware; expresión cron y próximas tres ejecuciones; ensamblador
x86-64 corto a C; fragmento en Ruby/PHP/Elixir explicado desde Python; descriptores/`@property`/
`__getattr__`; bash con `set -euo pipefail`, trap y subshell; `finally` con `return`; `git log
--graph` reconstruido; especificidad CSS; en inglés: Go con `defer` y closures; en inglés:
comprensión de listas anidada paso a paso.

## 02_lectura_de_errores_y_trazas

Qué dice cada línea de un error, traza, log o salida de herramienta y qué pista da; termina
con el siguiente paso de comprobación. Mensajes reales citados tal cual. Temas: traceback
encadenado de Python; rustc E0502 con spans; tsc TS2322 anidado; gcc «undefined reference» vs
«implicit declaration»; stack trace Java con tres «Caused by» y proxies; promesa rechazada sin
frames útiles en Node; NullReferenceException sin números de línea; panic de Go con goroutine
trace; dmesg del OOM killer; códigos de systemd (203/EXEC, 217/USER, 226/NAMESPACE);
`strace -f` con ENOENT/EACCES; EXPLAIN ANALYZE con estimación vs realidad; nginx «upstream
timed out»; pip ResolutionImpossible; cargo feature unification; `gdb bt` con frames `??`;
errores x509 de certificado (comprensión de TLS); eventos de `kubectl describe pod`
(ImagePullBackOff vs ErrImagePull, multiturno); OutOfMemoryError (heap vs GC overhead vs
Metaspace); RecursionError y el ciclo; mensajes de git (unrelated histories, fast-forward,
detached HEAD); Docker «COPY failed» y contexto; «could not serialize access»; logs de tres
servicios con un trace id; perf report (children vs self); invarianza en mypy/pyright;
terraform «Cycle» e «inconsistent final plan»; TypeError con stack minificado y source maps;
en inglés: backtrace de Rust; en inglés: bash con CRLF (`$'\r'`).

## 03_requisitos_y_especificacion

De una petición vaga a una especificación construible: qué se pide de verdad, supuestos,
preguntas con respuesta provisional, casos borde sistemáticos, criterios de aceptación, fuera
de alcance, verificación. Temas: exportador a CSV; reservas de salas (solapes, zonas,
cancelaciones); historia de usuario a Given/When/Then; dos requisitos contradictorios; casos
borde de subir foto de perfil; campo «nombre completo»; «buscar por nombre»; «100 peticiones
por minuto» (ventana, por quién, respuesta); borrar cuenta (soft vs hard, derivados, plazos);
no funcionales implícitos de un panel (multiturno); informe mensual (zona, retrasos,
reejecución); definir «usuario activo»; «API paginada»; eliminar duplicados («iguales»);
«ordenar alfabéticamente» (locale); «tiempo real» medible; importes y moneda con tabla de
casos; «debe ser rápido» en percentiles (rioplatense); integración con documentación
incompleta; de queja de usuario a bug reproducible; en inglés: espec de un comando CLI; webhook
de entrada (reintentos, duplicados, orden); «migrar sin perder nada» medible; «notificar al
usuario»; parser de fechas humanas; definición de hecho; requisitos ocultos de un formulario;
revisión de una espec del usuario (multiturno, revisor estricto); en inglés: «recently viewed
items»; comando interno «resume este hilo» (léxico de México).

## 04_descomposicion_y_planificacion

Plan concreto con pasos verificables, dependencias, camino crítico, riesgos y medida de hecho;
termina con el recorrido mental de un fallo en el paso k o el primer paso ejecutable hoy.
Temas: añadir verificación en dos pasos por correo; extraer el primer servicio (strangler
fig); investigar un bug intermitente en código desconocido (plan de 2 días); dividir una
feature en 6-8 PR con flag; tests primero para cálculo de precios (orden de casos); doble
escritura y backfill (multiturno: el backfill tarda 20 h); React 17 → 19; Spring Boot 2.7 →
3.x; internacionalizar cadenas sueltas; estimación por descomposición con rangos (Colombia);
camino crítico de 10 tareas dadas; deuda técnica priorizada; plan de pruebas de pagos; spike
de 2 días con criterios de salida; 6 semanas de Rust para alguien de Python; reescribir vs
refactorizar con tests de caracterización; checklist de lanzamiento con vuelta atrás;
observabilidad desde cero; dividir o unir repositorios; migración gradual a TypeScript;
azul/verde con cambio de esquema; primeras 4 horas de un incidente P1 (multiturno); ETL con
fuentes inestables; dependencia oculta a mitad del plan (multiturno); incorporación de un
júnior en 30 días; «haz la app más rápida» descompuesto; corte de un legado un fin de semana
(rioplatense); búsqueda de texto completo en PostgreSQL; en inglés: CLI que sincroniza con S3;
en inglés: premortem de una reescritura de pipeline.

## 05_matematicas_aplicadas_a_software

Modelo, cálculo con cifras y unidades, interpretación para la decisión y verificación por un
segundo camino (aproximación, cota o Monte Carlo corto). Temas: bits de un ID corto para 10
millones de objetos; disponibilidad en serie y paralelo; reintentos y probabilidad de éxito;
por qué no se promedian p99; tamaño de muestra de un test A/B; comparar dos benchmarks con
varianza; precisión de una alerta (tasa base); hashing consistente y fracción de claves
movidas; dimensionar un filtro de Bloom; límite de Shannon de un archivo; 0,1 + 0,2 y ulp;
suma de Kahan y `math.fsum` con cifras reales; desbordamiento de int32 (milisegundos, ids,
2038); matrices homogéneas 2D y orden de composición; mínimos cuadrados para predecir el
llenado de disco; altura de un B-tree; backoff con jitter (espera esperada); cadena de Markov
sano/degradado/caído (multiturno); Poisson y picos por segundo; muestreo de trazas al 1 %;
GB vs GiB y tiempo de transferencia (rioplatense); pairwise vs exhaustivo; caminos en un DAG y
detección de ciclo; tamaño de tabla hash y factor de carga; haversine y aproximación plana;
mediana, media y MAD en latencias; crecimiento lineal vs compuesto del disco (México); en
inglés: bits para N valores y bytes de un bitmap; en inglés: duplicados esperados al muestrear
con reemplazo; Monte Carlo como verificación (multiturno).

## 06_invariantes_y_correccion

Por qué un código es correcto: propiedad, demostración o refutación con un caso, cómo hacerla
explícita (assert, tipos, newtypes, ADT, match exhaustivo, propiedades) y el test que fallaría
si se rompiera. Temas: pre/postcondiciones de una transferencia; invariante del merge de dos
listas ordenadas; terminación con variante decreciente; máquina de estados de un pedido con
uniones discriminadas; estados inválidos irrepresentables (Rust enum); invariante de clase y
dónde se rompe; idempotencia demostrada (marcar leído vs incrementar); equivalencia de un
refactor por casos y test diferencial (multiturno); round-trip con fast-check; comprobadores
de invariantes de heap y BST; write skew y nivel de aislamiento; garantías exactas de
RAII/with/defer; inmutabilidad como invariante (México); assert vs newtype; contrato de una
API de paginación; Optional como invariante del tipo; totalidad con Result; exhaustividad con
`never`; cola circular (invariantes head/tail/count con traza); unidades en tipos; «nunca se
sirve un valor caducado» con reloj inyectado; doble partida con CHECK/trigger; merge de
intervalos demostrado; de espec en prosa a invariantes intermedias; invariantes como
propiedades de una normalización de cadenas; qué invariante protege un mutex; migración que
preserva invariantes (consultas de verificación); en inglés: demostrar terminación sobre un
árbol y recursión mutua; en inglés: reforzar un invariante de una caché del usuario; revisión
estricta de un cálculo de descuentos (rioplatense).

## 07_rendimiento_razonado

Modelo de coste con números (latencias típicas, caché, asignaciones, I/O, red, GC), dónde está
el cuello de botella, el cambio más pequeño y la medición que lo confirma; deja claro cuándo no
optimizar. Temas: presupuesto de latencia de 200 ms; lista vs diccionario para n pequeño; AoS
vs SoA (bytes por iteración); predicción de saltos con array ordenado; asignaciones en bucle
caliente y GC; CPU o I/O con números; Amdahl con 8 y 16 núcleos (y Gustafson); leer un perfil
de cProfile del usuario; round trips uno a uno vs lotes; índice vs escaneo por páginas
tocadas; cuándo no optimizar (2 ms diez veces al día); benchmark bien hecho (multiturno con
40 % de varianza); latencia de cola con fan-out de 100; colas ilimitadas y memoria; lecturas
aleatorias vs secuenciales; JSON vs binario (Colombia); compresión en tránsito (CPU vs ancho
de banda); GIL con hilos, procesos y asyncio; memoria de 10 millones de enteros (lista vs
array); concatenación cuadrática; regex con retroceso catastrófico (coste); tasa de aciertos de
caché y p99; pool de conexiones por Little; memoización de trabajo repetido; coste del logging
excesivo (rioplatense); estimar un job batch con hilos; flame graph en texto (multiturno); en
inglés: bucle 100× más lento en Python que en Go; en inglés: escaneo completo vs índice en
2 TB; rendimiento percibido en el navegador (300 kB de JS).

## 08_decisiones_tecnicas_y_criterio

Qué se decide de verdad, hechos vs opiniones, criterios con peso, información que falta y
cómo conseguirla barato, recomendación concreta con condiciones de cambio y señal temprana de
error. Temas: «B es 10 veces más rápida que A» (qué preguntar al benchmark); elegir entre tres
bibliotecas con tabla; hacer o comprar correo transaccional (coste a 3 años); clasificar y
priorizar deuda técnica; reescribir vs refactorizar (multiturno: el usuario insiste); leer
«los microservicios redujeron la latencia un 40 %»; ADR completo para una cola de
notificaciones; decisiones de uno y de dos sentidos (cinco ejemplos); YAGNI vs sistema de
plugins; coste total de una dependencia diminuta; dependencia del proveedor de nube; política
de compatibilidad (N-2); decir no a una feature con alternativa; priorización con
impacto/esfuerzo/confianza; propuesta de GraphQL sobre un REST que funciona; adoptar Deno/Bun
con criterios; matriz ponderada y prueba de sensibilidad; pre-mortem de un ORM nuevo; sesgos
(costo hundido, novedad, autoridad) (rioplatense); validar «exportar a Excel» en una semana;
monorepo vs multirepo para 12 personas; lenguaje de un servicio intensivo en CPU en un equipo
Python; estrellas y descargas como señal; decidir bajo incertidumbre con valor esperado
(multiturno); «depende» convertido en tabla de umbrales (caché en memoria vs Redis); revisar
el plan técnico de otro (revisor estricto, multiturno); discutir con un senior centrado en
evidencia (México); en inglés: Bun en producción; en inglés: riesgo de una actualización
mayor; revisión sin culpas de una decisión que salió mal.

## 09_algoritmos_paso_a_paso

Ejecutar a mano sobre datos pequeños mostrando cada estado (tablas, colas, pilas, punteros),
el paso donde la gente se equivoca, el resultado y la verificación (reconstrucción, recuento o
10 líneas ejecutables). Trazas exactas, comprobadas ejecutando el algoritmo. Temas: Levenshtein
con tabla y reconstrucción; LIS O(n²) con predecesores; mochila 0/1 2D (4 objetos, capacidad 7);
Dijkstra con estado de la cola en cada extracción; BFS y DFS sobre el mismo grafo; Kahn con
grados de entrada; union-find por rango con compresión; hash con sondeo lineal y lápida;
2-3 árbol con divisiones; heap mínimo (sift-up y sift-down); quicksort Lomuto con
intercambios; mergesort con comparaciones; tabla de fallos de KMP y búsqueda; Huffman y
desigualdad de Kraft; LRU de capacidad 3 con 10 accesos; complemento a dos y desbordamiento en
int8; Luhn sobre un número inventado; autómata de números decimales con tabla de transiciones;
NFA/DFA de `(a|b)*abb`; Hanoi con pila explícita; cambio de monedas 1-3-4 para 6 (donde falla
el greedy); permutaciones o sudoku 4×4 con podas; Euclides extendido para 240 y 46; 3^13 mod 7
por exponente binario; búsqueda binaria sobre la respuesta (reparto en 2 días); máximo de
ventana con deque; Bellman-Ford con arista negativa; commit en dos fases con un voto
negativo; en inglés: A* en una cuadrícula 4×4; en inglés: Boyer-Moore de mayoría o
Floyd-Warshall en 4 nodos.

## 10_grpo_verificable_ingenieria (40 filas, formato alpaca)

Problemas de ingeniería con respuesta única comparada automáticamente (número sin unidades ni
separadores de miles, o texto corto en minúsculas). Las filas 31-40 se reservan para la
evaluación: dificultad representativa, temas variados, solución corta. Toda respuesta se
comprueba ejecutando código. Temas: cierres con late binding (suma impresa); slicing con paso
negativo; `//` y `divmod` con negativos; `[1, 2, 3].map(parseInt)` como «1,nan,nan»; cuántos
`typeof` devuelven «object»; GROUP BY + HAVING sobre 6 pedidos (filas devueltas); COUNT(columna)
con LEFT JOIN y NULL; iteraciones de un while que duplica; `(0b1011 ^ 0b0110) | (1 << 3)`;
popcount de 1000; −5 en 8 bits en hexadecimal («fb»); uint8 250 + 10; hosts de una /26;
broadcast de 192.168.10.77/27; misma subred en /22 (sí/no); 3 MiB en bytes; segundos para
1 GB a 100 Mbit/s; p90 con método fijado; hash polinómico mod 101; T(n) = 2T(n/2) + n en 16;
distancia de edición de dos palabras; longitud de la LIS; nodos de un árbol binario completo
de altura 5; aristas de K8; coincidencias de `\d+`; longitud Base64 de 10 bytes; bytes UTF-8 de
«año»; bits para 1000 valores; cumpleaños (23); Amdahl con 4 núcleos y 75 % (2,5);
ejecuciones diarias de `*/15 8-10 * * *`; `len(list(range(10, 0, -3)))`; cima de una pila tras
push/pop; distancia de Dijkstra en un grafo dado; día de la semana del epoch («jueves»); canal
verde de #1E90FF; `0.1 + 0.2 == 0.3` («false»); `-7 % 3` en JavaScript (−1); comparaciones en el
peor caso de búsqueda binaria para 1000; Little con 200 peticiones/s y 50 ms. Entre 4 y 6 en
inglés.

## 11_semantica_de_lenguajes

La regla semántica real con su nombre, el fragmento mínimo con salida exacta, el modelo
mental, la trampa típica y la verificación (variante o herramienta: `dis`, `go vet`,
`cargo check`, `tsc --noEmit`). Temas: late binding en cierres de Python y las tres soluciones;
`var` vs `let` con `setTimeout` (hoisting, TDZ); coerción en `==` y `+` con tabla ejecutada;
`is` vs `==`, caché de enteros e interning; argumento mutable por defecto por la semántica de
evaluación; move vs borrow vs copy en Rust con errores exactos; slices de Go y la regla de
reasignación de `append`; paso por valor de referencias en Java con diagrama; struct vs class
en C#; comportamiento indefinido en C y `-fsanitize`; covarianza de arrays vs listas
(ArrayStoreException); narrowing de TypeScript y pérdida en callbacks; tipos condicionales
distributivos y `[T] extends [U]`; MRO y `super()` cooperativo; resolución de atributos
(descriptores, `__dict__`, `__getattr__`); generadores y agotamiento (Colombia); qué bloquea
el bucle de asyncio; `finally` con `return` y excepciones encadenadas; captura vs constante en
pattern matching; `==`, `equals` y `===` en Kotlin/Java; longitud UTF-16 vs code points vs
grafemas y NFC; 2^63 en Python, Go, Java y Rust; `and`/`or`/`&&`/`||` devuelven operandos;
`while (!flag)` sin `volatile` en Java; null safety, `!!` y platform types en Kotlin;
interfaz nil vs puntero nil en Go; lifetimes y elisión en Rust; resolución de sobrecarga en
Java/C++; en inglés: inmutabilidad de enteros y `x += 1`; en inglés: reglas de `this` en
JavaScript.

## 12_concurrencia_y_distribuidos_razonados

Tabla de intercalado (tiempo / A / B / estado) que demuestra la carrera, el bloqueo o la
anomalía; propiedad violada; arreglo mínimo y por qué elimina el paso malo; verificación con un
test que fuerza el intercalado o un segundo escenario. Temas: actualización perdida en un
contador con tres arreglos; comprobar-y-actuar en nombres de usuario y UNIQUE; interbloqueo con
grafo de espera y orden global; visibilidad sin happens-before (bandera y datos); historial
linealizable o no; exactamente-una-vez no existe (tabla de fallos y clave de idempotencia);
relojes de Lamport sobre un diagrama; relojes vectoriales sobre el mismo; tormenta de
reintentos con números; fencing tokens con pausa de GC; leases con relojes desincronizados;
partición con dos réplicas bajo CP y AP; quórums W + R > N con contraejemplo; doble escritura
sin outbox (cuatro puntos de fallo); saga de viaje que falla en el paso 3; orden en un tópico
con 3 particiones; TOCTOU en el sistema de archivos con `O_EXCL`; productor/consumidor con
`if` en vez de `while`; inanición de escritores en un RWLock; carreras lógicas con
async/await; tests concurrentes que comparten un puerto; replicación asíncrona y «no veo mi
escritura» (rioplatense); claves calientes en particionado; cerebro dividido con 2 nodos y
por qué 3; claves de idempotencia con TTL y dos peticiones simultáneas; reintento de pago con
at-least-once (tabla de casos); ¿lento o muerto? con heartbeat; saldo no negativo con `FOR
UPDATE` o CHECK; en inglés: carrera entre dos peticiones que crean el mismo recurso; en inglés:
interbloqueo en Go con dos mutex en orden opuesto (México en alguna fila).
