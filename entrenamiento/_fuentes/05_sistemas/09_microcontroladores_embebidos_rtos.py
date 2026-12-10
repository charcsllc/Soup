"""05_sistemas/09: microcontroladores, sistemas embebidos y RTOS (interrupciones, DMA, periféricos, FreeRTOS, bajo consumo, depuración, bootloaders)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Mi variable global que modifico en una interrupción no se actualiza en el bucle principal. Le he puesto volatile y a veces funciona, a veces no. STM32 con GCC -O2."},
            {
                "role": "assistant",
                "content": """`volatile` resuelve **la mitad** del problema (el compilador no cachea la variable en un registro), pero no la otra mitad: la **atomicidad**. Si la variable es de más de 32 bits, o si el bucle principal hace una operación de leer-modificar-escribir sobre ella, la interrupción puede entrar **entre** la lectura y la escritura, y el resultado se pierde o se lee a medias. «A veces funciona» es la firma exacta de una carrera.

**Caso 1: variable de 64 bits o `struct` (lectura desgarrada).** En un Cortex-M de 32 bits, leer un `uint64_t` son dos instrucciones `ldr`. Si la ISR escribe entre las dos, lees la mitad vieja y la mitad nueva:

```c
volatile uint64_t ticks_us;           // escrita en la ISR del temporizador

uint64_t leer_ticks(void) {
    uint64_t a, b;
    do { a = ticks_us; b = ticks_us; } while (a != b);   // lectura repetida hasta que sea coherente
    return a;
}
// o, más simple y determinista: deshabilitar la interrupción durante la copia
uint64_t leer_ticks_critico(void) {
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    uint64_t v = ticks_us;
    __set_PRIMASK(primask);           // restaurar, no habilitar a ciegas: quien nos llamó pudo tenerlas deshabilitadas
    return v;
}
```

**Caso 2: leer-modificar-escribir desde los dos lados (contador, banderas).** `contador++` en el bucle y `contador++` en la ISR, o `flags &= ~BIT` en el bucle y `flags |= BIT` en la ISR: cada uno es `ldr / add / str`; si la ISR entra tras el `ldr` del bucle, el `str` del bucle sobrescribe lo que la ISR hizo. `volatile` no lo impide. Soluciones, de mejor a peor:

1. **Diseñar para que solo un lado escriba**: la ISR escribe, el bucle solo lee (y viceversa). Un contador de eventos que la ISR incrementa y el bucle lee y **recuerda el último valor leído** (en vez de ponerlo a cero) elimina la carrera sin sección crítica. Para pasar datos, una cola circular de un productor y un consumidor con índices separados (cada índice lo escribe un solo lado): es seguro sin desactivar nada si los índices son de 32 bits.
2. **Atómicos de C11**: `atomic_fetch_add(&contador, 1)` y `atomic_fetch_or(&flags, BIT)`: en Cortex-M3/M4/M7 el compilador genera `ldrex/strex` (bucle de reintento); en M0/M0+ (sin `ldrex`) genera una llamada a una función de libatomic que desactiva interrupciones, lo que también vale.
3. **Sección crítica**: `__disable_irq()` / restaurar PRIMASK alrededor de la operación en el bucle principal. Corta y rara: cada microsegundo con interrupciones desactivadas es *jitter* para todo lo demás. Con FreeRTOS, `taskENTER_CRITICAL()`; o mejor, `taskENTER_CRITICAL_FROM_ISR` solo si de verdad hace falta en la ISR, que normalmente no.
4. **Instrucciones de bit-banding** o los registros `BSRR` del GPIO: para banderas de hardware, escribir un bit sin leer-modificar-escribir.

**Caso 3: el compilador reordena alrededor de `volatile`.** `volatile` ordena los accesos a variables `volatile` entre sí, pero no respecto a las **no** `volatile`. Si la ISR escribe un búfer (no volátil) y luego pone `listo = 1` (volátil), el compilador puede adelantar `listo = 1` antes de terminar el búfer, y el bucle verá `listo` con el búfer a medias. Arreglo: barrera de compilador y de memoria entre ambas: `__DMB()` (o `atomic_signal_fence(memory_order_seq_cst)`) tras escribir el búfer y antes de la bandera; y lo simétrico al leer. Los atómicos de C11 con `memory_order_release`/`acquire` lo hacen bien y portable.

**Caso 4: lo que no es una carrera pero lo parece**: la variable está en una sección que el *linker script* no inicializa, está en caché (Cortex-M7 con D-Cache y DMA: `SCB_CleanInvalidateDCache` antes/después), o la ISR nunca se ejecuta porque la prioridad o el `NVIC_EnableIRQ` falta; un `volatile` de más no arregla nada de eso. Un contador de entradas en la ISR, incrementado al principio y leído en el depurador, descarta lo último en un minuto.

