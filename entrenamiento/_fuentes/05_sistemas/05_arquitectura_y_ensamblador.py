"""05_sistemas/05: arquitectura de computadores y ensamblador (x86-64, ARM, RISC-V, cachés, pipeline, ABI, enlazado)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Este bucle en C recorre una matriz de 4096x4096 de floats y tarda 10 veces más si cambio el orden de los dos for. ¿Por qué tanto? Son las mismas 16 millones de sumas."},
            {
                "role": "assistant",
                "content": """Porque el procesador no lee floats, lee **líneas de caché de 64 bytes**, y la diferencia entre los dos órdenes es cuántos de esos 64 bytes aprovechas antes de que la línea se expulse.

En C una matriz `float m[4096][4096]` está guardada **por filas**: `m[i][j]` y `m[i][j+1]` son vecinos (4 bytes de distancia); `m[i][j]` y `m[i+1][j]` están a 16 KB.

```c
/* Orden bueno: el índice interno recorre la fila */
for (int i = 0; i < N; i++)
    for (int j = 0; j < N; j++)
        suma += m[i][j];
```

Cada línea de 64 bytes trae 16 floats consecutivos; los usas todos y pasas a la siguiente. Además el *prefetcher* detecta el patrón secuencial y trae las líneas antes de que las pidas. Un fallo de caché cada 16 accesos, y en la práctica casi ninguno porque el prefetch va por delante.

```c
/* Orden malo: el índice interno salta de fila en fila */
for (int j = 0; j < N; j++)
    for (int i = 0; i < N; i++)
        suma += m[i][j];
```

Cada acceso trae una línea de 64 bytes, usa **4 bytes** y salta 16 KB. La siguiente línea que te interesaría (la de `m[i][j+1]`) la expulsaron hace mucho: la columna entera son 4096 líneas = 256 KB solo de las líneas tocadas, y el bucle interior recorre 4096 filas antes de volver a la misma línea. Un fallo de caché **por acceso**. Y peor: con saltos de 16 KB cada acceso cae en una **página distinta**, así que también fallas en la TLB (unas 1500-2000 entradas; 4096 páginas no caben).

Lo que cuesta cada cosa, en órdenes de magnitud: L1 ~1 ns, L2 ~4 ns, L3 ~12 ns, RAM ~80 ns. Pasar de «casi todo L1» a «casi todo RAM» es el factor 10-50 que ves.

**Compruébalo en vez de creerme:**

```bash
gcc -O2 -o filas filas.c && gcc -O2 -o columnas columnas.c
perf stat -e cycles,instructions,cache-misses,L1-dcache-load-misses,dTLB-load-misses ./filas
perf stat -e cycles,instructions,cache-misses,L1-dcache-load-misses,dTLB-load-misses ./columnas
```

Las **instrucciones** serán casi iguales (es tu intuición: mismas sumas); los **ciclos** y los `cache-misses` no. El cociente instrucciones/ciclos (IPC) del bucle malo estará por debajo de 0,5: el procesador pasa la mayor parte del tiempo parado esperando memoria.

**Cuándo no puedes elegir el orden** (por ejemplo multiplicación de matrices, donde una se recorre por filas y otra por columnas, o una transposición): se usa **bloqueo** (*tiling*): procesas submatrices de, digamos, 64×64 que caben en L1/L2, y así cada línea traída se reutiliza muchas veces antes de salir.

```c
for (int ii = 0; ii < N; ii += B)
    for (int jj = 0; jj < N; jj += B)
        for (int i = ii; i < ii + B; i++)
            for (int j = jj; j < jj + B; j++)
                t[j][i] = m[i][j];          /* transposición por bloques de B×B */
```

Con `B` tal que `B*B*4*2` bytes quepan en L1 (32-48 KB → B = 32 o 64), la transposición pasa de «un fallo por elemento» a «un fallo por línea».