**Comprobarlo**: haz que el bucle principal lea en un bucle apretado mientras la ISR dispara a frecuencia alta (10-100 kHz) durante unos segundos y compara el total: con la versión original perderás incrementos (unos pocos por millón si la ventana es de 2-3 instrucciones); con atómicos o un solo escritor, cero. Y mira el ensamblador (`arm-none-eabi-objdump -d`) del `contador++`: tres instrucciones separadas es la prueba de que no era atómico.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué debe y no debe hacer una ISR? Tengo una rutina de interrupción de UART que procesa el mensaje entero y a veces pierdo bytes."},
            {
                "role": "assistant",
                "content": """Una ISR debe hacer **lo mínimo que el hardware exige en ese instante** y delegar el resto. Si procesas el mensaje entero dentro de la ISR de recepción, mientras procesas el byte N el byte N+1 llega al registro de datos de la UART, y si tardas más que un tiempo de byte (87 µs a 115200 baudios) el byte N+2 **sobrescribe** el N+1 antes de que lo leas: *overrun* (`ORE` en el registro de estado del STM32) y bytes perdidos. Eso es lo que te pasa.

**Lo que sí hace una ISR**:

- Leer el dato o el estado del periférico y **limpiar la bandera** de interrupción (si no, reentra inmediatamente).
- Guardar el dato en un **búfer** (cola circular) y, como mucho, actualizar un contador o una bandera.
- Decidir algo que no pueda esperar: parar un motor por sobrecorriente, cambiar un pin.
- Si hay RTOS: notificar a una tarea (`vTaskNotifyGiveFromISR`, `xQueueSendFromISR`) y pedir el cambio de contexto (`portYIELD_FROM_ISR`).

**Lo que no hace**:

- Analizar protocolos, `printf`, `malloc`, `strtok`, cálculos en coma flotante largos, escribir en flash, esperar a nada (`while (!flag)`, `HAL_Delay`).
- Llamar a funciones que no son seguras desde ISR (en FreeRTOS, solo las que acaban en `FromISR`; en HAL de ST, nada que use `HAL_Delay` ni bloqueos).
- Tardar más de unos **microsegundos**; como regla, una ISR de UART debería estar bajo 1-2 µs; las de control de motor, bajo 10-20 % del periodo de PWM.
- Ser reentrante sin querer: no habilites interrupciones dentro de la ISR salvo que sepas por qué.

**El patrón correcto para tu UART** (STM32 con registros; la idea es idéntica con cualquier micro):

```c
#define RX_TAM 256                       /* potencia de 2 para enmascarar sin división */
static volatile uint8_t  rx_buf[RX_TAM];
static volatile uint16_t rx_cabeza;      /* solo la escribe la ISR */
static volatile uint16_t rx_cola;        /* solo la escribe el consumidor */
static volatile uint32_t rx_overrun, rx_lleno;

void USART2_IRQHandler(void) {
    uint32_t isr = USART2->ISR;
    if (isr & USART_ISR_ORE) {           /* overrun: contar y limpiar, no bloquear */
        USART2->ICR = USART_ICR_ORECF;
        rx_overrun++;
    }
    if (isr & USART_ISR_RXNE) {
        uint8_t b = (uint8_t)USART2->RDR;              /* leer RDR limpia RXNE */
        uint16_t sig = (rx_cabeza + 1) & (RX_TAM - 1);
        if (sig != rx_cola) { rx_buf[rx_cabeza] = b; rx_cabeza = sig; }
        else rx_lleno++;                                /* el consumidor no da abasto: contar, no bloquear */
    }
}

/* En el bucle principal o en una tarea: consumir y parsear sin prisa */
int uart_leer_byte(uint8_t *b) {
    if (rx_cola == rx_cabeza) return 0;
    *b = rx_buf[rx_cola];
    rx_cola = (rx_cola + 1) & (RX_TAM - 1);
    return 1;
}
```

La cola de un productor (ISR) y un consumidor (bucle) con índices separados es segura **sin** desactivar interrupciones: cada índice lo escribe un solo lado y las lecturas de 16 bits son atómicas en Cortex-M. El parser corre en el bucle principal, puede tardar lo que quiera, y los bytes se acumulan en el búfer mientras tanto. Si el parser es más lento que el flujo **medio** de datos, el búfer se llena y `rx_lleno` sube: eso te dice que el problema es el consumidor, no la ISR.

**Mejor todavía: DMA.** La UART escribe en un búfer circular por DMA sin que la CPU toque nada byte a byte; la interrupción de *idle line* (`USART_ISR_IDLE`) o de medio/lleno del DMA avisa de que hay un bloque; el bucle lee desde la posición del DMA (`DMA_CNDTR`) hasta donde iba. Con esto, a 1-3 Mbaud no pierdes nada y la CPU se entera por paquete, no por byte. Es el modo que usa `HAL_UARTEx_ReceiveToIdle_DMA` de ST.

**Cómo medir que una ISR está bien**: pon un pin a 1 al entrar y a 0 al salir (una instrucción `BSRR` cada uno) y mira con el osciloscopio o analizador lógico: la anchura es su duración, la frecuencia su carga. Y cuenta los `ORE`: deben ser **cero** durante horas; cada uno es un byte perdido. Si tras mover el procesado al bucle siguen apareciendo, hay otra ISR de prioridad igual o mayor que tarda más que un tiempo de byte (una de I²C bloqueante o una de SysTick con trabajo), y la solución es la misma regla aplicada a esa otra.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cuándo necesito un RTOS y cuándo me basta un bucle principal con máquina de estados? Mi firmware tiene UART, sensores por I2C, un display y una conexión BLE."},
            {
                "role": "assistant",
                "content": """Con cuatro actividades independientes, una de ellas una pila BLE (que ya trae su propio planificador o exige un RTOS), lo más sensato es **un RTOS** (FreeRTOS, Zephyr, o el que la pila BLE imponga). Pero la regla general es otra: un RTOS no se necesita por el número de cosas, sino por si alguna de ellas **tiene que esperar** sin bloquear a las demás y por si tienes **plazos distintos** que respetar.

**El bucle principal con máquinas de estado (superloop)** funciona bien cuando todo cabe en «no bloquear nunca»: cada módulo tiene una función `tick()` que mira si hay algo que hacer, lo hace en microsegundos o pocos milisegundos y vuelve; el tiempo lo lleva un temporizador; las E/S van por interrupción o DMA con búferes. Es determinista, sin cambios de contexto ni pilas separadas, cabe en 2 KB de RAM, y se depura con un pin y un osciloscopio. Sus límites aparecen cuando:

- Una actividad necesita **esperar** en medio de una secuencia (enviar comando I²C, esperar 10 ms, leer, repetir) y escribirla como máquina de estados la convierte en 15 estados ilegibles, o cuando una biblioteca externa **bloquea** (la mayoría de pilas BLE, TCP/IP, sistemas de archivos, drivers de pantalla con `delay`).
- Hay una tarea **larga** (renderizar el display: 20-50 ms; procesar una trama de 500 bytes) que no se puede trocear y otra con **plazo corto** (responder a un comando BLE en < 10 ms): en un superloop, la larga retrasa a la corta.
- El código crece y varias personas lo tocan: en un superloop, cualquier módulo que tarde de más rompe el *timing* de todos, y nadie lo nota hasta producción.

**El RTOS** da **tareas con pilas propias** que pueden bloquear (esperar en una cola, un semáforo, un `vTaskDelay`) sin parar a las demás, **prioridades** (la tarea BLE con prioridad alta interrumpe el renderizado), y **primitivas** (colas, mutex, notificaciones) para comunicarlas de forma segura. A cambio: 1-2 KB de RAM por tarea (su pila) más el *kernel* (4-10 KB), cambios de contexto (1-3 µs en Cortex-M4), y una clase nueva de bugs (prioridades invertidas, *deadlocks*, desbordamientos de pila, llamadas no seguras desde ISR) que hay que saber evitar.

**Tu caso, con RTOS**, el reparto que funciona:

| Tarea | Prioridad | Bloquea en | Pila |
|---|---|---|---|
| BLE (la pila del fabricante) | alta (la que exija la pila) | sus propios eventos | la que diga el fabricante (2-4 KB) |
| Comandos UART | media | cola de bytes/líneas que llena la ISR o el DMA | 1 KB |
| Sensores I²C | media-baja | `vTaskDelay` periódico (cada 100 ms) y el semáforo del DMA de I²C | 1 KB |
| Display | baja | notificación de «hay cambios» + `vTaskDelayUntil` a 20-30 Hz | 1,5-2 KB (si hay renderizado con fuentes) |
| Idle / bajo consumo | la mínima | `tickless idle` y `WFI` | del kernel |

Reglas que evitan los bugs típicos:

1. **Una tarea por recurso compartido serializado**: el bus I²C lo toca **solo** la tarea de sensores (o se protege con un mutex si varias lo necesitan); el display, solo su tarea; las demás le mandan **mensajes** (cola con `struct` pequeños), nunca escriben en su búfer.
2. **ISR mínimas** que empujan a colas o notifican tareas; el trabajo en la tarea.
3. **Pilas dimensionadas y vigiladas**: `uxTaskGetStackHighWaterMark` en desarrollo, `configCHECK_FOR_STACK_OVERFLOW = 2`, y 30 % de margen. El desbordamiento de pila es el bug número uno con RTOS en micros pequeños.
4. **Mutex con herencia de prioridad** (los de FreeRTOS la tienen; los semáforos binarios no) para recursos compartidos entre prioridades distintas.
5. **Sin bloqueos largos con prioridad alta**: la tarea BLE no debe esperar al display; si necesita algo del display, lo pide por cola y sigue.
6. **Temporizadores de software** (`xTimerCreate`) para cosas periódicas breves sin tarea propia; pero su *callback* corre en la tarea del temporizador, y no debe bloquear.

**Alternativa intermedia** si la pila BLE lo permite (algunas corren en un coprocesador o con su propio planificador cooperativo, como las de Nordic con SoftDevice o el *event loop* de ESP-IDF, que ya es FreeRTOS): un superloop **con un planificador cooperativo** (tareas que ceden explícitamente, o *protothreads*/corrutinas) resuelve el problema de las esperas sin preempción ni pilas separadas. Vale para equipos muy pequeños; en cuanto hay una actividad de 20 ms y un plazo de 5 ms, se queda corto.

**Cómo decidir en cinco minutos**: lista cada actividad con su **peor tiempo de ejecución** sin trocear y su **plazo** máximo de respuesta. Si para todas `peor_tiempo_de_la_más_larga < plazo_de_la_más_exigente`, el superloop sirve y es más simple. Si no, o si alguna biblioteca bloquea, RTOS. Con BLE y un display, casi siempre es lo segundo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi tarea de FreeRTOS se cuelga en un HardFault aleatorio. ¿Cómo lo depuro? Tengo un ST-Link y GDB."},
            {
                "role": "assistant",
                "content": """Un HardFault en Cortex-M deja **toda la información** que necesitas en registros, pero el manejador por defecto (`while (1);`) la tira. El método, en orden:

**1. Un manejador de HardFault que capture el contexto.** Al entrar en una excepción, el núcleo apila automáticamente `r0-r3, r12, lr, pc, xpsr` en la pila que estaba activa (MSP o PSP: con FreeRTOS, las tareas usan PSP). El manejador tiene que averiguar cuál era y pasarle el puntero a una función en C:

```c
__attribute__((naked)) void HardFault_Handler(void) {
    __asm volatile (
        "tst lr, #4            \\n"   /* bit 2 de EXC_RETURN: 0 = MSP, 1 = PSP */
        "ite eq                \\n"
        "mrseq r0, msp         \\n"
        "mrsne r0, psp         \\n"
        "b hardfault_c         \\n"
    );
}

void hardfault_c(uint32_t *sp) {
    volatile uint32_t r0 = sp[0], r1 = sp[1], r2 = sp[2], r3 = sp[3];
    volatile uint32_t r12 = sp[4], lr = sp[5], pc = sp[6], psr = sp[7];
    volatile uint32_t cfsr  = SCB->CFSR;    /* causa: MemManage / BusFault / UsageFault, por bits */
    volatile uint32_t hfsr  = SCB->HFSR;    /* FORCED = escalado desde otro fallo; VECTTBL = tabla de vectores mala */
    volatile uint32_t mmfar = SCB->MMFAR;   /* dirección del fallo de memoria, válida si CFSR.MMARVALID */
    volatile uint32_t bfar  = SCB->BFAR;    /* dirección del BusFault, válida si CFSR.BFARVALID */
    /* opcional: guardar todo en RAM no inicializada (sección .noinit) y reiniciar, para leerlo tras el reset */
    __asm volatile ("bkpt #0");             /* parar aquí si hay depurador */
    while (1);
}
```

Con el depurador parado en `bkpt`, mira `pc` (la instrucción que falló), `lr` (quién la llamó) y `cfsr`. Los bits de `CFSR` que más aparecen:

| Bit | Nombre | Significa |
|---|---|---|
| `IACCVIOL` / `IBUSERR` | fallo al **traer la instrucción** | salto a una dirección inválida: puntero a función corrupto, **pila desbordada** que pisó una dirección de retorno, tabla de vectores mal |
| `DACCVIOL` / `PRECISERR` | acceso a datos inválido, con `MMFAR`/`BFAR` válido | puntero nulo o basura (`BFAR` = la dirección), acceso a periférico sin reloj habilitado (`RCC`), acceso fuera de RAM |
| `IMPRECISERR` | BusFault **impreciso** | una escritura a dirección mala que el núcleo no pudo asociar al `pc` (escrituras en búfer); `pc` apunta unas instrucciones después. Para hacerlo preciso en depuración: `SCB->ACTLR |= SCB_ACTLR_DISDEFWBUF_Msk` |
| `UNALIGNED` | acceso no alineado | `ldrd`/`strd` o acceso a `uint32_t` por un puntero a `char` desalineado; o `-munaligned-access` desactivado |
| `INVSTATE` | estado inválido | salto a una dirección con el bit 0 a cero (modo ARM en un núcleo solo Thumb): puntero a función corrupto o `-1` |
| `DIVBYZERO` | división por cero | solo si `SCB->CCR.DIV_0_TRP` está activado (actívalo en depuración) |
| `NOCP` | coprocesador no disponible | instrucción FPU con la FPU apagada (`SCB->CPACR` sin habilitar, o el contexto FPU no guardado en el cambio de tarea) |
| `STKERR` / `MSTKERR` | fallo **al apilar** la excepción | la pila de la tarea estaba ya fuera de la RAM: desbordamiento de pila casi seguro |

**2. En GDB, lo que acorta todo**:

```
(gdb) p/x *(uint32_t[8]*)$r0        # el contexto apilado, si entraste en hardfault_c con sp en r0
(gdb) info symbol 0x08004a3c        # qué función hay en pc
(gdb) list *0x08004a3c              # la línea de C
(gdb) p/x $cfsr                     # con el .svd cargado o el plugin de Cortex-Debug; si no, x/wx 0xE000ED28
(gdb) x/16wx $psp                   # la pila de la tarea
```

Si `pc` apunta a basura (`0x0`, `0xFFFFFFFE`, una dirección de RAM), `lr` tampoco sirve: mira la **pila de la tarea** hacia arriba buscando direcciones de flash (`0x080xxxxx`) para reconstruir quién estaba ejecutándose. Con `configRECORD_STACK_HIGH_ADDRESS` y el plugin de FreeRTOS para GDB (o `info threads` con el *awareness* de FreeRTOS en OpenOCD: `-rtos FreeRTOS` en el `.cfg`), puedes cambiar de tarea en el depurador y ver la pila de cada una.

**3. Las causas en orden de frecuencia con FreeRTOS**:

1. **Desbordamiento de pila de una tarea** (el 60 %): activa `configCHECK_FOR_STACK_OVERFLOW = 2` y define `vApplicationStackOverflowHook` con un `bkpt`; mira `uxTaskGetStackHighWaterMark` de cada tarea; dobla la pila de la sospechosa para confirmar. `printf` con `%f`, `sprintf`, funciones de la HAL con búferes locales y recursión son los grandes consumidores.
2. **Llamada no segura desde ISR**: `xQueueSend` en vez de `xQueueSendFromISR`, o una API con prioridad de interrupción por encima de `configMAX_SYSCALL_INTERRUPT_PRIORITY` (en STM32, prioridad numérica **menor** que ese valor): activa `configASSERT` (con un `bkpt` dentro); FreeRTOS lo detecta y para ahí en vez de corromper.
3. **Uso de un objeto no creado** (cola `NULL` porque `xQueueCreate` falló por falta de heap): `configASSERT` lo caza; vigila `xPortGetFreeHeapSize` y define `vApplicationMallocFailedHook`.
4. **Acceso a un periférico sin reloj**, o DMA escribiendo en un búfer de pila que ya no existe (la tarea devolvió mientras el DMA seguía): `BFAR` apunta al periférico o a la pila.
5. **FPU y cambio de contexto**: con `-mfloat-abi=hard` FreeRTOS debe compilarse con el puerto `ARM_CM4F`, no `ARM_CM3`; si no, el contexto de la FPU no se guarda y los `float` se corrompen entre tareas (y a veces `NOCP`).
6. **Carrera** sobre un puntero o una estructura compartida sin mutex: el puntero se lee a medias → `DACCVIOL` con `MMFAR`/`BFAR` «casi» válido.

**4. Para los fallos que solo ocurren a las 3 de la mañana sin depurador**: guarda el contexto del fallo en una zona de RAM `.noinit` más un número mágico, reinicia con `NVIC_SystemReset()`, y en el arranque siguiente, si el mágico está, vuelca el registro por UART o lo guarda en flash y lo envía por BLE/red. Un `pc`, un `lr`, el `cfsr` y el nombre de la tarea (`pcTaskGetName(NULL)` en el momento del fallo) resuelven la inmensa mayoría sin necesidad de reproducirlo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de firmware embebido. Das soluciones concretas, con código mínimo correcto y la forma de verificarlo en hardware."},
            {"role": "user", "content": "¿Cómo diseño un dispositivo con batería de botón que dure años? Un sensor que mide cada minuto y envía por radio cada hora."},
            {
                "role": "assistant",
                "content": """Para años con una CR2032 (220-230 mAh útiles, ~3 µA de media para 8 años) la regla es una: **el consumo lo decide lo que el equipo hace cuando no hace nada**. El micro en modo profundo debe estar en 1-3 µA, y todo lo demás **apagado de verdad**, no «en reposo».

**1. Presupuesto de energía**, que es lo primero que se hace y lo último que se cree. Carga media = suma de (corriente × tiempo) de cada estado, dividida por el periodo:

| Estado | Corriente | Duración | Veces/hora | Carga por hora |
|---|---|---|---|---|
| Sueño profundo (micro + RTC + fugas) | 2 µA | ~3600 s | | 7,2 mAs |
| Despertar, arrancar reloj, estabilizar | 3 mA | 2 ms | 60 | 0,36 mAs |
| Encender sensor, medir, apagar | 1,5 mA (sensor) + 3 mA (micro) | 20 ms | 60 | 5,4 mAs |
| Radio TX (1 paquete, +0 dBm) | 10 mA | 5 ms | 1 | 0,05 mAs |
| Radio RX de confirmación | 6 mA | 20 ms | 1 | 0,12 mAs |
| **Total** | | | | **13,1 mAs/h = 3,6 µA de media** |

220 mAh / 3,6 µA ≈ **61 000 h ≈ 7 años**. Fíjate en lo que domina: **el sueño** (55 %) y **la medida** (41 %), no la radio. Dos conclusiones: cada microamperio de sueño vale un año, y cada milisegundo con el sensor encendido cuenta más que la transmisión.

**2. El micro**: uno con modo *stop/standby* con RTC activo en ≤ 1-2 µA (hay familias enteras diseñadas para esto: STM32L0/L4/U5, EFM32, nRF52 en System OFF/ON con RTC, MSP430, SAML). Lo que lo consume de más:

- **Fugas por los pines**: un pin configurado como entrada flotante consume decenas de µA oscilando; un *pull-up* contra un sensor apagado, otros tantos. Al dormir: todos los pines no usados como **salida baja** o **entrada analógica** (desconecta el *buffer* de entrada), y los que van al sensor en el estado que no circule corriente a través del sensor apagado.
- **Periféricos con reloj**: apagar todos salvo el RTC (que va con el cristal de 32 kHz, ~0,3-0,5 µA). El *debugger* conectado (SWD) sube el consumo a mA: mide siempre con el depurador **desconectado** y el pin `SWCLK` sin *pull*.
- **Brown-out detector y regulador interno** en modo de bajo consumo; el BOR completo vale 10-20 µA en algunos chips.
- **Despertar rápido**: el tiempo de arrancar el oscilador principal y el regulador (10 µs a 2 ms según chip y configuración) es consumo a 2-5 mA; elige un chip con *wake-up* rápido y usa el oscilador interno (MSI/HSI) para la medida, no el cristal de alta frecuencia, que tarda ms en estabilizar.

**3. El sensor**: con un **MOSFET** (canal P, o un pin del micro si consume < 10-20 mA) se apaga **del todo**; el modo *sleep* del propio sensor suele dejar 0,5-5 µA, que son años. Secuencia: encender → esperar su tiempo de arranque (lee la hoja de datos: 2-50 ms; es el coste principal) → medir → apagar. Prefiere sensores con arranque rápido y medida corta aunque consuman más mientras están encendidos: 5 mA durante 2 ms (10 µAs) es mejor que 0,5 mA durante 100 ms (50 µAs).

**4. La radio**: el consumo está en el **tiempo encendida**, no en la potencia. Paquetes cortos, sin preámbulos largos, sin esperar confirmaciones que no necesites, y sin **escuchar**: un receptor encendido consume lo mismo que transmitir, y un protocolo que escucha 100 ms cada minuto gasta 10 mA · 0,1 s · 60 = 60 mAs/h, cinco veces todo tu presupuesto. Protocolos pensados para esto: BLE *advertising* sin conexión (un paquete de 30 bytes cada hora son µAs), LoRa clase A (transmite y escucha solo dos ventanas cortas después), Zigbee/Thread *sleepy end device*. **Agrupar**: enviar las 60 medidas en un paquete por hora en vez de una por minuto reduce 60× la energía de radio, y es lo que has planteado; bien.

**5. La pila**: una CR2032 tiene **resistencia interna de 10-40 Ω** (más en frío y al final de la vida): un pico de 20 mA produce una caída de 0,4-0,8 V y el micro se resetea aunque quede un 50 % de carga. Un **condensador de 100-470 µF** (electrolítico de baja fuga o cerámico grande) en paralelo con la pila suministra los picos de la radio y el sensor; la pila lo recarga lentamente. Y comprueba la **corriente de fuga del condensador** (un electrolítico barato puede fugar 1-5 µA: tu presupuesto entero). Tensión de corte del micro ≤ 1,8-2,0 V para aprovechar la pila hasta el final (una CR2032 pasa la mayor parte de su vida entre 2,9 y 2,5 V).

**6. El firmware**: la estructura es «despertar por RTC → hacer lo imprescindible sin bucles de espera (usar el RTC o un temporizador de bajo consumo para las esperas, no `delay` activo) → dormir». Un `while (!listo)` esperando al sensor a 3 mA durante 20 ms es el 40 % del presupuesto. Sin `printf` por UART (la UART consume, y el nivel lógico mantenido en un pin de TX hacia un conversor apagado fuga). *Watchdog* independiente de bajo consumo activado (si el firmware se cuelga despierto, la pila dura días).

**7. Medir, que es donde todos los planes mueren**: un multímetro no sirve (los picos de ms no se ven, y en µA el propio medidor cae tensión). Hacen falta un **analizador de consumo** (Nordic PPK2, Joulescope, Otii: miden de nA a A con resolución de µs y dibujan la curva) o, a falta de él, un *shunt* de 10 Ω con un osciloscopio para los picos **y** un multímetro en µA para el sueño con el equipo quieto durante minutos. Objetivos: sueño ≤ 2-3 µA; perfil de un ciclo de medida con área ≤ lo calculado; sin «escalones» inesperados (un pin que se queda alto, un periférico que no se apagó, el sensor que sigue consumiendo). Y la prueba de verdad: una pila nueva, un contador de ciclos en EEPROM, y un mes en la mesa; el consumo medio real calculado de la tensión de la pila (con su curva de descarga) o del *coulomb counting* del analizador te dice si los 7 años son 7 o son 7 meses.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo uso DMA en un microcontrolador? Necesito muestrear un ADC a 100 kHz y procesar los datos sin que la CPU se pase el día en interrupciones."},
            {
                "role": "assistant",
                "content": """DMA (*direct memory access*) es un controlador que mueve datos entre periféricos y memoria sin que la CPU intervenga: el ADC produce una muestra, el DMA la copia a tu búfer y avanza el puntero; la CPU solo se entera cuando el búfer está **medio lleno** y cuando está **lleno** (dos interrupciones por búfer en vez de una por muestra). A 100 kHz con un búfer de 1000 muestras, en vez de 100 000 interrupciones por segundo tienes 200, y entre ellas la CPU procesa 500 muestras cada 5 ms con calma.

**El patrón: búfer circular con *half/complete*** (*ping-pong* en un solo búfer):

```
búfer[0 .. N/2)  │  búfer[N/2 .. N)
   ↑ el DMA llena esta mitad mientras tú procesas la otra, y al revés
```

- Interrupción **HT** (*half transfer*): la primera mitad está completa y el DMA está escribiendo la segunda → procesa `[0, N/2)`.
- Interrupción **TC** (*transfer complete*): la segunda está completa y el DMA ha vuelto al principio → procesa `[N/2, N)`.
- Tu plazo para procesar cada mitad es el tiempo que el DMA tarda en llenar la otra: `N/2 / f_s` = 5 ms con N = 1000 y 100 kHz. Si tardas más, el DMA te sobrescribe lo que estás leyendo.

**Configuración (STM32 con HAL; en otros micros los nombres cambian, no la estructura)**:

1. **ADC** disparado por un **temporizador** a 100 kHz (no en modo continuo libre: la frecuencia de muestreo debe ser exacta y estable, y la da el temporizador, no el tiempo de conversión). `TIMx` con TRGO en *update*, ADC con `ExternalTrigConv = T_TRGO`, `ContinuousConvMode = DISABLE`, `DMAContinuousRequests = ENABLE`. Si muestreas varios canales, modo *scan* con secuencia, y el búfer se intercala (`ch0, ch1, ch0, ch1...`).
2. **DMA** en modo **circular**, periférico → memoria, tamaño de dato *half-word* (16 bits), incremento de memoria sí, de periférico no, prioridad alta.
3. Búfer en RAM **accesible por el DMA** (en STM32H7 y algunos F7, el DMA no llega a toda la RAM: la DTCM no es accesible por DMA; usa SRAM1/2/D2 y ponlo con `__attribute__((section(".dma_buffer")))` según el *linker script*). Y **alineado** a 4 bytes al menos (32 si hay caché).
4. Arranque: `HAL_ADC_Start_DMA(&hadc1, (uint32_t *)buf, N)` y `HAL_TIM_Base_Start(&htimX)`.

```c
#define N 1000
static uint16_t buf[N] __attribute__((aligned(32)));
static volatile uint32_t listo_mitad;        /* 1 = primera mitad lista, 2 = segunda */
static volatile uint32_t perdidas;

void HAL_ADC_ConvHalfCpltCallback(ADC_HandleTypeDef *h) { if (listo_mitad) perdidas++; listo_mitad = 1; }
void HAL_ADC_ConvCpltCallback(ADC_HandleTypeDef *h)     { if (listo_mitad) perdidas++; listo_mitad = 2; }

/* bucle principal o tarea: procesar fuera de la ISR */
void procesar_pendiente(void) {
    uint32_t m = listo_mitad;
    if (!m) return;
    listo_mitad = 0;
    uint16_t *p = (m == 1) ? &buf[0] : &buf[N / 2];
    /* en Cortex-M7 con D-Cache: invalidar antes de leer lo que escribió el DMA */
    SCB_InvalidateDCache_by_Addr((uint32_t *)p, (N / 2) * sizeof(uint16_t));
    filtrar_y_acumular(p, N / 2);            /* ≤ 5 ms de trabajo */
}
```

`perdidas` cuenta las veces que una mitad llegó antes de que procesaras la anterior: en funcionamiento normal debe ser **cero**; es tu detector de «la CPU no da abasto».

**Detalles que hacen que funcione a la primera o que cuesten una semana**:

- **Caché** (Cortex-M7, algunos M33/M55): la CPU lee de la D-Cache y el DMA escribe en RAM; sin invalidar, ves datos viejos. O invalida por rango como arriba (el búfer alineado a 32 bytes y de tamaño múltiplo de 32 para no invalidar líneas de otros datos), o pon el búfer en una región **no cacheable** con la MPU, o usa la DTCM si el DMA en tu chip llega a ella (MDMA en H7). El síntoma de olvidarlo: «el búfer siempre tiene los mismos valores» o «se actualiza a saltos».
- **Reloj del ADC y tiempo de muestreo**: a 100 kHz con 12 bits, la conversión total (muestreo + 12,5 ciclos) debe caber en 10 µs: con el ADC a 20-40 MHz sobra; con un tiempo de muestreo largo para fuentes de alta impedancia, calcula que `(t_muestreo + 12,5) / f_ADC < 10 µs`.
- **Prioridad del DMA y del bus**: si otro DMA (una pantalla, Ethernet) satura el bus, el del ADC puede perder una muestra (`OVR` en el ADC: la muestra nueva llegó antes de que el DMA leyera la anterior). Vigila el flag de *overrun* del ADC e inclúyelo en `perdidas`.
- **Procesar en bloque**: 500 muestras de golpe permiten usar CMSIS-DSP (`arm_fir_q15`, `arm_mean_q15`, FFT), que es 5-10× más rápido que muestra a muestra; y si el resultado por bloque es lo que necesitas (media, RMS, FFT), nunca tocas las muestras individualmente.
- **Apagar y reconfigurar**: para cambiar de frecuencia o de canales, `HAL_ADC_Stop_DMA` y volver a arrancar; no toques los registros con el DMA activo.

**Verificación**: un pin que conmuta en cada *callback* (HT y TC) visto en el osciloscopio: dos flancos cada 10 ms exactos (1000 muestras a 100 kHz), sin *jitter* (si lo hay, el temporizador no es la fuente de disparo). Un seno de 1 kHz de un generador en la entrada: el búfer debe contener exactamente 10 ciclos por 1000 muestras, continuos entre la primera y la segunda mitad (una discontinuidad en la frontera significa que procesas la mitad equivocada o que invalidas mal la caché). Y `perdidas == 0` durante una hora con todo el resto del firmware funcionando: con `perdidas > 0`, mide el tiempo de `procesar_pendiente` con el mismo pin y compáralo con los 5 ms.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un watchdog y cómo lo uso bien en un sistema con FreeRTOS y varias tareas? No quiero que se resetee cuando una tarea legítimamente tarda."},
            {
                "role": "assistant",
                "content": """Un *watchdog* es un temporizador de hardware que **resetea el micro** si el firmware no lo «alimenta» (reinicia su cuenta) antes de que expire. Protege contra cuelgues: bucles infinitos, *deadlocks*, corrupción de pila que salta a basura, periféricos que nunca responden. Con FreeRTOS, el error clásico es alimentarlo desde la tarea *idle* o desde un temporizador: así se alimenta aunque la mitad de las tareas estén bloqueadas para siempre, y el *watchdog* ya no vigila nada.

**El diseño correcto: un supervisor que exige que todas las tareas den señales de vida.**

1. Cada tarea que importa tiene un **bit** en una máscara de «vivas», y lo pone a 1 en cada vuelta de su bucle principal (o cada vez que completa una unidad de trabajo).
2. Una tarea de **supervisión** (o el *callback* de un temporizador de software, si es corto) corre con el periodo del *watchdog* dividido entre 2-3: comprueba que **todos** los bits esperados están a 1, los borra, y **solo entonces** alimenta al *watchdog* de hardware. Si falta uno, no alimenta, y el reset llega.
3. Para una tarea que **legítimamente tarda** (un cálculo de 2 s, una escritura en flash de 500 ms, una actualización OTA), dos opciones: que marque su bit **dentro** del trabajo largo en puntos conocidos (en el bucle de la operación), o que **anuncie** su tarea larga antes de empezar (`supervisor_espera(tarea_X, 5000 ms)`) y el supervisor le conceda ese plazo temporal. Lo segundo es más limpio: la tarea dice «voy a tardar 5 s» y se vigila ese plazo, no el normal.

```c
#include "FreeRTOS.h"
#include "task.h"

#define N_TAREAS 4
static uint32_t vivas;                                   /* bits puestos por cada tarea */
static TickType_t plazo_extra[N_TAREAS];                 /* tick hasta el que se perdona a cada tarea */

void vida(unsigned id) { __atomic_or_fetch(&vivas, 1u << id, __ATOMIC_RELAXED); }

void anunciar_tarea_larga(unsigned id, uint32_t ms) {
    plazo_extra[id] = xTaskGetTickCount() + pdMS_TO_TICKS(ms);
}

static void tarea_supervisor(void *arg) {
    const TickType_t periodo = pdMS_TO_TICKS(500);       /* watchdog de hardware a ~1,5-2 s */
    TickType_t ultimo = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&ultimo, periodo);
        uint32_t v = __atomic_exchange_n(&vivas, 0, __ATOMIC_RELAXED);
        TickType_t ahora = xTaskGetTickCount();
        bool todas = true;
        for (unsigned i = 0; i < N_TAREAS; i++) {
            bool viva = v & (1u << i);
            bool perdonada = (int32_t)(plazo_extra[i] - ahora) > 0;
            if (!viva && !perdonada) { todas = false; registrar_tarea_muerta(i); }
        }
        if (todas) alimentar_watchdog_hw();              /* IWDG->KR = 0xAAAA en STM32 */
        /* si no: no alimentar; el reset llegará en < 2 s, con la tarea culpable ya registrada */
    }
}
```

`registrar_tarea_muerta` escribe el id (y, si puedes, el `pc` de esa tarea: con `vTaskGetInfo` o inspeccionando su pila) en RAM `.noinit` o en el registro de respaldo del RTC, para que tras el reset sepas **quién** colgó el sistema: un reset de *watchdog* sin esa información es un misterio repetido.

**Elección del *watchdog* de hardware**:

- **Independiente** (IWDG en STM32, WDT con su propio oscilador en la mayoría): con reloj propio (LSI/RC interno), sigue funcionando aunque el reloj principal se pare o el firmware reconfigure los relojes mal. Es el que vigila. Periodo: 1-4 s en sistemas de control; más largo solo si hay razones.
- **De ventana** (WWDG): además de un máximo, tiene un **mínimo**: alimentarlo demasiado pronto también resetea. Detecta un bucle que alimenta sin parar (código que se ha saltado el flujo normal). Más exigente de usar; útil en seguridad funcional.
- Activarlo **por hardware** (*option bytes* en STM32: `IWDG_SW = 0`, arranca solo desde el reset) para que vigile también el arranque y no dependa de que el firmware lo active; en depuración, congelarlo cuando el núcleo está parado (`DBGMCU->APB1FZ |= DBG_IWDG_STOP`) o no podrás usar puntos de ruptura.

**Reglas que evitan los errores habituales**:

- Nunca alimentar desde la ISR de un temporizador ni desde la tarea *idle*: ambas siguen vivas con todo lo demás muerto.
- Nunca alimentar dentro de bucles de espera de periféricos («mientras espero al I²C, alimento»): si el I²C no responde nunca, has convertido el cuelgue en un cuelgue vigilado que no resetea. Las esperas tienen *timeout*, y al expirar, se recupera (reinicio del bus) o se deja de marcar la vida.
- El tiempo de alimentación menor que la mitad del periodo del *watchdog* (margen para *jitter* del planificador y para el error del oscilador LSI, que es ±50 % en algunos chips: calcula el periodo mínimo real).
- Al arrancar tras un reset, **leer la causa** (`RCC->CSR` bits `IWDGRSTF`, `WWDGRSTF`, `PINRSTF`, `BORRSTF`, `SFTRSTF`) y registrarla con un contador: un dispositivo que se resetea por *watchdog* una vez al día tiene un bug, aunque «funcione».
- Un reset no arregla el estado externo: el firmware tras el reset debe asumir que los periféricos, los actuadores y los dispositivos remotos están en estado desconocido y reinicializarlos de forma segura (motores parados antes de nada).

**Comprobación**: provoca cada fallo a propósito y verifica que el *watchdog* lo caza con el culpable registrado: una tarea con `for (;;);`, una tarea bloqueada en un semáforo que nadie da, un *deadlock* de dos mutex, un `vTaskSuspend` olvidado, y una ISR que no vuelve. Y lo contrario: la operación larga legítima con su `anunciar_tarea_larga` **no** debe provocar reset. Cronometra el tiempo entre el cuelgue y el reset con un pin: debe ser el periodo configurado, y con el LSI al ±50 %, dentro del rango que calculaste.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo comunico dos microcontroladores de forma fiable por UART? Necesito un protocolo que no se pierda con ruido ni se desincronice."},
            {"role": "assistant", "content": """Un protocolo de tramas fiable sobre UART tiene cuatro piezas: **delimitación** (saber dónde empieza y acaba una trama aunque se pierdan bytes), **integridad** (detectar corrupción), **resincronización** (recuperarse tras basura) y, si hace falta garantía de entrega, **confirmación y reenvío**. Esto es lo que funciona y se escribe en una tarde:

**1. Delimitación con *byte stuffing*: COBS o SLIP.** El problema clásico: si usas un byte de inicio (`0x7E`) y ese valor aparece en los datos, el receptor se confunde. Las soluciones:

- **COBS** (*Consistent Overhead Byte Stuffing*): elimina todos los `0x00` de la carga reemplazándolos por longitudes; luego usas `0x00` como terminador de trama. Sobrecarga máxima de 1 byte por cada 254; sin ambigüedad; el receptor, al ver un `0x00`, sabe que terminó una trama **siempre**. Es la opción moderna.
- **SLIP / HDLC-like**: escapar `0x7E` y `0x7D` con `0x7D 0x5E` / `0x7D 0x5D`. Sencillo; sobrecarga variable (hasta el doble si los datos son todos delimitadores).

**2. Integridad con CRC-16**, no con suma de comprobación (una suma no detecta bytes intercambiados ni muchos errores de dos bits). CRC-16/CCITT (`0x1021`) o CRC-16/MODBUS: detecta todos los errores de 1 y 2 bits, todos los de ráfagas de hasta 16 bits y el 99,998 % del resto. Para tramas de más de 1-4 KB o ruido severo, CRC-32.

**3. Formato de trama** (antes de COBS):

```
| tipo (1) | secuencia (1) | longitud (1-2) | carga (0..N) | CRC-16 (2) |
```

- `tipo`: comando, respuesta, ACK, NACK, evento.
- `secuencia`: número que el emisor incrementa; permite detectar duplicados y emparejar respuestas.
- `longitud`: redundante con COBS (ya sabes dónde acaba), pero permite rechazar tramas truncadas antes del CRC y limitar el tamaño del búfer.

**4. Receptor como máquina de estados que nunca se cuelga**: acumula bytes hasta `0x00`, descodifica COBS, comprueba longitud y CRC; si algo falla, **descarta y sigue**: nunca se queda esperando «el resto» de una trama rota. Si el búfer se llena sin `0x00`, descarta todo y reinicia. Así, tras cualquier basura, el siguiente `0x00` resincroniza.

```c
/* Receptor: llamar por cada byte recibido (desde el consumidor de la cola de la ISR, no desde la ISR) */
#define MAX_TRAMA 260
static uint8_t  rx[MAX_TRAMA];
static uint16_t rx_n;

void rx_byte(uint8_t b) {
    if (b == 0x00) {                                  /* fin de trama */
        uint8_t dec[MAX_TRAMA];
        int n = cobs_decode(rx, rx_n, dec);           /* -1 si codificación inválida */
        rx_n = 0;
        if (n < 5) return;                            /* mínimo: tipo+seq+len+crc */
        uint16_t len = dec[2];
        if (len + 5 != n) return;                     /* longitud incoherente: descartar */
        uint16_t crc = crc16_ccitt(dec, n - 2);
        if (crc != (uint16_t)(dec[n - 2] | (dec[n - 1] << 8))) { estadisticas.crc_mal++; return; }
        procesar_trama(dec[0], dec[1], &dec[3], len);
        return;
    }
    if (rx_n < MAX_TRAMA) rx[rx_n++] = b;
    else { rx_n = 0; estadisticas.desbordes++; }      /* basura sin fin de trama: reiniciar */
}
```

**5. Confirmación y reenvío** (solo si no puedes permitirte perder un mensaje; para telemetría periódica, no hace falta: la siguiente muestra lo cubre):

- Por cada comando, el receptor responde ACK con la misma `secuencia` (o la respuesta con datos, que vale de ACK).
- El emisor espera la respuesta con un *timeout* (3-5× el tiempo de ida y vuelta: a 115200 con tramas de 50 bytes, 10-20 ms) y reenvía hasta 3 veces; luego informa de fallo a quien mandó el comando.
- El receptor, si ve una `secuencia` repetida de la anterior, **no reejecuta** el comando (el ACK se perdió) pero sí reenvía el ACK. Esto hace los comandos idempotentes frente a reenvíos.
- Un solo comando en vuelo por sentido (*stop-and-wait*) es suficiente para UART entre dos micros; ventanas deslizantes solo si el enlace es lento y lejano.

**6. El enlace físico**, que resuelve la mitad del «ruido» antes del protocolo: masas unidas, cable corto o par trenzado con masa, y si son más de 1-2 metros o hay motores cerca, **RS-485** (diferencial) o al menos RS-232 con sus ±12 V; una UART a 3,3 V por un cable de 3 m junto a un variador no es un enlace serio. Velocidad: la más baja que cumpla el caudal (menos errores); 115200 es cómodo; 1 Mbaud pide cuidado con la relación de baudios de los dos relojes (error < 2 % entre ambos; los osciladores RC internos de 1 % en cada lado ya rozan el límite, mejor cristal).

**Verificación**: inyecta errores a propósito (un generador que invierte un bit por cada 1000 bytes, o simplemente tocar el cable con la mano) y comprueba que el receptor **nunca** acepta una trama corrupta (contador `crc_mal` sube, `procesar_trama` no recibe basura), que resincroniza en la siguiente trama válida, y que con ACK/reenvío ningún comando se pierde ni se ejecuta dos veces. Lleva estadísticas (`crc_mal`, `desbordes`, `reenvíos`, `timeouts`) accesibles por un comando del propio protocolo: en campo, son la diferencia entre «a veces falla» y «hay un 0,3 % de tramas con CRC malo y 0 pérdidas, el cable está mal»."""},
            {"role": "user", "content": "¿Me das la implementación de COBS y del CRC-16 para que no me equivoque?"},
            {
                "role": "assistant",
                "content": """Aquí tienes ambas, con sus vectores de prueba para que puedas comprobarlas antes de confiar en ellas.

**COBS** (codifica eliminando los ceros; el terminador `0x00` lo añades tú al enviar y lo detectas al recibir, como en el receptor de antes):

```c
#include <stdint.h>
#include <stddef.h>

/* Codifica n bytes de src en dst. dst necesita n + n/254 + 1 bytes. Devuelve la longitud codificada (sin el 0x00 final). */
size_t cobs_encode(const uint8_t *src, size_t n, uint8_t *dst) {
    size_t  out = 1;            /* posición de escritura; dst[0] será el primer código */
    size_t  code_pos = 0;       /* posición del código pendiente */
    uint8_t code = 1;           /* distancia al próximo cero (o al final), más uno */
    for (size_t i = 0; i < n; i++) {
        if (src[i] == 0) {
            dst[code_pos] = code;
            code_pos = out++;
            code = 1;
        } else {
            dst[out++] = src[i];
            if (++code == 0xFF) {        /* bloque de 254 sin ceros: cerrar y abrir otro */
                dst[code_pos] = code;
                code_pos = out++;
                code = 1;
            }
        }
    }
    dst[code_pos] = code;
    return out;
}

/* Descodifica n bytes de src (sin el 0x00 final) en dst. Devuelve la longitud, o -1 si la codificación es inválida. */
int cobs_decode(const uint8_t *src, size_t n, uint8_t *dst) {
    size_t out = 0;
    for (size_t i = 0; i < n;) {
        uint8_t code = src[i++];
        if (code == 0) return -1;                     /* un cero dentro no es válido */
        if (i + code - 1 > n) return -1;              /* el bloque se sale de la trama: truncada */
        for (uint8_t j = 1; j < code; j++) dst[out++] = src[i++];
        if (code != 0xFF && i < n) dst[out++] = 0;    /* el cero que sustituía el código, salvo tras un bloque de 254 o al final */
    }
    return (int)out;
}
```

Vectores de prueba (de la especificación de COBS; `encode` debe dar exactamente esto y `decode` devolver el original):

| Entrada | Codificada |
|---|---|
| `00` | `01 01` |
| `00 00` | `01 01 01` |
| `11 22 00 33` | `03 11 22 02 33` |
| `11 22 33 44` | `05 11 22 33 44` |
| `11 00 00 00` | `02 11 01 01 01` |
| 254 bytes `01..FE` | `FF 01 02 ... FE` |
| 255 bytes `01..FF` | `FF 01 02 ... FE 02 FF` |

Nota el último: con 254 bytes sin cero el código es `0xFF` y **no** se inserta cero al descodificar; es el caso que más implementaciones caseras rompen, por eso está en la tabla.

**CRC-16/CCITT-FALSE** (polinomio `0x1021`, inicial `0xFFFF`, sin reflexión, sin XOR final; es el que usan muchos protocolos de micro y el que da `0x29B1` para `"123456789"`):

```c
uint16_t crc16_ccitt(const uint8_t *p, size_t n) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)p[i] << 8;
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}
```

Vector de prueba: `crc16_ccitt((const uint8_t *)"123456789", 9) == 0x29B1`. Si te sale `0x31C3`, tienes el inicial a `0x0000` (variante XMODEM); si `0x906E`, estás usando la variante con reflexión (X-25). Cualquiera vale mientras **ambos extremos usen la misma**; el vector de prueba es para que lo confirmes.

Si prefieres **CRC-16/MODBUS** (reflejado, polinomio `0x8005` reflejado = `0xA001`, inicial `0xFFFF`), que es igual de bueno y el que ya conocerás si has tocado Modbus RTU:

```c
uint16_t crc16_modbus(const uint8_t *p, size_t n) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < n; i++) {
        crc ^= p[i];
        for (int b = 0; b < 8; b++)
            crc = (crc & 1) ? (uint16_t)((crc >> 1) ^ 0xA001) : (uint16_t)(crc >> 1);
    }
    return crc;
}
/* "123456789" → 0x4B37 */
```

Para velocidad en el micro (a 1 Mbaud el bucle bit a bit consume ~1 µs por byte en un Cortex-M a 80 MHz, aceptable; en un AVR a 16 MHz, no), una tabla de 256 entradas de `uint16_t` (512 bytes en flash) hace el cálculo en una operación por byte; la tabla se genera con el mismo bucle en el arranque o en el PC. Y muchos STM32 tienen **CRC por hardware** (`CRC->DR`), aunque el periférico por defecto calcula CRC-32 sobre palabras de 32 bits; en los F0/F3/L4/H7 es configurable a 16 bits con polinomio propio.

**Prueba de integración rápida** en el PC antes de meterlo en el micro: compila `cobs_encode/decode` y `crc16_ccitt` con un `main` que (1) comprueba la tabla de vectores, (2) codifica y descodifica 100 000 tramas aleatorias de longitud 0-300 con ceros frecuentes y verifica que el resultado es idéntico y que la codificada no contiene ningún `0x00`, y (3) voltea un bit aleatorio en 100 000 tramas y verifica que el CRC detecta todas. Con `-fsanitize=address,undefined` para cazar un índice fuera de rango en los casos de 254/255 bytes. Cinco minutos y el protocolo deja de ser una fuente de sorpresas.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo hago un bootloader para actualizar el firmware por UART o por radio sin brickear el dispositivo si se corta a mitad?"},
            {
                "role": "assistant",
                "content": """La propiedad que lo hace seguro es una sola: **nunca borrar el firmware que funciona hasta tener el nuevo completo y verificado**. Todo lo demás son detalles de cómo cumplirla. Hay dos diseños según la flash disponible:

**Diseño A: dos bancos (A/B).** La flash tiene espacio para dos imágenes. El bootloader arranca la que esté marcada como activa; la actualización se escribe en el banco **inactivo**; al terminar, se verifica (CRC o firma) y solo entonces se cambia la marca. Un corte en cualquier punto deja la imagen activa intacta. Es lo que hay que hacer si la flash lo permite (y en micros con *dual bank* por hardware, como muchos STM32 G4/L4/H7, el banco se puede incluso **intercambiar** sin copiar, por un bit de *option byte*).

**Diseño B: un banco + zona de descarga.** No cabe la imagen dos veces en flash interna, pero hay una flash externa SPI (o una zona menor si las imágenes se comprimen). La actualización se descarga **entera** a la externa, se verifica, y entonces el bootloader la copia a la interna. El riesgo está en la copia: si se corta a mitad, la interna está a medias. Se cubre así: la copia es **reanudable** (el bootloader, al arrancar, ve que hay una imagen externa válida con la marca «copiando» y repite la copia desde el principio; es idempotente), y el bootloader mismo **nunca se toca**. El dispositivo puede quedar sin aplicación unos segundos, nunca sin bootloader.

**Lo que no es seguro**: recibir y escribir directamente sobre la imagen activa; borrar al empezar la descarga; verificar «lo que se ha escrito» por sectores sin verificar el conjunto; un bootloader que se actualice a sí mismo sin un segundo nivel.

**Estructura de la flash (diseño A, STM32 de 512 KB como ejemplo)**:

```
0x0800_0000  bootloader (16-32 KB)         ← nunca se escribe en campo
0x0800_8000  metadatos (1 sector)          ← qué banco está activo, contadores
0x0801_0000  banco A (240 KB)
0x0804_C000  banco B (240 KB)
```

**Cabecera de cada imagen** (al principio del banco, antes de la tabla de vectores, o en un sector fijo):

```c
typedef struct {
    uint32_t magic;          /* 0x46574D31 'FWM1': distingue un banco con imagen de uno vacío/borrado */
    uint32_t tamano;         /* bytes de la imagen tras la cabecera */
    uint32_t version;        /* para rechazar downgrades si se quiere, y para registro */
    uint32_t crc32;          /* CRC de la imagen (sin la cabecera), o hash si hay firma */
    uint8_t  firma[64];      /* ECDSA P-256 sobre el hash, si el producto lo exige; si no, 0 */
    uint32_t crc_cabecera;   /* CRC de los campos anteriores */
} cabecera_t;
```

**Lógica del bootloader** (pequeña, sin RTOS, sin dependencias; con *watchdog* activo):

1. Leer metadatos: banco activo, y una **cuenta de intentos** de la imagen nueva.
2. Si hay una imagen marcada «nueva, pendiente de confirmar» y sus intentos < 3: incrementar intentos, verificar su cabecera y CRC, y arrancarla. Si los intentos llegan a 3 sin que la aplicación **confirme** (ver abajo), volver a marcar activa la anterior: **rollback automático**.
3. Si no, verificar la imagen activa (CRC completo: 240 KB a 1-2 µs/KB son unos ms) y arrancarla. Si está corrupta, probar la otra. Si ninguna vale, quedarse en modo de recuperación (recibir por UART con el protocolo de siempre).
4. Arrancar: desactivar interrupciones y periféricos que el bootloader usó, poner `SCB->VTOR` a la dirección de la tabla de vectores de la aplicación, cargar `MSP` desde la primera palabra y saltar a la segunda (`reset handler`).

**La confirmación desde la aplicación**: en el primer arranque de una imagen nueva, la aplicación hace sus comprobaciones (periféricos, comunicación con el servidor, lo que signifique «funciono») y entonces escribe en los metadatos «confirmada». Si se cuelga antes (y el *watchdog* resetea), el bootloader cuenta el intento; a los 3, vuelve a la versión anterior. Esto cubre el caso de «la imagen es válida pero no funciona», que el CRC no cubre.

**Escritura en flash sin sorpresas**:

- Borrar el banco destino **antes** de recibir; escribir por bloques alineados al tamaño de programación (8-32 bytes en muchos STM32 con ECC: escribir dos veces la misma palabra sin borrar es un error de ECC y un fallo al leerla después).
- Verificar cada bloque leyéndolo tras escribir (y el CRC total al final).
- Interrupciones deshabilitadas o código en RAM durante el borrado si el bootloader se ejecuta desde la misma flash (en *single bank*, leer la flash mientras se borra para el núcleo).
- Los **metadatos** se escriben de forma atómica: dos copias con número de secuencia (la válida es la de mayor secuencia con CRC correcto), o una zona de «registro» donde se añaden entradas sin borrar hasta llenarla; nunca un único sector que se borra y se reescribe (un corte entre el borrado y la escritura deja el sistema sin metadatos).

**Protocolo de transferencia**: el mismo de tramas con CRC y ACK que usarías para cualquier cosa, con comandos `INICIO(tamaño, versión, crc)`, `BLOQUE(offset, datos)`, `FIN`. Bloques de 128-1024 bytes, cada uno con su CRC y confirmación, reanudable (el emisor pregunta `¿hasta dónde tienes?` y sigue desde ahí tras un corte). Por radio con pérdidas, bloques pequeños y confirmación por bloque; por UART, bloques de 1 KB y ventana de 1.

**Firma**: si el dispositivo está en campo y alguien puede acercarse con un portátil, la imagen debe ir **firmada** (ECDSA con la clave pública en el bootloader; `micro-ecc`, `mbedTLS` o el acelerador del chip) y el bootloader rechaza lo que no verifica. Un CRC protege de corrupción; no de una imagen de otro.

**Verificación**, cada uno de estos cortes a propósito, en el banco de pruebas, con un relé en la alimentación o un pin de reset controlado por un script:

1. Corte al 10 %, 50 % y 99 % de la descarga → arranca la versión anterior; se puede reanudar.
2. Corte entre «imagen verificada» y «marca activa escrita» → arranca la anterior o la nueva, pero una de las dos, y los metadatos son coherentes.
3. Imagen nueva que se cuelga en el arranque (un `while(1)` a propósito) → tres intentos y *rollback* automático.
4. Imagen con un bit cambiado → rechazada por CRC; con la firma mal → rechazada.
5. 1000 ciclos de actualización A→B→A automatizados sin intervención → cero fallos, y los contadores de reintentos y rechazos en cero.
6. Bootloader con la flash de la aplicación borrada a mano → entra en recuperación y acepta una imagen por UART.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo depuro un bus I2C que a veces se queda colgado con SDA a nivel bajo? El micro ya no puede hablar con nada hasta que quito la alimentación."},
            {
                "role": "assistant",
                "content": """SDA bloqueada a bajo es el fallo clásico de I²C y tiene una causa precisa: un **esclavo que se quedó a mitad de una transferencia** manteniendo SDA a 0 (está enviando un bit a 0 de un byte de lectura, o un ACK) porque el maestro **no completó** la secuencia de relojes que esperaba: un reset del micro en medio de una lectura, una ISR de I²C interrumpida, un *timeout* del driver que abandonó sin generar STOP, o ruido que el esclavo interpretó como un pulso de SCL. El esclavo espera más pulsos de reloj; el maestro ve SDA ocupada y no puede generar START. Quitar la alimentación resetea al esclavo; es por eso que «se arregla» así.

**1. Recuperación por software (lo que debe hacer el firmware al detectar el bloqueo)**: la secuencia estándar (NXP UM10204, sección 3.1.16):

1. Comprobar `SDA == 0` con el bus en reposo (leer el pin como GPIO).
2. Configurar SCL como GPIO de salida (drenador abierto) y generar **hasta 9 pulsos** de reloj a ~100 kHz, comprobando SDA tras cada uno: en cuanto el esclavo termine el byte que estaba enviando y vea que no recibe ACK, soltará SDA.
3. Con SDA ya alta, generar un **STOP** (SDA de bajo a alto con SCL alto) para que todos los esclavos vuelvan a reposo.
4. Devolver los pines al periférico I²C y **reinicializarlo** (`HAL_I2C_DeInit` / `Init`, o el reset del periférico por RCC, porque el controlador del micro también puede estar en un estado inconsistente: `BUSY` pegado es habitual).

```c
void i2c_recuperar(void) {
    /* SCL y SDA como GPIO drenador abierto con pull-up, SCL en alto */
    gpio_config_open_drain(SCL_PIN); gpio_config_open_drain(SDA_PIN);
    gpio_set(SCL_PIN); gpio_set(SDA_PIN);
    for (int i = 0; i < 9 && !gpio_read(SDA_PIN); i++) {
        gpio_clear(SCL_PIN); delay_us(5);
        gpio_set(SCL_PIN);   delay_us(5);
    }
    /* STOP: SDA baja con SCL bajo, luego SCL alto, luego SDA alto */
    gpio_clear(SCL_PIN); delay_us(5); gpio_clear(SDA_PIN); delay_us(5);
    gpio_set(SCL_PIN);   delay_us(5); gpio_set(SDA_PIN);   delay_us(5);
    i2c_reinit_periferico();
    estadisticas.recuperaciones++;
}
```

Llámala al arrancar (antes de la primera transacción: cubre el reset del micro a mitad de una lectura) y cada vez que el driver devuelva *timeout* o `BUSY` con el bus en reposo. Si SDA sigue a 0 tras los 9 pulsos, el esclavo está **realmente roto** o en un estado que requiere su reset (paso 2).

**2. Reset del esclavo**: si el esclavo tiene pin de reset, úsalo (desde un GPIO; es la recuperación definitiva). Si no, alimentarlo a través de un MOSFET controlado por el micro (*power cycling* selectivo), que es lo que debes diseñar en la próxima revisión para cualquier esclavo sin reset. Algunos dispositivos soportan además el **General Call reset** (`0x00` seguido de `0x06`): envíalo después de la recuperación por relojes.

**3. Encontrar la causa**, que es lo que evita que vuelva a pasar. Con un analizador lógico (10-20 € los de 8 canales a 24 MHz, con sigrok/PulseView, que decodifica I²C) sobre SDA y SCL durante horas, con disparo en «SDA bajo durante > 1 ms»: el último tráfico antes del bloqueo te dice quién y qué. Las causas por frecuencia:

- **Reset o *timeout* del maestro a mitad de lectura**: la transacción decodificada termina sin STOP. Revisa el driver: cualquier abandono de una transacción (timeout, error) debe pasar por la recuperación; y nunca resetear el micro (*watchdog* incluido) sin antes intentar cerrar la transacción en curso.
- **ISR de I²C de baja prioridad** interrumpida por otra ISR larga a mitad de un byte con *clock stretching*: el esclavo se queda esperando. Sube la prioridad del I²C o acorta la otra ISR.
- **Ruido en SCL**: un pulso espurio cuenta como reloj y desplaza al esclavo un bit respecto al maestro. Mira los flancos con el osciloscopio: *pull-ups* demasiado altos (subidas lentas y redondeadas, especialmente con varios dispositivos o cable), pistas largas junto a conmutación, falta de masa en el cable. Baja los *pull-ups* a 2,2-4,7 kΩ, reduce la velocidad a 100 kHz como prueba, añade 100 pF a masa en el extremo si el ruido es de alta frecuencia (dentro del límite de 400 pF del bus).
- **Dos maestros** sin arbitraje, o un esclavo con la **misma dirección** que otro: las respuestas se mezclan. `i2cdetect` (o un escaneo del firmware) con cada dispositivo aislado.
- **Alimentación del esclavo** que cae (*brown-out* parcial en un sensor con su propio LDO) lo reinicia a mitad de transacción.
- **Esclavos con *clock stretching*** y un maestro que no lo soporta bien (algunos micros, y el I²C por *bit-banging* mal hecho): el maestro sigue sin esperar a que el esclavo suelte SCL. Verifica que el maestro espera a SCL alto tras soltarlo.

**4. Robustez en el driver**, lo que debe tener cualquier código de I²C en producción:

- *Timeouts* en **todas** las esperas (bandera `BUSY`, `TXE`, `RXNE`, ACK): un `while (!(I2C->SR & FLAG))` sin límite es un cuelgue garantizado.
- Tras cada error: recuperación por relojes + reinicialización del periférico + reintento una vez; si falla, registrar y marcar el dispositivo como no disponible hasta la siguiente ventana.
- Estadísticas por esclavo (NACK, *timeouts*, recuperaciones) consultables: te dicen si es un esclavo concreto o el bus entero.
- En el arranque, recuperación preventiva y luego escaneo de los esclavos esperados.

**Verificación**: provoca el bloqueo a propósito (resetea el micro con un pulsador en mitad de lecturas continuas, o cortocircuita SCL a masa un instante con un cable mientras lee) y comprueba que el firmware lo detecta y lo recupera **sin** quitar alimentación, en menos de un segundo, y que el contador de recuperaciones sube. Después, con el analizador lógico una noche entera sobre el sistema real: cero recuperaciones significa que la causa raíz está resuelta; una cada pocas horas, que todavía hay ruido o una transacción que se abandona, y el registro te dirá cuál.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué hace el linker script de un microcontrolador y qué son .text, .data, .bss, la pila y el heap? Me ha salido 'region RAM overflowed' y no sé qué recortar."},
            {
                "role": "assistant",
                "content": """El *linker script* (`.ld`) le dice al enlazador **qué memorias hay** (flash y RAM, con dirección y tamaño) y **en cuál va cada sección** del programa. «region RAM overflowed by N bytes» significa que la suma de lo que va a RAM supera la RAM del chip; saber qué va a RAM es saber qué recortar.

**Secciones y dónde viven**:

| Sección | Qué contiene | Flash | RAM | Quién la inicializa |
|---|---|---|---|---|
| `.isr_vector` | tabla de vectores | sí (al principio) | no | — |
| `.text` | código y constantes `const` | sí | no (salvo que lo copies a propósito) | — |
| `.rodata` | cadenas literales, tablas `const` | sí | no | — |
| `.data` | variables globales/estáticas **con valor inicial distinto de 0** | sí (los valores) | **sí** (ocupa el doble: flash + RAM) | el código de arranque copia flash → RAM antes de `main` |
| `.bss` | globales/estáticas inicializadas a 0 o sin inicializar | no | **sí** | el arranque la pone a cero |
| heap | `malloc`, `new`, `printf` con `%f` en newlib | no | sí, lo que `_Min_Heap_Size` reserve | — |
| pila (stack) | locales, direcciones de retorno, contexto de ISR | no | sí, `_Min_Stack_Size` (y con RTOS, una por tarea) | — |

El mensaje de error aparece cuando `.data + .bss + heap_mín + stack_mín > RAM`. Lo que ocupa cada parte lo dice el enlazador:

```bash
arm-none-eabi-size -A firmware.elf              # tamaño de cada sección
arm-none-eabi-nm --size-sort -S firmware.elf | grep -iE ' [bBdD] ' | tail -30   # las 30 variables más grandes en RAM (b/B = bss, d/D = data)
# o genera el mapa: -Wl,-Map=firmware.map y busca en él las secciones .bss y .data
```

**Qué recortar, por orden de efecto**:

1. **Búferes grandes globales** (`uint8_t buf[8192]`): los primeros en la lista de `nm`. Reduce tamaño, comparte un búfer entre usos que no coinciden en el tiempo, o reserva solo lo que la velocidad real exige.
2. **Tablas que deberían ser `const`**: una tabla de 2 KB sin `const` va a `.data` (RAM + flash); con `const` va a `.rodata` (solo flash). Lo mismo con cadenas: `char msg[] = "..."` es `.data`; `const char *msg = "..."` o `static const char msg[] = "..."` es `.rodata`. Es el recorte más barato que existe.
3. **Heap**: si no usas `malloc` (y en un micro pequeño no deberías), `_Min_Heap_Size = 0`. `printf` de newlib con `%f` usa `malloc`; `printf` de `newlib-nano` sin `float` (`--specs=nano.specs` y sin `-u _printf_float`) no; o usa una implementación pequeña (`printf` de mpaland/eyalroz) sin heap.
4. **Pilas sobredimensionadas**: mide con `uxTaskGetStackHighWaterMark` (FreeRTOS) o rellenando la pila con un patrón y mirando hasta dónde se borró; deja un 30 % de margen y recorta el resto. Sin RTOS, `_Min_Stack_Size` de 1-2 KB suele bastar si no hay `printf` con flotantes ni recursión.
5. **Variables locales grandes** no aparecen en el mapa: van a la pila en tiempo de ejecución y desbordan en silencio. Un `char tmp[1024]` dentro de una función es más peligroso que un global, porque no lo ves hasta que corrompe.
6. **Bibliotecas**: la HAL completa, una pila TCP/IP, un sistema de archivos o un *parser* JSON traen sus propios búferes estáticos; muchos son configurables (`LWIP_MEM_SIZE`, `FF_MAX_SS`, tamaños de cola).
7. **`-Os`** y **`-ffunction-sections -fdata-sections -Wl,--gc-sections`**: elimina código y datos no referenciados; a veces quita varios KB de RAM de variables de módulos que no usas.

**Lo que no es un recorte**: subir `_Min_Stack_Size` «por seguridad» o quitar el `-Wl,--gc-sections` para que compile. Y «cabe por 50 bytes» es no caber: el heap y la pila crecen en ejecución y el enlazador solo comprueba los mínimos declarados.

**El trozo del linker script que importa** (típico de STM32, para que sepas qué tocar):

```ld
MEMORY {
  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 128K
  RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 20K
}
_Min_Heap_Size  = 0x200;     /* 512 B: baja a 0 si no hay malloc */
_Min_Stack_Size = 0x400;     /* 1 KB */
SECTIONS {
  .isr_vector : { KEEP(*(.isr_vector)) } > FLASH
  .text       : { *(.text*) *(.rodata*) } > FLASH
  .data       : { _sdata = .; *(.data*); _edata = .; } > RAM AT > FLASH   /* AT: copia en flash, vive en RAM */
  _sidata = LOADADDR(.data);
  .bss        : { _sbss = .; *(.bss*) *(COMMON); _ebss = .; } > RAM
  ._user_heap_stack : { . = . + _Min_Heap_Size; . = . + _Min_Stack_Size; } > RAM
}
```

El código de arranque (`startup_*.s` o `Reset_Handler`) copia `_sidata → _sdata.._edata` y pone a cero `_sbss.._ebss` antes de llamar a `main`: por eso las globales tienen su valor al empezar, y por eso una variable que quieras que **sobreviva a un reset** necesita una sección propia (`.noinit`) excluida de ese bucle.

**Verificación**: tras el recorte, `arm-none-eabi-size` debe mostrar `.data + .bss` con margen (RAM usada ≤ 70-80 % del total contando pila y heap), y una prueba de estrés (todas las funciones activas, la peor ruta de llamadas, `printf` con los mayores argumentos) con la pila rellenada con un patrón (`0xA5`) y comprobada después: el *high-water mark* real es lo que necesitas, no lo que el enlazador reservó.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo genero PWM para un motor DC con un timer de STM32 y leo su encoder de cuadratura? Quiero un lazo de velocidad a 1 kHz."},
            {
                "role": "assistant",
                "content": """Son tres temporizadores con tres papeles: uno en modo **PWM** para el puente, otro en modo **encoder** para contar pulsos sin interrupciones, y un tercero (o el SysTick) que dispara el **lazo de control** a 1 kHz. Nada de esto pasa por ISR de pulso a pulso.

**1. PWM.** Frecuencia: **16-25 kHz** (por encima del oído, por debajo de donde las pérdidas de conmutación del puente crecen). Con el temporizador a 84 MHz (TIM1 en un F4), `PSC = 0`, `ARR = 4199` → 20 kHz, y el ciclo de trabajo es `CCR / (ARR + 1)` con 4200 pasos de resolución (12 bits). Modo PWM1, salida en `TIMx_CHy`, y si el puente lo pide, salidas complementarias con **tiempo muerto** (`TIM1`/`TIM8` tienen `CHxN` y `BDTR.DTG`: 100-500 ns para MOSFET con driver típico). Para un puente H con un driver tipo «PWM + DIR», un canal de PWM y un GPIO de dirección; para «dos PWM» (uno por lado), dos canales del mismo temporizador para que estén sincronizados.

```c
/* TIM1 CH1 a 20 kHz, 84 MHz de reloj de timer */
TIM1->PSC  = 0;
TIM1->ARR  = 4199;
TIM1->CCR1 = 0;
TIM1->CCMR1 = (6 << TIM_CCMR1_OC1M_Pos) | TIM_CCMR1_OC1PE;   /* PWM mode 1, preload */
TIM1->CCER  = TIM_CCER_CC1E;
TIM1->BDTR  = TIM_BDTR_MOE;                                  /* main output enable (solo TIM1/TIM8) */
TIM1->CR1   = TIM_CR1_ARPE | TIM_CR1_CEN;
static inline void pwm_set(float d) {                        /* d en [-1, 1] */
    GPIO_DIR = (d >= 0);
    uint32_t ccr = (uint32_t)(fabsf(d) * 4200.0f);
    TIM1->CCR1 = ccr > 4199 ? 4199 : ccr;                    /* preload: se aplica en el siguiente periodo, sin glitch */
}
```

`OC1PE` + `ARPE` (preload) garantizan que `CCR` cambie solo al final del periodo: sin eso, escribir `CCR` a mitad de periodo produce un pulso de anchura rara.

**2. Encoder.** Los temporizadores de propósito general (TIM2/3/4/5 en STM32) tienen **modo encoder** (`SMS = 011`: cuenta en ambos flancos de A y B, ×4): el contador sube o baja solo, según la dirección, hasta 16 o 32 bits, sin una sola interrupción. Con filtro de entrada (`IC1F`/`IC2F`) para rebotes y ruido.

```c
/* TIM3 CH1/CH2 como encoder, modo x4, filtro 0x3 */
TIM3->SMCR  = 3 << TIM_SMCR_SMS_Pos;
TIM3->CCMR1 = (1 << TIM_CCMR1_CC1S_Pos) | (1 << TIM_CCMR1_CC2S_Pos) | (3 << TIM_CCMR1_IC1F_Pos) | (3 << TIM_CCMR1_IC2F_Pos);
TIM3->CCER  = 0;                               /* polaridad normal en ambos */
TIM3->ARR   = 0xFFFF;                          /* o 0xFFFFFFFF en TIM2/TIM5 de 32 bits */
TIM3->CNT   = 0;
TIM3->CR1   = TIM_CR1_CEN;
```

La velocidad se obtiene **por diferencia de cuentas** entre dos lecturas del lazo (método M): `Δcuentas / Δt`. Con un encoder de 1000 ppr ×4 = 4000 cuentas por vuelta y 1 ms de periodo, a 60 rpm (1 vuelta/s) son 4 cuentas por muestra: resolución de velocidad pobre (±25 %) a baja velocidad. Para bajas velocidades, método T (medir el tiempo entre pulsos con *input capture*) o filtrar la estimación; para un motor a cientos de rpm con 1000 ppr, M a 1 kHz va bien. La diferencia se calcula en entero con signo del ancho del contador para que el desbordamiento se anule: `int16_t delta = (int16_t)(TIM3->CNT - cnt_anterior);`.

**3. Lazo a 1 kHz.** Un temporizador básico (TIM6) con interrupción a 1 kHz, o `vTaskDelayUntil` con RTOS, ejecuta el PID. Dentro: leer el encoder, calcular velocidad, filtrar un poco (un filtro IIR de primer orden, α = 0,2-0,3), PID con **anti-windup** y **saturación**, y escribir el PWM. Unas decenas de µs.

```c
typedef struct { float kp, ki, kd, i, prev, out_max; } pid_t;
float pid_paso(pid_t *p, float ref, float med, float dt) {
    float e = ref - med;
    p->i += e * dt;
    float u = p->kp * e + p->ki * p->i + p->kd * (e - p->prev) / dt;
    p->prev = e;
    if (u > p->out_max) { u = p->out_max; if (e > 0) p->i -= e * dt; }     /* anti-windup: no integrar hacia la saturación */
    else if (u < -p->out_max) { u = -p->out_max; if (e < 0) p->i -= e * dt; }
    return u;
}

void TIM6_DAC_IRQHandler(void) {
    TIM6->SR = 0;
    static uint16_t cnt_ant;
    uint16_t cnt = TIM3->CNT;
    int16_t delta = (int16_t)(cnt - cnt_ant); cnt_ant = cnt;
    float rpm = delta * (60.0f * 1000.0f / 4000.0f);          /* cuentas/ms → rpm con 4000 cuentas/vuelta */
    vel_filtrada += 0.25f * (rpm - vel_filtrada);
    pwm_set(pid_paso(&pid_vel, consigna_rpm, vel_filtrada, 0.001f));
}
```

Derivada sobre la **medida** (no sobre el error) si la consigna cambia a saltos, para evitar el pico de la derivada; y limitar la rampa de consigna (aceleración máxima) para que el motor no pida corriente infinita.

**Sintonía rápida**: `ki = kd = 0`, sube `kp` hasta que oscile, baja a la mitad; sube `ki` hasta que elimine el error estacionario sin sobreoscilar mucho; `kd` pequeño o cero (con la cuantificación del encoder, la derivada es ruido). Registra consigna, velocidad y PWM por UART a 1 kHz y dibuja el escalón: tiempo de subida, sobreoscilación, error estacionario. Es más fiable que cualquier fórmula.

**Verificación en hardware**: PWM en el osciloscopio: 20 kHz exactos y anchura proporcional a `CCR`, sin pulsos estrechos al cambiar de valor (preload bien). Encoder: gira el eje una vuelta a mano y `CNT` debe cambiar exactamente 4000 (±0); si cambia 2000, el modo es ×2; si salta de forma errática, falta filtro o hay ruido en el cable (par trenzado, *pull-ups* y 1 nF). Lazo: un pin que conmuta en la ISR a 1 kHz y mide su duración (< 50 µs). Y la prueba de seguridad: PWM a cero y motor parado cuando se detiene el lazo (si el temporizador del lazo falla, el *watchdog* debe llevar el PWM a cero, no dejarlo donde estaba).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo hago tests unitarios de firmware embebido? Todo mi código llama a la HAL y solo puedo probarlo en la placa."},
            {
                "role": "assistant",
                "content": """Se puede probar el 80-90 % del firmware **en el PC**, en milisegundos y en CI, si separas la lógica del hardware con una capa fina. La estructura que lo permite y las herramientas:

**1. Separar en tres capas**, con una interfaz entre cada dos:

- **Lógica** (parsers, máquinas de estado, control, protocolos, cálculo): C puro, sin `#include "stm32f4xx_hal.h"`, sin acceso a registros, sin `HAL_Delay`. Recibe datos por parámetros y devuelve resultados o llama a **funciones de una interfaz** (`salida_set(nivel)`, `bus_escribir(buf, n)`, `reloj_ms()`).
- **Interfaz de hardware** (HAL propia, *board support*): un `.h` con prototipos simples y dos implementaciones: la **real** (envuelve la HAL del fabricante; 5-10 líneas por función) y la **falsa** (*fake/mock*) para el PC.
- **Drivers de periférico** (lo que habla con registros): lo que de verdad solo se prueba en placa, y es la parte más pequeña.

```c
/* hal_propia.h: lo único que la lógica conoce del hardware */
typedef struct { int (*escribir)(const uint8_t *, size_t); int (*leer)(uint8_t *, size_t, uint32_t timeout_ms); } bus_t;
uint32_t reloj_ms(void);
void     gpio_set(int pin, bool nivel);
bool     gpio_get(int pin);

/* sensor.c: lógica probable en PC */
int sensor_leer_temperatura(const bus_t *bus, float *t) {
    uint8_t cmd = 0x2C, raw[2];
    if (bus->escribir(&cmd, 1) != 0) return -1;
    if (bus->leer(raw, 2, 10) != 0) return -2;
    *t = ((raw[0] << 8) | raw[1]) * 175.0f / 65535.0f - 45.0f;
    return 0;
}
```

**2. Inyectar dependencias**: pasa `bus_t *`, el reloj o los *callbacks* como parámetros (o punteros a función en una `struct`), no como símbolos globales que el enlazador resuelve contra la HAL. Así el test construye un `bus_t` falso que devuelve los bytes que quiera. Alternativa sin cambiar firmas: **sustitución en el enlazado** (compilar el test con `fake_hal.c` en vez de `hal_stm32.c`); funciona, pero obliga a un *fake* por módulo global y es menos flexible.

**3. Framework de tests en C**: **Unity** (un `.c` y un `.h`, aserciones claras, el estándar en embebido) con **CMock** si quieres *mocks* generados automáticamente a partir de los `.h`, y **Ceedling** como sistema de construcción que lo junta todo (`ceedling test:all`). Alternativas: **CppUTest** (C++ pero prueba C, con detección de fugas de memoria), **GoogleTest** si ya lo usas, o **pytest** llamando al código C compilado como biblioteca compartida vía `ctypes`/`cffi` (cómodo para generar vectores y comparar con NumPy).

```c
/* test_sensor.c con Unity */
#include "unity.h"
#include "sensor.h"
static uint8_t respuesta[2]; static int fallo_lectura;
static int fake_escribir(const uint8_t *b, size_t n) { TEST_ASSERT_EQUAL_UINT8(0x2C, b[0]); return 0; }
static int fake_leer(uint8_t *b, size_t n, uint32_t t) { if (fallo_lectura) return -1; memcpy(b, respuesta, n); return 0; }
static const bus_t bus_falso = { fake_escribir, fake_leer };

void test_conversion_25_grados(void) {
    respuesta[0] = 0x66; respuesta[1] = 0x66;           /* 0x6666 → 25,0 °C */
    float t; TEST_ASSERT_EQUAL_INT(0, sensor_leer_temperatura(&bus_falso, &t));
    TEST_ASSERT_FLOAT_WITHIN(0.05f, 25.0f, t);
}
void test_fallo_de_bus_se_propaga(void) {
    fallo_lectura = 1; float t;
    TEST_ASSERT_EQUAL_INT(-2, sensor_leer_temperatura(&bus_falso, &t));
}
```

Compilado con `gcc` nativo (no `arm-none-eabi`) y con `-fsanitize=address,undefined`: los desbordamientos de búfer y el comportamiento indefinido que en la placa son un HardFault aleatorio aquí son un mensaje con la línea.

**4. Qué se prueba dónde**:

| En el PC (rápido, cada commit) | En la placa (lento, cada versión) |
|---|---|
| Parsers de protocolo, con tramas corruptas, truncadas, límites | Que el periférico real responde (I²C, SPI, UART) |
| Máquinas de estado: todas las transiciones, incluidas las inválidas | *Timing* real: duración de ISR, jitter del lazo |
| Control (PID, filtros) contra un modelo de planta en C o Python | Consumo, temperatura, EMI |
| Gestión de colas, búferes circulares, aritmética con desbordamiento | Arranque, bootloader, reset por watchdog |
| Lógica de negocio: umbrales, alarmas, calibración | Prueba de integración completa con hardware externo |

Para lo de la placa, un **test de hardware automatizado** (*hardware-in-the-loop* mínimo): el firmware con un comando de «autotest» por UART que ejercita cada periférico y reporta, lanzado desde un script de Python en CI con una placa conectada por USB (`pytest` + `pyserial`; OpenOCD/pyOCD para flashear). No sustituye a los tests unitarios; los complementa con lo que ellos no ven.

**5. Trampas y cómo evitarlas**:

- **Tiempo**: la lógica nunca llama a `HAL_GetTick` directamente; recibe `ahora_ms` o usa `reloj_ms()` de la interfaz, que el test controla («avanza 1001 ms y comprueba que expira el *timeout*»).
- **Interrupciones**: la ISR real solo llama a una función de la lógica (`uart_rx_byte(b)`), que es lo que el test llama directamente.
- **Tipos y endianidad**: el PC es de 64 bits y *little-endian* como el Cortex-M; `int` es de 32 en ambos, pero `long` no (64 en PC Linux, 32 en ARM): usa `<stdint.h>` siempre. Y `-m32` o `-Wconversion` para cazar supuestos.
- **`#ifdef TEST` en la lógica**: señal de que falta una interfaz; evítalo.
- **Cobertura**: `gcov`/`lcov` sobre los tests nativos te dice qué ramas de la máquina de estados nunca se ejercitan; apunta al 80 %+ en la lógica.

**Comprobación de que la separación es real**: la lógica debe compilar en el PC con `gcc -c sensor.c` sin `-I` hacia la HAL del fabricante. Si no compila, hay una dependencia que colarse; muévela a la interfaz. Y el `make test` completo debe correr en menos de un segundo, porque un test lento es un test que no se ejecuta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo saco mensajes de depuración de un micro sin ralentizarlo? printf por UART me cambia el timing y los bugs desaparecen."},
            {
                "role": "assistant",
                "content": """Lo que cambia el *timing* no es el `printf` en sí, es **esperar a la UART**: cada carácter a 115200 baudios son 87 µs bloqueados, y un mensaje de 40 caracteres son 3,5 ms. Hay cuatro formas de evitarlo, de menos a más intrusiva en el código:

**1. RTT (Real-Time Transfer) de SEGGER**, o su equivalente libre en OpenOCD/pyOCD. El micro escribe en un **búfer circular en RAM**; el depurador (J-Link, o cualquier SWD con OpenOCD `rtt`) lee ese búfer por SWD en segundo plano **sin parar el núcleo**. Coste en el micro: una copia a memoria, ~1 µs por mensaje, sin ISR ni periférico. Funciona en cualquier Cortex-M con solo `SWDIO/SWCLK`, también dentro de ISR, y a varios MB/s. Es la mejor opción para depuración:

```c
#include "SEGGER_RTT.h"
SEGGER_RTT_printf(0, "adc=%u t=%lu\\n", valor, HAL_GetTick());   /* no bloquea; si el búfer se llena, descarta (modo configurable) */
```

Con OpenOCD: `rtt setup 0x20000000 0x10000 "SEGGER RTT"`, `rtt start`, `rtt server start 9090 0` y `nc localhost 9090`. Con pyOCD: `pyocd rtt`.

**2. SWO / ITM** (Cortex-M3 y superiores, necesita el pin `SWO` además de SWD): el núcleo tiene un puerto de traza en el que escribes con `ITM_SendChar`; sale por `SWO` a 1-2 Mb/s sin bloquear (la escritura en el registro ITM tarda unos ciclos; si el FIFO está lleno, espera). Vivado... Cube/STM32CubeIDE, OpenOCD (`tpiu config`) y `swo` de pyOCD lo leen. Además del texto, el ITM/DWT dan **traza de eventos**: excepciones, muestreo periódico del `pc` (un perfilador estadístico sin tocar el código), y *watchpoints* de datos. Menos universal que RTT (necesita el pin y un adaptador que lo capture), pero el perfilado por `pc` es muy valioso.

**3. UART con DMA y búfer** (si solo tienes UART): el `printf` escribe en un búfer circular en RAM y el DMA lo vacía por la UART; el coste para el código es la copia. Lo que **no** debe hacer: esperar a que haya sitio (si el búfer se llena, descartar y contar). Con un búfer de 1-2 KB a 921600 baudios, caben 100 mensajes por ms sin bloquear.

```c
static uint8_t  tx_buf[2048];
static volatile uint16_t tx_cab, tx_cola;     /* cab: productor (printf); cola: la avanza el DMA al terminar */
static volatile uint32_t descartados;

int _write(int fd, const char *p, int n) {            /* newlib llama aquí desde printf */
    for (int i = 0; i < n; i++) {
        uint16_t sig = (tx_cab + 1) & 2047;
        if (sig == tx_cola) { descartados++; break; }
        tx_buf[tx_cab] = p[i]; tx_cab = sig;
    }
    uart_dma_arrancar_si_parado();                     /* lanza un DMA con el tramo contiguo [cola, cab) o [cola, fin) */
    return n;
}
```

**4. Sin texto: registro binario y pines.** Para *timing* fino, nada supera **un pin por evento** (`GPIOx->BSRR`: 1 ciclo) y un analizador lógico: entrada y salida de cada ISR y tarea en pines distintos te da el diagrama temporal real sin perturbar nada. Y para datos: **registrar valores en un array en RAM** (un *trace buffer* de `struct { uint32_t t; uint16_t id, valor; }`) en lugar de formatear texto; se vuelca después por RTT o se lee con el depurador parado (`x/100dw buf` en GDB, o exportando a CSV). Formatear cuesta 10-50 µs; guardar un `struct`, 0,1 µs.

**Reglas para que la depuración no se convierta en el bug**:

- Nunca `printf` con `%f` en una ISR ni en tareas con plazo: la conversión de flotante en newlib tarda cientos de µs y usa `malloc`. Imprime enteros (`valor_x1000`) o guarda binario.
- Niveles (`LOG_DEBUG/INFO/WARN/ERROR`) con macro que compila a nada por debajo del nivel elegido, no un `if` en tiempo de ejecución que sigue evaluando los argumentos.
- Marca de tiempo en cada mensaje (`DWT->CYCCNT` para µs, o el tick) y el nombre de la tarea/ISR: un registro sin tiempo no sirve para carreras.
- El búfer de RTT/DMA **descarta** cuando se llena y lo cuenta; nunca bloquea. Un contador de descartes que sube te avisa de que estás registrando más de lo que cabe, que es información, no un fallo.
- Para bugs que «desaparecen» al depurar: deja el registro mínimo **siempre compilado** en producción (RTT o binario en RAM `.noinit` que sobrevive a un reset), y lee el búfer después del fallo. Un *post-mortem* de los últimos 200 eventos antes del HardFault resuelve lo que ninguna sesión interactiva reproduce.

**Verificación de que no perturba**: mide la duración de la ISR o del lazo crítico con el pin de antes **con y sin** el registro activo: la diferencia debe ser de microsegundos (RTT/binario) y nunca de milisegundos (UART bloqueante). Si tras pasar a RTT el bug «vuelve a aparecer», bien: ahora puedes verlo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Necesito guardar configuración y un registro de eventos en la flash interna del micro. ¿Cómo evito desgastarla y cómo hago que un corte de luz no la corrompa?"},
            {
                "role": "assistant",
                "content": """La flash interna tiene dos limitaciones que marcan el diseño: se borra **por sectores** (2-128 KB, según chip) y solo se puede escribir de 1 a 0 sin borrar, y cada sector aguanta **10 000-100 000 ciclos de borrado**. Escribir la configuración «en su sitio» cada vez (borrar + escribir el sector) agota los ciclos en semanas si guardas a menudo, y un corte entre el borrado y la escritura deja el sector vacío. Las dos técnicas estándar:

**1. Registro de solo adición (*append-only journal*) para configuración y eventos.** No sobrescribes: cada nueva versión se **añade** a continuación de la anterior en un sector, como un registro. Al leer, la última entrada válida es la vigente. Cuando el sector se llena, copias la entrada vigente a un segundo sector, lo marcas activo y borras el primero. Cada escritura de configuración cuesta solo el tamaño de la entrada, y el sector se borra una vez por cada `tamaño_sector / tamaño_entrada` escrituras: con un sector de 2 KB y entradas de 32 bytes, 64 escrituras por borrado → con 10 000 ciclos, 640 000 escrituras de configuración. Dos sectores (A/B) para la rotación.

Formato de entrada, diseñado para sobrevivir a cortes:

```c
typedef struct {
    uint16_t magic;      /* 0xC0F1: marca de entrada; 0xFFFF = espacio libre (flash borrada) */
    uint16_t longitud;
    uint32_t secuencia;  /* creciente; la mayor válida es la vigente */
    uint8_t  datos[24];
    uint16_t crc;        /* sobre todo lo anterior */
    uint16_t fin;        /* 0x0000 escrito en ÚLTIMO lugar: marca "entrada completa" */
} entrada_t;             /* 36 bytes; redondear al múltiplo de la unidad de escritura del chip (8 o 16 en flash con ECC) */
```

Escritura: (1) encontrar el primer hueco libre (todo `0xFF`), (2) escribir todos los campos **salvo `fin`**, (3) escribir `fin = 0`. Si se corta antes del paso 3, la entrada tiene `fin = 0xFFFF` y se ignora al leer; la anterior sigue siendo la vigente. Si se corta a mitad del paso 2, el CRC no cuadra: también se ignora. Al leer, se recorre el sector, se valida cada entrada (magic, CRC, fin) y se queda la de mayor `secuencia`.

Rotación: cuando no cabe una entrada más, (1) escribir la vigente en el sector B como primera entrada, (2) escribir en B una marca de «sector activo» con un contador de época mayor que el de A, (3) borrar A. Si se corta entre 1 y 3, los dos sectores tienen datos: gana el de época mayor con contenido válido, y el otro se borra en el siguiente arranque.

**2. Flash con ECC (STM32 L4/G4/H7/U5, muchos otros modernos)**: la unidad de escritura es de 8 o 16 bytes y **no se puede reescribir** una palabra sin borrar (ni siquiera de 1 a 0): el ECC lo detecta como error y a veces provoca un fallo al leer. El truco de «escribir `fin` después» tiene que respetar esa unidad: `fin` en su propia palabra de 8/16 bytes, no compartida con el CRC. Y una palabra escrita a medias por un corte puede dar **error de ECC al leer** (NMI o HardFault en algunos chips): el lector debe tolerarlo (manejar la NMI de ECC marcando la entrada como inválida, o leer con comprobación previa en chips que lo permiten). Lee la sección de ECC de tu manual de referencia antes de diseñar; es la fuente de más cuelgues inexplicables en este campo.

**3. Para un registro de eventos grande** (miles de entradas), lo mismo con **varios sectores en anillo**: cada sector lleva una cabecera con número de época; se escribe en el más nuevo hasta llenarlo, se borra el más antiguo y se continúa. Las entradas de tamaño fijo con `magic`+CRC+`fin` se recorren igual.

**4. Alternativas que ahorran trabajo**:

- **Bibliotecas hechas**: `EEPROM emulation` de ST (X-CUBE-EEPROM), **LittleFS** (sistema de archivos para flash, con nivelado de desgaste y tolerancia a cortes por diseño; 4-8 KB de código; para flash interna configura el tamaño de bloque al del sector) y **SPIFFS** (más antiguo). LittleFS es la opción correcta si tienes > 2-3 tipos de datos o archivos de tamaño variable.
- **FRAM externa** (I²C/SPI, 4-256 KB): escrituras ilimitadas en la práctica (10¹⁴), sin borrado, byte a byte, a velocidad de bus, y sin problema de cortes a nivel de celda (solo la atomicidad del *struct*: escribe con secuencia + CRC igual). Cuesta 1-3 € y elimina toda la complejidad anterior para configuración y contadores que cambian mucho.
- **EEPROM real** (en micros que la tienen: STM32L0/L1, AVR, PIC): 100 000-1 000 000 ciclos por byte y escritura por byte; sigue necesitando atomicidad (secuencia + CRC), pero no rotación.

**5. Lo que nunca hay que hacer**: escribir en flash desde una ISR o con el *watchdog* a punto de expirar (un borrado de sector tarda 20-100 ms y en *single bank* para la CPU: alimenta el *watchdog* antes o usa *dual bank*); guardar contadores que cambian cada segundo (horas de funcionamiento, por ejemplo) en flash directamente: acumúlalos en RAM y guarda cada 10-60 minutos o al detectar caída de alimentación (un comparador en la entrada del regulador que avise 5-10 ms antes de que caiga la tensión: tiempo de sobra para una escritura de 32 bytes, no para un borrado).

**Verificación**: un test en el PC con un *fake* de flash (un array con reglas de «solo de 1 a 0» y «borrado por sector») que ejecuta 100 000 escrituras con **cortes simulados** en cada posible punto (el *fake* lanza un «corte» tras N bytes escritos, para N de 0 al tamaño de la entrada), y comprueba que tras cada corte la lectura devuelve la última entrada completa o la anterior, nunca basura ni nada. En placa: 1000 ciclos de guardar + cortar alimentación con un relé controlado por script, leyendo la configuración tras cada arranque; y un contador de borrados por sector en los metadatos para saber en campo cuánto desgaste llevas.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo funcionan las prioridades de interrupción en Cortex-M (NVIC) y por qué FreeRTOS me obliga a configurar configMAX_SYSCALL_INTERRUPT_PRIORITY? Me he liado con los números."},
            {
                "role": "assistant",
                "content": """La confusión viene de dos convenciones cruzadas: en el NVIC, **número menor = prioridad más alta** (0 es la máxima), y cada fabricante implementa solo algunos bits de prioridad, de modo que el valor que escribes se desplaza. Vamos por partes.

**1. Bits de prioridad.** El registro de prioridad de cada interrupción tiene 8 bits, pero el chip implementa solo los **N más significativos** (ST: 4 bits → 16 niveles; NXP y Nordic: 2-4 bits; algunos 3). Con 4 bits, las prioridades válidas van de 0 a 15 y se escriben como `prio << 4` en el registro. CMSIS lo esconde: `NVIC_SetPriority(IRQn, 5)` hace el desplazamiento por ti con `__NVIC_PRIO_BITS`. Pero si lees el registro crudo o pasas el valor a FreeRTOS, ves el valor desplazado: prioridad 5 es `0x50`.

**2. Preempción y subprioridad.** Los bits implementados se reparten entre **grupo de preempción** (puede interrumpir a una ISR en curso) y **subprioridad** (solo decide el orden entre pendientes con el mismo grupo; no interrumpe). Lo configura `NVIC_SetPriorityGrouping` (`HAL_NVIC_SetPriorityGrouping(NVIC_PRIORITYGROUP_4)` en ST: los 4 bits a preempción, 0 a subprioridad). **Usa todos los bits para preempción**; la subprioridad casi nunca aporta nada y confunde. FreeRTOS lo exige.

**3. Anidamiento.** Una ISR de prioridad 3 puede ser interrumpida por una de prioridad 0-2, no por una de 3 o mayor. Es automático en el NVIC; no hay que habilitar nada en la ISR. Un ISR nunca es interrumpida por una de **igual** prioridad.

**4. FreeRTOS y `configMAX_SYSCALL_INTERRUPT_PRIORITY`.** El *kernel* necesita secciones críticas: para protegerlas, en vez de deshabilitar todas las interrupciones, sube `BASEPRI` a un umbral, con lo que las interrupciones de prioridad **lógicamente mayor** (número menor) que ese umbral siguen funcionando **pero no pueden llamar a ninguna API de FreeRTOS**, y las de prioridad menor o igual quedan enmascaradas durante la sección crítica y sí pueden usar las API `FromISR`. Ese umbral es `configMAX_SYSCALL_INTERRUPT_PRIORITY`, y se da **ya desplazado** (`0x50` para prioridad 5 con 4 bits), mientras `configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY` (5) es la versión sin desplazar para pasarla a `NVIC_SetPriority`. Con ST, el valor habitual es 5:

| Prioridad NVIC (ST, 4 bits) | Puede llamar API `FromISR` | Enmascarada en secciones críticas | Para |
|---|---|---|---|
| 0-4 | **no** (configASSERT salta si lo haces) | no (latencia mínima garantizada) | control de motor, seguridad, captura de tiempo exacta: solo tocan hardware y variables propias |
| 5-15 | sí | sí (unos µs de latencia extra) | todo lo que habla con tareas: UART, DMA, temporizadores de aplicación, botones |
| 15 (la mínima) | — | — | `PendSV` y `SysTick` del propio kernel: FreeRTOS los pone ahí (`configKERNEL_INTERRUPT_PRIORITY = 0xF0`) |

El error típico: dejar una interrupción en la prioridad por defecto **0** (la HAL de ST las crea a 0 si no dices otra cosa) y llamar a `xQueueSendFromISR` desde ella. Con `configASSERT` definido, FreeRTOS lo detecta en `vPortValidateInterruptPriority` y se para; sin él, corrompe las estructuras del kernel de forma intermitente. Regla: **toda ISR que use una API de FreeRTOS, prioridad ≥ 5** (numéricamente), y `configASSERT` siempre definido en desarrollo.

**5. `__disable_irq()` frente a `BASEPRI`**: `__disable_irq()` (PRIMASK) bloquea todo, incluidas las de prioridad 0-4; `taskENTER_CRITICAL()` solo bloquea hasta el umbral. Si tu código tiene secciones críticas propias, usa las del kernel (`taskENTER_CRITICAL` / `taskENTER_CRITICAL_FROM_ISR`) para no romper la garantía de latencia de las prioridades altas. Y nunca `__enable_irq()` a ciegas al final: restaura el estado anterior (PRIMASK o BASEPRI guardado).

**6. Una asignación razonable para un sistema típico**:

```c
HAL_NVIC_SetPriorityGrouping(NVIC_PRIORITYGROUP_4);          /* todos los bits a preempción */
HAL_NVIC_SetPriority(TIM1_UP_TIM10_IRQn, 1, 0);               /* lazo de corriente del motor: por encima del kernel, sin API */
HAL_NVIC_SetPriority(EXTI15_10_IRQn,     2, 0);               /* parada de emergencia: igual */
HAL_NVIC_SetPriority(DMA2_Stream0_IRQn,  6, 0);               /* ADC por DMA: notifica a una tarea */
HAL_NVIC_SetPriority(USART2_IRQn,        7, 0);               /* UART: cola a una tarea */
HAL_NVIC_SetPriority(I2C1_EV_IRQn,       8, 0);
HAL_NVIC_SetPriority(I2C1_ER_IRQn,       8, 0);
/* SysTick y PendSV: FreeRTOS los deja en 15 */
```

**Verificación**: imprime (o mira en el depurador, registros `NVIC->IPR[]`) la prioridad real de cada interrupción habilitada tras la inicialización y compárala con tu tabla: la HAL y algunas bibliotecas (USB, Ethernet, SDIO) las cambian por su cuenta. Con `configASSERT` activo, ejecuta cada camino de ISR al menos una vez; si alguno llama a una API con prioridad < 5, parará ahí. Y con los pines por ISR en el analizador lógico, comprueba que la de prioridad 1 (motor) nunca se retrasa por las de 6-8: su *jitter* debe ser de ciclos, no de microsegundos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "How do I choose a microcontroller for a new product? There are thousands of parts and I keep going in circles between STM32, ESP32, nRF52, RP2040 and so on."},
            {
                "role": "assistant",
                "content": """Pick by **constraints first, ecosystem second, part number last**. Most of the thousands of parts are eliminated by five questions, and the remaining choice is about the tools and the supply chain, not the silicon.

**1. The eliminating questions**

| Question | What it eliminates |
|---|---|
| **Radio?** Which: BLE, Wi-Fi, 802.15.4/Thread/Zigbee, LoRa, cellular | No radio → STM32/NXP/Microchip/RP2040 class. BLE only → nRF52/nRF54, STM32WB, EFR32. Wi-Fi → ESP32 family (almost alone at low cost), or an external module. Thread/Zigbee → nRF52840/nRF54, EFR32, ESP32-C6/H2. LoRa → STM32WL or an external SX126x |
| **Battery?** Target current in sleep and average | Battery for months/years → parts with ≤ 1-2 µA stop-with-RTC and fast wake-up (STM32L/U, nRF52, EFM32, MSP430, SAML). Mains or USB powered → anything |
| **Peripherals that must be hardware** | Motor control needs advanced timers with dead-time (STM32 G4/F3/F4, dsPIC); USB device → built-in USB (not RP2040 PIO tricks if you need certification simplicity); Ethernet MAC → STM32F4/F7/H7, i.MX RT, SAME5x; a display with RGB interface → LTDC on STM32F4/F7/H7, i.MX RT; a camera → DCMI; high-res ADC (16-bit, differential) → STM32H7/G4, SAMD5x, or external; CAN-FD → STM32G4/H7, SAME5x, RP2350 via PIO (no) |
| **Compute and memory** | A UI with fonts and images, TLS, or signal processing at kHz → ≥ 100 MHz Cortex-M4F/M7/M33, ≥ 256 KB RAM; a sensor node → M0+/M3 at 48 MHz with 32 KB is plenty. Count RAM for the stacks you will actually need (TLS alone wants 40-60 KB) |
| **Security requirements** | Secure boot, hardware crypto, TrustZone, PUF → Cortex-M33 parts (STM32U5/L5, nRF54, LPC55, SAML11, ESP32-C3/S3 with secure boot v2 and flash encryption) |

**2. Ecosystem, which costs you more hours than the chip costs euros**

- **Toolchain and HAL quality**: ST has the largest community and the most tutorials; its HAL is verbose but complete, and LL drivers exist for lean code. Nordic's SDK is now Zephyr-based (nRF Connect): excellent for BLE, steeper learning curve. ESP-IDF is FreeRTOS-based, well documented, with Wi-Fi/BLE stacks that just work. RP2040/RP2350 SDK is small and pleasant; PIO is unique for custom interfaces. NXP MCUXpresso is solid; Microchip's MPLAB Harmony is heavier.
- **RTOS and middleware you will need**: FreeRTOS runs everywhere; Zephyr covers most (and brings drivers, shell, logging, device tree); if you want Rust, Embassy supports STM32, nRF and RP2040 best.
- **Debug**: SWD with a cheap probe works on all of these; ETM trace only on larger parts. Make sure your chosen part has a dev kit with a built-in debugger (Nucleo, nRF DK, ESP32 DevKit with JTAG over USB on S3/C3, Pico with picoprobe).
- **Longevity and supply**: for a product you must be able to buy the part for 5-10 years. ST, NXP, Microchip and Renesas publish longevity commitments; check the distributor stock and lead time **today** for the exact package, and pick a part with pin-compatible siblings (STM32 is good at this: F4 → F7, L4 → L5/U5 families share pinouts) so you can swap if one dries up. The 2021-2023 shortage took STM32F1/F4 to 52-week lead times; design-in a second source footprint if volume matters.
- **Cost**: for ≤ 1000 units, the chip price barely matters compared with engineering time; pick the easiest ecosystem. For 100 k units, 1 € per unit is 100 k€, and the cheapest adequate part (CH32V, PY32, GD32, Nuvoton, or the smallest STM32C0/G0) becomes worth the extra tooling pain.

**3. The usual short list, by product type**

| Product | First choice | Second |
|---|---|---|
| Sensor node, BLE, coin cell | nRF52832/nRF52840 (or nRF54L15) | STM32WB55 |
| IoT device with Wi-Fi, mains powered | ESP32-S3 (or C3/C6 if small) | STM32 + external Wi-Fi module |
| Industrial controller, CAN, Ethernet, no radio | STM32H7 / STM32F4 | NXP i.MX RT (more compute), SAME5x |
| Motor drive | STM32G4 (timers, op-amps, comparators, fast ADC) | dsPIC33, TI C2000 |
| Wearable with display | nRF5340 (dual core, BLE on one) | STM32U5 (low power, graphics) |
| Cheap, high volume, no radio | STM32C0/G0, CH32V003 (RISC-V, cents) | PY32, Nuvoton M0 |
| Hobby/prototype with odd interfaces | RP2040/RP2350 (PIO) | Teensy 4.x (i.MX RT, fastest) |
| Hard real-time + Linux-like features | i.MX RT1170 (M7 + M4) | STM32MP1 (A7 + M4, actual Linux) |

**4. Decide and verify, in that order**

1. Write the five answers down in one page; shortlist 2-3 parts that satisfy all of them with ≥ 30 % margin in RAM/flash (firmware always grows) and ≥ 2× in pins (you will add a sensor).
2. Buy the dev kits for the two finalists (30-60 € each) and do the **riskiest thing** of your product on each in a week: the radio range test, the sleep current measurement, the display refresh, the motor loop timing. One of them will reveal a problem the datasheet did not.
3. Check the errata sheet of the chosen part for your peripherals (I²C and USB erratas are common and painful) and the distributor availability in your package. Then, and only then, start the schematic.

The circle you are in ends when you accept that STM32, nRF52, ESP32 and RP2040 are all fine chips and the question is which **constraints** you actually have; a product that needs Wi-Fi is an ESP32 question, a coin-cell BLE product is an nRF question, and a motor controller is an STM32G4 question, regardless of how many parts the catalog lists.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Mi reloj de tiempo real atrasa 3 minutos al mes. ¿Es normal? ¿Cómo lo mejoro sin un módulo GPS?"},
            {
                "role": "assistant",
                "content": """3 minutos al mes son **70 ppm** de error (180 s / 2 592 000 s). Un cristal de reloj de 32,768 kHz tiene una tolerancia de fábrica de ±20 ppm y un coeficiente de temperatura parabólico de unos −0,035 ppm/°C² alrededor de 25 °C: a 10 °C o a 40 °C ya va 8 ppm lento, y a 0 °C, 22 ppm. Así que 70 ppm es **más** de lo que debería dar el cristal solo; lo normal mal compensado son 20-40 ppm (1-2 minutos al mes). Las causas por orden:

1. **Condensadores de carga equivocados.** El cristal especifica una capacidad de carga `C_L` (6, 7, 9 o 12,5 pF); el oscilador del micro ve `C_L = (C1·C2)/(C1+C2) + C_parásita`. Con `C_L` mayor que la nominal el cristal oscila **lento**; con menor, rápido. Una placa con dos condensadores de 22 pF (típico de cristales de 12,5 pF) para un cristal de 6 pF da varias decenas de ppm de atraso. Comprueba la hoja de datos del cristal y la capacidad parásita (2-5 pF de pistas y pines) y pon `C1 = C2 = 2·(C_L − C_parásita)`: para 6 pF con 3 pF parásitos, 6 pF cada uno; para 12,5 pF, 18-20 pF.
2. **Trazado**: pistas largas o cerca de señales digitales (capacidad variable, acoplamiento), sin anillo de masa, o un plano de masa **bajo** las pistas del cristal con mucha capacidad. Pistas cortas (< 1 cm), anillo de masa alrededor, sin nada debajo.
3. **Potencia de excitación** (*drive strength*) del oscilador mal configurada: muy baja y a veces no arranca o lo hace fuera de frecuencia; muy alta y acelera el envejecimiento. Los STM32 tienen `LSEDRV`; usa la mínima que arranque de forma fiable a −20 °C.
4. **Un cristal barato de ±50-100 ppm** o uno que no es de reloj (los de 32 kHz de 1 € de dudosa procedencia). Especifica ±10-20 ppm de un fabricante conocido.
5. **Compensación por temperatura ausente** en un equipo que vive en exteriores o en una caja que se calienta.

**Medir antes de tocar**: saca el reloj por un pin (STM32: `RCC_MCO` con LSE, o la salida de calibración del RTC `RTC_CALIB` a 512 Hz o 1 Hz) y mídelo con un frecuencímetro de referencia conocida, o compara con un pulso de 1 PPS de un GPS prestado durante un día, o simplemente contra la hora de red (NTP) de un PC durante una semana con un registro de las diferencias. Con el número de ppm **y** la temperatura ambiente apuntada, sabes cuánto es cristal y cuánto es temperatura.

**Mejoras, de más barata a más precisa**:

1. **Calibración en fábrica (o en el banco)**: todos los RTC modernos tienen un registro de **calibración digital** que añade o quita pulsos del contador periódicamente (STM32: `RTC_CALR`, ±487 a +488 ppm en pasos de 0,95 ppm; otros micros tienen equivalente). Mides el error de cada unidad una vez (30-60 s contra referencia bastan para ±1 ppm) y escribes la corrección en la flash. Resultado: ±2-3 ppm a temperatura constante (5-8 s al mes). Cuesta un minuto por unidad en producción.
2. **Compensación por temperatura en firmware**: el micro lee su sensor de temperatura (o uno externo cerca del cristal) cada minuto y ajusta la calibración según la parábola del cristal (`Δf/f = −0,035 · (T − 25)²` ppm; el coeficiente exacto lo da el fabricante del cristal). Resultado: ±3-5 ppm en todo el rango. Es lo que hace un «TCXO por software».
3. **Un cristal de reloj con mejor tolerancia** (±5-10 ppm) y, sobre todo, **un TCXO de 32,768 kHz** o un **RTC externo con compensación integrada** (DS3231, RV-3028, RV-8803, PCF2131): ±2-5 ppm de −40 a +85 °C **sin** que tú hagas nada, con su propia batería de respaldo opcional. 1-5 €. Es la solución correcta para un producto que debe mantener la hora en cualquier sitio: 5 ppm son 13 s al mes, 2,6 minutos al año.
4. **Sincronización externa periódica**: si el equipo tiene **cualquier** conectividad (Wi-Fi, LTE, BLE con un teléfono, RS-485 con un maestro, DCF77/WWVB en Europa/EE. UU.), corrige la hora cada día: entonces lo que importa es la deriva **entre sincronizaciones**, y 70 ppm en un día son 6 segundos, que a menudo es aceptable. NTP/SNTP por Wi-Fi da ±50 ms; un teléfono por BLE, ±1 s; un GPS, ±1 µs (y no hace falta que sea «un módulo» caro: los de 5 € con 1 PPS sirven para calibrar la unidad en el banco aunque no vayan en el producto).
5. **Modelo de envejecimiento**: los cristales derivan ±3-5 ppm el primer año y menos después; con la calibración 1 hecha a los 6 meses en lugar de a la salida de fábrica, o repetida en cada sincronización (ajustar la calibración digital según la deriva observada desde la última sincronización, un lazo de control lento), el error se mantiene en pocos ppm toda la vida.

**Lo que no funciona**: «ajustar en software sumando N segundos al día» sin usar el registro de calibración: funciona pero descalibra los eventos del RTC (alarmas, *wake-up*) y es lo mismo que el registro hace bien; y corregir por temperatura con el sensor interno del micro cuando el cristal está en otra parte de la placa a otra temperatura (mide junto al cristal o acepta ±2-3 °C de error, que son 0,3 ppm: bien).

**Verificación**: tras calibrar, registra la diferencia contra una referencia cada hora durante dos semanas **con la temperatura**: la pendiente de la recta es el error residual en ppm (objetivo ≤ 3-5 con calibración; ≤ 1-2 con compensación térmica o TCXO), y si la diferencia sigue a la temperatura (sube en las noches frías), lo que queda es el coeficiente térmico y la compensación 2 o un TCXO lo resuelve.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo refresco una pantalla TFT por SPI sin que el micro se quede bloqueado? Uso un ILI9341 de 320x240 y la animación va a tirones."},
            {
                "role": "assistant",
                "content": """Un ILI9341 a 320×240×16 bits son 153 600 bytes por fotograma; por SPI a 40 MHz, 31 ms solo en transferir (32 fps como máximo teórico). Si lo haces con `HAL_SPI_Transmit` bloqueante y píxel a píxel con un *chip select* y un comando por píxel, tardas 10× más y la CPU no hace nada más mientras tanto: ahí están los tirones. Tres cambios, en orden de efecto:

**1. Transferir regiones, no píxeles.** El controlador tiene un comando de **ventana** (`CASET`/`PASET` = columnas y páginas, luego `RAMWR`) tras el cual acepta un flujo continuo de píxeles que rellena la ventana. Un rectángulo de 100×50 son 3 comandos y 10 000 bytes seguidos, no 5000 transacciones. Toda la biblioteca gráfica debe trabajar así: dibujar en un búfer en RAM y volcar **solo el rectángulo que cambió** (*dirty rectangle*).

**2. SPI por DMA, sin bloquear.** El DMA envía los bytes mientras la CPU dibuja el siguiente rectángulo; una interrupción al terminar permite encadenar. A 40 MHz de SPI (el ILI9341 admite hasta ~50-60 MHz para escritura aunque la hoja diga 10) y en modo de 16 bits (`SPI_DATASIZE_16BIT`, para no transmitir byte a byte con hueco entre bytes), el bus va al 95 % de ocupación. Mantén `CS` bajo durante toda la ráfaga y `D/C` alto (datos); un `CS` por píxel añade µs de hueco cada 2 bytes.

```c
/* Volcado de un rectángulo del framebuffer (RGB565 en RAM) por DMA; no bloquea */
static volatile bool dma_ocupado;
void lcd_volcar_rect(uint16_t x, uint16_t y, uint16_t w, uint16_t h, const uint16_t *pix) {
    while (dma_ocupado) { /* o encolar: mejor que esperar */ }
    lcd_set_window(x, y, x + w - 1, y + h - 1);          /* CASET, PASET, RAMWR: 3 comandos cortos, bloqueantes está bien */
    LCD_DC_DATA(); LCD_CS_LOW();
    dma_ocupado = true;
    HAL_SPI_Transmit_DMA(&hspi1, (uint8_t *)pix, w * h);   /* en modo 16 bits, "size" son palabras */
}
void HAL_SPI_TxCpltCallback(SPI_HandleTypeDef *h) { LCD_CS_HIGH(); dma_ocupado = false; /* notificar a la tarea gráfica */ }
```

El rectángulo tiene que ser **contiguo en memoria** para un solo DMA: o el *framebuffer* es de la anchura de la ventana (volcar filas completas), o se copia la región a un búfer lineal antes, o se usa un DMA 2D si el micro lo tiene (DMA2D en STM32F4/F7/H7: copia y convierte formato por hardware).

**3. Doble búfer o *framebuffer* parcial.** Un *framebuffer* completo son 150 KB de RAM: cabe en un F4 de 192 KB con poco margen, en un F7/H7 sobra, en un F1 o un ESP32 clásico (con sus 320 KB fragmentados) a veces no. Opciones:

- **Framebuffer completo + rectángulos sucios**: la CPU dibuja en RAM (rápido, sin SPI), se anota la unión de las zonas modificadas y al final del ciclo se vuelcan solo esas. Para una interfaz con un reloj y unos iconos que cambian, son unos KB por fotograma: 60 fps sin esfuerzo.
- **Doble búfer**: dos *framebuffers*; mientras el DMA vuelca uno, la CPU dibuja en el otro. 300 KB de RAM; vale la pena solo si **todo** cambia cada fotograma (vídeo, un juego).
- **Búfer de franjas** (lo que hacen LVGL y TouchGFX por defecto con poca RAM): un búfer de 320×20-40 líneas (13-26 KB); se renderiza la pantalla en franjas y cada una se vuelca por DMA mientras se dibuja la siguiente. Permite pantalla completa con 1/10 de la RAM a costa de redibujar todo cada vez.

**4. Una biblioteca que ya hace todo esto**: **LVGL** (gratis, con *dirty rectangles*, doble búfer parcial, DMA a través de un *callback* `flush_cb` que tú implementas con el código de arriba, y `lv_disp_flush_ready()` desde el *callback* del DMA). Escribir tu propia gestión de regiones sucias es un proyecto; adaptar LVGL son 50 líneas.

**5. Lo que aún puede dar tirones** con todo lo anterior:

- **Dibujar en la misma tarea que hace otras cosas lentas** (leer un sensor por I²C bloqueante, escribir en flash): la tarea gráfica es una tarea propia, de prioridad baja, a la que las demás envían eventos; con `vTaskDelayUntil` a 30-60 Hz.
- **Fuentes antialiasadas y transparencias** en software en un M4 a 80 MHz: 320×240 con *blending* son millones de operaciones; limita el *antialiasing* a lo que se ve, usa fuentes de 1 bpp para texto pequeño, o un micro con DMA2D/GPU 2D.
- **Tearing** (se ve una línea donde el controlador está refrescando mientras escribes): el ILI9341 tiene el pin `TE` (*tearing effect*): sincroniza el volcado con el pulso de `TE` por una interrupción EXTI. Solo importa con animaciones de pantalla completa.
- **SPI compartido** con una tarjeta SD o un sensor: el bus entero para el que tenga la transacción en curso; un mutex y transacciones grandes. Mejor dos SPI distintos.

**Verificación**: mide el tiempo de volcado de pantalla completa con un pin: a 40 MHz / 16 bits debe estar en 31-35 ms; si ves 100+, el DMA no está en 16 bits, hay huecos por `CS`, o la velocidad real del SPI no es la que crees (mira el *prescaler*: a 84 MHz de APB con `/2` son 42 MHz; con `/4`, 21). Mide el uso de CPU de la tarea gráfica (`vTaskGetRunTimeStats`) a 30 fps con tu interfaz real: con *dirty rectangles* y DMA debe quedar por debajo del 20-30 %; y una animación de un reloj de agujas debe ir fluida mientras la UART y los sensores siguen trabajando en sus tareas.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre bare metal, FreeRTOS, Zephyr y ESP-IDF, y cuál me conviene para un producto IoT de un equipo pequeño que tiene que mantenerse años?"},
            {
                "role": "assistant",
                "content": """Cuatro niveles de «cuánto te dan hecho» a cambio de «cuánto tienes que aprender y aceptar». Para un producto IoT (radio, protocolo de red, actualización remota, seguridad) de un equipo pequeño que lo mantendrá años, la respuesta corta: **ESP-IDF si el chip es un ESP32; Zephyr (vía nRF Connect) si es nRF; y en otros chips, FreeRTOS con bibliotecas elegidas por ti o Zephyr si el chip tiene buen soporte**. Lo que hay detrás:

**Bare metal** (sin SO: superloop + ISR, con la HAL del fabricante o registros): control total, RAM mínima, sin dependencias. Para un producto IoT **no**: necesitas una pila TCP/IP o BLE, TLS, un cliente MQTT/CoAP, OTA, un sistema de archivos... y todas esas bibliotecas esperan un RTOS o te obligan a integrarlas a mano. Bare metal es para sensores sin red, controladores de motor y bootloaders.

**FreeRTOS** (kernel solo: tareas, colas, semáforos, temporizadores, ~9 KB de código): el estándar de facto; corre en todo; licencia MIT; curva de aprendizaje de días; lo conoce cualquier ingeniero embebido. Lo que **no** trae: drivers, pila de red, TLS, sistema de archivos, *shell*, *logging*, gestión de energía, *device tree*. Eso lo eliges y lo integras tú: lwIP o la pila del fabricante, mbedTLS, coreMQTT (de los propios *FreeRTOS libraries*), LittleFS, el gestor de OTA de la plataforma en la nube (AWS IoT tiene uno para FreeRTOS). El resultado es un sistema **a tu medida** que entiendes entero, y cuyo mantenimiento (actualizar cada biblioteca, parches de seguridad de TLS, cambiar de HAL si cambias de chip) recae en ti. Para un equipo pequeño con un solo producto y un chip conocido, es manejable; con tres productos en dos familias de chips, empieza a pesar.

**Zephyr** (SO completo de la Linux Foundation: kernel con prioridades y SMP, **drivers unificados** para cientos de placas, *device tree* para describir el hardware, Kconfig para configurar, pila de red con IPv4/6, TLS, MQTT, CoAP, LwM2M, BLE propio (muy completo), Thread/Zigbee vía OpenThread, *logging*, *shell*, *power management*, MCUboot como bootloader con OTA, sistema de archivos, *settings*, tests con Twister, y un proceso de desarrollo con revisión de código y CVE): lo que se parece a «un Linux para microcontroladores». A cambio: **curva de aprendizaje de semanas** (device tree, Kconfig, west, la estructura de un proyecto), compilaciones más largas, una capa de abstracción que a veces estorba para el hardware que ya conoces por registros, y el riesgo de que el soporte de tu placa concreta sea «de comunidad» con huecos. Nordic lo adoptó como base de su SDK (nRF Connect), con lo que para nRF52/53/54/91 es el camino oficial y **muy** bien mantenido; para STM32, NXP y Microchip el soporte es bueno en las placas populares. La ventaja a largo plazo: cambiar de chip es cambiar un *device tree*, no reescribir drivers; y las actualizaciones de seguridad llegan por el canal del proyecto.

**ESP-IDF** (el *framework* de Espressif: FreeRTOS modificado + drivers + Wi-Fi/BLE/Thread + lwIP + mbedTLS + MQTT + HTTP + OTA + NVS + sistemas de archivos + *provisioning* + *secure boot* y cifrado de flash, con `idf.py` y un gestor de componentes): hace para ESP32 lo que Zephyr hace en general, pero cerrado a sus chips y con todo integrado y probado junto. Si el chip es un ESP32, usar otra cosa es nadar contra corriente: las pilas de radio son binarios que esperan ESP-IDF (Zephyr tiene soporte parcial para ESP32, con el Wi-Fi vía *blobs* y por detrás). Lo que hay que asumir: dependencia de un solo fabricante y de su calendario (las versiones LTS se mantienen ~30 meses), compilaciones pesadas, y que «FreeRTOS» aquí es su *fork* (SMP, dos núcleos) con diferencias.

**Para decidir**, con el criterio de «mantener años con un equipo pequeño»:

| Chip del producto | Recomendación | Por qué |
|---|---|---|
| ESP32 (cualquier variante) | ESP-IDF | integración de radio, OTA y seguridad que nadie más da en ese chip; versiones LTS |
| nRF52/53/54/91 | Zephyr (nRF Connect SDK) | es el SDK oficial; BLE, Thread, LTE-M y MCUboot/OTA resueltos |
| STM32, NXP, Microchip con red o BLE | Zephyr si la placa está bien soportada; si no, FreeRTOS + lwIP/mbedTLS + MCUboot | Zephyr da OTA, TLS y mantenimiento de seguridad «gratis»; FreeRTOS da control a cambio de integrar y mantener tú |
| Micro muy pequeño (≤ 64 KB), sin red, o control de motor | bare metal o FreeRTOS | Zephyr es demasiado para eso |
| Varios chips distintos en la misma empresa | Zephyr | una sola forma de trabajar y de probar para todos |

**Lo que importa más que la elección**, para esos años: (1) **un bootloader con OTA segura desde el día uno** (MCUboot en Zephyr y nRF, el de ESP-IDF, o uno propio en FreeRTOS: diseñarlo después es lo que hace que el producto en campo sea inactualizable); (2) **compilación reproducible** fijando versiones (el `west.yml`, el `idf.py` con versión fijada, los *submodules* de FreeRTOS y bibliotecas) y en un contenedor, para poder construir el firmware de hace tres años con un parche; (3) **tests automáticos** de la lógica en PC y de integración en una placa en CI; (4) un **inventario de dependencias** (SBOM) para saber qué versión de mbedTLS llevas cuando salga la siguiente CVE. Con eso, cualquiera de los cuatro se mantiene; sin eso, ninguno.

**Prueba antes de comprometerte**: una semana con el *dev kit* y el *framework* candidato haciendo el camino crítico del producto (conectar a la red, enviar un dato cifrado, recibir una actualización OTA, dormir y despertar). Si al final de la semana el OTA funciona, es el bueno. Si has pasado la semana peleando con la configuración, el *framework* te está diciendo algo sobre los próximos años.""",
            },
        ]
    },
]