La regla general que resume todo esto: **el rendimiento lo marca el patrón de acceso a memoria, no el número de operaciones**. Mide con `perf stat` antes de optimizar aritmética; la mayoría de las veces el cuello es la caché.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo leo la salida de gcc -S? Compilé esta función y no entiendo qué hace el ensamblador que genera:\n\n```c\nlong suma(const long *v, long n) {\n    long s = 0;\n    for (long i = 0; i < n; i++) s += v[i];\n    return s;\n}\n```"},
                {
                "role": "assistant",
                "content": """Con `gcc -O2 -S -masm=intel suma.c` (sintaxis Intel, más legible que la AT&T por defecto) obtienes algo muy parecido a esto en x86-64:

```asm
suma:
        test    rsi, rsi            ; ¿n == 0?  (rsi = n, segundo argumento)
        jle     .L4                 ; si n <= 0, saltar a devolver 0
        lea     rdx, [rdi+rsi*8]    ; rdx = v + n*8 : puntero al final (un elemento más allá)
        xor     eax, eax            ; s = 0  (eax = rax; escribir eax pone a cero los 64 bits)
.L3:
        add     rax, QWORD PTR [rdi]; s += *v
        add     rdi, 8              ; v++
        cmp     rdi, rdx            ; ¿hemos llegado al final?
        jne     .L3                 ; si no, otra vuelta
        ret                         ; valor de retorno en rax
.L4:
        xor     eax, eax            ; s = 0
        ret
```

Las claves para leerlo:

**1. La convención de llamada (ABI de System V, Linux/macOS).** Los primeros seis argumentos enteros o punteros van en `rdi, rsi, rdx, rcx, r8, r9`; el retorno en `rax`. Así que `rdi = v`, `rsi = n`, y la función acaba con la suma en `rax`. En Windows x64 serían `rcx, rdx, r8, r9`. Lo que no está en el código fuente son registros que el compilador puede destrozar sin guardar (`rax, rcx, rdx, rsi, rdi, r8-r11`, *caller-saved*); si hubiera necesitado `rbx` o `r12-r15` los vería hacer `push` al entrar y `pop` al salir.

**2. El compilador reescribió tu bucle.** Tú escribiste «contador `i` de 0 a n, acceso `v[i]`»; él generó «puntero de `v` a `v+n`, incremento de 8». Es *strength reduction* más eliminación de la variable de inducción: ahorra una multiplicación por 8 y un registro. La condición `i < n` se convirtió en `v != fin`.

**3. Idiomas que conviene reconocer:**

- `xor eax, eax` es «poner a cero»; es más corto que `mov eax, 0` y rompe dependencias en el pipeline. Escribir un registro de 32 bits limpia la mitad alta.
- `lea rdx, [rdi+rsi*8]` no accede a memoria: `lea` es «calcula la dirección» y se usa como multiplicación-suma barata (`base + índice*escala + desplazamiento`).
- `test rsi, rsi` es `and` sin guardar resultado, solo para fijar banderas; seguido de `jle`, comprueba «≤ 0».
- `QWORD PTR [rdi]` es una lectura de 8 bytes desde la dirección en `rdi`.

**4. Lo que no ves con `-O2` y sí con `-O3`**: vectorización. Con `-O3` (o `-O2 -ftree-vectorize` en gcc antiguos) el bucle principal usará registros `xmm`/`ymm` y `vpaddq` para sumar 2 o 4 enteros por instrucción, con un prólogo para alinear y un epílogo escalar para los restos. Si lo pruebas con `-O3 -march=native` verás unas 40 líneas en lugar de 12; es el mismo bucle, desenrollado y en paralelo.

**Herramientas que hacen esto más cómodo que leer el `.s`:**

```bash
gcc -O2 -g -c suma.c && objdump -d -M intel -S suma.o    # ensamblador intercalado con las líneas de C
```

Y Compiler Explorer (godbolt.org) para ver en vivo cómo cambia la salida al tocar el código o las banderas, con los colores emparejando línea de C y bloque de ensamblador; es la forma habitual de aprender a leer esto. Si quieres saber **cuánto** cuesta cada instrucción y dónde se atasca el bucle, `llvm-mca` sobre ese fragmento te da el análisis de puertos y la latencia del ciclo del bucle.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es exactamente una predicción de salto fallida y por qué ordenar un array antes de un bucle con un if lo acelera 5x?"},
            {
                "role": "assistant",
                "content": """Porque un procesador moderno no espera a saber el resultado de un `if` para seguir: **adivina** qué rama tomará, sigue ejecutando instrucciones por ese camino (10-20 instrucciones por delante, a veces más de 100 en vuelo) y, si adivinó bien, no ha perdido nada. Si adivinó mal, tiene que **descartar todo lo que hizo por el camino equivocado** y empezar por el bueno: eso son 15-20 ciclos tirados en una CPU actual.

El predictor acierta cuando el salto tiene **patrón**: siempre tomado, nunca tomado, alternando, o correlacionado con los saltos anteriores. Con los datos ordenados, tu `if (v[i] > umbral)` es «falso, falso, falso, ..., verdadero, verdadero, verdadero»: falla **una vez**, en la frontera. Con los datos aleatorios, el resultado es una moneda al aire y falla el 50 % de las veces: medio fallo por elemento × 15 ciclos = unos 7-8 ciclos extra por elemento, cuando el trabajo útil era 1-2. Ahí está tu factor 5.

**Verlo con contadores:**

```bash
perf stat -e branches,branch-misses,cycles,instructions ./programa_ordenado
perf stat -e branches,branch-misses,cycles,instructions ./programa_aleatorio
```

Misma cuenta de `instructions`; `branch-misses` pasa de ~0 % a ~25-50 % de `branches`, y `cycles` se multiplica.

**Cómo quitar el salto sin ordenar** (ordenar cuesta n log n, no siempre compensa):

1. **Aritmética sin ramas.** Convierte la condición en un valor 0/1 y multiplícalo o enmascara:

```c
/* con salto */
if (v[i] >= 128) suma += v[i];

/* sin salto: el compilador genera cmov o una máscara */
suma += (v[i] >= 128) ? v[i] : 0;
/* o explícito: */
long mascara = -(long)(v[i] >= 128);    /* 0 o 0xFFFF...FF */
suma += v[i] & mascara;
```

El compilador suele hacerlo solo con `-O2` para expresiones sencillas (`cmov`, *conditional move*), pero no cuando hay efectos secundarios en la rama o la rama es grande. Un `cmov` cuesta 1-2 ciclos siempre, acierte o no la «predicción» que ya no existe.

2. **Vectorizar**: con SIMD la condición se evalúa en paralelo sobre 4-8 elementos y se aplica una máscara; no hay saltos por elemento. `-O3 -march=native` lo hace si el bucle es lo bastante simple; si no, intrínsecos o una biblioteca.

3. **Separar los datos antes** (particionar en dos arrays por la condición) cuando el bucle se va a ejecutar muchas veces sobre los mismos datos: amortiza la clasificación.

**Cuándo NO hace falta preocuparse**: si la condición es predecible (casi siempre verdadera, o sigue un patrón), el predictor acierta y el salto es gratis. La mayoría de los `if` de un programa son así. Solo merece la pena cuando `perf stat` enseña un `branch-misses` alto **en un bucle caliente**, que son los dos requisitos: muchos fallos y mucho tiempo ahí. Si la rama se ejecuta mil veces en todo el programa, no importa cuántas falle.

Un detalle que explica cosas raras: el predictor tiene memoria **limitada y compartida** por todo el proceso; un bucle con muchos saltos distintos o una tabla de saltos (`switch` grande, funciones virtuales llamadas sobre objetos de tipos mezclados) sufre lo mismo. Ordenar un vector de objetos por tipo antes de llamar a sus métodos virtuales acelera por la misma razón que tu `if`: el salto indirecto se vuelve predecible.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre x86 y ARM a nivel práctico? Mi servidor nuevo es ARM (Graviton) y mi código en C va distinto, no sé si es normal."},
            {
                "role": "assistant",
                "content": """Es normal que vaya **distinto**; que vaya **peor** depende de qué hacía tu código. Las diferencias que de verdad se notan en C:

**1. Modelo de memoria más débil.** x86 garantiza que las escrituras de un hilo se ven en orden por los demás (TSO: solo reordena lecturas antes de escrituras anteriores). ARM reordena casi todo salvo que se lo prohíbas. Código con hilos que «funcionaba» en x86 sin usar atómicos ni barreras, porque confiaba en el orden de las escrituras, en ARM se rompe de forma intermitente. Si ves corrupciones o lecturas de valores a medias que en x86 no pasaban, es esto: usa `<stdatomic.h>` con el orden que necesites (`memory_order_acquire`/`release`) o mutex. Lo que estaba bien escrito con atómicos funciona igual en ambos.

**2. Lo que es atómico sin pedirlo.** En x86, un `mov` alineado de 8 bytes es atómico y el compilador genera accesos simples; en ARM también para accesos alineados, pero los accesos **no alineados** que x86 tolera (con penalización) en ARM pueden no ser atómicos y, en `structs` empaquetados con `#pragma pack`, generar varios accesos. Revisa `__attribute__((packed))` y casts de `char*` a `int*`.

**3. `char` tiene signo distinto.** En x86 `char` es `signed`; en ARM (Linux, ABI AAPCS64) es **`unsigned`**. Un `char c = getchar(); if (c == EOF)` o una tabla indexada con un `char` negativo cambian de comportamiento. Compila con `-Wall -Wextra` y, si quieres el mismo comportamiento, `-fsigned-char` o, mejor, `int8_t`/`uint8_t` explícitos.

**4. Intrínsecos SIMD.** `<immintrin.h>` (SSE/AVX) no existe en ARM; el equivalente es NEON (`<arm_neon.h>`) y, en Graviton3+, SVE. Si tu código tiene `#ifdef __SSE2__` y un camino escalar de respaldo, en ARM va por el escalar: ahí está la diferencia de velocidad que notas. Opciones: `sse2neon.h` (cabecera que traduce intrínsecos SSE a NEON, buena para portar rápido), Highway o `std::simd`/`xsimd` para código portable, o dejar que el compilador vectorice con `-O3 -mcpu=native`.

**5. Página de 4 KB en x86; 4 KB o 64 KB en ARM según el kernel.** RHEL/CentOS para ARM usan 64 KB; Ubuntu y Amazon Linux, 4 KB. Código que supone `PAGE_SIZE == 4096` (alineaciones de `mmap`, búferes de E/S directa) falla con 64 KB. Usa `sysconf(_SC_PAGESIZE)`.

**6. Rendimiento por núcleo y conteo.** Graviton tiene núcleos sin *hyperthreading*: cada vCPU es un núcleo físico. Un código que escala bien por hilos suele rendir **mejor** por dólar; uno que depende de un solo hilo muy rápido con reloj alto puede ir algo más lento que en un x86 de 3,5-4 GHz. Mide ambos con tu carga, no con un *benchmark* genérico.

**7. Punto flotante.** Resultados pueden diferir en el último bit: ARM fusiona multiplicación-suma (`fmadd`) por defecto con `-O2` y x86 solo si compilas con `-mfma`. Si tus tests comparan flotantes con igualdad exacta, fallarán. Es un bug del test; compara con tolerancia. Para forzar el mismo comportamiento, `-ffp-contract=off` en ambos.

**Checklist para la migración:**

```bash
gcc -O2 -Wall -Wextra -Wconversion -fsanitize=undefined,address ...   # UBSan caza accesos no alineados y signos de char
gcc -O2 -mcpu=native ...                                              # en ARM, -mcpu en vez de -march
perf stat -e cycles,instructions,branch-misses ./programa             # perf funciona igual en ARM
```

Y TSan (`-fsanitize=thread`) para lo del modelo de memoria: en ARM la carrera que en x86 era inofensiva ahora produce fallos reales, y TSan la señala con la pila de ambos hilos.

Lo que **no** cambia: el kernel, las bibliotecas, los sistemas de archivos, Python/Java/Go/Node (que ya están portados y optimizados), Docker (con imágenes `arm64`; las `amd64` corren bajo emulación y van 5-10 veces más lentas, revisa `docker image inspect --format '{{.Architecture}}'`). Si todo tu código es Python o Java, lo más probable es que la diferencia que notas sea una imagen de contenedor emulada o una dependencia nativa sin rueda para `aarch64` que `pip` compiló sin optimizar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de sistemas de bajo nivel. Explicas la máquina real con ejemplos comprobables."},
            {"role": "user", "content": "¿Qué pasa en la pila cuando llamo a una función en x86-64? Quiero entender un stack overflow que me da gdb y qué significa rbp y rsp."},
            {
                "role": "assistant",
                "content": """La pila es una región de memoria que **crece hacia direcciones bajas**, y dos registros la gobiernan: `rsp` (*stack pointer*) apunta siempre al último valor apilado, es decir, al límite actual; `rbp` (*base pointer*) es, por convención, un ancla fija dentro del marco de la función actual para referirse a locales y argumentos con desplazamientos constantes. Con optimización muchos compiladores prescinden de `rbp` como ancla (`-fomit-frame-pointer`) y lo usan como registro normal; sin optimización (`-O0`) lo verás siempre.

**Una llamada, paso a paso** (ABI System V):

```asm
; en el llamador
mov  edi, 5          ; primer argumento en rdi (los seis primeros van en registros)
call f               ; 1) apila la dirección de retorno (rsp -= 8)  2) salta a f

; en f, prólogo típico sin optimizar
f:
push rbp             ; 3) guarda el rbp del llamador (rsp -= 8)
mov  rbp, rsp        ; 4) nuevo ancla: rbp = rsp
sub  rsp, 32         ; 5) reserva 32 bytes para locales (rsp -= 32)
mov  DWORD PTR [rbp-4], edi   ; guarda el argumento en una local
...
; epílogo
leave                ; mov rsp, rbp ; pop rbp   → deshace 5), 4), 3)
ret                  ; 6) saca la dirección de retorno y salta (rsp += 8)
```

Así queda la memoria justo después del prólogo, de direcciones altas a bajas:

```
[rbp+16]  argumentos 7.º en adelante (si los hay; los seis primeros van en registros)
[rbp+8]   dirección de retorno   ← lo que `call` apiló
[rbp+0]   rbp guardado del llamador
[rbp-4]   primera local (int)
...
[rsp]     tope actual del marco; por debajo de aquí, libre (zona roja de 128 bytes aparte)
```

Cada marco guarda el `rbp` anterior en `[rbp]`: es una **lista enlazada de marcos** y gdb la sigue para construir la traza (`bt`). Con `-fomit-frame-pointer` gdb usa en su lugar la información de desenrollado de `.eh_frame`; por eso a veces `bt` funciona aunque no haya `rbp`.

**Qué es un desbordamiento de pila y por qué gdb dice `SIGSEGV`.** La pila del hilo principal tiene un tamaño máximo (`ulimit -s`, 8 MB por defecto; hilos de pthreads, 8 MB o lo que pida `pthread_attr_setstacksize`). Debajo del límite hay una **página de guarda** sin permisos. Cuando `rsp` baja hasta ella (por recursión sin fin o por una local enorme, `char buf[10*1024*1024]`), la primera escritura allí lanza `SIGSEGV`. Reconocerlo en gdb:

```
(gdb) bt                       # cientos o miles de marcos de la misma función: recursión
(gdb) bt -5                    # los últimos cinco (gdb 10+); o "bt 5" para los primeros
(gdb) p $rsp                   # una dirección justo por debajo del final de la pila
(gdb) info proc mappings       # busca la línea [stack]: su inicio es el límite
(gdb) p/x $rsp - 0x7ffd1234000 # distancia al límite; negativa o casi cero = desbordamiento
```

Si la causa es una local gigante, `bt` mostrará un solo marco de tu función y el `SIGSEGV` en el prólogo (el `sub rsp, N` seguido de la primera escritura, o en el *probe* de pila si compilas con `-fstack-clash-protection`).

**Lo otro que puede ser** si `bt` está roto (`?? ()` en todos los marcos) o la traza no tiene sentido: un **desbordamiento de búfer** en la pila que sobreescribió el `rbp` guardado o la dirección de retorno. No es «stack overflow» en el sentido de agotarla; es corrupción. Con `-fstack-protector-strong` (activo por defecto en la mayoría de distribuciones) abortaría con «stack smashing detected» en lugar de dar una traza basura; `-fsanitize=address` te señala la línea exacta que escribió fuera de sitio.

**Arreglos según la causa**: recursión → convertirla en iteración o acotar la profundidad (y para recursión legítima profunda, `ulimit -s unlimited` en la sesión o una pila mayor para el hilo: `pthread_attr_setstacksize` con 64-256 MB); local grande → `malloc`/`static`/`std::vector`; corrupción → ASan y arreglar el índice.

Y para ver todo esto sin un fallo: `gdb ./programa`, `break f`, `run`, y `info frame` te imprime dónde están la dirección de retorno, el `rbp` guardado y los locales de ese marco, con sus direcciones reales.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es el 'false sharing' y cómo lo detecto? Tengo dos hilos que escriben cada uno en su propio contador y van más lentos que un solo hilo."},
            {
                "role": "assistant",
                "content": """*False sharing* es cuando dos hilos escriben en variables **distintas** que caen en la **misma línea de caché** (64 bytes). Para el protocolo de coherencia (MESI) la unidad es la línea, no la variable: cada vez que el hilo A escribe su contador, invalida la línea en la caché del núcleo de B; cuando B escribe el suyo, la roba de vuelta. La línea rebota entre núcleos a 40-100 ns por viaje, y dos hilos que deberían ser independientes acaban serializados por el hardware y más lentos que uno solo. Tu síntoma es el de libro.

Casi seguro que tus contadores son algo así:

```c
long contador[2];                 /* 16 bytes consecutivos: misma línea */
/* hilo 0: contador[0]++ en bucle; hilo 1: contador[1]++ en bucle */
```

o campos adyacentes de un `struct`.

**Detectarlo**: el contador de hardware que lo delata son los accesos que fallan en la caché local y se sirven desde la caché de otro núcleo («HITM», *hit modified*):

```bash
perf stat -e cycles,instructions,cache-misses ./programa
# IPC bajo (< 1) en un bucle que debería ir a 3-4 es la primera pista
perf c2c record ./programa
perf c2c report --stdio | head -60
```

`perf c2c` (cache-to-cache) existe para esto: lista las líneas de caché con más tráfico HITM, los desplazamientos dentro de la línea que toca cada hilo y desde qué función. Si ves una línea con dos desplazamientos (por ejemplo 0x0 y 0x8) escritos por hilos distintos, es *false sharing*.

Si no tienes `perf c2c` (algunas máquinas virtuales no exponen los contadores), la prueba de mesa es más simple: separa las variables y mide. Si el tiempo se divide por 5-10, era eso.

**Arreglo: cada variable en su propia línea.**

```c
#include <stdalign.h>

struct contador_aislado {
    alignas(64) long valor;        /* el struct ocupa 64 bytes y empieza alineado a 64 */
};
struct contador_aislado contadores[2];
```

En C++17, `std::hardware_destructive_interference_size` da el tamaño en lugar de escribir 64; en Rust, `#[repr(align(64))]`; en Java, campos de relleno o `@Contended` (JDK interno) y en Go, un `_ [64]byte` entre campos. Alternativa sin cambiar la estructura: que cada hilo acumule en una **variable local** (registro) y solo escriba en la compartida al final o cada N iteraciones. Esta suele ser la mejor: elimina también el tráfico cuando sí es compartida de verdad.

**Dónde aparece sin que lo busques:**

- Arrays de contadores o de estados «por hilo» indexados por el id del hilo (`stats[tid]`): el caso de arriba, disfrazado.
- Un `struct` con un campo de solo lectura muy consultado (una configuración) junto a uno que se escribe mucho (un contador): los lectores sufren las invalidaciones del escritor. Se separan en dos líneas.
- Un mutex o un atómico junto a los datos que protege, cuando otros hilos leen los datos sin tomar el mutex.
- El asignador: `malloc` pequeño desde dos hilos puede devolver bloques adyacentes. jemalloc y tcmalloc tienen cachés por hilo que lo evitan en gran medida.

**Lo que no es *false sharing*** aunque se parezca: dos hilos escribiendo **la misma** variable (eso es compartir de verdad, y el coste es inherente; se arregla particionando el trabajo, no alineando). Y el **límite de ancho de banda**: si con 8 hilos todos van más lentos y `perf c2c` no muestra HITM, es que saturas la memoria, no la coherencia.

Medida de referencia para saber qué esperar tras arreglarlo: dos hilos incrementando contadores aislados deben dar casi exactamente el doble de incrementos por segundo que uno. Si no llegan, mira el siguiente sospechoso con `perf c2c`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué hace el enlazador y por qué me da 'undefined reference' si el .h incluido tiene la función declarada?"},
            {
                "role": "assistant",
                "content": """Porque el `.h` solo le dice al **compilador** que la función existe y qué forma tiene; quién la **implementa** es asunto del **enlazador**, y el enlazador no lee cabeceras. «Undefined reference» significa: compilé tu archivo creyendo que `funcion()` existiría en algún sitio, y al juntar todos los objetos y bibliotecas no apareció en ninguno.

**Qué hace cada etapa:**

1. **Compilador** (`gcc -c a.c` → `a.o`): traduce cada `.c` **por separado**. Cuando ve una llamada a una función declarada pero no definida en ese archivo, deja un hueco con una nota: «aquí va la dirección del símbolo `funcion`». Esas notas son las **reubicaciones** (*relocations*) y el símbolo queda marcado como *undefined* (`U`) en la tabla de símbolos del `.o`.
2. **Enlazador** (`ld`, invocado por `gcc a.o b.o -lx`): junta todos los objetos, construye una tabla con los símbolos **definidos** (`T` texto, `D` datos...) de todos ellos y de las bibliotecas, y rellena cada hueco con la dirección del símbolo correspondiente. Si un símbolo que alguien necesita no está definido en nada de lo que le has pasado, falla con `undefined reference to 'funcion'`.

**Verlo:**

```bash
nm a.o | grep funcion        # "U funcion": a.o la usa y no la define
nm b.o | grep funcion        # "T funcion": b.o la define; si no sale, ahí está el problema
nm -D /usr/lib/x86_64-linux-gnu/libm.so.6 | grep ' sqrt'   # símbolos exportados de una biblioteca compartida
```

**Las cinco causas habituales, y cómo se ven:**

1. **No pasaste el `.o` o la biblioteca** que la define. `gcc main.c` sin `util.c` (o sin `-lm` para `sqrt`, `-lpthread` en sistemas antiguos, `-lssl -lcrypto`). Arreglo: añádela.

2. **Orden de las bibliotecas estáticas.** El enlazador procesa los argumentos de izquierda a derecha y de una `.a` solo saca los objetos que resuelven símbolos **ya pendientes en ese momento**. `gcc -lfoo main.o` falla; `gcc main.o -lfoo` funciona. Regla: los que usan, antes; las bibliotecas, después, y en orden de dependencia (si `libfoo` usa `libbar`, `-lfoo -lbar`). Con dependencias circulares, `-Wl,--start-group ... --end-group`.

3. **C++ y C mezclados (name mangling).** C++ codifica los tipos en el nombre del símbolo: `funcion(int)` es `_Z7funcioni`. Si la implementación es C y la llamas desde C++ sin `extern "C"` en la declaración, buscas `_Z7funcioni` y existe `funcion`. `nm` te lo enseña con los dos nombres distintos; `c++filt _Z7funcioni` los traduce. Arreglo en la cabecera:

```c
#ifdef __cplusplus
extern "C" {
#endif
int funcion(int);
#ifdef __cplusplus
}
#endif
```

4. **Declaración y definición no coinciden** (en C++): `void f(int)` en el `.h`, `void f(long)` en el `.cpp`. Son dos funciones distintas con mangling distinto. En C no pasa (sin mangling), y ahí el error sería en ejecución.

5. **Plantillas (templates) definidas en un `.cpp`.** Una plantilla solo genera código cuando se instancia, y para instanciarla el compilador necesita ver la definición en esa unidad. Si la definición está en un `.cpp` distinto del que la usa, no se instancia y el enlazador no la encuentra. Arreglo: la definición va en la cabecera (o instanciación explícita en el `.cpp`).

Otras más raras: una función `static` en el `.c` que la define (visible solo allí), `inline` sin definición disponible en C99 (`inline` en C necesita una definición `extern` en algún sitio), o una biblioteca compartida compilada con `-fvisibility=hidden` que no exporta el símbolo (`nm -D` no lo muestra; `nm` sin `-D` sí, con `t` minúscula).

**El mensaje completo ayuda**: `main.o: in function 'main': main.c:12: undefined reference to 'funcion'` dice **quién** la pide y **dónde**. Y `-Wl,--trace-symbol=funcion` hace que el enlazador cuente en qué archivos encontró referencias y definiciones de ese símbolo, que es la forma rápida de ver qué objeto o biblioteca falta o va en el orden equivocado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué significa que una CPU sea 'superescalar, fuera de orden, con pipeline de 14 etapas'? ¿Y qué puedo hacer yo como programador con esa información?"},
            {"role": "assistant", "content": """Tres propiedades independientes, cada una con una consecuencia práctica.

**Pipeline de N etapas.** Ejecutar una instrucción no es un paso, son varios: traerla de memoria (*fetch*), decodificarla, renombrar registros, esperar operandos, ejecutarla, acceder a memoria si toca, escribir el resultado. Un pipeline de 14 etapas significa que esas fases están encadenadas como una cadena de montaje y hay hasta 14 instrucciones en distintas fases a la vez. **Consecuencia**: la latencia de una instrucción (de entrada a salida) son 14+ ciclos, pero el **caudal** es una por ciclo si nada se atasca. Y lo que atasca una cadena de montaje es tener que vaciarla: un salto mal predicho vacía las 14 etapas y vuelve a empezar; por eso un fallo de predicción cuesta ≈ la longitud del pipeline.

**Superescalar.** Hay varias unidades de ejecución en paralelo (en una CPU moderna, 4-8 «puertos»: varias ALU enteras, 2-3 de carga, 1-2 de almacenamiento, 2-3 de coma flotante/vector). El procesador puede **emitir** 4-6 instrucciones por ciclo si son independientes y hay un puerto libre para cada una. **Consecuencia**: el IPC máximo (instrucciones por ciclo) es 4-6, no 1. Un bucle con IPC 0,8 está usando una quinta parte de la máquina; `perf stat` te da el IPC y es el primer número que mirar.

**Fuera de orden (out-of-order).** Las instrucciones se traen y retiran en orden, pero se **ejecutan** en el orden en que sus operandos están listos, dentro de una ventana de 200-500 instrucciones (el *reorder buffer*). Si una carga de memoria tarda 80 ns (300 ciclos), el procesador sigue ejecutando lo que no depende de ella. **Consecuencia**: el hardware ya solapa trabajo con esperas por ti. Pero la ventana es finita: si cada iteración depende del resultado de la anterior (una **cadena de dependencias**), no hay nada independiente que adelantar y el pipeline se queda a la latencia de la cadena.

**Qué puedes hacer tú con esto:**

1. **Romper cadenas de dependencias largas.** El caso clásico: `suma += v[i]` en coma flotante. Cada suma depende de la anterior, la latencia de `addsd` son 4 ciclos → 1 suma cada 4 ciclos aunque haya dos unidades libres. Con 4 acumuladores independientes que sumas al final, 4 sumas en vuelo → 4× más rápido. (El compilador no lo hace solo en coma flotante porque cambia el redondeo; con `-ffast-math` o `-fassociative-math` sí.) Lo mismo para una lista enlazada recorrida con `p = p->next`: cada carga depende de la anterior; un array no.

2. **Dar trabajo independiente alrededor de los accesos lentos.** Si procesas dos elementos por iteración (o dos arrays distintos), cuando uno falla en caché el otro sigue. El desenrollado manual o `-funroll-loops` ayuda exactamente así.

3. **Mirar la saturación de puertos**, no la cuenta de instrucciones. Dos multiplicaciones y seis sumas enteras por iteración pueden ir a un ciclo por iteración; ocho cargas de memoria no, porque solo hay 2-3 puertos de carga. `llvm-mca` sobre el ensamblador del bucle te dice qué puerto es el cuello.

4. **No «optimizar» lo que el hardware ya hace.** Reordenar a mano instrucciones independientes, precalcular direcciones o evitar una instrucción aquí y allá no suele dar nada: el fuera de orden ya lo reordena y el renombrado de registros elimina las dependencias falsas. Lo que el hardware **no** puede arreglar es: dependencias verdaderas, saltos impredecibles y fallos de caché. Esos tres son tu territorio.

Un número para calibrar: un bucle «perfecto» hace 3-4 IPC. Si `perf stat` te da 2-3, estás bien; 1, hay dependencias o saltos; por debajo de 0,5, es memoria."""},
            {"role": "user", "content": "Lo de los 4 acumuladores, ¿puedes enseñármelo con código y cómo compruebo que de verdad va más rápido?"},
            {
                "role": "assistant",
                "content": """Aquí están las dos versiones y cómo medirlas con honestidad (mismo compilador, mismas banderas, mismo array, varias repeticiones).

```c
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define N (1 << 24)          /* 16 M doubles = 128 MB: no cabe en caché; mide memoria y cadena a la vez */
#define REPS 5

static double suma_simple(const double *v, size_t n) {
    double s = 0.0;
    for (size_t i = 0; i < n; i++) s += v[i];
    return s;
}

static double suma_4acc(const double *v, size_t n) {
    double s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    size_t i = 0;
    for (; i + 4 <= n; i += 4) {
        s0 += v[i];  s1 += v[i + 1];  s2 += v[i + 2];  s3 += v[i + 3];
    }
    for (; i < n; i++) s0 += v[i];                /* resto */
    return (s0 + s1) + (s2 + s3);
}

static double cronometrar(double (*f)(const double *, size_t), const double *v, size_t n, double *res) {
    struct timespec a, b;
    double mejor = 1e9;
    for (int r = 0; r < REPS; r++) {
        clock_gettime(CLOCK_MONOTONIC, &a);
        *res = f(v, n);
        clock_gettime(CLOCK_MONOTONIC, &b);
        double t = (b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9;
        if (t < mejor) mejor = t;                 /* el mínimo es la medida más estable */
    }
    return mejor;
}

int main(void) {
    double *v = malloc(N * sizeof *v);
    for (size_t i = 0; i < N; i++) v[i] = (double)(i % 1000) * 0.001;
    double r1, r2;
    double t1 = cronometrar(suma_simple, v, N, &r1);
    double t2 = cronometrar(suma_4acc, v, N, &r2);
    printf("simple: %.3f ms  (%.3f ns/elem)  resultado %.6f\\n", t1 * 1e3, t1 * 1e9 / N, r1);
    printf("4 acc : %.3f ms  (%.3f ns/elem)  resultado %.6f\\n", t2 * 1e3, t2 * 1e9 / N, r2);
    free(v);
    return 0;
}
```

Compila **sin** `-ffast-math` (si no, el compilador hace la transformación él mismo y no verás diferencia) y mide:

```bash
gcc -O2 -o acc acc.c && ./acc
perf stat -e cycles,instructions ./acc        # el IPC del programa completo; sube con la versión de 4 acumuladores
```

**Qué esperar**: con N = 16 M el array está en RAM, así que parte del tiempo es ancho de banda de memoria y la mejora será de 1,5-2,5×, no 4×. Para ver el efecto puro de la cadena de dependencias, baja `N` a `1 << 12` (32 KB, cabe en L1) y sube `REPS` a 10000: entonces la versión simple irá a ≈4 ciclos/elemento (latencia de `addsd`) y la de 4 acumuladores a ≈1 ciclo/elemento o menos: ahí sí verás el 4×. Es instructivo correr los dos tamaños: enseña que el cuello cambia de «dependencias» a «memoria» según dónde viven los datos.

Dos comprobaciones que valen la pena:

- Los **resultados** difieren en los últimos decimales (`%.6f` quizá no lo muestre; `%.17g` sí). Es el redondeo asociativo: por eso el compilador no lo hace solo y por eso tus tests deben comparar con tolerancia.
- Mira el ensamblador (`gcc -O2 -S -masm=intel`): en `suma_simple` verás un único `addsd xmm0, [rdi]` por iteración; en `suma_4acc`, cuatro `addsd` sobre `xmm0..xmm3`. Con `-O3 -march=native` el compilador vectoriza la de 4 acumuladores a `vaddpd` sobre `ymm` (4 doubles por instrucción) y además mantiene varios acumuladores vectoriales: la combinación de ambas ideas, SIMD y paralelismo a nivel de instrucción, que es como se escribe una reducción rápida de verdad.

Si quieres la versión definitiva sin escribir intrínsecos: `-O3 -march=native -ffast-math` sobre `suma_simple` y compara con tu `suma_4acc`; el compilador suele ganar porque usa 8 acumuladores vectoriales. El valor del ejercicio manual es entender **por qué** gana.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué es RISC-V y por qué todos hablan de él? ¿Tiene sentido aprender su ensamblador en vez de x86?"},
            {
                "role": "assistant",
                "content": """RISC-V es una **arquitectura de conjunto de instrucciones (ISA) abierta**: la especificación es libre, cualquiera puede diseñar y vender un procesador que la implemente sin pagar licencias, al contrario que x86 (Intel/AMD) y ARM (licencia de Arm Holdings). Técnicamente es un RISC limpio y moderno; estratégicamente, es la primera ISA viable que no controla una empresa. Esa combinación es lo que explica el ruido.

**Lo técnico, en lo que importa:**

- **Base pequeña y extensiones.** `RV32I`/`RV64I` son unas 40 instrucciones enteras; todo lo demás son extensiones con letra: `M` (multiplicación/división), `A` (atómicas), `F`/`D` (coma flotante simple/doble), `C` (instrucciones comprimidas de 16 bits), `V` (vectores de longitud variable), `Zicsr`, etc. Un chip anuncia su perfil como `RV64GC` (`G` = IMAFD). Puedes construir un núcleo mínimo para un microcontrolador o uno de servidor con el mismo manual.
- **Codificación regular**: instrucciones de 32 bits (16 con `C`), campos de registro siempre en la misma posición, sin modos de direccionamiento complejos. Decodificar es trivial: por eso hay decenas de implementaciones abiertas (Rocket, BOOM, CVA6, PicoRV32) que puedes leer y sintetizar en una FPGA.
- **32 registros** (`x0` siempre cero, `x1`-`x31` con alias `ra`, `sp`, `a0`-`a7`, `s0`-`s11`, `t0`-`t6`), carga/almacenamiento como únicas instrucciones de memoria, sin banderas de estado (los saltos comparan dos registros directamente: `beq a0, a1, etiqueta`).
- **Modelo de memoria** débil como ARM (RVWMO), con `fence` explícitos; no TSO salvo la extensión `Ztso`.

Un ejemplo para ver el estilo (la misma `suma` de un array de longs):

```asm
suma:                       # a0 = v, a1 = n → a0 = resultado
    mv      t0, a0          # t0 = puntero
    li      a0, 0           # resultado = 0
    slli    a1, a1, 3       # n *= 8
    add     a1, t0, a1      # a1 = fin
    beq     t0, a1, fin
bucle:
    ld      t1, 0(t0)       # t1 = *p
    add     a0, a0, t1
    addi    t0, t0, 8
    bne     t0, a1, bucle
fin:
    ret                     # alias de jalr x0, 0(ra)
```

**Dónde está hoy**: microcontroladores (Espressif ESP32-C3/C6, controladores en SSD, discos y GPU de NVIDIA como núcleos de gestión), placas tipo Raspberry Pi (VisionFive 2, Milk-V), núcleos en chips de Google, Qualcomm y Western Digital, y un ecosistema de Linux (Debian, Fedora, Ubuntu) ya funcional. Portátiles y servidores competitivos con x86/ARM de gama alta: en desarrollo (Tenstorrent, Ventana, SiFive P870), aún no en tu escritorio.

**¿Aprender su ensamblador?** Para **aprender arquitectura**, sí, sin duda: es pequeño, regular, y en una tarde lo lees todo; x86 arrastra 45 años de capas y su manual tiene miles de páginas. Lo que entiendas sobre pipeline, llamadas, pila y memoria en RISC-V se traslada directamente a ARM y, con más esfuerzo, a x86. Los cursos de arquitectura (Berkeley, la mayoría de universidades, el libro de Patterson y Hennessy) ya lo usan por eso.

Para **leer el ensamblador que genera tu compilador en el trabajo**, aprende el de la máquina donde corre tu código: x86-64 si son servidores Intel/AMD, AArch64 si son Graviton, Apple o móviles. Leer `perf annotate` o `objdump` en la arquitectura de producción es la habilidad que se cobra. La buena noticia es que después de RISC-V, AArch64 se lee en un fin de semana (misma filosofía, más instrucciones), y x86 se vuelve «raro pero comprensible».

**Para empezar en una hora**: instala `gcc-riscv64-linux-gnu` y `qemu-user` (`apt install gcc-riscv64-linux-gnu qemu-user`), compila con `riscv64-linux-gnu-gcc -O2 -S -o - suma.c` para ver el ensamblador, y ejecuta binarios con `qemu-riscv64 -L /usr/riscv64-linux-gnu ./programa`. Compiler Explorer también tiene RISC-V como destino; es la forma más rápida de comparar la misma función en las tres ISA lado a lado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Por qué `-O3` a veces es más lento que `-O2`? Y ¿qué hace exactamente `-march=native`?"},
            {
                "role": "assistant",
                "content": """**`-O3` puede ser más lento** porque sus optimizaciones extra apuestan por el caudal a costa del tamaño del código, y la apuesta no siempre sale:

- **Desenrollado y vectorización agresivos** (`-funroll-loops` parcial, `-ftree-loop-vectorize` con umbrales más bajos, `-fpeel-loops`): un bucle de 10 líneas se convierte en 200 instrucciones con prólogo de alineación, cuerpo vectorizado y epílogo escalar. Si el bucle se ejecuta pocas iteraciones (muy común: bucles sobre 3-8 elementos), el coste de los prólogos y de elegir camino supera lo ganado; y si hay muchos bucles así, el código ya no cabe en la caché de instrucciones (32 KB L1i) ni en la caché de micro-ops, y cada fallo cuesta más que la vectorización ahorró.
- **Inlining más agresivo** (`-finline-functions`, umbrales más altos): funciones medianas se copian en cada punto de llamada. Mismo efecto: más código, más fallos de L1i, y a veces peor asignación de registros en la función resultante (más derrames a la pila).
- **Clonación de funciones** por constantes (`-fipa-cp-clone`) y **versionado de bucles** (crear dos versiones según si dos punteros se solapan): más código otra vez.

Nada de eso es un bug: en código numérico con bucles largos `-O3` suele dar un 10-30 % más. En código «de aplicación» (muchas funciones pequeñas, ramas, cadenas, estructuras), `-O2` empata o gana, y por eso las distribuciones compilan con `-O2`. La respuesta correcta es **medir con tu programa**: compila ambas, `perf stat -e cycles,instructions,L1-icache-load-misses` sobre la misma entrada, y mira si `L1-icache-load-misses` sube con `-O3` mientras `cycles` no baja. Si tienes tiempo, `-O2` más PGO (`-fprofile-generate`, ejecutar, `-fprofile-use`) suele ganar a `-O3` a secas, porque el compilador aprende qué bucles son calientes y solo desenrolla esos.

**`-march=native`** le dice al compilador: «genera código para **exactamente** la CPU en la que estás compilando», con dos efectos:

1. **Conjunto de instrucciones**: habilita todas las extensiones que esa CPU tiene (AVX2, AVX-512, FMA, BMI2, POPCNT, AES...). Sin `-march`, gcc en x86-64 genera código para el x86-64 base de 2003: solo SSE2, sin FMA, sin `popcnt` como instrucción. Con `-march=native` en un Zen 4 o un Sapphire Rapids usa AVX-512 y FMA, y la vectorización de `-O3` tiene con qué trabajar.
2. **Modelo de coste** (`-mtune`): elige entre secuencias equivalentes según las latencias de esa microarquitectura.

Puedes ver qué significa en tu máquina:

```bash
gcc -march=native -Q --help=target | grep -E '^\\s+-m(arch|tune)='
gcc -march=native -dM -E - </dev/null | grep -E '__AVX|__FMA|__BMI'
```

**El riesgo**: el binario resultante **solo funciona en CPU iguales o superiores**. Lo compilas en tu portátil con AVX-512, lo copias al servidor sin AVX-512, y revienta con `Illegal instruction (core dumped)` en la primera función vectorizada. Lo mismo con imágenes de Docker construidas en una máquina y desplegadas en otra. Por eso:

- Software que distribuyes: sin `-march=native`. Usa `-march=x86-64-v2` (SSE4.2, POPCNT: cualquier CPU desde 2009) o `-march=x86-64-v3` (AVX2, FMA, BMI: desde 2013-2015, lo que RHEL 10 exige) como mínimo común, o **dispatch en tiempo de ejecución** (`__attribute__((target_clones("avx2","default")))` en gcc genera las dos versiones y elige al arrancar).
- Software que compilas y ejecutas en la misma máquina (HPC, tu estación de trabajo, un contenedor construido en el propio host): `-march=native` es gratis y suele valer 10-50 % en código numérico.

Combinación razonable para empezar sin medir nada: `-O2 -march=x86-64-v3` para distribuir, `-O2 -march=native` para local, y `-O3` solo en los archivos con bucles numéricos donde hayas comprobado que ayuda (gcc permite `#pragma GCC optimize("O3")` o banderas por archivo en el `Makefile`).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo que escribir una función en ensamblador x86-64 que llamaré desde C. ¿Cuáles son las reglas de la ABI que no puedo saltarme?"},
            {
                "role": "assistant",
                "content": """Para Linux, macOS y BSD (ABI System V AMD64), estas son las que, si las rompes, dan fallos intermitentes difíciles de cazar:

**1. Argumentos y retorno.** Enteros y punteros, en orden: `rdi, rsi, rdx, rcx, r8, r9`; el séptimo y siguientes, en la pila (el primero de ellos en `[rsp+8]` a la entrada, justo encima de la dirección de retorno). Flotantes y dobles: `xmm0`-`xmm7`. Retorno entero en `rax` (y `rdx` para 128 bits); flotante en `xmm0`. Para `struct` por valor hay reglas de clasificación por campos; si el `struct` es mayor de 16 bytes se pasa por memoria. En **Windows** es otra ABI (`rcx, rdx, r8, r9`, 32 bytes de *shadow space* obligatorios, y `xmm6-15` preservados): si tu código tiene que funcionar en ambos, dos versiones o un envoltorio.

**2. Registros que debes preservar** (*callee-saved*): `rbx, rbp, r12, r13, r14, r15`. Si los usas, `push` al entrar y `pop` al salir en orden inverso. **Todo lo demás puedes destruirlo**: `rax, rcx, rdx, rsi, rdi, r8-r11` y **todos** los `xmm`. Corolario: si **tú** llamas a una función de C desde tu ensamblador, después de la llamada no supongas nada sobre esos registros.

**3. Alineación de la pila: 16 bytes en el momento del `call`.** Es la que más se rompe. Al entrar a tu función, `rsp` está desalineado 8 (el `call` apiló la dirección de retorno). Si vas a llamar a otra función, antes del `call` `rsp` tiene que ser múltiplo de 16; un `push` (o `sub rsp, 8`) lo arregla, y después deshácelo. Si no lo haces, la función llamada puede fallar con `SIGSEGV` en una instrucción `movaps` que carga desde la pila (glibc y el código vectorizado lo asumen). Funciona «a veces» según quién te llame, que es la peor clase de bug.

**4. Zona roja.** Tienes 128 bytes por debajo de `rsp` que puedes usar como temporales **sin reservarlos**, siempre que tu función no llame a nadie (una función hoja). Un manejador de señal no los pisa. Si llamas a algo, esa zona ya no es tuya.

**5. Banderas de dirección**: `DF` debe estar a 0 al entrar y salir (`cld` si usaste `std` para `rep movsb` hacia atrás). El estado de `x87` y `mxcsr` (modo de redondeo) también se asume por defecto.

**6. Nombres y secciones**: en Linux el símbolo se llama igual que en C (`suma`); en macOS lleva guion bajo (`_suma`). Declara `.globl suma` y `.type suma, @function` en Linux. Marca la pila como no ejecutable con `.section .note.GNU-stack,"",@progbits` al final del archivo, o el enlazador avisará (y en algunos sistemas el binario tendrá pila ejecutable).

Un esqueleto correcto que respeta todo esto (sintaxis Intel con GAS):

```asm
        .intel_syntax noprefix
        .text
        .globl  procesar
        .type   procesar, @function
# long procesar(const long *v, long n)  → llama a long ayudante(long) por cada elemento y suma
procesar:
        push    rbp                 # callee-saved que voy a usar
        push    rbx                 # otro; tras dos push rsp está alineado a 16 de nuevo
        push    r12
        sub     rsp, 8              # tres push desalinean: compensar para el call
        mov     rbx, rdi            # v    (sobrevive a las llamadas)
        mov     r12, rsi            # n
        xor     ebp, ebp            # acumulador
.bucle:
        test    r12, r12
        jle     .fin
        mov     rdi, [rbx]          # argumento para ayudante
        call    ayudante            # destruye rax, rcx, rdx, rsi, rdi, r8-r11, xmm*
        add     rbp, rax
        add     rbx, 8
        dec     r12
        jmp     .bucle
.fin:
        mov     rax, rbp            # retorno
        add     rsp, 8
        pop     r12
        pop     rbx
        pop     rbp
        ret
        .size   procesar, .-procesar
        .section .note.GNU-stack,"",@progbits
```

**Cómo comprobar que lo hiciste bien** (no te fíes de que «funciona»):

- Compila el C con `-O2` **y** con `-O0`; si tu función rompe la ABI, suele fallar solo en uno de los dos.
- Llama a tu función desde un bucle con otro código activo alrededor (variables locales en registros preservados) y comprueba sus valores después: delata un `rbx`/`r12` pisado.
- `valgrind` avisa de accesos a pila fuera de rango; `gdb` con `display/i $pc` y `p $rsp % 16` justo antes de cada `call` confirma la alineación.
- Y la referencia que tiene todas las reglas con los casos raros: el documento «System V Application Binary Interface, AMD64 Architecture Processor Supplement», sección 3.2. Vale leerlo una vez entero.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi programa usa punteros de 64 bits para todo y leí que 'los punteros solo usan 48 bits'. ¿Es verdad? ¿Puedo guardar datos en los bits sobrantes?"},
            {
                "role": "assistant",
                "content": """Es verdad a medias, y guardar datos ahí funciona hoy en tu máquina y se rompe en la siguiente. Los detalles:

**Qué hay en un puntero de 64 bits en x86-64 con paginación de 4 niveles**: el hardware traduce solo los **48 bits** bajos (256 TB de espacio virtual). Los bits 48-63 deben ser una **extensión de signo** del bit 47: todos 0 para la mitad baja (usuario, `0x0000_0000_0000_0000` a `0x0000_7FFF_FFFF_FFFF`) o todos 1 para la mitad alta (kernel). Un puntero con esos bits en cualquier otro estado es **no canónico** y desreferenciarlo da `SIGSEGV` (en realidad `#GP`, no un fallo de página, pero el resultado para ti es el mismo).

Así que sí: en un proceso de usuario, los 16 bits altos son siempre cero y «sobran». Y además los bits **bajos** también sobran según la alineación: un puntero a algo alineado a 8 bytes tiene los 3 bits bajos a cero; a 16 bytes, 4 bits.

**Por qué es frágil guardar cosas en los altos:**

1. **Paginación de 5 niveles** (Intel Ice Lake y posteriores, AMD Zen 4): 57 bits de dirección virtual. Linux la activa si el hardware la tiene, pero por compatibilidad **solo entrega direcciones por encima de 47 bits si el proceso las pide** (`mmap` con una pista por encima de ese límite). Un programa normal no las verá nunca... hasta que una biblioteca o un asignador las pida, o hasta que ese comportamiento cambie.
2. **ARM con Top-Byte Ignore** y **extensiones de etiquetado de memoria (MTE)**: el propio hardware usa los bits 56-63 para etiquetas; si tú guardas datos ahí, chocas con el asignador que etiqueta (Android ya lo hace).
3. **Herramientas**: ASan, HWASan, Valgrind, y los recolectores de basura conservadores interpretan los bits altos a su manera. Un puntero «sucio» confunde a cualquiera que lo mire.
4. **CHERI y punteros de 128 bits** en arquitecturas futuras, y el **LAM** (*Linear Address Masking*) de Intel, que precisamente formaliza el uso de bits altos pero con reglas que debe seguir el kernel.

**Si lo haces de todos modos** (JavaScript engines, algunos asignadores y bases de datos lo hacen, con pleno conocimiento), hazlo bien:

- Prefiere los **bits bajos de alineación**: son una garantía del lenguaje y del asignador (`alignof`), no de la CPU. Un puntero a un objeto alineado a 16 bytes te da 4 bits que **nunca** van a cambiar de significado. Es el truco de las listas enlazadas con marca de color, de los `std::variant` compactos y de los punteros «con bit de bloqueo».
- Si usas los altos, enmascara **siempre** al leer (`p & ((1ULL << 48) - 1)` con extensión de signo para la mitad alta) y nunca pases el puntero sucio a nadie.
- Empaqueta y desempaqueta en **una sola función** cada cosa, con `static_assert`/`_Static_assert` sobre `sizeof(void*) == 8` y un test en arranque que verifique que las direcciones que `malloc` devuelve en esta máquina tienen los bits que esperas a cero.
- Pasa por `uintptr_t`, no por aritmética sobre `void*`: convertir un entero con basura en los bits altos a puntero y de vuelta es comportamiento indefinido en C y los compiladores lo aprovechan.

**La alternativa que suele ser mejor**: no comprimir punteros sino **índices**. Si tus objetos están en un array o en una arena, un `uint32_t` de índice ocupa la mitad que un puntero, no tiene ninguno de los problemas anteriores, sobrevive a la serialización y a mover la arena, y se puede combinar con unos bits de etiqueta de forma totalmente portable. Es lo que hace la mayoría de código de alto rendimiento moderno (motores de juegos, bases de datos columnares, los *handles* de Vulkan).

Resumen: los bits altos sobran **hoy, en x86-64 de usuario, con 4 niveles**; esas son tres condiciones que no controlas. Los bits bajos de alineación los controlas tú. Y los índices evitan la pregunta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Explain what happens between pressing power and the first instruction of the kernel on an x86 PC, at the CPU level. I know the UEFI/GRUB story but not what the processor itself does."},
            {
                "role": "assistant",
                "content": """At the silicon level the sequence is older and stranger than the firmware story suggests. Here it is from reset to the kernel's entry point.

**1. Reset state.** When the reset signal is released, every core starts in **16-bit real mode**, exactly like an 8086 from 1978, with `CS:IP` set so that execution begins at the **reset vector** `0xFFFFFFF0`, 16 bytes below the top of 4 GB. The chipset maps the SPI flash chip holding the firmware there, so the first instruction fetched is from flash. Caches are off, there is no RAM yet (memory controller untrained), no paging, no interrupts. Only one core, the **bootstrap processor (BSP)**, runs; the others (**APs**) wait in a halt until the firmware wakes them with an INIT/SIPI inter-processor interrupt much later.

**2. Before the first instruction: microcode and security engines.** On modern chips the CPU is not actually first. The **Intel ME / AMD PSP** (a separate small processor in the chipset or on the die) boots from flash, verifies the firmware image if Boot Guard / Platform Secure Boot is enabled, and only then releases the main cores. The core also loads **microcode** from on-die ROM at reset; the firmware later patches it with a newer version via the `WRMSR` to `IA32_BIOS_UPDT_TRIG`. So "first instruction" is already after a firmware-owned processor ran and after microcode initialized the core's internal state.

**3. Cache-as-RAM (CAR).** The first firmware code (the **SEC phase** in UEFI, the "bootblock" in coreboot) has no RAM. It configures the CPU caches in a no-evict mode so that a few hundred KB of L2 behave as scratch memory, sets up a stack there, and switches from real mode to **32-bit protected mode** (`CR0.PE`) or straight to 64-bit long mode on recent firmware, because nobody wants to write real code in real mode.

**4. Memory training.** The **PEI phase** runs the memory reference code (MRC): it reads the SPD EEPROM on each DIMM over SMBus, programs the memory controller (timings, voltages, rank layout), and then **trains** the signal timing by writing and reading patterns at varying delays until every lane has a clean eye. This is why the first boot after changing RAM takes seconds longer, and why firmware caches the training result in flash (MRC cache) for later boots. After this, there is RAM, the stack moves there, and CAR is torn down.

**5. Platform initialization.** The **DXE phase** enumerates PCIe (assigning bus numbers and BARs), initializes the chipset, USB, graphics (GOP), builds the ACPI tables (what the OS will later use to learn about CPUs, interrupts, power states), the SMBIOS tables, and the UEFI memory map. It also starts the APs with SIPI so they can be counted, microcode-patched, and parked. System Management Mode (SMM) is set up here: a hidden execution mode with its own memory (SMRAM) that keeps running under the OS for power management and firmware services.

**6. Boot device selection and the loader.** The **BDS phase** reads the boot order from NVRAM variables (`BootOrder`, `Boot0000`...), finds the ESP partition, loads `BOOTX64.EFI` or the registered loader (shim, GRUB, systemd-boot), verifies its signature if Secure Boot is on, and jumps into it as a UEFI application: 64-bit long mode, identity-mapped paging, interrupts available through UEFI's event model, and the full set of boot services (file system, memory allocation, console).

**7. Kernel handoff.** GRUB loads `vmlinuz` and the initramfs into memory and, for Linux, calls the kernel's **EFI stub** entry point (or the legacy 32-bit entry with a boot_params struct). The kernel's early code then calls `ExitBootServices()`: from that instruction on, UEFI's drivers and memory allocator are gone, the kernel owns the machine, and it builds its own page tables, GDT, IDT, and switches to its own stack. **That** is the first truly "kernel" instruction: `startup_64` in `arch/x86/kernel/head_64.S`, running in long mode with paging on, a long way from the 16-bit `0xFFFFFFF0` where the core woke up.

**Where to see the traces of all this later:**

```bash
sudo dmesg | head -40                 # "BIOS-provided physical RAM map", "efi: EFI v2.8", the microcode revision
sudo dmidecode -t bios                # firmware vendor/version/date (SMBIOS table built in step 5)
cat /sys/devices/system/cpu/cpu0/microcode/version
sudo efibootmgr -v                    # the NVRAM variables of step 6
cat /sys/firmware/acpi/tables/ -A     # the ACPI tables, via acpidump / iasl -d to decompile
```

For the fully readable version of steps 3 to 6, coreboot's source is the best teacher: `src/arch/x86/bootblock_crt0.S` is the reset vector code, `cpu/x86/car.S` the cache-as-RAM setup, and each mainboard's `romstage.c` the memory init. Reading it is how most people learn what firmware actually is.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué son las operaciones atómicas a nivel de hardware y por qué `x++` no es atómico aunque sea una sola línea?"},
            {
                "role": "assistant",
                "content": """`x++` es una línea de C pero **tres operaciones de la máquina**: leer `x` de memoria a un registro, sumar 1 al registro, escribir el registro a memoria. Entre la lectura y la escritura, otro núcleo puede hacer las suyas:

```
Hilo A: lee x (=5)                 Hilo B: lee x (=5)
Hilo A: suma → 6                   Hilo B: suma → 6
Hilo A: escribe 6                  Hilo B: escribe 6      ← se perdió un incremento
```

Compruébalo con el compilador: `gcc -O2 -S` de `x++` sobre una variable global produce `add DWORD PTR x[rip], 1`, que parece una sola instrucción, y **sigue sin ser atómico** entre núcleos: internamente la CPU hace leer-modificar-escribir, y otro núcleo puede intercalarse. Solo es atómico respecto a interrupciones en el mismo núcleo.

**Qué hace el hardware para que sí lo sea.** Dos familias:

1. **x86: prefijo `lock`.** `lock add [x], 1` (o `lock xadd`, `lock cmpxchg`) hace que el núcleo retenga la línea de caché en estado exclusivo durante toda la operación: ningún otro núcleo puede leerla ni escribirla entre la lectura y la escritura. Antiguamente bloqueaba el bus entero; hoy es un bloqueo de la línea en el protocolo de coherencia. Coste: 15-25 ciclos sin contención (frente a 1 del `add` normal), porque además actúa como **barrera de memoria completa**. Con contención (varios núcleos sobre la misma línea), 50-100+ ciclos y la línea rebotando.

2. **ARM, RISC-V, POWER: load-linked / store-conditional (LL/SC).** `ldaxr` carga y marca la dirección; `stlxr` escribe **solo si nadie tocó esa dirección desde la carga**, y devuelve éxito o fallo. El incremento atómico es un bucle: cargar, sumar, intentar escribir, repetir si falló. ARMv8.1 añadió además instrucciones atómicas directas (`ldadd`, `cas`) como las de x86, porque el bucle escala peor con mucha contención.

Lo que **tú** escribes para obtener eso, en C11/C++11:

```c
#include <stdatomic.h>
atomic_int x;
atomic_fetch_add(&x, 1);                                        // lock xadd en x86, ldadd/bucle LL-SC en ARM
atomic_fetch_add_explicit(&x, 1, memory_order_relaxed);         // solo atomicidad, sin barrera: más barato para un contador
```

El segundo punto es la otra mitad del asunto: **atomicidad y orden son cosas distintas**. `relaxed` garantiza que no se pierden incrementos, pero no que otro hilo vea este incremento antes o después de otras escrituras tuyas. Si el contador es un simple «cuántas veces pasó», `relaxed` basta y en ARM es notablemente más barato. Si el atómico sirve para **publicar** datos («ya está listo el búfer»), necesitas `release` al escribir y `acquire` al leer, para que las escrituras previas al búfer sean visibles cuando se vea la bandera. Por defecto (`seq_cst`) el compilador pone lo más fuerte y seguro; empieza ahí y relaja solo donde `perf` diga que importa.

**Lo que no es atómico aunque lo parezca:**

- `volatile int x; x++`: `volatile` solo impide al compilador cachear el valor en un registro o eliminar accesos; no genera `lock` ni barreras. Sirve para registros de hardware mapeados en memoria, no para hilos.
- Un `int64_t` en un x86 de 32 bits, o un `struct` de dos campos: dos accesos separados, una lectura puede ver mitad vieja y mitad nueva (*torn read*). `atomic_is_lock_free` dice si un tipo tiene instrucción atómica o el compilador lo emula con un mutex escondido.
- Operaciones compuestas sobre atómicos: `if (atomic_load(&x) == 0) atomic_store(&x, 1)` tiene la misma carrera que `x++`. Para «si es esto, ponlo a aquello» existe `atomic_compare_exchange_strong` (`cmpxchg`), que es la primitiva con la que se construyen los mutex, las colas sin bloqueo y casi todo lo demás.

**Verificación**: ThreadSanitizer (`-fsanitize=thread`) detecta el `x++` no atómico desde dos hilos como «data race» con las dos pilas; es la forma de encontrar los que ya tienes. Y un test de estrés que haga un millón de incrementos desde 8 hilos y compruebe el total exacto distingue en un segundo lo atómico de lo que solo lo parece.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cuánto cuesta una llamada a función? Me dicen que use funciones pequeñas pero temo que el overhead de las llamadas haga lento mi código."},
            {
                "role": "assistant",
                "content": """Una llamada a función con pocos argumentos en una CPU moderna cuesta del orden de **1-3 ns** (3-10 ciclos): el `call` apila la dirección de retorno y salta, el `ret` la saca y vuelve; el predictor de saltos anticipa ambos (hay un predictor específico para `ret`, la *return stack buffer*) y los argumentos van en registros, así que no hay tráfico de memoria por ellos. Añade lo que la función necesite preservar (`push`/`pop` de 1-3 registros, 1 ciclo cada uno). Con el compilador en `-O2`, además, **la mayoría de las funciones pequeñas ya no se llaman: se insertan en línea** (*inlining*) y el coste es cero.

Así que la regla «funciones pequeñas» no tiene coste medible en el 99 % del código. Las excepciones, que son las que debes conocer:

**1. Funciones pequeñas en bucles muy calientes que el compilador no puede insertar.** No puede cuando: la función está en **otra unidad de compilación** (otro `.c`) sin LTO; es **virtual** o se llama **a través de un puntero** que el compilador no puede resolver; es **recursiva**; o está en una **biblioteca compartida** (la llamada pasa por la PLT: un salto indirecto más). En esos casos pagas los 1-3 ns por llamada, y si la función hace 1 ns de trabajo (una comparación, un acceso a array), el coste relativo es grande.

Arreglos, de menor a mayor esfuerzo: `-flto` (*link-time optimization*: el compilador ve todo el programa al enlazar y puede insertar entre archivos); mover la función pequeña a la cabecera como `static inline`; para llamadas por puntero en bucles, especializar el bucle (una versión por función llamada, o una plantilla en C++); `-fvisibility=hidden` para que las llamadas internas de una biblioteca no pasen por la PLT.

**2. Funciones con muchos argumentos o que devuelven `struct` grandes.** El séptimo argumento y siguientes van por la pila; un `struct` de retorno de más de 16 bytes se escribe en memoria que el llamador reserva y pasa como puntero oculto. Siguen siendo nanosegundos, pero ya no «gratis».

**3. Llamadas que impiden otras optimizaciones.** Ese es el coste real e invisible: una llamada a una función opaca obliga al compilador a suponer que **cualquier memoria pudo cambiar** (salvo locales cuya dirección no escapó) y que hay que **volver a cargar** los valores que tenía en registros. Un bucle que llama a `tamaño()` en cada iteración puede dejar de vectorizarse y recargar `n` cada vez. Es el motivo de que `for (i = 0; i < strlen(s); i++)` sea cuadrático: `strlen` se llama cada vuelta porque el compilador no puede demostrar que `s` no cambia... y aunque pueda, con una función externa no lo intenta.

**Cómo saber si te afecta a ti, en vez de temerlo:**

```bash
perf record -g ./programa && perf report --no-children     # ¿aparece alguna función pequeña con mucho "self" time? ¿Está en un bucle caliente?
perf annotate funcion_sospechosa                           # ¿ves los call/ret o el cuerpo insertado en el llamador?
gcc -O2 -fopt-info-inline-missed ...                       # el compilador te dice qué no pudo insertar y por qué
```

Si una función pequeña aparece en `perf report` con tiempo propio apreciable, no se insertó; mira por qué con `-fopt-info-inline-missed`. Si no aparece, está insertada o no importa.

**Y la regla contraria, que importa más**: la legibilidad de funciones pequeñas con nombre claro vale más que un 2 % que, con `-O2` y LTO, tampoco vas a conseguir. Donde el rendimiento se gana de verdad es en el patrón de acceso a memoria, en los algoritmos y en no hacer trabajo innecesario, y todo eso se ve mejor en código bien descompuesto. Escribe funciones pequeñas, mide con `perf`, y aplana a mano **solo** el bucle que el perfil señale.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre little-endian y big-endian y cuándo me puede morder? Estoy escribiendo un parser de un formato binario."},
            {
                "role": "assistant",
                "content": """La diferencia es en qué orden se guardan los bytes de un número de más de un byte en memoria. El valor `0x12345678` (4 bytes) se guarda:

- **Little-endian** (x86, ARM en su modo habitual, RISC-V): `78 56 34 12`. El byte **menos** significativo en la dirección más baja.
- **Big-endian** (red, SPARC, POWER antiguo, muchos formatos de archivo): `12 34 56 78`. El más significativo primero, «como se lee».

Casi todas las CPU en las que vas a ejecutar tu parser son little-endian. Casi todos los protocolos de red (TCP/IP, DNS, TLS) y bastantes formatos de archivo (PNG, JPEG, Java class, muchos formatos antiguos de Mac) son big-endian. Otros son little-endian (BMP, ZIP, WAV, ELF en x86, la mayoría de formatos nacidos en PC), y algunos tienen marca de orden (TIFF: `II` o `MM`; UTF-16 con BOM). El formato que estás parseando lo especifica; si no, mira un archivo real con `xxd` y un valor conocido.

**Dónde muerde:**

1. **Leer el número con un cast.** `uint32_t v = *(uint32_t *)p;` da el valor correcto solo si el archivo y la CPU coinciden, y además es comportamiento indefinido en C si `p` no está alineado (en ARM antiguo o con `-fsanitize=undefined` revienta). Nunca en un parser.

2. **Enviar un `struct` por la red con `write(fd, &s, sizeof s)`.** Funciona entre dos x86, falla contra otra cosa, y además el relleno (*padding*) del `struct` depende del compilador. Lo mismo al escribir un `struct` a disco.

3. **Comparar hashes o firmas** calculados leyendo enteros de bytes: distinto resultado según la máquina.

**La forma correcta: descodificar byte a byte, siempre.** Es portable, independiente de la alineación y el compilador la convierte en una sola carga (más `bswap` si hace falta) con `-O2`:

```c
#include <stdint.h>
#include <string.h>

static inline uint32_t leer_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}
static inline uint32_t leer_le32(const uint8_t *p) {
    return ((uint32_t)p[3] << 24) | ((uint32_t)p[2] << 16) | ((uint32_t)p[1] << 8) | p[0];
}
static inline void escribir_be32(uint8_t *p, uint32_t v) {
    p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}
/* alternativa igual de portable para little-endian en una máquina little-endian: memcpy, que el compilador convierte en un mov */
static inline uint32_t leer_le32_memcpy(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return v; }  /* ¡solo válido si el host es LE! */
```

Los casts `(uint32_t)` antes de desplazar evitan que `p[0] << 24` desborde el `int` con signo cuando el byte es ≥ 0x80 (otro comportamiento indefinido clásico). Para 16 y 64 bits, igual con 2 y 8 bytes. En Python, `struct.unpack('>I', b)` (`>` big, `<` little) o `int.from_bytes(b, 'big')`; en Go, `binary.BigEndian.Uint32`; en Rust, `u32::from_be_bytes`.

Si prefieres las funciones de la biblioteca: `ntohl`/`htonl` (red ↔ host, solo 16 y 32 bits) o `be32toh`/`le32toh`/`htole64` de `<endian.h>` (glibc; en macOS son `OSSwapBigToHostInt32` de `<libkern/OSByteOrder.h>`). Siguen requiriendo que primero traigas los bytes a un entero de forma alineada (`memcpy`).

**Flotantes**: IEEE 754 también tiene orden de bytes; se trata igual: `memcpy` los 4 u 8 bytes a un `uint32_t`/`uint64_t`, corrige el orden, y `memcpy` al `float`/`double`. Nunca con un cast de puntero.

**Verificación de tu parser**: construye los bytes a mano para un valor conocido (`uint8_t b[] = {0x12, 0x34, 0x56, 0x78};` debe leerse como `0x12345678` con `leer_be32` y `0x78563412` con `leer_le32`), y compila además con `-fsanitize=undefined,address` y, si puedes, bajo `qemu-system-ppc64` o cualquier emulador big-endian (`qemu-user` con `s390x` también sirve): un parser que pasa sus tests en ambas máquinas no depende del orden del host. Y en producción, un test con un archivo real del formato y sus valores conocidos, en cada *commit*.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es SIMD y cuándo merece la pena escribir intrínsecos a mano en vez de dejar que el compilador vectorice?"},
            {
                "role": "assistant",
                "content": """SIMD (*single instruction, multiple data*) son instrucciones que operan sobre registros anchos (128 bits SSE/NEON, 256 AVX2, 512 AVX-512, variable en SVE y RISC-V `V`) tratándolos como vectores: un `vaddps ymm0, ymm1, ymm2` suma 8 floats en una instrucción con la misma latencia que una suma escalar. Para código que repite la misma operación sobre muchos datos, es la diferencia entre 1 y 8-16 elementos por ciclo.

**Lo que el compilador hace solo** (auto-vectorización, `-O2` en gcc 12+/clang, `-O3` en gcc antiguo, siempre con `-march` adecuado para que haya instrucciones anchas):

- Bucles **simples y regulares**: índice que avanza de 1 en 1, cuerpo sin llamadas opacas, sin saltos fuera del bucle (`break`), sin dependencias entre iteraciones (salvo reducciones de suma/mín/máx, que reconoce), accesos contiguos o con paso constante.
- Para flotantes, las reducciones solo con `-ffast-math`/`-fassociative-math` (porque cambian el redondeo).
- Si dos punteros pueden solaparse (`a[i] = b[i] + c[i]` con `a` y `b` quizá el mismo array), genera dos versiones y comprueba en tiempo de ejecución, o no vectoriza; `restrict` en los parámetros le quita la duda.

Antes de escribir una línea de intrínsecos, pregunta al compilador por qué no vectorizó:

```bash
gcc -O3 -march=native -fopt-info-vec-missed -c nucleo.c     # gcc: "not vectorized: ..." con la razón por bucle
clang -O3 -march=native -Rpass-missed=loop-vectorize -c nucleo.c
```

Las razones habituales se arreglan en C: añadir `restrict`, sacar la llamada a función del bucle o hacerla `inline`, cambiar `break` por una bandera, usar `int` o `size_t` consistentemente como índice (mezclar tipos con signo mete comprobaciones de desbordamiento), separar el bucle en dos si una parte es vectorizable y otra no. Con eso se recupera el 80 % de los casos.

**Cuándo sí merece la pena a mano:**

1. **El patrón no es un bucle regular**: búsqueda de un byte en una cadena con salida anticipada, parseo (contar comas, localizar comillas), descodificación de UTF-8 o de base64, comparación de claves de longitud variable. El compilador no sabe transformar «busca y sal» en «compara 32 bytes, saca una máscara de bits, `tzcnt`».
2. **Necesitas instrucciones sin equivalente en C**: barajados (`shuffle`/`permute`), `movemask`, saturación, comparación de cadenas (`pcmpistri`), población de bits por vector, `gather`/`scatter`, operaciones con máscaras de AVX-512.
3. **El redondeo importa y no puedes usar `-ffast-math`** pero quieres paralelizar una reducción con un orden que tú controlas.
4. **Has medido**: `perf` dice que ese bucle es el 30 % del tiempo, el compilador no lo vectorizó por una razón que no puedes quitar, y la ganancia esperada compensa mantener código específico por arquitectura.

**Cómo escribirlos sin arrepentirte:**

- No uses intrínsecos crudos (`_mm256_*`, `vaddq_f32`) directamente por todo el código: envuelve en una **capa portable** o usa una biblioteca que ya lo sea: Google Highway, xsimd, `std::experimental::simd` (C++), `std::simd` en Rust nightly, o los *portable SIMD* de Zig. Escribes el algoritmo una vez y compila a SSE4, AVX2, AVX-512, NEON y SVE.
- Mantén **la versión escalar** al lado como referencia y como camino de respaldo, y un test que compare las dos sobre entradas aleatorias incluyendo tamaños no múltiplos del ancho del vector (los **restos** son donde están los bugs).
- Despacha en tiempo de ejecución (`__builtin_cpu_supports("avx2")`, o `target_clones`) si distribuyes binarios: un `vpaddd ymm` en una CPU sin AVX2 es un `SIGILL`.
- Cuidado con la **alineación** (cargas alineadas `_mm256_load_ps` sobre memoria no alineada a 32 fallan; usa `loadu` salvo que garantices la alineación) y con la **transición AVX↔SSE** en código antiguo (`vzeroupper`, que el compilador inserta solo si usas intrínsecos a través de él).

Un ejemplo pequeño del caso 1, contar bytes iguales a `c` en un búfer, que un compilador rara vez vectoriza bien por el acumulador de 8 bits y la salida en 32:

```c
#include <immintrin.h>
size_t contar_byte_avx2(const uint8_t *p, size_t n, uint8_t c) {
    __m256i patron = _mm256_set1_epi8((char)c);
    size_t total = 0, i = 0;
    for (; i + 32 <= n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(p + i));
        uint32_t mascara = _mm256_movemask_epi8(_mm256_cmpeq_epi8(v, patron));
        total += __builtin_popcount(mascara);
    }
    for (; i < n; i++) total += (p[i] == c);      /* resto escalar */
    return total;
}
```

32 bytes por iteración, 4 instrucciones; frente al escalar, 10-20× en búferes grandes. Y el test que lo acompaña: `contar_byte_avx2(buf, n, c) == contar_byte_escalar(buf, n, c)` para `n` de 0 a 200 con datos aleatorios.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo funciona una interrupción a nivel de CPU y qué diferencia hay con una excepción y una llamada al sistema? Veo los tres términos mezclados."},
            {
                "role": "assistant",
                "content": """Los tres usan el **mismo mecanismo** de la CPU (parar lo que hacía, saltar a un manejador del kernel con privilegios, volver después), y se distinguen por **quién lo provoca y cuándo**:

| | Interrupción | Excepción | Llamada al sistema |
|---|---|---|---|
| Origen | hardware externo (teclado, NIC, temporizador, otro núcleo) | la instrucción que se está ejecutando (división por cero, página no presente, instrucción inválida) | el programa, a propósito (`syscall`) |
| Momento | asíncrona: en cualquier instrucción | sincrónica: en la instrucción culpable | sincrónica: donde el programa la pone |
| Al volver | se reanuda la instrucción interrumpida (nunca se ejecutó a medias) | según el tipo: se **reintenta** la misma (fallo de página tras traer la página), se **continúa** en la siguiente (*trap*, como un `int3` de depuración), o no se vuelve (*abort*: error de hardware) | se continúa en la instrucción siguiente, con el resultado en un registro |
| Ejemplo en Linux | `/proc/interrupts` | `SIGSEGV`, `SIGFPE`, fallo de página, `SIGILL` | `strace` |

**Qué hace la CPU en x86-64 cuando ocurre cualquiera de los tres**, en orden:

1. Termina (o aborta limpiamente) la instrucción actual. Las interrupciones externas se atienden solo entre instrucciones; una instrucción nunca queda a medias.
2. Busca el manejador: para interrupciones y excepciones, en la **IDT** (*Interrupt Descriptor Table*, 256 entradas; las 32 primeras reservadas para excepciones: 0 división, 6 instrucción inválida, 13 protección general, 14 fallo de página...). El número de vector lo da la propia excepción o el controlador de interrupciones (APIC) para las externas. Para `syscall`, no pasa por la IDT: salta directamente a la dirección guardada en el registro `MSR_LSTAR`, que es más rápido.
3. Cambia a **anillo 0** (modo kernel) si venía de usuario, y cambia a la pila del kernel (desde la TSS o, con `syscall`, el kernel la cambia manualmente en su primera instrucción).
4. Apila `SS, RSP, RFLAGS, CS, RIP` (y un código de error en algunas excepciones; el fallo de página además deja la dirección culpable en `CR2`). Para `syscall`, guarda `RIP` en `RCX` y `RFLAGS` en `R11` en lugar de apilar.
5. Salta al manejador. En Linux, `entry_64.S` guarda el resto de registros, llama a la función C correspondiente (`do_page_fault`, el `irq_handler` del dispositivo, o `sys_read` según el número en `rax`), y vuelve con `iretq` (interrupciones/excepciones) o `sysret` (llamadas).

Todo eso cuesta entre 100 y 1000+ ns según la CPU y las mitigaciones (KPTI cambia tablas de páginas en cada entrada al kernel, por Meltdown).

**Por qué importa distinguirlos cuando depuras:**

- Una **interrupción** es inocente respecto a tu código: si tu programa va lento y `perf` muestra tiempo en manejadores de IRQ o en `ksoftirqd`, el problema es el dispositivo o su controlador (una NIC a 10 Gb/s sin coalescencia de interrupciones puede generar un millón por segundo). `/proc/interrupts` muestra cuántas y en qué núcleo; `irqbalance` o afinidad manual (`/proc/irq/N/smp_affinity`) las reparten.
- Una **excepción** señala tu código (o datos): `SIGSEGV` es un fallo de página que el kernel no pudo resolver (dirección sin mapeo o sin permiso); `SIGFPE`, división entera por cero (no flotante: esa da `inf`/`NaN` salvo que actives trampas); `SIGILL`, instrucción que esta CPU no tiene (binario compilado con `-march=native` en otra máquina) o un salto a basura; `SIGBUS`, acceso no alineado en arquitecturas estrictas o `mmap` de un archivo más allá de su fin.
- Los **fallos de página resueltos** son excepciones que no ves: miles por segundo son normales (`perf stat -e page-faults`). Solo los *mayores* (que leen de disco) cuestan.
- Las **llamadas al sistema** son el coste que controlas: `strace -c` las cuenta; menos y más grandes es siempre el camino.

Un detalle que une los tres: el **manejador de señales** de tu programa (`sigaction`) corre en modo usuario *después* de que el kernel haya atendido la excepción; cuando tu `SIGSEGV` handler imprime la dirección culpable (`siginfo->si_addr`), ese valor viene de `CR2` que el kernel copió en el paso 4. Y `gdb` captura las excepciones **antes** que tu manejador porque usa `ptrace`, que el kernel consulta en el mismo camino de entrega de la señal.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Para qué sirve `perf annotate` y cómo encuentro la instrucción exacta que hace lento un bucle?"},
            {
                "role": "assistant",
                "content": """`perf annotate` muestra el ensamblador de una función con, al lado de cada instrucción, el **porcentaje de muestras** que cayeron en ella. Es la herramienta para pasar de «esta función es lenta» a «esta instrucción es la que espera». Con dos salvedades que hay que conocer para no leerlo mal.

**Flujo completo:**

```bash
gcc -O2 -g -fno-omit-frame-pointer -o programa programa.c     # -g para intercalar el C; -O2 porque medir -O0 no sirve
perf record -e cycles:u -F 5000 ./programa                     # :u = solo espacio de usuario; -F frecuencia de muestreo
perf report --no-children --sort sym                           # qué funciones; apunta la caliente
perf annotate --stdio -s funcion_caliente | less               # o interactivo: perf report, Enter sobre la función, "a"
```

En la salida, cada línea es `porcentaje : dirección : instrucción`, y con `-g` las líneas del C aparecen intercaladas antes de las instrucciones que generaron. Busca las instrucciones con los porcentajes altos.

**Salvedad 1: el «skid».** La muestra se atribuye a la instrucción **siguiente** a la que de verdad causó la espera, a veces dos o tres más allá, porque la CPU registra la interrupción del contador un poco después del evento. Así, si ves un 40 % en un `add rax, rdx` inofensivo justo después de un `mov rdx, [rbx+8]`, la lenta es la **carga de memoria** anterior: el `add` solo está esperando su operando. Regla: cuando una instrucción barata aparece caliente, mira la carga o la división justo antes. Con eventos precisos (`cycles:pp` o `cycles:ppp` en Intel con PEBS, o `-e cpu/event=.../p`) el skid se reduce a 0-1 instrucción.

**Salvedad 2: fuera de orden.** El tiempo no «pertenece» a una instrucción; el pipeline tiene cientos en vuelo y la muestra cae donde esté el *retire* bloqueado. Lo que `perf annotate` te da es dónde se **retira** el tiempo: casi siempre la instrucción que consume el resultado de una espera larga. Es suficiente para localizar la causa en el 90 % de los casos.

**Cómo leer lo que encuentres:**

- **Caliente en un `mov` desde memoria** (o en la instrucción siguiente): fallo de caché. Confirma con `perf stat -e L1-dcache-load-misses,LLC-load-misses` o con `perf record -e mem_load_retired.l3_miss:pp` para muestrear solo los accesos que fallaron en L3 y ver qué línea de C los produce. Arreglo: patrón de acceso, estructura de datos más compacta, *prefetch*.
- **Caliente en un `div`/`idiv`**: la división entera cuesta 20-90 ciclos. Si el divisor es constante el compilador ya la convirtió en multiplicación; si no, replantea (dividir una vez fuera del bucle, potencias de 2 con desplazamiento, aritmética de punto fijo).
- **Caliente en un `cmp`/`test` seguido de salto**: fallos de predicción. Confirma con `perf stat -e branch-misses` y el porcentaje; arreglo: sin ramas (`cmov`), ordenar datos, vectorizar.
- **Caliente en `call`/`ret`** o en el prólogo de una función diminuta: no se insertó en línea (`-fopt-info-inline-missed`).
- **Repartido uniformemente** por todo el cuerpo del bucle: no hay una espera dominante; el bucle está limitado por el **número de instrucciones** o por un puerto saturado. Entonces el camino es reducir trabajo (algoritmo), vectorizar, o `llvm-mca` para ver qué puerto satura.
- **Caliente en una instrucción `lock`** o en accesos a una variable compartida: contención o *false sharing*; `perf c2c`.

**Dos complementos que ahorran tiempo:**

- `perf annotate` sobre código con **inlining** mezcla varias funciones de origen en una; las líneas de C intercaladas indican de qué archivo vienen. `--inline` en `perf report` muestra la cadena.
- Para una vista de **qué espera el pipeline** en lugar de dónde, el análisis *top-down*: `perf stat --topdown` (Intel) o `perf stat -M TopdownL1`, que reparte los ciclos en *frontend bound*, *backend bound* (memoria o cálculo), *bad speculation* y *retiring*. Te dice la **clase** de problema antes de buscar la instrucción, y evita perseguir un `mov` cuando el problema era la caché de instrucciones.

Comprueba el arreglo igual que el diagnóstico: mismo `perf record`, mismo `perf annotate`; el porcentaje de la instrucción culpable debe bajar y el tiempo total con él. Si el porcentaje se mueve a otra instrucción y el total no cambia, no era esa: el *skid* te había engañado y la causa está una instrucción más arriba.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo un microcontrolador de 8 bits y otro ARM Cortex-M4 de 32 bits. ¿Qué cambia 'por dentro' para que uno sea tanto más rápido que el otro al mismo reloj?"},
            {
                "role": "assistant",
                "content": """Al mismo reloj, la diferencia está en **cuánto trabajo hace cada ciclo** y en **cuántos ciclos necesita cada cosa que tu código hace**. Comparando un AVR típico (ATmega, 8 bits, 16-20 MHz) con un Cortex-M4 (32 bits, 100-180 MHz, pero supongamos el mismo reloj):

**1. Anchura de datos.** Sumar dos `int32_t` en el AVR son 4 instrucciones (`add`, `adc`, `adc`, `adc`) más mover 8 bytes entre registros; en el M4, una. Multiplicar 32×32→32: el AVR tiene multiplicador 8×8 (2 ciclos) y necesita unas 15-20 instrucciones; el M4, `mul` en 1 ciclo. Un `float`: el AVR lo emula por software en cientos de ciclos; el M4 **con FPU** (M4F) lo hace en 1-3 ciclos. Un `uint8_t` cuesta parecido en ambos; en cuanto tus variables son de 16 o 32 bits o flotantes, el AVR pierde por 4-50×.

**2. Pipeline y memoria.** El AVR es una arquitectura Harvard sencilla con pipeline de 2 etapas: la mayoría de instrucciones son 1 ciclo, lo cual está bien, pero un `ld`/`st` a SRAM son 2 y un salto tomado 2. El M4 tiene pipeline de 3 etapas con predicción de salto básica, bus Harvard con buses separados para instrucciones y datos (puede cargar una instrucción y un dato en el mismo ciclo), y una unidad de carga/almacenamiento que solapa accesos. Resultado: a igual número de instrucciones, el M4 consigue casi 1 instrucción/ciclo sostenida; el AVR, 0,6-0,8.

**3. Registros y modos de direccionamiento.** El AVR tiene 32 registros de 8 bits (16 utilizables para la mayoría de operaciones inmediatas) y tres pares de punteros (X, Y, Z); un `struct` con varios campos de 16 bits se accede con bastante ir y venir. El M4 tiene 13 registros de 32 bits de uso general, direccionamiento base+desplazamiento+índice escalado, `ldm`/`stm` para mover varios registros de golpe, y carga/almacenamiento con pre/post-incremento. El compilador genera 2-4× menos instrucciones para el mismo C.

**4. Instrucciones especializadas (DSP).** El M4 tiene SIMD de 16 bits (dos operaciones por instrucción), multiplicación-acumulación con saturación (`smlad`, `qadd`), rotaciones y manipulación de bits (`ubfx`, `clz`, `rbit`). Un filtro FIR o una FFT van 10-100× más rápido que en el AVR y hay bibliotecas (CMSIS-DSP) que los explotan.

**5. Interrupciones.** El AVR guarda poco contexto por hardware (solo el PC); el compilador apila todos los registros que usa el manejador, 20-40 ciclos de entrada. El M4 apila 8 registros por hardware en ~12 ciclos, con *tail-chaining* (de una interrupción a la siguiente sin desapilar) y *late arrival*; la latencia es más predecible y el manejador empieza a trabajar antes.

**Dónde el AVR no está en desventaja**: código que hace E/S de bits (`PORTB |= (1 << 3)` es 1 instrucción `sbi` en AVR; en el M4 son 2-3 con el bit-banding o carga-modifica-almacena), consumo en reposo (según el chip), y determinismo total (sin caché, sin predicción: cada instrucción tarda lo que dice la tabla). Para encender LED, leer botones y hablar por UART, los dos sobran; para procesar audio, controlar un motor con PID en coma flotante o mover una pantalla, el M4 lo hace cómodamente y el AVR no llega.

**Compruébalo tú** con el mismo código en ambos: compila una función de prueba (un filtro, una suma de 32 bits sobre un array) con `avr-gcc -O2 -S -mmcu=atmega328p` y con `arm-none-eabi-gcc -O2 -S -mcpu=cortex-m4 -mthumb`, y cuenta instrucciones. Luego, en el hardware, mide con un contador de ciclos: en el M4 está integrado (`DWT->CYCCNT`, 32 bits, lectura de 1 instrucción); en el AVR, un temporizador de 16 bits antes y después. La relación de ciclos para código de 32 bits o flotante estará entre 5 y 30; para código de bytes y E/S, cerca de 1.""",
            },
        ]
    },
]
