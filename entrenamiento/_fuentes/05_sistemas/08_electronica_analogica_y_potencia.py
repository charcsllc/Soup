"""05_sistemas/08: electrónica analógica y de potencia (amplificadores operacionales, filtros, fuentes conmutadas, reguladores, ADC, PCB, EMI, medida)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Mi amplificador operacional en configuración no inversora oscila a unos 2 MHz con una carga capacitiva de 10 nF. ¿Por qué y cómo lo arreglo?"},
            {
                "role": "assistant",
                "content": """Oscila porque la **capacidad de carga** forma un polo con la **resistencia de salida** del operacional que añade retardo de fase dentro del lazo de realimentación. El operacional tiene ya un margen de fase limitado (típicamente 45-60° a ganancia unidad); el polo `1/(2π·R_out·C_L)`, con R_out de 50-100 Ω y 10 nF, cae en 160-320 kHz, muy por debajo de la frecuencia de ganancia unidad del operacional (varios MHz): resta hasta 90° de fase, el margen se agota y el circuito oscila cerca de donde la ganancia de lazo cruza 0 dB con fase −180°. Tus 2 MHz encajan.

**Confirmarlo**: quita la carga (o reduce a 100 pF) y la oscilación debe desaparecer; mira la respuesta a un escalón de entrada pequeño con el osciloscopio: el *ringing* (oscilación amortiguada en el flanco) te dice cuánto margen queda, y si sigue oscilando permanentemente, no queda ninguno.

**Arreglos**, de más simple a más fino:

1. **Resistencia de aislamiento en serie con la salida** (`R_iso`, 10-100 Ω), **fuera** del lazo (la realimentación se toma antes de la resistencia):

```
      ┌─────────────────────────┐
      │                         │
 Vin ─┤+                        │
      │  op-amp ──┬── R_iso ──┬─┴─ Vout
 ┌────┤−          │           │
 │    └───────────│───────────│
 │   Rf           │          C_L (10 nF)
 └────/\\/\\/\\──────┘           │
 Rg a GND                    GND
```

`R_iso` separa `C_L` de la salida del operacional: el polo pasa a estar en `1/(2π·(R_out+R_iso)·C_L)` pero, lo que importa, añade un **cero** en `1/(2π·R_iso·C_L)` que devuelve fase. Empieza con 22-47 Ω y mira el escalón: sin *ringing* o con una sola sobreoscilación pequeña está bien. El coste: una caída de tensión en continua `R_iso·I_carga` (con 10 mA y 33 Ω son 330 mV) y la salida ya no es «ideal» en continua; si eso importa, pasa al método 3.

2. **Compensación «en el lazo» con condensador de realimentación** (`C_f`, 10-100 pF en paralelo con `R_f`): añade un cero en la realimentación que recupera fase en la zona del cruce. Funciona junto con `R_iso` pequeña; solo, suele ser insuficiente con 10 nF.

3. **Doble realimentación** (*in-loop compensation*): `R_iso` en serie, realimentación en continua tomada **después** de `R_iso` (en la carga, a través de `R_f`) y realimentación en alta frecuencia tomada **antes** de `R_iso` (a través de `C_f` directo a la salida del operacional). Así la continua es exacta en la carga y la alta frecuencia no ve la capacidad:

```
op-amp out ──┬── R_iso ──┬── Vout (en la carga, C_L a GND)
             │           │
            C_f         R_f
             │           │
             └─────┬─────┘
                   │
              entrada − del op-amp (Rg a GND)
```

Valores de partida: `R_iso = 20-50 Ω`, `C_f` tal que `1/(2π·R_f·C_f)` esté ~3-5× por debajo de la frecuencia de ganancia unidad del operacional. Ajustar mirando el escalón.

4. **Un operacional que admita carga capacitiva**: varios fabricantes especifican «unity-gain stable with any capacitive load» (familias con compensación interna adaptativa o `R_out` muy baja): leer la hoja de datos en la curva «phase margin vs capacitive load» o «overshoot vs C_L». Si vas a conducir cables largos (cada metro de coaxial son ~100 pF) o entradas de ADC con condensador de muestreo grande, es la opción limpia.

5. **Subir la ganancia de lazo cerrado**: a ganancia 10 el cruce de 0 dB está una década más abajo y el polo de la carga resta menos fase en ese punto. No siempre puedes, pero si tu etapa es un seguidor (ganancia 1), que es el caso más difícil de estabilizar, repartir la ganancia de otra forma puede resolverlo sin añadir componentes.

**Lo que no debes hacer**: poner un condensador grande «a la salida para filtrar» sin `R_iso` (es exactamente lo que te oscila), ni cargar la salida con una resistencia a masa para «amortiguar» (ayuda poco y gasta corriente), ni confiar en que el circuito «funciona» porque en continua mide bien: una oscilación de 2 MHz a 50 mV de amplitud pasa desapercibida en un multímetro y arruina la señal, calienta el operacional y radia.

**Verificación**: escalón de 100 mV a la entrada, mira la salida con el osciloscopio a ≥ 20 MHz de ancho de banda y la sonda en ×10 (una sonda ×1 añade 100 pF más y falsea la medida): sin oscilación sostenida, sobreoscilación < 10-20 %, y tiempo de asentamiento razonable. Después, con la carga real (el cable y el ADC de verdad, no un condensador en el banco), porque la capacidad real nunca es la que pusiste en el prototipo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué diferencia hay entre un regulador lineal y uno conmutado, y cuándo elijo cada uno? Necesito 3,3 V a 500 mA desde una batería de 2 celdas de litio (7,4 V)."},
            {
                "role": "assistant",
                "content": """Para 7,4 V → 3,3 V a 500 mA desde batería: **conmutado (buck)**, y si la carga es analógica o de radio sensible al ruido, **buck seguido de un lineal LDO** para la parte sensible. Un lineal solo, aquí, tiraría a la basura más de la mitad de la batería.

**Lineal (LDO o regulador serie)**: un transistor de paso controlado por un lazo que mantiene la salida constante. La corriente de salida es la misma que la de entrada; la diferencia de tensión se disipa como calor: `P_disipada = (V_in − V_out) · I_out`. En tu caso: `(7,4 − 3,3) · 0,5 = 2,05 W` de calor para entregar `3,3 · 0,5 = 1,65 W` útiles: **eficiencia del 45 %**. La batería dura la mitad de lo que podría y necesitas un disipador o un encapsulado grande (un SOT-223 soporta ~1 W al aire; 2 W piden D-PAK con cobre en la PCB). A cambio: salida muy limpia (ruido de µV, rechazo de rizado de 60-80 dB), sin EMI, dos condensadores, respuesta rápida a transitorios de carga, barato.

**Conmutado (buck)**: un interruptor (MOSFET) troceando la entrada a 0,5-2 MHz, una bobina y un condensador que promedian; el lazo ajusta el ciclo de trabajo `D ≈ V_out / V_in`. La energía se transfiere, no se disipa: eficiencia **85-95 %**. Para tu caso: 1,65 W útiles con ~0,15-0,25 W de pérdidas, sin disipador, y la batería dura casi el doble que con el lineal. A cambio: rizado de salida de 10-50 mV a la frecuencia de conmutación y sus armónicos, EMI que hay que controlar con el diseño de la PCB, una bobina (volumen, coste), y más cuidado en el diseño.

**Criterio de decisión**, en este orden:

1. **Potencia disipada en el lineal** `(V_in − V_out) · I_out`: por debajo de ~0,3-0,5 W, lineal sin pensarlo (barato, limpio, fácil). Por encima de 1 W, conmutado salvo razón fuerte.
2. **Batería**: cada vatio perdido es autonomía. Conmutado, aunque la disipación sea tolerable.
3. **Sensibilidad al ruido de la carga**: ADC de precisión, referencia de tensión, RF, amplificadores de micrófono: lineal **detrás** del conmutado (buck a 3,6-3,8 V, LDO a 3,3 V: el LDO solo disipa `0,4 · I`, y limpia el rizado del buck).
4. **Diferencia de tensión pequeña** (por ejemplo 3,6 V → 3,3 V): un LDO es casi tan eficiente como un buck (92 %) y mucho más simple: lineal.
5. **Necesitas subir la tensión** (una celda de litio 3,0-4,2 V → 5 V): solo conmutado (*boost*), o *buck-boost* si la entrada cruza la salida.

**Tu diseño concreto**: un buck síncrono integrado de 1 A, entrada hasta 17-18 V (margen para el cargador), frecuencia 1-2 MHz (bobina pequeña, 2,2-4,7 µH), con estas decisiones:

- **Bobina**: `L ≈ V_out · (1 − V_out/V_in) / (f · ΔI_L)` con `ΔI_L` el 30 % de `I_out`: `3,3 · (1 − 3,3/7,4) / (1e6 · 0,15) ≈ 12 µH` a 1 MHz; a 2 MHz, 6 µH → 4,7 o 6,8 µH comercial, con corriente de saturación ≥ `I_out + ΔI_L/2 ≈ 0,6 A` con margen (1 A). Tipo blindado (menos EMI).
- **Condensadores**: cerámicos X5R/X7R de 10-22 µF a la salida (uno o dos; cuidado con la pérdida de capacidad con la tensión de polarización: un 10 µF de 6,3 V a 3,3 V puede ser 6 µF reales) y 10 µF a la entrada, pegados al chip.
- **Pista de conmutación** (nodo `SW`) lo más corta posible: es la antena principal.
- Un **LDO de 3,3 V con 300-500 mV de margen** desde una salida de buck de 3,7 V para lo analógico, si lo hay.
- Modo de bajo consumo en reposo (**PFM / burst / Eco mode**) si el equipo pasa tiempo en espera: un buck normal consume 1-5 mA solo en estar encendido; con PFM, 10-50 µA.

Eficiencia esperada: 88-92 % a 500 mA; 1,65 W a la carga por 1,8-1,9 W de la batería, frente a 3,7 W con el lineal. En una batería de 2000 mAh son unas 8 h frente a unas 4.

**Verificación**: mide la corriente de **entrada** con la carga a 500 mA y calcula `η = (3,3 · 0,5) / (V_in · I_in)`; mira el rizado de salida con el osciloscopio en acoplamiento AC, sonda ×10 con la punta de masa **cortísima** (la pinza de masa larga capta la conmutación y te enseña 200 mV de ruido que no están en la salida); comprueba con la carga real que la salida no cae durante los transitorios (un escalón de 50 a 500 mA, mira el hundimiento y la recuperación); y toca el chip tras 10 minutos a plena carga: tibio está bien, quemar significa que algo (bobina saturada, frecuencia mal, capa de cobre insuficiente) no es lo que calculaste.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo leo correctamente un sensor analógico con el ADC de un microcontrolador? Mis lecturas tienen mucho ruido y saltan ±20 cuentas."},
            {
                "role": "assistant",
                "content": """±20 cuentas en un ADC de 12 bits es un 0,5 % de la escala: es demasiado para ser la resolución del ADC y casi siempre viene de **la forma de conectar el sensor y la referencia**, no del ADC en sí. En orden de probabilidad y con la comprobación de cada causa:

**1. Impedancia de la fuente demasiado alta.** El ADC de un microcontrolador es de **muestreo por condensador**: al empezar una conversión conecta un condensador interno (5-15 pF) a tu señal y necesita cargarlo hasta ½ LSB en el **tiempo de muestreo**. Si tu sensor tiene 100 kΩ de salida (un divisor con un potenciómetro, un termistor con una resistencia grande, un sensor de pH), la constante RC es demasiado lenta para el tiempo de muestreo por defecto (a menudo 1,5-3 ciclos de ADC): la lectura queda a medias y además **depende de lo que se midió antes** (otro canal con otra tensión), que se ve como ruido correlacionado al cambiar de canal.

Comprobación: lee el mismo canal dos veces seguidas y descarta la primera; si el ruido baja mucho, es esto. Arreglo: **aumentar el tiempo de muestreo** del ADC (STM32: `SamplingTime` a 47,5-640 ciclos; ESP32 y AVR tienen menos control), o **bajar la impedancia**: un condensador de 10-100 nF del pin del ADC a masa (actúa como depósito de carga y como filtro paso bajo: con 100 kΩ y 100 nF la constante es 10 ms, suficiente para señales lentas), o un seguidor con operacional entre sensor y ADC si la señal es rápida. La hoja de datos del micro da la impedancia máxima permitida para cada tiempo de muestreo (STM32: tabla «R_AIN max»).

**2. Referencia del ADC ruidosa o igual a la alimentación.** Si `V_ref = V_DD` (lo habitual por defecto), todo el ruido de la alimentación (conmutación del propio micro, un buck, el USB) entra en la medida. Un buck con 50 mV de rizado sobre 3,3 V son 60 cuentas de 12 bits. Comprobación: mide una tensión **estable e independiente** (una pila con un divisor, una referencia externa) y mira si el ruido es el mismo; si lo es, el problema es la referencia, no el sensor. Arreglo: pin `V_REF+` alimentado desde un **LDO o referencia dedicada** (un 2,5 V o 3,0 V de referencia con 10 µF + 100 nF al lado), o al menos la alimentación analógica (`V_DDA`) separada de la digital con un filtro LC/RC (una ferrita + 10 µF). Si el sensor es **ratiométrico** (un divisor alimentado por la misma `V_DD`), el ruido de la referencia se cancela y debes usar `V_DD` como referencia a propósito.

**3. Masa y trazado.** El pin de masa del sensor va a un punto donde circula corriente de otra cosa (un motor, LED, el regulador) y la lectura ve esa caída. Comprobación: observa el ruido con el resto del sistema apagado o desconectado; si cae, es acoplamiento. Arreglo: masa del sensor y masa analógica del micro unidas en **un punto** cerca del ADC, retorno de las corrientes grandes por otro camino; cables del sensor cortos o trenzados/apantallados; condensador de 100 nF entre `V_DDA` y `V_SSA` pegado al chip.

**4. Ruido aliasado.** Una interferencia a 50 Hz (red) o a kHz (conmutación) muestreada a una tasa baja aparece como ruido lento aleatorio. Comprobación: muestrea a 1-10 kHz durante un segundo, dibuja la señal o haz una FFT (NumPy, o la de la IDE si la tiene): un pico claro a 50 Hz o a la frecuencia de un regulador lo identifica. Arreglo: **filtro RC analógico** antes del ADC con corte por debajo de la mitad de la frecuencia de muestreo y de la interferencia (para un sensor de temperatura, 1-10 Hz de corte: 100 kΩ + 1 µF o 10 kΩ + 10 µF), y muestreo a frecuencia múltiplo de la interferencia promediando un periodo completo (20 ms para 50 Hz).

**5. Lo del propio micro**: muestrear mientras hay actividad digital intensa (DMA, USB, radio Wi-Fi en un ESP32, el *core* a máxima frecuencia) añade ruido interno de 2-10 cuentas; algunos micros tienen un modo de **reducción de ruido del ADC** (AVR: `ADC Noise Reduction sleep`) o permiten parar el reloj de periféricos durante la conversión. El ESP32 clásico tiene un ADC notablemente no lineal y ruidoso; la calibración de fábrica (`esp_adc_cal`) y promediar son obligatorios ahí.

**Después de arreglar las causas**, promediar es legítimo y potente: la media de N muestras reduce el ruido **aleatorio** en √N (16 muestras → ±5 cuentas; 64 → ±2,5), y con un bit de ruido real se puede **sobremuestrear** y ganar resolución (4^n muestras por n bits extra: 256 muestras promediadas de un ADC de 12 bits dan ~16 bits efectivos si el ruido es blanco y de ≥ 1 LSB). Pero promediar no quita el ruido **sistemático** (impedancia de fuente, referencia que varía con la carga, interferencia sincrónica), por eso primero las causas y después el promedio. Un **filtro exponencial** `y += (x − y) / 8` es la versión barata y continua del promedio para lecturas periódicas.

Código típico que recoge todo, para un STM32 con HAL (la idea es la misma en cualquier micro):

```c
// ADC configurado con: tiempo de muestreo largo (p. ej. 247.5 ciclos), V_REF+ desde referencia externa,
// 16 conversiones por DMA en modo continuo sobre el mismo canal → media por hardware o software.
uint16_t buf[16];
HAL_ADC_Start_DMA(&hadc1, (uint32_t *)buf, 16);
// ... en el callback de fin de conversión:
uint32_t suma = 0;
for (int i = 0; i < 16; i++) suma += buf[i];
uint16_t lectura = suma >> 4;                      // media de 16: ruido aleatorio /4
static float filtrada = 0;
filtrada += (lectura - filtrada) * 0.125f;          // filtro exponencial para la visualización/control lento
float voltios = filtrada * (2.5f / 4095.0f);        // 2.5 V de referencia externa
```

**Comprobación final**: con la entrada del ADC conectada a una tensión fija y limpia (un divisor de dos resistencias de 1 kΩ desde la propia referencia, con 1 µF a masa), el ruido debe ser ≤ ±1-2 cuentas sin promediar en un ADC de 12 bits bien montado. Si lo consigues ahí, lo que quede con el sensor real es del sensor o de su cable, y eso ya se trata con el filtro RC y el apantallado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es el desacoplo, por qué hay que poner condensadores de 100 nF en cada chip y cómo los coloco bien?"},
            {
                "role": "assistant",
                "content": """El **desacoplo** (o *bypass*) resuelve un problema de **velocidad**: cuando un chip digital conmuta, necesita un pulso de corriente de decenas o cientos de mA durante nanosegundos. El regulador está a centímetros, y una pista de PCB tiene unos 1 nH por milímetro; con `V = L·di/dt`, 5 cm de pista (50 nH) con un pulso de 100 mA en 1 ns son `50e-9 · 0,1 / 1e-9 = 5 V` de caída. La alimentación del chip se hundiría y luego rebotaría: errores lógicos, reset espontáneo, EMI. El condensador de desacoplo, **pegado al pin**, es un depósito de carga local que entrega ese pulso desde unos milímetros de distancia; el regulador lo rellena después, despacio.

**Por qué 100 nF y no un solo condensador grande**: lo que importa a esas frecuencias no es la capacidad, es la **impedancia** del condensador, que tiene un mínimo en su frecuencia de autorresonancia (`f = 1/(2π√(L·C))`, con L la inductancia del encapsulado y las pistas, ~0,5-1 nH para un 0402/0603 bien montado) y por encima de ella **sube** como una bobina. Un 100 nF 0603 resuena alrededor de 15-25 MHz; un 10 µF 1206, en 1-3 MHz; por encima de su resonancia los dos son inductancias y da igual la capacidad. Así que:

- **100 nF (o 10-100 nF en 0402)** por pin de alimentación: cubre los 10-200 MHz de los flancos digitales.
- **1-10 µF** uno por grupo de chips o por regulador: cubre los kHz-MHz de los cambios de carga más lentos.
- En diseños rápidos (FPGA, procesadores), varios valores escalonados (100 nF, 10 nF, 1 nF) para bajar la impedancia en una banda ancha, y planos de alimentación/masa adyacentes que actúan como condensador de muy baja inductancia a cientos de MHz. Pero cuidado: dos valores distintos cerca pueden crear un **antirresonancia** (pico de impedancia) entre sus frecuencias; en diseños críticos se mira la curva de impedancia del conjunto.

**Cómo colocarlos** (lo que de verdad cambia el resultado, más que el valor):

1. **Lo más cerca posible del pin**: la inductancia total del lazo (pin → condensador → masa → vuelta al pin) es lo que cuenta. A menos de 2-3 mm del pin de `VCC`; en la misma cara que el chip si puedes.
2. **Lazo corto a masa**: el otro terminal del condensador a masa por una **vía propia** (o dos) inmediatamente al lado del pad, al plano de masa. No compartir la vía con otros componentes, no hacer pasar la masa del condensador por una pista larga.
3. **El condensador entre el pin y la fuente**, no «colgando» de una pista larga: la alimentación debe llegar al condensador y de ahí al pin (o al pin y al condensador desde el mismo punto), para que la corriente de alta frecuencia no tenga que desviarse.
4. **Un condensador por cada par de pines de alimentación/masa** de un chip grande (una FPGA de 200 pines tiene 20-40 pares; la hoja de datos o la guía de PCB dice cuántos y de qué valor). En un micro de 48 pines con 3 pares `VDD/VSS`, tres condensadores.
5. **Vías anchas y pistas anchas** entre pad, vía y pin: la inductancia baja con la anchura.
6. En la cara opuesta al chip, **justo debajo del pin** con vías, es aceptable y a veces la única forma en BGA; la vía añade ~0,3-0,5 nH, que está bien.
7. **Dieléctrico X7R o X5R** para cerámicos (C0G/NP0 para los pequeños de RF); nunca Y5V/Z5U (pierden la mitad de la capacidad con tensión y temperatura). Y tensión nominal ≥ 2× la de trabajo (un 100 nF de 16 V a 3,3 V conserva su capacidad; uno de 6,3 V a 5 V pierde bastante).

**Lo que la alimentación analógica necesita además**: separar `AVDD` de `DVDD` con una **ferrita** (o una resistencia de 10 Ω) y su propio condensador de 1-10 µF + 100 nF: los pulsos digitales no deben llegar al ADC, a la referencia ni al PLL.

**Cómo saber si lo has hecho bien**: con el osciloscopio en acoplamiento AC, sonda ×10, punta de masa de **menos de 1 cm** (un resorte de masa o un cable corto soldado), directamente **en los pines** de alimentación del chip mientras funciona a pleno rendimiento. El rizado de alta frecuencia debe estar por debajo del 2-3 % de la tensión (≤ 100 mV sobre 3,3 V; en analógico, mucho menos). Si ves picos de 300-500 mV sincronizados con los flancos del reloj, los condensadores están lejos o su lazo a masa es largo. Y una prueba complementaria: una **sonda de campo cercano** casera (una espira de cable coaxial de 1 cm) paseada por la placa con el osciloscopio o un analizador de espectro barato (un SDR de 20 € sirve) enseña dónde radia la placa, y casi siempre son los chips con mal desacoplo y los nodos de conmutación de los reguladores.

Regla práctica para cada chip nuevo que pongas en una PCB: abre la hoja de datos, busca «decoupling» o «power supply recommendations», y pon exactamente lo que dice, donde dice. El fabricante ya hizo las medidas que tú no vas a hacer.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero electrónico con experiencia en diseño de hardware y laboratorio. Explicas con números y dices cómo comprobarlo con instrumentos."},
            {"role": "user", "content": "Necesito conmutar una carga de 24 V y 5 A (una bomba) con un microcontrolador de 3,3 V. ¿MOSFET o relé? ¿Cómo lo dimensiono y protejo?"},
            {
                "role": "assistant",
                "content": """Para una bomba de 24 V / 5 A controlada desde 3,3 V: **MOSFET de canal N en el lado bajo con un driver o, si la conmutación es ocasional, un relé con su transistor de mando**. Los dos funcionan; la elección la marca cuántas veces vas a conmutar y si necesitas PWM:

| | MOSFET | Relé |
|---|---|---|
| Conmutaciones | ilimitadas, PWM a kHz (control de velocidad) | 10⁵-10⁶ ciclos mecánicos; solo on/off, ≤ 1-2 Hz |
| Pérdidas en conducción | `I²·R_DS(on)`: con 10 mΩ y 5 A, 0,25 W, sin disipador | contacto: ~0; bobina: 0,3-0,5 W mientras está activado |
| Aislamiento | ninguno: la masa de la carga es la del micro (salvo optoacoplador) | galvánico: 1,5-5 kV entre bobina y contactos |
| Protección frente a picos de la carga | necesita diodo de rueda libre y margen de tensión | el arco gasta el contacto; un diodo/TVS en la carga ayuda |
| Fallo típico | cortocircuito o calor por conmutar mal | contacto pegado o quemado tras muchos ciclos con carga inductiva |

Una bomba suele querer **control de velocidad o arranque suave** (PWM): MOSFET.

**Dimensionado del MOSFET**

1. **Tensión `V_DS`**: ≥ 2× la de la fuente para absorber picos: **60 V** mínimo para 24 V (los de 40 V son justos con una carga inductiva; los de 100 V sobran pero no estorban).
2. **Corriente y `R_DS(on)`**: la cifra de «50 A» del encapsulado es irrelevante; lo que importa es `P = I² · R_DS(on)` a la **tensión de puerta que tú puedes dar** y a temperatura de trabajo. Con 5 A: 10 mΩ → 0,25 W (un DPAK/TO-220 sin disipador aguanta ~1-1,5 W al aire; en SMD con cobre de la PCB, ~1 W); 50 mΩ → 1,25 W (ya necesita disipador o cobre generoso).
3. **La puerta con 3,3 V es el problema**: la mayoría de MOSFET de potencia especifican `R_DS(on)` a `V_GS = 10 V` y están a medio conducir a 3,3 V (un IRFZ44 clásico a 3,3 V apenas se enciende: calentará y fallará). Dos soluciones:
   - **MOSFET de nivel lógico** especificado a `V_GS = 2,5-4,5 V` con `R_DS(on)` ≤ 20-30 mΩ ahí (hay cientos: busca en la hoja de datos la curva `R_DS(on)` vs `V_GS`, y `V_GS(th)` ≤ 1,5-2 V). Para 5 A y conmutación lenta (on/off o PWM < 1 kHz), un MOSFET lógico conducido **directamente** desde el pin con una resistencia de 100-470 Ω en serie es suficiente.
   - **Driver de puerta** (un MOSFET pequeño o un IC de driver tipo *low-side gate driver*) alimentado a 10-12 V que conmute la puerta rápido y con tensión plena. Obligatorio si haces PWM a decenas de kHz: la carga de puerta de un MOSFET grande (20-100 nC) desde un pin de 3,3 V con 10-20 mA tarda microsegundos en cada flanco, y durante esos microsegundos el MOSFET está a medio camino disipando mucho (pérdidas de conmutación `≈ ½·V·I·(t_on + t_off)·f`: con 24 V, 5 A, 2 µs totales y 20 kHz son 2,4 W; con un driver y 50 ns, 0,06 W).
4. **Encapsulado y térmica**: con `R_θJA` del encapsulado (TO-220 al aire ~62 °C/W; DPAK sobre 1 cm² de cobre ~50 °C/W) y la potencia calculada, `T_junction = T_ambiente + P · R_θJA` debe quedar por debajo de 100-110 °C (máximo 150-175). Si no, disipador o un MOSFET con menos `R_DS(on)`.

**Circuito y protecciones**

```
        +24 V ──────┬──────────────┐
                    │              │
                  bomba        D1 (rueda libre: Schottky o rápido, ≥ 60 V, ≥ 5 A; cátodo a +24 V)
                    │              │
                    ├──────────────┘
                    │ drenador
   pin 3,3 V ──R_g──┤ MOSFET canal N (nivel lógico)
   (220 Ω)      │   │ fuente
              R_pd  │
            (10-47k)│
                GND ┴─── GND (masa de potencia, unida a la del micro en un solo punto)
```

- **D1, diodo de rueda libre**, en antiparalelo con la bomba: al cortar, la inductancia del motor intenta mantener la corriente y, sin diodo, la tensión en el drenador se dispara a cientos de voltios y destruye el MOSFET en el primer apagado. Con PWM el diodo conduce en cada ciclo: tiene que ser rápido (Schottky o ultrarrápido) y aguantar la corriente media.
- **`R_g` (100-470 Ω)**: limita la corriente del pin al cargar la puerta y amortigua oscilaciones. Con driver, 5-22 Ω.
- **`R_pd` (10-47 kΩ)** de puerta a masa: mantiene el MOSFET apagado cuando el micro está en reset o sin programar (los pines arrancan flotando; sin esta resistencia la bomba puede arrancar sola al encender).
- **TVS o varistor** de 30-33 V entre +24 V y masa cerca del MOSFET si la fuente o el cableado son largos (picos de la red, otros motores).
- **Fusible** en la línea de 24 V (7,5 A) o un *eFuse*: el MOSFET en corto se convierte en un cable.
- **Pistas**: 5 A piden ≥ 2-3 mm de ancho con cobre de 35 µm para no calentar; el camino bomba → MOSFET → masa → fuente lo más corto y compacto posible. La masa del micro se une a la de potencia en **un punto** (junto al condensador de entrada de 24 V) para que los pulsos de 5 A no circulen por la masa de la lógica.
- **Condensador** de 100-470 µF (electrolítico de baja ESR) + 1 µF cerámico en la entrada de 24 V, cerca del MOSFET: la fuente suele estar lejos y el cable tiene inductancia.

**Si eliges relé**: bobina de 24 V (o 5 V si tienes esa tensión) conducida por un transistor NPN o un MOSFET pequeño desde el pin (la bobina pide 30-80 mA, que el pin no da), **diodo en antiparalelo con la bobina** (1N4148/1N4007), contactos de 10 A **para carga inductiva** (la cifra del relé «10 A» suele ser para resistiva; para motor, elige 2× la corriente), y un TVS o un RC (*snubber*, 100 Ω + 100 nF de 630 V) en paralelo con el contacto para alargarle la vida. Un **relé de estado sólido** (SSR) de CC es un MOSFET con optoacoplador en una caja: cómodo, aislado, caro, sin PWM rápido.

**Verificación**: con la carga real, osciloscopio en el drenador: en el apagado, el pico no debe superar ~35-40 V (el diodo lo recorta a 24 + 0,5-1 V; si ves 60-80 V, el diodo está lejos o es lento). Mide la caída `V_DS` en conducción con un multímetro (a 5 A, con 10 mΩ, 50 mV; si ves 500 mV, la puerta no está a plena tensión). Temperatura del MOSFET tras 10 minutos a plena carga con la mano o un termómetro IR: < 60 °C de carcasa es cómodo. Y la prueba de reset: apaga y encende el micro con la bomba conectada; la bomba no debe moverse hasta que el programa lo ordene.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño un filtro paso bajo de segundo orden con un operacional para 1 kHz de corte? ¿Sallen-Key o multiple feedback? ¿Butterworth o Bessel?"},
            {
                "role": "assistant",
                "content": """Para un paso bajo de 2.º orden a 1 kHz en una aplicación general: **Sallen-Key con ganancia unidad y respuesta Butterworth**, con los valores de abajo. Cambia a Bessel si lo que pasa por el filtro son pulsos o flancos cuya forma importa, y a MFB si necesitas ganancia o una banda atenuada más limpia.

**Butterworth o Bessel (o Chebyshev)**: es un compromiso entre banda de paso plana, caída rápida y comportamiento con transitorios.

| Respuesta | Banda de paso | Caída tras el corte | Respuesta al escalón | Para |
|---|---|---|---|---|
| **Butterworth** | la más plana (−3 dB en f_c) | 12 dB/octava (2.º orden) | sobreoscilación ~4 % | medida general, audio, antialiasing moderado |
| **Bessel** | cae suave desde antes de f_c | más lenta cerca del corte | **sin sobreoscilación**, retardo de grupo constante | pulsos, señales de forma (ECG, datos digitales filtrados, osciloscopios) |
| Chebyshev | con rizado (0,5-1 dB) | la más rápida | sobreoscilación grande, *ringing* | cuando necesitas rechazar algo justo encima del corte y no te importa la forma |

**Sallen-Key o MFB (*multiple feedback*)**:

- **Sallen-Key**: entrada al operacional por el terminal **no inversor** → alta impedancia de entrada, ganancia unidad posible (el operacional como seguidor), menos componentes críticos. Debilidad: a frecuencias muy por encima del corte la atenuación se **degrada** (la salida del operacional tiene impedancia finita y los condensadores le pasan la señal directamente): un Sallen-Key a 1 kHz puede dejar pasar más de lo esperado a 100 kHz-1 MHz. Para antialiasing de un ADC que muestrea a 20 kHz, suficiente; para rechazar un ruido de conmutación a 500 kHz, no.
- **MFB**: entrada por el **inversor**, ganancia ≥ 1 en valor absoluto (invierte la señal), más sensible a la tolerancia del operacional, pero la atenuación en alta frecuencia **sigue cayendo** y los componentes son menos sensibles. Preferible cuando necesitas ganancia y un suelo de atenuación bueno.

**Diseño Sallen-Key Butterworth, ganancia 1, f_c = 1 kHz**

Topología:

```
Vin ──R1──┬──R2──┬───────┐
          │      │       │+
         C1      │     op-amp ──┬── Vout
          │      C2      │−     │
          │      │       └──────┘  (seguidor: salida a la entrada −)
          └──────┴── ... C1 va de la unión R1-R2 a Vout; C2 de la entrada + a GND
```

Es decir: R1 desde Vin a un nodo A; R2 de A a la entrada +; **C1 de A a la salida**; **C2 de la entrada + a masa**; la salida realimentada a la entrada −.

Con ganancia unidad, para Butterworth se necesita `Q = 1/√2 = 0,707`. Un conjunto de ecuaciones cómodo con **R1 = R2 = R** es:

- `C1 = 2·Q / (2π·f_c·R)`... pero la forma más práctica es elegir **C2 primero** de un valor comercial y resolver:
- `f_c = 1 / (2π·√(R1·R2·C1·C2))`
- `Q = √(R1·R2·C1·C2) / (C2·(R1 + R2))` (con ganancia 1)

Con `R1 = R2 = R` y la relación `C1 = 2·C2` sale exactamente `Q = 0,707` (Butterworth). Entonces `f_c = 1 / (2π·R·C2·√2)`.

Elige `C2 = 10 nF` (C0G/NP0 o película, nunca X7R para filtros de precisión: su capacidad varía con la tensión): `C1 = 20 nF` (dos de 10 nF en paralelo, o 22 nF que da Q = 0,74, dentro de lo razonable). Entonces `R = 1 / (2π · 1000 · 10e-9 · 1,414) = 11,25 kΩ` → **R1 = R2 = 11,3 kΩ** (E96) o 11 kΩ (E24; f_c = 1,02 kHz). Resumen:

| Componente | Valor |
|---|---|
| R1, R2 | 11,3 kΩ (1 %) |
| C1 | 20 nF (2 × 10 nF) o 22 nF |
| C2 | 10 nF |
| Operacional | GBW ≥ 100 × f_c × Q... en la práctica ≥ 1 MHz basta para 1 kHz; entrada FET o CMOS (corriente de polarización baja, para que las resistencias de 11 kΩ no introduzcan *offset*); alimentación simple con un punto medio de referencia si es un sistema de 3,3/5 V únicos |

Comprueba: `f_c = 1/(2π·√(11,3k·11,3k·20n·10n)) = 1/(2π·√(2,554e-11)) = 1/(2π·5,054e-6) = 996 Hz`. `Q = 5,054e-6 / (10n · 22,6k) = 0,707`. Bien.

**Para Bessel** con la misma topología y ganancia 1: `Q = 0,577` y la frecuencia característica debe escalarse (`f_0 = 1,272 · f_c` para que −3 dB caiga en f_c). Con R1 = R2: `C1/C2 = 4·Q² = 1,33` → `C2 = 10 nF, C1 = 13,3 nF` (15 nF aceptable), y `R = 1/(2π·1272·√(C1·C2)) = 1/(2π·1272·11,5e-9) = 10,9 kΩ`. Para **MFB** y para órdenes superiores, usa una herramienta (Analog Devices *Filter Wizard*, TI *FilterPro*/*Filter Designer*, o el módulo `scipy.signal` para los polos y luego la topología): hacerlo a mano es propenso a errores de signo en Q.

**Lo que decide el resultado real más que las fórmulas**:

- **Tolerancias**: con componentes del 5 % la f_c puede moverse un 10 % y la Q un 15 %. Resistencias del 1 % y condensadores del 5 % (C0G, película) para un filtro que se parezca al diseño.
- **Operacional en alimentación simple**: la señal debe estar centrada en `V_CC/2`; crea esa referencia con un divisor y un condensador (y un seguidor si alimentas varias etapas) y acopla la entrada en AC si hace falta. Un operacional *rail-to-rail* de entrada y salida evita recortes cerca de los extremos.
- **Impedancia de la fuente**: el filtro supone que lo que ataca a R1 tiene impedancia baja. Si el sensor tiene 10 kΩ de salida, se suma a R1 y cambia todo: pon un seguidor delante o inclúyela en el cálculo.

**Verificación**: barre con un generador de señales (o con un DAC del micro) de 10 Hz a 100 kHz a amplitud constante y mide la salida: −3 dB (0,707 en amplitud) en ~1 kHz, −12 dB en 2 kHz, −24 dB en 4 kHz para Butterworth de 2.º orden. Y un escalón: la respuesta debe tener ≤ 5 % de sobreoscilación (Butterworth) o ninguna (Bessel). Si en alta frecuencia la atenuación deja de crecer en torno a −40/−50 dB, es la limitación del Sallen-Key que mencioné; si molesta, un RC sencillo a la salida (1 kΩ + 10 nF, corte 16 kHz) la mejora, o cambia a MFB.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo mido correctamente con un osciloscopio sin engañarme? Veo ruido en todo y no sé qué es real."},
            {
                "role": "assistant",
                "content": """El osciloscopio es honesto; lo que engaña es **la sonda, su masa y el acoplamiento**. Las comprobaciones que separan lo real de lo que la medida inventa, en el orden en que debes hacerlas:

**1. La pinza de masa larga es una antena.** La pinza de cocodrilo de 15 cm forma un lazo de varios cm² con la punta: capta cualquier campo magnético cercano (fuentes conmutadas, motores, la propia placa) y, con la inductancia del cable, resuena en 50-200 MHz y te enseña «ruido» que no está en la señal. Prueba: toca con la punta de la sonda **el mismo punto** donde está la pinza de masa; si ves algo distinto de una línea plana, eso es lo que la sonda inventa. Arreglo: **resorte de masa** (el muelle que viene con la sonda, que la conecta a masa a 1 cm de la punta) o un trozo de cable rígido de 1-2 cm soldado a masa junto al punto de medida. Para medir rizado de una fuente, es obligatorio.

**2. Sonda en ×10, siempre que puedas.** En ×1 la sonda carga el circuito con ~100 pF y 1 MΩ, y su ancho de banda cae a 6-10 MHz: señales rápidas se redondean y los circuitos sensibles cambian de comportamiento con la sonda puesta (un oscilador que se para, un operacional que empieza a oscilar). En ×10, 10-15 pF y 10 MΩ, y el ancho de banda completo. Y dile al osciloscopio que la sonda está en ×10 (la mayoría lo detectan; si no, el menú de canal) o leerás todo 10 veces más pequeño.

**3. Compensa la sonda.** Conecta la punta a la salida de calibración (la onda cuadrada de 1 kHz del propio osciloscopio) y ajusta el tornillo del conector hasta que los flancos sean cuadrados: sin sobreoscilación ni redondeo. Una sonda descompensada muestra flancos con pico o con esquina caída en **todas** las medidas, y confunde con un problema del circuito. Hazlo cada vez que cambies la sonda de canal.

**4. Ancho de banda y muestreo frente a lo que buscas.** Un osciloscopio de 100 MHz atenúa 3 dB a 100 MHz y muestra un flanco de 1 ns como de ~3,5 ns (`t_r ≈ 0,35/BW`). Si la señal que miras tiene flancos de 2 ns, lo que ves es el osciloscopio, no la señal. Al revés, para una señal lenta con ruido rápido superpuesto, **limitar el ancho de banda** a 20 MHz (botón en el menú de canal) quita el ruido que no te interesa y te enseña la señal. Y el muestreo: con la base de tiempos lenta (ms/div) el osciloscopio muestrea a baja tasa y una interferencia rápida aparece **aliasada** como una señal lenta falsa; mira la tasa de muestreo real en pantalla y comprueba que es ≥ 5-10× la frecuencia más alta presente, o usa el modo **peak detect** para ver los picos aunque la tasa sea baja.

**5. Acoplamiento AC/DC y la referencia.** Para ver un rizado de 20 mV sobre 12 V, acoplamiento **AC** y una escala de 10 mV/div; en DC no podrías ampliar sin sacar la señal de pantalla. Pero el acoplamiento AC tiene un corte en ~10 Hz: señales lentas (un arranque, una deriva) se deforman; usa DC con *offset* para esas. Y comprueba dónde está el **cero** (el marcador del canal): un desplazamiento del trazo no es una continua en la señal si el canal tiene *offset* aplicado.

**6. Dos sondas, dos masas**: las masas de todos los canales están unidas dentro del osciloscopio **y a tierra de la red**. Si pones la pinza de masa en un punto que no es masa del circuito (para medir «entre dos puntos»), cortocircuitas ese punto a tierra: a veces humo. Para medir entre dos puntos, **modo diferencial** (Ch1 − Ch2 con las dos puntas, pinzas de masa en la masa real) o una **sonda diferencial**. Y nunca un osciloscopio de red midiendo directamente en un circuito conectado a la red sin aislamiento: la pinza de masa en el neutro o en el vivo es un cortocircuito a tierra; se usa sonda diferencial de alta tensión o un transformador de aislamiento para el circuito bajo prueba (no para el osciloscopio).

**7. Disparo y promediado.** Si el trazo «baila», el disparo no está estable: sube el nivel de disparo por encima del ruido, usa **disparo por flanco con filtro HF reject** o el modo **normal** en vez de **auto**. El **promedio** (acquire → average, 16-64) elimina el ruido no correlacionado con el disparo y deja lo que se repite: útil para ver una señal pequeña enterrada en ruido, pero también **oculta** el ruido real si lo que buscas es precisamente el ruido. Para ver el peor caso, **modo envolvente** o *persistence* infinita.

**8. Lo que sí es real y suele ignorarse**: si tras el resorte de masa, ×10 compensada y ancho de banda limitado sigues viendo picos **sincronizados con algo** (el reloj del micro, la conmutación del regulador, el PWM), es ruido real del circuito: mide su **frecuencia** y su **sincronismo** con un segundo canal en la fuente sospechosa (disparando desde ella) y ya sabes de dónde viene.

**Rutina antes de concluir nada sobre una señal ruidosa**:

```
1. Punta y pinza al mismo punto de masa → línea plana? Si no, arregla la masa.
2. Sonda ×10, compensada en la salida de calibración.
3. Resorte de masa o cable corto; sin pinza de cocodrilo.
4. Ancho de banda limitado a 20 MHz si la señal es lenta; completo si buscas flancos.
5. Tasa de muestreo ≥ 10× la frecuencia máxima presente; peak detect para no perder picos.
6. Disparo estable (nivel, normal, HF reject), sin promediar la primera vez.
7. Mide la frecuencia del ruido y busca su fuente con el segundo canal.
```

Con eso, lo que queda en pantalla es la señal y su ruido real, y las decisiones de diseño (desacoplo, filtrado, trazado) que tomes a partir de ahí estarán basadas en el circuito y no en la sonda.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un snubber y cómo lo calculo para un MOSFET que conmuta un transformador en una fuente flyback?"},
            {"role": "assistant", "content": """Un **snubber** es una red (normalmente RC, RCD o un TVS) que **absorbe la energía de un pico de tensión** que aparece al cortar la corriente en una inductancia, limitándolo a un valor que el semiconductor aguante y amortiguando la oscilación que lo acompaña. En un *flyback* es casi siempre necesario, por la **inductancia de fuga** del transformador.

**De dónde sale el pico**: el primario tiene una inductancia magnetizante `L_m` (la que almacena la energía útil, que se transfiere al secundario al cortar) y una **inductancia de fuga** `L_lk` (1-3 % de `L_m` en un transformador bien hecho; 5-10 % en uno malo) cuya energía **no** se transfiere al secundario porque no está acoplada. Al cortar el MOSFET, la corriente de `L_lk` no tiene a dónde ir salvo a la capacidad del drenador: la tensión sube a `V_in + V_reflejada + pico`, con el pico `≈ I_pk · √(L_lk / C_oss)` que puede ser de cientos de voltios, y luego oscila con `L_lk` y `C_oss` a varios MHz (eso es el *ringing* que ves en el drenador). Sin snubber: avalancha del MOSFET en cada ciclo, calor, EMI y muerte prematura.

**Las tres opciones y cuándo usar cada una**:

1. **RCD** (resistencia, condensador, diodo) en paralelo con el primario: es el estándar en *flyback*. El diodo carga el condensador con la energía de fuga en cada corte; el condensador se mantiene a una tensión `V_sn` por encima de la reflejada; la resistencia disipa esa energía de forma continua. Es eficiente en términos de tensión máxima bien controlada.
2. **TVS (o Zener de potencia) + diodo** en paralelo con el primario: fija el pico a la tensión del TVS; disipa solo cuando el pico supera ese valor; menos componentes, más pérdidas a plena carga que el RCD si el TVS está muy cerca de la reflejada. Bueno en potencias bajas (< 20-30 W) y cuando quieres un recorte duro.
3. **RC** en paralelo con el MOSFET (o con el diodo del secundario): no limita el pico, **amortigua el ringing** (EMI). Se combina con el RCD cuando la oscilación persiste.

**Cálculo del RCD**, paso a paso con un ejemplo: `V_in = 300 V` (rectificado de red), `V_out = 12 V`, relación `N_p/N_s = 10` → tensión reflejada `V_r = (V_out + V_f_diodo) · N = 12,7 · 10 = 127 V`; corriente de pico del primario `I_pk = 1,2 A`; inductancia de fuga medida `L_lk = 20 µH` (mide con el secundario en cortocircuito y un medidor de inductancia; no la supongas); frecuencia `f = 65 kHz`; MOSFET de 600 V.

1. **Elige `V_sn`**, la tensión del condensador del snubber **por encima de `V_in`**: la regla es `V_sn = 1,5 a 2 × V_r` (más alta → menos pérdidas pero más tensión en el MOSFET; más baja → el snubber se come también energía útil de la magnetizante porque conduce durante más tiempo). `V_sn = 2 · 127 = 254 V`. Tensión máxima en el drenador: `V_in + V_sn = 554 V` + el pico de la conmutación del diodo (~30-50 V) → **600 V está muy justo; usa un MOSFET de 650-700 V**, o baja `V_sn` a 200 V (`V_DS,max ≈ 530 V`).

2. **Potencia que debe disipar**:
   `P_sn = ½ · L_lk · I_pk² · f · V_sn / (V_sn − V_r)`
   `= 0,5 · 20e-6 · 1,44 · 65e3 · 254 / (254 − 127) = 0,936 · 2 = 1,87 W`
   El factor `V_sn / (V_sn − V_r)` es lo que castiga un `V_sn` cercano a `V_r`: con `V_sn = 1,3·V_r` sería ×4,3.

3. **Resistencia**: `R_sn = V_sn² / P_sn = 254² / 1,87 = 34,5 kΩ` → **33 kΩ**, de **≥ 3 W** (2 W de disipación real: dos de 68 kΩ / 2 W en paralelo, o una de potencia; a plena carga el snubber está caliente, es normal).

4. **Condensador**: que el rizado de `V_sn` en un ciclo sea pequeño (5-10 %): `C_sn = V_sn / (ΔV · R_sn · f) = 254 / (0,1 · 254 · 33e3 · 65e3) = 4,7 nF`. Usa **10 nF**, de **≥ 630 V** (en el peor arranque la tensión supera el régimen), de **película** (polipropileno) o cerámico C0G de alta tensión; nunca X7R de tensión justa.

5. **Diodo**: **ultrarrápido** (`t_rr` ≤ 50-75 ns) o SiC, de ≥ 600-800 V y corriente de pico ≥ `I_pk` (la corriente media es pequeña, pero en cada corte conduce todo `I_pk` durante unos 100-300 ns). Un 1N4007 lento aquí se destruye y además hace de corto durante su recuperación.

**Montaje**: el lazo primario → diodo → condensador → resistencia debe ser **corto** y cerca del drenador y del pin del transformador; la resistencia puede estar algo más lejos (lleva continua). La inductancia del lazo del snubber reduce su eficacia en el primer pico.

**Verificación en el banco**, que es donde se afina:

- Osciloscopio con **sonda ×100 o de alta tensión** (una ×10 de 300 V nominal con 550 V de pico es un riesgo), resorte de masa, en el drenador: a plena carga y mínima `V_in`, el pico máximo debe quedar **≥ 10-15 % por debajo** de la tensión del MOSFET en todas las condiciones (arranque, cortocircuito de salida, carga máxima).
- Mide `V_sn` real con un multímetro **sobre el condensador** (es continua): si es mucho más alta que la diseñada, la fuga es mayor que la medida o `I_pk` es mayor; si es más baja, puedes subir `R_sn` y ahorrar potencia.
- Temperatura de `R_sn` con termómetro IR tras 10 minutos: la potencia real `V_sn² / R_sn`; compárala con la calculada.
- Si el *ringing* sigue (oscilación de varios MHz tras el recorte), añade el **RC de amortiguamiento** en paralelo con el MOSFET: `C_rc ≈ 3-5 × C_oss` (típicamente 100-470 pF), `R_rc ≈ √(L_lk / C_rc)` (con 20 µH y 220 pF, ≈ 300 Ω; empieza ahí y ajusta mirando la onda), de 1 W, porque disipa `C_rc · V² · f` en cada ciclo (220 pF · 550² · 65 kHz = 4,3 W... demasiado: con 100 pF y ajustando, ~2 W; es la razón por la que el RC solo se pone si hace falta y lo más pequeño posible).

Y la medida que tendrías que haber hecho antes de todo: **reducir `L_lk`** en el propio transformador (bobinado intercalado, primario en dos mitades con el secundario en medio, pocas capas) baja el pico, las pérdidas del snubber y la EMI a la vez; un snubber grande suele ser el síntoma de un transformador mejorable.""",
            },
            {"role": "user", "content": "He medido: Vsn real = 310 V en vez de 254, y la resistencia de 33k quema (unos 3 W). ¿Qué está pasando?"},
            {
                "role": "assistant",
                "content": """Los dos datos son coherentes entre sí y apuntan a lo mismo: **el snubber está recibiendo más energía por ciclo de la que calculaste**. Con `V_sn = 310 V` sobre 33 kΩ, la potencia es `310² / 33 000 = 2,9 W`: cuadra con los 3 W que mides. Como `P = ½·L_lk·I_pk²·f·V_sn/(V_sn − V_r)`, y `f` y `V_r` son fijos, la energía extra viene de **`L_lk` mayor**, **`I_pk` mayor**, o de que el snubber se está llevando **energía de la magnetizante**, no solo de la fuga. Resuélvelo hacia atrás:

Con `V_sn = 310` y `V_r = 127`, el factor `V_sn/(V_sn − V_r) = 1,69`; la energía de fuga por ciclo implícita es `E = P / (f · 1,69) = 2,9 / (65e3 · 1,69) = 26,4 µJ`, frente a los `½ · 20µ · 1,44 = 14,4 µJ` que calculaste: **casi el doble**. Tres candidatos, con su comprobación:

**1. `I_pk` real mayor que 1,2 A.** La energía va con el cuadrado: 1,6 A ya explican el doble. Mide la corriente del primario con una **sonda de corriente** o con una resistencia de *shunt* de 0,1-0,2 Ω en la fuente del MOSFET (osciloscopio en el *shunt*, masa en la masa de potencia): el pico justo antes del corte es `I_pk`. Suele ser mayor que el diseño cuando la frecuencia real es más baja de lo previsto, cuando el controlador trabaja en límite de corriente, o cuando la carga real es mayor que la nominal. Si `I_pk` es 1,6 A, el transformador puede estar también cerca de saturar (la corriente sube en forma de «codo» al final del pulso: es la firma de la saturación, y multiplica la fuga efectiva).

**2. `L_lk` mayor de 20 µH en condiciones reales.** La medida con el secundario en corto a baja frecuencia con un medidor LCR suele dar menos de la fuga efectiva a 65 kHz con la corriente real. Mide de otra forma: con la fuente funcionando y el osciloscopio en el drenador, el *ringing* tras el recorte oscila a `f_ring = 1/(2π·√(L_lk·C_total))`; con `C_total ≈ C_oss + C_sn_parásita + C_transformador` (~200-400 pF), `L_lk = 1/((2π·f_ring)²·C_total)`. Si `f_ring` es 1,5 MHz con 300 pF, `L_lk ≈ 37 µH`: ahí tienes el doble. Un transformador con primario y secundario en capas separadas sin intercalar tiene fácilmente 3-5 % de fuga.

**3. El snubber conduce energía de la magnetizante.** Ocurre cuando `V_sn` queda **demasiado cerca** de `V_r`... pero aquí ya está a 310 frente a 127, así que no es el caso principal. Sí ocurre, en cambio, si el **diodo del snubber es lento**: durante su recuperación inversa el snubber sigue conectado al primario mientras el secundario conduce, y traga energía útil en cada ciclo (y se calienta el propio diodo). Toca el diodo: si quema, cámbialo por uno ultrarrápido o SiC. Y si el `C_sn` es mucho mayor del necesario, en el arranque y en los transitorios absorbe más de lo debido, pero en régimen no cambia la potencia media.

**Qué hacer según lo que encuentres**:

- Si `I_pk` es el culpable: revisa el punto de operación (frecuencia real, ciclo de trabajo máximo, límite de corriente del controlador) y la saturación del núcleo; corrige el diseño del primario, no el snubber.
- Si `L_lk` es 35-40 µH: **rebobina o rediseña el transformador** (primario partido en dos mitades con el secundario entre ellas: la fuga baja 3-4×). Es la solución honesta; el snubber solo esconde el problema a costa de vatios y de EMI.
- Si no puedes tocar el transformador ahora: recalcula el snubber con los valores **medidos**. Con `E = 26,4 µJ` y aceptando `V_sn = 310 V` (comprueba que `V_in,max + 310 + pico` queda bajo la tensión del MOSFET: con 650 V y `V_in = 373 V` (264 Vac), `373 + 310 = 683 V`: **no cabe**; necesitas un MOSFET de 800 V, o bajar `V_sn` y aceptar más pérdidas, o rebobinar). Si decides `V_sn = 250 V`: `P = 26,4µ · 65e3 · 250/123 = 3,5 W`, `R = 250²/3,5 = 17,9 kΩ` → 18 kΩ de **5 W** (o varias en serie-paralelo de 2-3 W). Es mucha potencia perdida para una fuente de, digamos, 30 W (más del 10 %): otro argumento para el transformador.
- Alternativa que reduce pérdidas si la fuga es alta: un **TVS + diodo** dimensionado a ~250-280 V en lugar del RCD: solo disipa la energía por encima del recorte, con menos pérdidas que un RCD a `V_sn` baja; o un **snubber regenerativo** (devolver la energía de fuga a la entrada o a un bobinado auxiliar), más complejo y reservado a potencias mayores.

Mientras tanto, lo que estás viendo no es un error de cálculo del snubber: es el snubber **midiendo** por ti un transformador con el doble de fuga de lo que creías, o un primario trabajando con más corriente. La resistencia caliente es el instrumento.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo diseño la PCB de una fuente conmutada para que no radie ni se acople a lo demás? Reglas concretas de trazado."},
            {
                "role": "assistant",
                "content": """La EMI de una fuente conmutada sale de dos cosas: **lazos de corriente con di/dt alto** (radian campo magnético, y su inductancia produce picos de tensión) y **nodos con dV/dt alto** (radian campo eléctrico y acoplan capacitivamente a lo que tengan cerca). Todo el trazado consiste en hacer esos lazos **pequeños** y esos nodos **pequeños y lejos de lo sensible**. Las reglas, en orden de importancia:

**1. Identifica los lazos de conmutación y hazlos mínimos.** Son los caminos por los que la corriente **cambia bruscamente** en cada flanco. En un **buck**: condensador de entrada → MOSFET alto → MOSFET bajo (o diodo) → vuelta al condensador de entrada. En un **boost**: MOSFET → diodo → condensador de salida → masa → MOSFET. En un **flyback**: condensador de entrada → primario → MOSFET → masa; y en el secundario, bobinado → diodo → condensador de salida. La bobina **no** está en el lazo caliente (su corriente es continua, con rizado triangular suave).

Regla: el **condensador cerámico** de ese lazo (10 µF o 1-4,7 µF de alta frecuencia, 0603/0805) va **pegado** a los pines del interruptor, a milímetros, y el camino de vuelta por masa justo debajo o al lado. El área del lazo en mm² es proporcional a lo que radia. Un buck integrado bien colocado tiene ese condensador a 1-2 mm de `VIN`/`GND`; a 10 mm ya es visible en un analizador de espectro.

**2. El nodo de conmutación (`SW`, el drenador, el ánodo del diodo de un boost) lo más pequeño posible.** Es el nodo que salta entre 0 y `V_in` en nanosegundos. Hazlo **corto y ancho** (ancho para la corriente, corto para la capacidad al resto), sin pistas que salgan de él más de lo necesario, **sin plano** de `SW` grande «para disipar» (si necesitas disipar por él, que sea en la cara del componente y pequeño), y **nada sensible cerca**: ni el pin de realimentación, ni el divisor de `FB`, ni el compensador, ni pistas de señal analógica que pasen por debajo en la capa siguiente. La capacidad parásita de `SW` a cualquier cosa es un camino de ruido directo.

**3. Plano de masa continuo justo debajo**, en la capa 2, sin cortes bajo la fuente. La corriente de retorno de alta frecuencia va **bajo** la pista de ida; si el plano tiene una ranura (una pista que lo cruza, una fila de vías), el retorno rodea la ranura, el lazo crece y radia. En 2 capas, la cara inferior bajo la fuente entera es masa, y las pistas que haya que pasar por ahí van **fuera** del área de la fuente. No «masa dividida analógica/digital» con una unión en un punto, salvo que sepas exactamente por qué: casi siempre empeora. Un plano continuo y **colocación** (lo ruidoso en un extremo, lo sensible en el otro) es lo que funciona.

**4. Realimentación (`FB`) y compensación**: el divisor de `FB` cerca del pin del controlador, con la resistencia superior conectada al punto de la salida donde quieres regular (en el condensador de salida), y la pista desde ahí al divisor **lejos** de `SW` y de la bobina (su campo también acopla), preferiblemente en una capa interior blindada por masa. La pista de `FB` es la entrada de un amplificador de alta ganancia: cualquier ruido ahí se convierte en inestabilidad o en *jitter* de la frecuencia de conmutación.

**5. Bobina**: **blindada** (núcleo cerrado, *shielded*), orientada para que su campo de fuga no pase sobre pistas sensibles; el pad del lado `SW` corto y el del lado de salida puede ser más largo. No pongas componentes sensibles ni el controlador justo debajo de ella en la otra cara (campo magnético atraviesa la placa).

**6. Condensador de salida** con su masa unida al plano con 2-3 vías pegadas al pad, cerca de la bobina; el lazo bobina → C_out → masa también lleva rizado, aunque menos agresivo.

**7. Pistas de puerta** (si hay driver externo): cortas, con la vuelta por masa al lado; una pista de puerta larga oscila y conmuta mal.

**8. Separación respecto al resto de la placa**: la fuente en una esquina o un borde, con su propia zona de 1-2 cm de margen; **la señal analógica, los ADC, la referencia, los relojes y las radios lo más lejos posible** y con el plano de masa continuo entre medias. Las pistas de señal no cruzan la zona de la fuente en ninguna capa. Si la placa es compacta y no puedes alejar, una **ferrita** en la alimentación que sale de la fuente hacia lo analógico más su condensador local (filtro LC) separa en frecuencia lo que no puedes separar en espacio.

**9. Filtro de entrada**: un **filtro LC o pi** (bobina de 1-10 µH o ferrita + condensadores a los dos lados) en la entrada de la fuente evita que el rizado de la corriente de entrada salga por el cable de alimentación (que es una antena excelente de 1 m); el condensador cerámico de entrada del punto 1 se queda **dentro**, el filtro **fuera**, hacia el conector.

**10. Vías y planos de potencia**: para corrientes de varios amperios, 2-4 vías por conexión pad-plano (cada vía de 0,3 mm aguanta ~1 A sin calentar mucho); pistas de potencia de 1 mm por amperio aproximadamente con 35 µm de cobre (más estricto en el interior); rellenar con cobre no es «gratis»: un relleno conectado a `SW` es una antena y uno conectado a `V_in` cerca de `SW` es un condensador.

**Lo que verifica el diseño**, antes y después de fabricar:

- Antes: en el *layout*, dibuja mentalmente (o con el resaltado de redes) el lazo del punto 1 y mide su longitud: < 10-15 mm total en un buck pequeño es bueno; 30-40 mm es malo. Comprueba que `SW` no tiene pistas largas y que nada sensible comparte capa adyacente con él.
- Después: **sonda de campo cercano** (bucle de 1 cm de coaxial) con analizador de espectro o SDR, paseada a 5 mm de la placa: el pico a la frecuencia de conmutación y sus armónicos debe estar localizado sobre el lazo caliente y caer rápido al alejarse; si lo encuentras fuerte sobre otras partes, hay un camino de acoplamiento (plano cortado, pista de `SW` larga). Rizado de salida en el condensador de salida con resorte de masa: picos de conmutación (los *spikes* estrechos sobre el rizado triangular) de más de 20-50 mV suelen ser lazo caliente grande o mala masa del `C_out`. Y la prueba final, si vas a certificar: un prelaboratorio de EMC con antena a 3 m (emisiones radiadas) y LISN (conducidas); un diseño con estas reglas suele pasar EN 55032 clase B con márgenes de 6-10 dB sin más filtrado; uno sin ellas falla por 20 dB y no hay ferrita que lo arregle.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es la impedancia de salida de una fuente y por qué mi placa se resetea cuando el módulo de radio transmite, si la fuente da 2 A y la placa consume 300 mA?"},
            {
                "role": "assistant",
                "content": """Porque «2 A» es la corriente **media** que la fuente puede entregar, y el problema es **dinámico**: el módulo de radio pasa de 20 mA a 300-500 mA en un microsegundo al empezar a transmitir, y la fuente, con sus cables y su lazo de control, no puede responder tan rápido. Durante decenas de microsegundos la tensión en la placa **cae** (un hundimiento o *droop*); si baja del umbral de *brown-out* del micro (2,7-2,9 V en un sistema de 3,3 V, típicamente) durante más de unos microsegundos, el micro se resetea. Es uno de los fallos más comunes con módulos Wi-Fi (ESP32: picos de 400-600 mA), LTE/GSM (picos de 2 A en GSM, en ráfagas de 577 µs) y LoRa.

**La impedancia de salida** es cómo se cuantifica eso: `Z_out(f) = ΔV / ΔI` a cada frecuencia. En continua, una fuente regulada tiene milésimas de ohmio (la regulación la hace casi perfecta). Pero el lazo de regulación tiene un **ancho de banda** (1-50 kHz en un buck típico; unos kHz en un LDO barato; cientos de Hz en un adaptador de pared con optoacoplador): por encima, la fuente ya no «ve» el cambio de carga a tiempo, y quien responde es **el condensador de salida** (`Z = 1/(2π·f·C)` más su ESR) y, por encima de su resonancia, su ESL. Y entre la fuente y tu placa hay **un cable** con 1 µH por metro aproximadamente (`Z = 2π·f·L`: a 1 MHz, 6 Ω por metro) y resistencia. Resultado: un pico de 400 mA en 1 µs (contenido espectral hasta ~300 kHz) ve varios ohmios de impedancia: `0,4 A × 2-5 Ω = 0,8-2 V` de hundimiento. Ahí está tu reset.

**Confirmarlo**: osciloscopio en **DC**, acoplado directamente a `VCC` del micro (resorte de masa), disparo en el flanco **negativo** a 3,0 V, en modo normal: verás el hundimiento justo cuando el módulo transmite (pon el segundo canal en el pin de habilitación de la radio o en el consumo con un *shunt*). Si el mínimo baja del umbral de reset del micro (hoja de datos: `V_POR`/`V_BOD`), confirmado. También suele verse como un reset «cuando conecta al Wi-Fi» o «al enviar el primer paquete».

**Arreglos, de más eficaz a menos**:

1. **Un depósito de carga local, grande, pegado al módulo de radio**: un electrolítico o polímero de **100-470 µF** de baja ESR (o un cerámico de 47-100 µF X5R en 1210, aunque pierde capacidad con la tensión) entre `VCC` y masa a menos de 1 cm de los pines de alimentación del módulo, más el 10 µF + 100 nF cerámicos de siempre. El cálculo: para que un pulso de `ΔI = 0,5 A` durante `t = 50 µs` (hasta que el regulador responde) hunda menos de `ΔV = 0,15 V`: `C = ΔI · t / ΔV = 0,5 · 50e-6 / 0,15 = 167 µF` → 220-330 µF. Los módulos GSM piden 1000 µF o más por sus ráfagas de 2 A.

2. **Regulador local en la placa**, cerca del módulo, en vez de depender del cable desde la fuente: un buck o LDO de 1 A con sus condensadores a 2 cm del consumidor convierte el cable en algo irrelevante (el cable alimenta al regulador, que tiene un lazo rápido y un condensador local). Es la arquitectura correcta: la fuente externa da una tensión intermedia (5 o 12 V) y cada bloque consumidor tiene su regulador y su depósito.

3. **Cable más corto, más grueso o con los dos conductores juntos** (trenzados): reduce `L` y `R`. Y un **condensador en la entrada de la placa**, junto al conector (10-100 µF), que absorbe lo que el cable no puede dar.

4. **Separar la alimentación del micro de la de la radio**: un regulador LDO pequeño (o al menos una ferrita + 10 µF) para el micro: aunque la radio hunda su rama 300 mV, el micro no lo ve. A menudo es la medida más barata.

5. **Subir el umbral de tolerancia**: configurar el *brown-out detector* del micro al nivel más bajo que su velocidad permita (ESP32 e AVR permiten elegir); o un regulador de 3,3 V con la salida en el margen alto (3,4-3,45 V) para ganar 100-150 mV de margen. Son parches, no soluciones, pero suman.

6. En el **software**: arrancar la radio con el micro en estado estable, no en el primer milisegundo tras el reset (cuando los condensadores aún se cargan y la fuente está en rampa); y, si el módulo lo permite, limitar la potencia de transmisión o activar el modo de arranque suave de la radio.

**Regla de dimensionado para que no vuelva a pasar**: para cada consumidor con picos, calcula `C_local ≥ ΔI · t_respuesta / ΔV_tolerable` con `t_respuesta` de 20-100 µs (un buck local rápido) a 1-5 ms (un adaptador de pared por cable), y comprueba con el osciloscopio en DC durante la ráfaga real que `V_min` queda ≥ 100-150 mV por encima del umbral de reset. Si el módulo trae en su hoja de datos una «corriente de pico» y una «caída máxima permitida en VCC» (los de radio casi siempre: «VCC ripple during TX < 100 mV» o similar), ese es el requisito de diseño, y la fuente de «2 A» no tiene nada que ver con él.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Explica qué es el ruido térmico, el ruido de disparo y el 1/f, y cómo calculo el ruido total de un amplificador de sensor."},
            {
                "role": "assistant",
                "content": """Son tres mecanismos físicos distintos que se suman en cuadratura (potencias, no amplitudes) y marcan el suelo de lo que puedes medir. Lo esencial de cada uno y luego el cálculo completo con un ejemplo.

**Ruido térmico (Johnson-Nyquist)**: toda resistencia a temperatura `T` genera una tensión aleatoria por la agitación de sus electrones, blanca (igual a todas las frecuencias) y con densidad espectral:

`e_n = √(4·k·T·R)` → a 300 K, **`e_n ≈ 0,13 nV/√Hz · √(R en Ω)`**: 1 kΩ → 4,1 nV/√Hz; 10 kΩ → 12,9; 1 MΩ → 129.

El valor RMS en un ancho de banda `B` es `e_n · √B`: 10 kΩ en 10 kHz de ancho de banda son 1,29 µV RMS. Es **irreducible** salvo bajando `R` o `T`; es el motivo de que las entradas de bajo ruido tengan resistencias pequeñas y de que los detectores de precisión se enfríen.

**Ruido de disparo (shot noise)**: la corriente es un flujo de cargas discretas; su llegada aleatoria produce fluctuaciones con densidad:

`i_n = √(2·q·I)` → **`i_n ≈ 0,57 pA/√Hz · √(I en µA)`**: 1 µA → 0,57 pA/√Hz; 1 nA → 18 fA/√Hz.

Aparece donde hay una barrera que las cargas cruzan de forma independiente: diodos, fotodiodos (la corriente de oscuridad y la de señal **ambas** hacen ruido de disparo), uniones base-emisor de transistores bipolares (la corriente de polarización de la entrada de un operacional bipolar). También blanco. En una resistencia pura no hay ruido de disparo (los electrones no son independientes), por eso el térmico y el de disparo son cosas distintas.

**Ruido 1/f (flicker)**: densidad que crece hacia las frecuencias bajas como `1/f` (o `1/f^α` con α ≈ 0,8-1,2). De origen en defectos, trampas de carga en semiconductores, fluctuaciones de contacto; cada dispositivo tiene su «frecuencia de codo» `f_c` donde el 1/f iguala al ruido blanco: 1-10 Hz en operacionales buenos de entrada bipolar, 100-1000 Hz en CMOS, kHz en algunos JFET y MOSFET de potencia. En continua y en medidas lentas (temperatura, peso, presión) es el ruido que **domina**, y promediar más tiempo **no lo reduce** como al blanco (la integral de 1/f diverge logarítmicamente). Se combate con **chopper/auto-zero** (operacionales *zero-drift*, que lo eliminan modulando la señal por encima del codo) o modulando el sensor (excitación AC, *lock-in*).

**Cálculo del ruido total de un amplificador de sensor.** Modelo: fuente con resistencia `R_s`, amplificador no inversor con `R_f`/`R_g`, operacional con ruido de tensión `e_n` y de corriente `i_n` (hoja de datos, en nV/√Hz y pA/√Hz, con su codo 1/f), ancho de banda `B`. Todas las fuentes se refieren a la **entrada** y se suman en cuadratura:

```
e_total,entrada² = e_n²                       (ruido de tensión del op-amp)
                 + (i_n · R_s)²               (ruido de corriente del op-amp sobre la resistencia de fuente)
                 + 4kT·R_s                    (térmico de la fuente)
                 + 4kT·(R_f ∥ R_g)            (térmico de la red de realimentación, visto en la entrada)
                 + (i_n · (R_f ∥ R_g))²       (corriente de ruido de la entrada inversora sobre la red)
e_total,salida = G · e_total,entrada · √(B · 1,57)   # 1,57 = factor de un filtro de 1er orden (ancho de banda de ruido)
```

**Ejemplo**: puente de galgas con `R_s = 350 Ω`, ganancia `G = 100` (`R_f = 99 kΩ`, `R_g = 1 kΩ` → `R_f ∥ R_g ≈ 990 Ω`), ancho de banda 100 Hz (filtro de 1er orden), dos operacionales candidatos:

| | Op-amp A: bipolar bajo ruido | Op-amp B: CMOS zero-drift |
|---|---|---|
| `e_n` | 1,1 nV/√Hz, codo 10 Hz | 5,5 nV/√Hz, sin 1/f |
| `i_n` | 1,7 pA/√Hz | 0,02 pA/√Hz |
| `e_n²` | 1,21 | 30,3 |
| `(i_n·R_s)²` = (1,7p·350)² / (0,02p·350)² | 0,35 | 0,00005 |
| `4kT·R_s` (350 Ω → 2,4 nV/√Hz) | 5,8 | 5,8 |
| `4kT·(R_f∥R_g)` (990 Ω → 4,05 nV/√Hz) | 16,4 | 16,4 |
| `(i_n·990)²` | 2,8 | 0,0004 |
| **suma (nV²/Hz)** | **26,6** → 5,2 nV/√Hz | **52,5** → 7,2 nV/√Hz |
| RMS entrada en 100 Hz (×√157) | 65 nV | 91 nV |
| RMS salida (×100) | 6,5 µV | 9,1 µV |

Observaciones que valen más que los números:

- El término **dominante** en los dos casos es el térmico de la **red de realimentación** (990 Ω): bajar `R_g` a 100 Ω y `R_f` a 9,9 kΩ (misma ganancia) reduce ese término a 1,6 y el total de A a 9 nV²/Hz (3 nV/√Hz). Las resistencias de realimentación son ruido **tuyo**, y es lo primero que se optimiza.
- Con `R_s` pequeña (350 Ω), el `i_n` apenas importa y el bipolar de bajo `e_n` gana. Con `R_s = 100 kΩ` (un fotodiodo, un pH), `(i_n · R_s)²` del bipolar sería (1,7p·100k)² = 28 900 nV²/Hz: catastrófico; ganaría el CMOS por 100×. **La regla**: `e_n` manda con fuentes de baja impedancia; `i_n` manda con fuentes de alta impedancia; el cruce está en `R_s = e_n / i_n` (650 Ω para A, 275 kΩ para B).
- El **1/f** no está en la tabla: para el op-amp A, con codo en 10 Hz y medida desde 0,1 Hz, hay que integrar `e_n² · (1 + f_c/f)`, lo que añade `e_n² · f_c · ln(f_alta/f_baja) = 1,21 · 10 · ln(100/0,1) = 84 nV²` extra → en una medida lenta, A sube a ~1 nV²·Hz... es decir, en continua el zero-drift B puede ganar aunque su `e_n` sea 5× mayor. Para medidas de continua lentas, el codo 1/f importa más que `e_n`.
- El ADC que viene detrás añade su propio ruido (su LSB y su ruido de transición), y la **referencia** del ADC también: todo en cuadratura.

**Cómo medirlo** para comprobar el cálculo: cortocircuita la entrada (o pon la `R_s` real sin señal), registra la salida con un ADC o un osciloscopio con promediado desactivado durante unos segundos, y calcula la desviación estándar: debe parecerse al RMS de salida calculado (dentro de ±30 %; si es mucho mayor, hay interferencia, no ruido: 50 Hz y sus armónicos salen en la FFT como picos, el ruido como un suelo plano con subida hacia bajas frecuencias por el 1/f).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo protejo las entradas de mi placa contra ESD y sobretensión? Es un producto con conectores externos (USB, RS-485, entradas de sensor)."},
            {
                "role": "assistant",
                "content": """La protección se diseña por **conector**, con tres capas que trabajan juntas: un **dispositivo que desvíe la energía** (TVS o diodos ESD), una **impedancia que limite la corriente** (resistencia o ferrita) hacia el chip, y un **camino a masa corto** para que la energía desviada no entre en la placa por otro sitio. Y antes de eso, las normas que vas a tener que cumplir dicen qué energía esperar:

| Amenaza | Norma de ensayo | Forma | Nivel típico de producto |
|---|---|---|---|
| ESD (descarga de una persona) | IEC 61000-4-2 | pico de 1 ns, 30 A a 8 kV contacto | ±8 kV contacto, ±15 kV aire (nivel 4) |
| Transitorios rápidos (relés, motores) | IEC 61000-4-4 (EFT/burst) | ráfagas de 5/50 ns, 2-4 kV | ±2 kV en alimentación, ±1 kV en señal |
| Sobretensión (rayos inducidos, conmutación de red) | IEC 61000-4-5 (surge) | 8/20 µs, hasta decenas de amperios | ±0,5-2 kV en líneas largas |
| Sobretensión continua (cable mal conectado, 24 V en una entrada de 3,3 V) | funcional, no EMC | continua | depende del producto |

**Por conector:**

**USB (2.0; para 3.x los diodos deben tener < 0,5 pF)**: array de **diodos ESD de baja capacidad** (< 1 pF por línea) en `D+`/`D−` lo más cerca posible del conector, con `V_RWM` ≥ 5 V y `V_clamp` bajo; un **TVS de 5-6 V** en `VBUS` (y, si alimentas desde USB, un fusible reseteable o un eFuse de 500 mA-1 A delante); la carcasa del conector a masa de chasis con un condensador de 1 nF + resistencia de 1 MΩ en paralelo si la masa de señal y la de chasis están separadas. El array ESD va **entre el conector y la ferrita/resistencia** de la línea, y el chip después.

**RS-485**: es la línea que más sufre (cables largos, exterior, varios equipos con masas distintas). Protección en tres etapas sobre `A` y `B`:
1. **Descargador de gas (GDT)** o TVS de alta energía (SMCJ, 1500 W) de `A` y `B` a masa del bus, para los *surges* de kV.
2. **Resistencias o PTC** de 10-22 Ω en serie en cada línea (o un fusible de pista), que coordinan la primera y la tercera etapa y limitan la corriente.
3. **TVS bidireccional de ~7-12 V** (según el margen de modo común del transceptor, −7 a +12 V en RS-485 estándar) de `A` y `B` a masa, junto al transceptor.
Además: **transceptor con protección integrada** (hay familias con ±15 kV ESD y ±4 kV surge en los pines del bus), **aislamiento galvánico** (transceptor aislado con su DC-DC) si los equipos están en edificios distintos o con alimentaciones separadas; sin aislamiento, la diferencia de potencial de masas entre dos edificios puede ser de decenas de voltios en una tormenta y el transceptor muere aunque la ESD esté perfecta. Y la masa del bus (el tercer hilo) con una resistencia de 100 Ω a la masa local para limitar la corriente de lazo.

**Entradas de sensor (analógicas, 0-10 V, 4-20 mA, termopar, etc.)**:
- **Resistencia en serie** de 1-10 kΩ antes de cualquier diodo: con 10 kΩ, una sobretensión de 24 V solo mete 2 mA, que los diodos de protección internos del operacional o del ADC soportan sin daño en muchos casos (comprueba el máximo de corriente de entrada en la hoja de datos, típicamente 10 mA). Es la protección más barata y efectiva contra conectar la tensión equivocada; su coste es ruido térmico y una constante RC con la capacidad de entrada (10 kΩ con 50 pF: 1,6 MHz, irrelevante para sensores lentos).
- **Diodos de recorte** (Schottky o de baja fuga, tipo BAV199 para entradas de alta impedancia) a los rieles de alimentación analógica, o un TVS bidireccional de baja capacidad, después de la resistencia y antes del operacional.
- Para 4-20 mA: la resistencia de carga de 100-250 Ω seguida de la misma red; un TVS de 30-36 V si el lazo puede ver 24 V más picos.
- Un **operacional o ADC con entradas tolerantes a sobretensión** (*overvoltage protected inputs*, hasta ±40 V con la alimentación apagada) simplifica mucho; vale el sobreprecio en producto.
- **Filtro RC o LC** en la entrada que haga también de filtro EMI (la EFT de 5 ns ni llega).

**Reglas de trazado que deciden si la protección funciona**:

1. Los diodos/TVS **pegados al conector**, en la primera posición de la línea, con el camino a masa **más corto posible** (vías directas al plano de masa, dos por pad). Un TVS a 3 cm del conector con 2 cm de pista de masa tiene 20-30 nH que, con 30 A en 1 ns, son 600-900 V de pico antes de que el TVS recorte: el chip ya murió.
2. La **masa de protección** debe tener un camino directo al punto de tierra del chasis o al conector de alimentación, sin pasar por debajo de la lógica: la corriente de la ESD debe salir de la placa por donde entró, no cruzarla.
3. **Nada de pistas de señal** pasando cerca del conector o del TVS que puedan acoplar el pico por inducción.
4. **Ranuras en el plano** entre la zona de conectores y el resto, con un solo punto de unión, solo cuando el diseño lo exige (aislamiento); si no, plano continuo.
5. La carcasa metálica de los conectores a **tierra de chasis**, y el chasis a la masa de la placa en un punto (o por condensador si hay que aislar).

**Dimensionado del TVS**: `V_RWM` (tensión de trabajo) ≥ la máxima tensión normal de la línea con margen (para 3,3 V, un TVS de 3,3-5 V; para RS-485 ±12 V); `V_clamp` a la corriente del pulso (8/20 µs para surge; la hoja de datos da `V_c` a `I_pp`) por debajo del máximo absoluto del chip que protege; **capacidad** compatible con la señal (< 1 pF para USB y señales de MHz; decenas de pF no importan en 4-20 mA); potencia de pulso (400-600 W para ESD y EFT; 1500 W o GDT para *surge* de 2 kV en líneas largas). Y **unidireccional** en líneas que solo son positivas (recorta más bajo en negativo), **bidireccional** en RS-485 y señales simétricas.

**Verificación**: una pistola ESD de laboratorio (o un servicio de precertificación) a ±8 kV contacto en cada pin accesible y en la carcasa, con el equipo funcionando y mirando que no se resetee ni se corrompan datos (criterio B: puede perturbarse pero debe recuperarse solo) ni se dañe (criterio C/D inaceptable). Sin pistola: una prueba casera indicativa es un encendedor piezoeléctrico (unos 5-10 kV, poca energía) acercado a los conectores; si eso lo resetea, la pistola lo matará. Y la prueba funcional de sobretensión: 24 V en cada entrada de sensor durante un minuto con la placa encendida; después, todo debe seguir midiendo igual.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "I need to measure current from 1 mA to 10 A on a 48 V rail with an MCU. Shunt or Hall sensor? How do I size the shunt and the amplifier?"},
            {
                "role": "assistant",
                "content": """For 1 mA to 10 A (four decades) on a 48 V rail, a **shunt with a high-side current-sense amplifier** is the right tool if you can accept 0.3-0.5 W of loss at full load; a **Hall sensor** only if you need galvanic isolation or cannot tolerate any series resistance. Hall sensors have offsets and noise of 5-20 mA, so they cannot see 1 mA anyway: the low end of your range already decides.

**Shunt value: the trade-off**

The shunt converts current to a small voltage; the amplifier needs that voltage to be well above its offset at the low end, and the shunt must not waste power or heat at the high end.

- At 10 A you want `V_shunt` of 50-100 mV (standard sense amplifiers are designed for this range): `R = 5-10 mΩ`. Power: `I²·R = 100 · 0.005 = 0.5 W` at 5 mΩ, `1 W` at 10 mΩ. Take **5 mΩ** in a 2512 or a 4-terminal metal element shunt rated ≥ 2 W (derate for temperature), low temperature coefficient (≤ 50 ppm/°C; metal-alloy shunts, not thick-film).
- At 1 mA, `V_shunt = 5 µV`. A good current-sense amplifier has `V_offset` of 10-50 µV, and offset drift of 0.1-0.5 µV/°C. **5 µV is below the offset**: with one shunt and one gain you will not read 1 mA; your floor is roughly `V_offset / R = 25 µV / 5 mΩ = 5 mA`, and 1 % accuracy would need ≥ 500 mA.

So one shunt covers 10 A down to ~5-10 mA honestly. For the full four decades you have three options:

1. **Two gains on one shunt**: two amplifiers (or one with switched gain) from the same 5 mΩ shunt: gain 50 for 0-10 A (0-250 mV... use gain 20 for 0-1 V into a 3.3 V ADC → 0-10 A full scale) and gain 500-1000 for the low range (5 µV → 5 mV at 1 mA, still fighting the offset; a **zero-drift** amplifier with `V_os` ≤ 5 µV is required, e.g. a chopper-stabilized current-sense amp). Floor ~1-2 mA with averaging. This is the usual engineering answer.
2. **Two shunts in series with a bypass MOSFET**: a 500 mΩ shunt for the low range (1 mA → 500 µV, comfortably above offsets; 100 mA → 50 mV) shorted out by a MOSFET when the current exceeds ~100 mA, leaving only the 5 mΩ. Needs a comparator with hysteresis and fast switching; the 500 mΩ shunt dissipates 5 W if the bypass fails to engage at 10 A, so protect it. Best dynamic range, more complex.
3. **A dedicated power-monitor IC with integrated ADC** (16-bit, programmable gain, I²C/SPI; several vendors make them for 0-80 V rails): with a 5 mΩ shunt they resolve ~2.5 µV per LSB at the finest range and have ±10 µV offset: floor ≈ 2-5 mA, and no analog design on your side. For 1 mA you still need option 1 or 2 underneath, but for "1 mA to 10 A" where the bottom decade is "nice to know" rather than "±1 %", this is the pragmatic pick.

**High-side vs low-side**: on a 48 V rail, **high-side** (shunt in the +48 V line) keeps the load's ground intact, detects shorts to ground, and is what the system usually needs. It requires an amplifier whose inputs tolerate the common-mode voltage: pick a current-sense amplifier rated for ≥ 60-80 V common mode (the 48 V rail can sit at 56-60 V when charging; add transient margin). Low-side (shunt in the return) allows any op-amp but lifts the load's ground by `V_shunt` and misses ground faults.

**Amplifier choice, concretely**: a high-side current-sense amplifier (fixed gain 20, 50, 100 or 200; CMRR > 100 dB so the 48 V does not leak into the measurement; bandwidth ≥ 100 kHz if you want to see load steps or protect against shorts; zero-drift input for the low range; output swing to the ADC's reference). Resist the temptation to build it from a general-purpose op-amp and a resistor network: 100 dB of CMRR at 48 V needs resistor matching of 0.001 %, which only laser-trimmed integrated parts give you.

**Layout rules that decide the accuracy**:

- **Kelvin connection**: route the two sense traces from the inner edges of the shunt pads (or the dedicated sense terminals of a 4-terminal shunt), symmetric, short, side by side, straight to the amplifier inputs. 1 mm of copper trace carries ~0.5 mΩ: 10 % error on a 5 mΩ shunt if you pick up the voltage at the wrong place.
- An **RC filter** in each sense line (10-100 Ω + 1-10 nF to ground, matched) to kill switching noise before the amplifier; matched so it does not add offset.
- Keep the shunt **away** from heat sources and from the amplifier (a 0.5 W shunt at 60 °C with a 50 ppm/°C tempco drifts 0.1 %; fine, but a thick-film 200 ppm one drifts 0.4 %).
- Power path copper ≥ 3 mm wide for 10 A, with the shunt in a straight run (no current crowding at one pad).

**Calibration and verification**: the MCU calibrates **offset** at zero load on each power-up (short the load, read the ADC, store) and **gain** once in production against a known current (a precision bench supply with a 4-wire multimeter in series at 1 A and 10 A). Check linearity at 10 mA, 100 mA, 1 A, 10 A against the multimeter; expected result with option 1 and a zero-drift amplifier: ±0.5 % above 100 mA, ±2 % at 10 mA, ±5-10 % at 1 mA (dominated by residual offset and noise, which averaging 64 samples brings down). Watch the reading at full load for ten minutes: a slow upward creep is the shunt heating (tempco or self-heating), and the fix is a better shunt, not software.

If 1 mA at ±1 % is a hard requirement (battery leakage measurement, standby-power metering), only option 2 or a dedicated metering front-end with a larger shunt in the low range gets there; the single 5 mΩ shunt is the right design for everything above a few milliamps, and it is worth confirming which the specification actually means.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué pasa realmente en una batería de litio al cargarla y por qué el cargador hace CC/CV? ¿Qué tengo que respetar si diseño el cargador?"},
            {
                "role": "assistant",
                "content": """Al cargar, los iones de litio salen del óxido metálico del cátodo, cruzan el electrolito y se intercalan entre las capas de grafito del ánodo. La tensión de la celda sube con el estado de carga (3,0 V vacía, ~3,7 V a mitad, 4,2 V llena en química NMC/LCO estándar; 3,6-3,65 V en LFP). Dos límites físicos marcan el protocolo:

- **Corriente máxima**: si fuerzas los iones demasiado deprisa, no alcanzan a intercalarse en el grafito y se depositan como **litio metálico en la superficie** (*plating*): pérdida irreversible de capacidad y dendritas que pueden perforar el separador y provocar un cortocircuito interno. Ocurre con corrientes altas, con la celda **fría** (< 0-10 °C, donde la difusión es lenta) y cerca del final de la carga.
- **Tensión máxima**: por encima de ~4,2-4,25 V (según química) el electrolito empieza a oxidarse y el cátodo se degrada estructuralmente; a 4,4-4,5 V se genera gas y calor, y a partir de ahí la celda puede entrar en fuga térmica. Cada 0,1 V por encima de lo nominal acorta la vida a la mitad aproximadamente; cada 0,1 V por debajo la alarga (muchos sistemas cargan a 4,1 V para durar más).

De ahí **CC/CV**: **corriente constante** mientras la tensión está por debajo del límite (es la fase donde entra el 70-80 % de la carga, limitada por el *plating*), y en cuanto la celda llega a 4,2 V, **tensión constante** a 4,2 V mientras la corriente decrece sola a medida que la celda se llena (la celda «pide» cada vez menos a esa tensión). Se termina cuando la corriente cae a un umbral (típicamente C/10 a C/20: 50-100 mA para una celda de 1000 mAh). Si siguieras en CC más allá de 4,2 V, superarías el límite de tensión; si cortaras al llegar a 4,2 V sin fase CV, dejarías un 20-30 % sin cargar.

**Lo que tienes que respetar si diseñas el cargador** (todo esto lo hacen los IC de carga lineales o conmutados; diséñalo con uno de ellos, no con un regulador y un transistor):

1. **Tensión de fin de carga con precisión de ±0,5 % o mejor** (4,2 V ± 20 mV): un error de +1 % son 42 mV, que ya cuestan vida. Para LFP, 3,60-3,65 V. Los IC de carga lo especifican como *regulation accuracy*.
2. **Corriente de carga ≤ la que la celda admite**: la hoja de datos da la corriente estándar (0,5 C) y la máxima (1 C, a veces 2-3 C en celdas de potencia); por defecto 0,5 C (500 mA para 1000 mAh): calienta menos, dura más. Nunca la corriente que «da el adaptador».
3. **Precarga** (*trickle*) si la celda está por debajo de ~3,0 V: solo C/10 hasta que suba a 3,0 V; una celda muy descargada tiene la capa protectora del ánodo dañada y la corriente plena puede causar *plating* o calentamiento. Si la celda está por debajo de 2,0-2,5 V, **no cargar** (puede haber disolución del colector de cobre y un cortocircuito latente); los IC tienen un umbral de «celda muerta» y un temporizador de precarga que aborta si no sube.
4. **Temperatura**: carga solo entre 0 y 45 °C (algunas celdas 10-45), descarga −20 a 60. El cargador lee un **NTC** pegado a la celda (los packs lo incluyen en el conector, el pin `T`); JEITA recomienda además reducir corriente y tensión en los márgenes (por ejemplo a 0-10 °C cargar a 0,25 C; a 45-60 °C a 4,1 V). Sin NTC, limitarás la carga a interiores con el equipo en reposo y asumes el riesgo.
5. **Terminación y temporizador de seguridad**: terminar por corriente (C/10) **y** tener un temporizador máximo (por ejemplo 3-4 h para 0,5 C): una celda degradada puede no bajar nunca de C/10 en CV y se cocería sin el temporizador.
6. **Recarga automática**: cuando la celda, en reposo, baja de ~4,05-4,1 V, volver a cargar; no mantener la celda permanentemente a 4,2 V con corriente de mantenimiento (el litio **no** se carga de mantenimiento como el plomo; mantenerlo a tope lo degrada).
7. **Protección independiente del cargador** en la celda o el pack: un **IC de protección** (o el BMS del pack) que corta por sobretensión (≥ 4,25-4,3 V), subtensión (≤ 2,5-2,8 V), sobrecorriente y cortocircuito, con su MOSFET en serie. Es la segunda barrera: si el cargador falla, la protección actúa. Los packs comerciales lo llevan; con celdas sueltas, lo pones tú.
8. **Camino de alimentación** (*power path*): si el equipo funciona mientras carga, que la carga del sistema no engañe la terminación (el IC vería que la corriente nunca baja de C/10) y que el sistema arranque con la batería vacía: los IC con *power path* separan la corriente al sistema de la corriente a la celda.
9. **Varias celdas en serie**: cada celda llega a 4,2 V en un momento distinto; sin **balanceo** (resistencias que drenan las más llenas en CV, dentro del BMS), la más débil se sobrecarga mientras las demás no llegan. Con 2 o más en serie, BMS con balanceo, siempre.
10. **Mecánica y térmica**: la celda sin presión ni perforación, lejos de fuentes de calor (un buck a 60 °C al lado de la celda acorta su vida y la saca del rango de carga), con sitio para la **hinchazón** (las de bolsa crecen 8-10 % al final de su vida), y un fusible o PTC en serie si la protección no cubre cortocircuitos externos.

**Qué hace un IC de carga típico** por ti: todo lo anterior salvo el NTC (hay que ponerlo), el BMS de pack multiceldas y la mecánica. Un cargador lineal de una celda desde USB (5 V → 4,2 V a 500-1000 mA) es un chip, dos condensadores, una resistencia de programación de corriente y el NTC; disipa `(5 − 3,7) · 0,5 = 0,65 W` a mitad de carga, que un encapsulado con pad térmico sobre 1 cm² de cobre maneja. Para más de 1 A o desde 12-24 V, cargador conmutado.

**Verificación en el banco**: registra tensión y corriente de la celda durante una carga completa (un multímetro con registro, o el propio ADC del equipo): debes ver precarga (si partía baja), CC plana a la corriente programada, el codo exacto a 4,20 V ± 0,02, CV con la corriente decayendo exponencialmente, y corte a C/10, sin que la tensión supere nunca 4,2 V ni un instante (un pico al conectar el cargador con la celda llena es un fallo del lazo). Temperatura de la celda durante la carga: ≤ 5-10 °C por encima de ambiente a 0,5 C. Y la prueba de fallo: desconecta el NTC o simula 60 °C con una resistencia: el cargador debe parar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo diseño el divisor de tensión para medir una batería de 12 V con un ADC de 3,3 V sin vaciar la batería y sin perder precisión?"},
            {
                "role": "assistant",
                "content": """Tres requisitos que tiran en direcciones distintas: **consumo bajo** quiere resistencias grandes; **precisión y estabilidad** quieren resistencias pequeñas (menos ruido, menos efecto de la corriente de fuga del ADC) o un seguidor; y **el ADC** quiere ver una impedancia baja durante el muestreo. El diseño que cumple los tres:

**1. Rango.** Una batería de plomo de 12 V va de 10,5 (vacía) a 14,8 V (cargando); una de litio 3S, de 9 a 12,6 V. Diseña para el máximo con margen: `V_max = 16 V` → a 3,3 V de fondo de escala (mejor 3,0 V, para dejar 10 % de margen al ADC y a la tolerancia de las resistencias): relación `k = 3,0 / 16 = 0,1875`. Con `k = R2 / (R1 + R2)`: `R1 / R2 = (1 − k) / k = 4,33`. Resolución resultante con 12 bits: `16 V / 4096 = 3,9 mV` por cuenta; sobra para una batería.

**2. Consumo frente a precisión.** La corriente del divisor es `V / (R1 + R2)`:

| R1 + R2 | Corriente a 12 V | Consumo al mes (12 V) | Fuente para el ADC (R1 ∥ R2) |
|---|---|---|---|
| 10 kΩ | 1,2 mA | 860 mAh | ~1,6 kΩ |
| 100 kΩ | 120 µA | 86 mAh | ~16 kΩ |
| 1 MΩ | 12 µA | 8,6 mAh | ~160 kΩ |
| 10 MΩ | 1,2 µA | 0,9 mAh | ~1,6 MΩ |

Para un equipo que debe durar meses con la batería, 1 MΩ ya es casi despreciable frente a la autodescarga de la propia batería (plomo: 3-5 %/mes de 10 Ah = 300-500 mAh). Pero 160 kΩ de impedancia de fuente es **demasiado para muestrear directo**, y con 1-10 MΩ la corriente de fuga del pin del ADC (hasta 1 µA en algunos micros, más con temperatura) introduce errores de decenas de mV (1 µA × 160 kΩ = 160 mV en el pin = 850 mV equivalentes en la batería). Soluciones:

- **Condensador en el nodo del ADC**: 100 nF - 1 µF de la unión del divisor a masa. Durante el muestreo (microsegundos), el condensador aporta la carga que las resistencias no pueden; entre muestras, se recarga. Constante de tiempo `(R1 ∥ R2) · C = 160k · 100n = 16 ms`: la lectura sigue a la batería en ~50-80 ms, perfecto para algo que cambia en minutos. Esto resuelve el muestreo, **no** la fuga del pin.
- **Alargar el tiempo de muestreo del ADC** al máximo, por la misma razón.
- **Seguidor con operacional** de bajo consumo (hay operacionales CMOS de < 1 µA con entradas de pA de fuga): separa el divisor del ADC. Añade su *offset* (1-5 mV, que a `k = 0,19` son 5-25 mV en la batería) y consumo propio. Vale cuando necesitas precisión real con un divisor de MΩ.
- **Conmutar el divisor**: un MOSFET (canal P en el lado alto o un canal N en el lado bajo) que conecta el divisor solo durante la medida (unos ms cada minuto). Así puedes usar 10-100 kΩ (preciso, sin problema de fuga) con consumo medio de nanoamperios. Es la solución de los productos con batería: el divisor «apagado» no consume nada y se mide con 1,2 mA durante 10 ms una vez por minuto = 0,2 µA de media. Ojo con el **canal N en el lado bajo** y el pin del ADC: si el MOSFET se abre, el pin queda a la tensión de la batería a través de R1: pon un diodo de recorte o usa el canal P arriba.

**3. Precisión real**: los errores, con su remedio:

- **Tolerancia de las resistencias**: con 1 % en ambas, el error de `k` puede ser ±2 %: 240 mV a 12 V. **Calibra** una vez con un multímetro de referencia (medir la batería real, guardar el factor en memoria no volátil) y la tolerancia desaparece; queda la **deriva térmica**: con 100 ppm/°C y 40 °C de variación, 0,4 % → usa 25-50 ppm/°C (película metálica) y, si puedes, las dos resistencias del mismo lote y tipo para que deriven juntas (la relación es lo que importa, no el valor absoluto).
- **Referencia del ADC**: si es `V_DD` desde un regulador con ±2 %, ese error va directo a la medida. Referencia dedicada (±0,1-0,5 %) o calibrar también eso (midiendo la referencia interna del micro, que suele estar calibrada en fábrica y permite calcular `V_DD` real en cada lectura).
- **Error de offset del ADC** (1-4 cuentas): irrelevante a 3,9 mV/cuenta.
- **Ruido**: promediar 16-64 muestras; la batería no cambia en el tiempo que tardas.

**Diseño concreto para un equipo de bajo consumo**, batería 12 V, ADC de 12 bits a 3,3 V (referencia interna calibrada):

```
V_bat ──R1 (330 kΩ, 0,1 %, 25 ppm)──┬──R2 (75 kΩ, 0,1 %, 25 ppm)── GND
                                   │
                                  C (100 nF) a GND
                                   │
                                  ADC (tiempo de muestreo máximo, 32 muestras promediadas)
```

`k = 75 / 405 = 0,1852` → 16 V dan 2,96 V. Corriente: 30 µA a 12 V (21 mAh al mes). Fuente para el ADC: 61 kΩ con 100 nF: tiempo de muestreo del ADC con 61 kΩ en un STM32 requiere ≥ 47 ciclos de ADC para 12 bits; con el condensador, sobra. Fuga del pin: con ≤ 50 nA típico, 3 mV de error en el pin (16 mV en la batería): aceptable; si el micro especifica 1 µA, baja el divisor a 100 kΩ totales o pon el seguidor.

Si el consumo de 30 µA es inaceptable (equipo de años con pila), la versión conmutada: `R1 = 33 kΩ, R2 = 7,5 kΩ`, MOSFET canal P en el lado alto controlado por un pin del micro (con resistencia de puerta a `V_bat` para que esté apagado por defecto y un NPN o un divisor para que el pin de 3,3 V pueda apagar un MOSFET cuya fuente está a 12 V), medida de 5 ms cada 60 s.

**Verificación**: mide `V_bat` con un multímetro de 4½ dígitos y compárala con la lectura del micro a 10,5, 12 y 14,5 V (una fuente de laboratorio en lugar de la batería): tras calibrar un punto, el error en los otros debe ser ≤ 0,2-0,3 % (eso es la linealidad del ADC y la relación de las resistencias). Luego en una cámara o con un secador de pelo: a 50 °C la lectura no debe moverse más del 0,2 %. Y con el multímetro en serie con el divisor, la corriente debe ser la calculada: si es mayor, hay una fuga (el condensador, un pad sucio, el pin del ADC configurado como salida).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué son las reflexiones en una línea de transmisión y a partir de qué velocidad tengo que preocuparme por la impedancia de las pistas en mi PCB?"},
            {
                "role": "assistant",
                "content": """Una pista deja de ser «un cable» y pasa a ser una **línea de transmisión** cuando la señal tarda en recorrerla un tiempo comparable al **tiempo de subida del flanco**. Entonces lo que hay en el otro extremo no «se ve» instantáneamente: el flanco viaja, llega al final, y si la impedancia allí no es la de la línea, **una parte rebota** y vuelve, sumándose a lo que sigue llegando: sobreoscilaciones, escalones en los flancos, dobles disparos de reloj, errores de datos.

**La regla para saber si te afecta**: la señal viaja en una PCB FR-4 a unos **15 cm/ns** (la mitad de la velocidad de la luz, por el dieléctrico; en microstrip exterior algo más, ~17). Una pista es «larga» eléctricamente si su retardo supera **1/6 a 1/4 del tiempo de subida** `t_r` del flanco (no de la frecuencia de la señal: lo que importa es el flanco):

`L_crítica ≈ t_r · 15 cm/ns / 6`

| Tiempo de subida del driver | Pista crítica aproximada | Dónde aparece |
|---|---|---|
| 10 ns (lógica lenta, I²C, UART) | > 25 cm | casi nunca en una placa |
| 2 ns (micro a 3,3 V, SPI a decenas de MHz) | > 5 cm | buses SPI largos, señales a conectores |
| 1 ns (FPGA LVCMOS, SDRAM) | > 2,5 cm | buses de memoria, relojes |
| 300 ps (DDR3/4, LVDS, HDMI, USB 2.0 HS) | > 7-8 mm | todo; se diseña como línea de transmisión siempre |
| 50-100 ps (PCIe, USB 3, SATA, 10GbE) | > 2 mm | todo, con pares diferenciales controlados |

Atención a la trampa: la **frecuencia** del reloj no determina `t_r`. Un micro a 16 MHz con salidas de 1-2 ns tiene flancos que ya generan reflexiones en 5 cm; y un reloj de 100 MHz con flancos de 2 ns se comporta igual que un reloj de 1 MHz con los mismos flancos. Mira `t_r` en la hoja de datos del driver (o mídelo), no la frecuencia.

**Qué pasa en el rebote**: el coeficiente de reflexión en el extremo es `Γ = (Z_carga − Z_0) / (Z_carga + Z_0)`. Una entrada CMOS es casi un circuito abierto (`Z_carga → ∞`, `Γ ≈ +1`): el flanco **se duplica** al llegar (una señal de 3,3 V intenta llegar a 6,6 V hasta que los diodos de protección la recortan), vuelve al driver, allí se refleja de nuevo según la impedancia de salida del driver (típicamente 20-50 Ω, `Γ` negativo), y así oscila amortiguándose en varios viajes: el *ringing* característico. Una pista con **bifurcaciones** (un reloj a tres chips en estrella) tiene reflexiones en cada rama que se suman en los demás; es el peor caso.

**Cómo controlarlo**, de más barato a más completo:

1. **Resistencia de terminación en serie en el driver** (`R_s`): `R_s + R_out,driver ≈ Z_0` (típicamente 22-50 Ω). Funciona así: el flanco sale a media amplitud (divisor entre `R_s + R_out` y `Z_0`), llega al extremo abierto, se duplica (amplitud completa, que es lo que la entrada CMOS debe ver) y la reflexión al volver encuentra `R_s + R_out = Z_0`: se absorbe, no rebota más. Una resistencia de 22-33 Ω pegada al pin del driver resuelve el 90 % de los problemas en buses punto a punto de una sola carga. Es lo que ponen las placas con SDRAM y los módulos SPI rápidos.
2. **Terminación en paralelo en el receptor**: una resistencia `Z_0` (50-100 Ω) al final de la línea a masa (o Thevenin, dos resistencias a `V_CC` y masa; o AC con condensador en serie para no gastar continua). Absorbe la onda incidente sin reflexión; consume corriente (3,3 V / 50 Ω = 66 mA mientras está a 1: por eso solo en señales que lo justifican) y hace falta que el driver pueda con esa corriente. Es la terminación de los buses multipunto (LVDS, RS-485, relojes a varios receptores con la terminación al final de la cadena).
3. **Controlar `Z_0`**: para que las terminaciones funcionen, la pista debe tener impedancia conocida y constante: en FR-4 de 4 capas, una pista de ~0,15-0,2 mm sobre un plano a 0,1-0,2 mm da ~50 Ω (la calculadora de tu herramienta de PCB o del fabricante te da el ancho exacto para tu *stackup*). Pares diferenciales a 90 Ω (USB) o 100 Ω (LVDS, Ethernet, HDMI, PCIe) con separación controlada. Sin cambios de capa innecesarios (cada vía es una discontinuidad), sin ramas (*stubs*) colgando, plano de retorno continuo justo debajo (una ranura en el plano bajo la pista cambia `Z_0` y rompe la línea).
4. **Topología**: punto a punto siempre que puedas; si un reloj va a tres sitios, un *buffer* de reloj con tres salidas (o *daisy-chain* con terminación al final), nunca una estrella. Los *stubs* más cortos que `t_r · 15 cm/ns / 10`.
5. **Flancos más lentos a propósito** donde la velocidad no hace falta: muchos drivers tienen *slew rate* configurable (FPGA: `SLEW = SLOW`; micros: *speed* de los GPIO); una resistencia en serie de 100-220 Ω con la capacidad de entrada también lo hace. Un I²C o un SPI a 1 MHz con flancos de 10 ns no tiene reflexiones aunque la pista mida 30 cm. Es la primera opción cuando se puede.

**Verlo**: osciloscopio de ≥ 500 MHz con sonda activa (o pasiva ×10 con resorte de masa, consciente de que ella misma carga la línea) **en el receptor**: flancos con un escalón a media altura (reflexión de un *stub* o de una carga a mitad de línea), sobreoscilación de más del 20 % con varias oscilaciones (extremo abierto sin `R_s`), o un flanco que «sube dos veces» (reflexión del driver). Y la prueba más simple: añade una resistencia de 33 Ω en serie en el driver y mira si el *ringing* desaparece; si lo hace, era una línea de transmisión. Para pares de alta velocidad (USB 3, PCIe), el diagrama de ojo con un osciloscopio de muestreo o la prueba de cumplimiento del estándar; a esas velocidades el diseño se hace con simulación (IBIS del driver, `Z_0` del *stackup*) antes de fabricar, porque ya no se arregla con una resistencia.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo elijo un condensador? Veo electrolíticos, cerámicos, de tántalo, de película, y en los cerámicos cosas como X7R, C0G, derating... No sé qué poner dónde."},
            {
                "role": "assistant",
                "content": """La elección la deciden cuatro cosas: **cuánta capacidad** necesitas, **a qué frecuencia** debe funcionar (ESR y ESL), **cuánto le importa que la capacidad sea estable** (con tensión, temperatura, tiempo), y **qué pasa si falla**. Cada tecnología gana en una zona:

| Tecnología | Rango útil | Puntos fuertes | Puntos débiles | Dónde va |
|---|---|---|---|---|
| **Cerámico clase 2** (X7R, X5R) | 1 nF - 100 µF | barato, ESR muy baja, pequeño, sin polaridad, sin desgaste | **pierde capacidad con la tensión** (hasta 50-80 % en 0402/0603 de 10 µF), con temperatura (±15 %), envejece (−2 a −5 % por década de horas), **piezoeléctrico** (canta y genera ruido con vibración), **se agrieta** con flexión de la PCB (y el agrietado es un cortocircuito) | desacoplo, filtros de alimentación, salida de reguladores (si la hoja de datos lo permite), temporización no crítica |
| **Cerámico clase 1** (C0G/NP0) | 0,5 pF - 100 nF | **estable** (±30 ppm/°C, sin variación con tensión, sin envejecimiento, sin piezoeléctrico), pérdidas mínimas | capacidad baja por tamaño, más caro | filtros analógicos, osciladores, redes de compensación, circuitos RF, muestreo y retención, todo lo que afecte a precisión |
| **Electrolítico de aluminio** | 1 µF - 100 000 µF | capacidad enorme por euro, aguanta picos de tensión | ESR alta (0,1-2 Ω), ESL moderada, **polarizado**, **se seca** (vida de 2000-10 000 h a su temperatura máxima; ×2 por cada 10 °C menos), fuga de continua, malo en frío | depósito de energía en entradas y salidas de fuentes de baja frecuencia, filtrado de 50/100 Hz, acoplo de audio |
| **Polímero de aluminio** (OS-CON, SP-Cap) | 10 - 1000 µF | ESR muy baja (5-30 mΩ), sin secado, buen frío, aguanta rizado | precio, fuga mayor, tensiones ≤ 35 V | salida de reguladores conmutados, alimentación de CPU/FPGA, donde el cerámico no da la capacidad y el electrolítico no da la ESR |
| **Tántalo** (MnO₂) | 1 - 1000 µF | estable con temperatura y tensión, pequeño, buena vida | **falla en cortocircuito con llama** si se le aplica un pico de tensión o corriente excesiva; *derating* obligatorio del 50 % en tensión; precio y ética del suministro | cada vez menos; sustituido por polímero y cerámicos grandes. Los **tántalo-polímero** (sin MnO₂) son más seguros y con ESR baja |
| **Película** (poliéster PET, polipropileno PP) | 1 nF - 100 µF | muy estable, autorregenerante (un fallo dieléctrico no lo cortocircuita), tensiones altas (hasta kV), ESR baja, sin polaridad, sin piezoeléctrico | grande, caro para capacidades altas | snubbers, filtros de red (clase X/Y), audio de calidad, resonantes de potencia, muestreo de precisión, cualquier cosa a > 100 V |
| **Supercondensador** | 0,1 - 3000 F | energía | 2,7 V por celda, ESR alta, fuga | respaldo de RTC y memoria, picos de corriente de radios con batería pequeña |

**Las trampas de los cerámicos clase 2**, que son los que más se usan y más se usan mal:

1. **Pérdida de capacidad con la tensión** (*DC bias derating*): un 10 µF X5R 0603 de 6,3 V a 5 V puede tener **3 µF**. La curva «capacitance vs DC bias» está en la hoja de datos del fabricante (Murata, TDK, Samsung tienen herramientas en línea que la dibujan para cada referencia). Reglas: tamaño 0805/1206 para los de 10-22 µF, tensión nominal ≥ 2× la de trabajo, y verifica la curva si la capacidad importa (entrada de un buck, estabilidad de un LDO).
2. **X7R frente a X5R frente a Y5V**: la primera letra es la temperatura mínima (X = −55 °C, Y = −30), la cifra la máxima (5 = 85, 7 = 125), la última letra la variación (R = ±15 %, V = +22/−82 %). **Y5V y Z5U no se usan** en nada que importe: pierden hasta el 80 % de la capacidad en los extremos de temperatura.
3. **Agrietamiento por flexión**: un 1206 cerca de un borde de la placa, de un tornillo o de un conector se agrieta al atornillar o al insertar; la grieta es un cortocircuito en la alimentación. Para esas posiciones: 0603 o menores (flexan menos), o cerámicos con terminales flexibles (*soft termination*), o polímero.
4. **Ruido piezoeléctrico**: en circuitos de audio o en placas con vibración, el cerámico clase 2 convierte vibración en tensión (y rizado de tensión en zumbido audible). C0G o película en el camino de la señal.

**Los electrolíticos**: su **vida** es el parámetro: `L = L_0 · 2^((T_max − T_trabajo)/10)`; uno de 2000 h a 105 °C trabajando a 65 °C dura 32 000 h (3,6 años continuos); a 45 °C, 128 000 h. Elige 105 °C de categoría, con la corriente de **rizado nominal** ≥ la que va a soportar (en la salida de una fuente de 100 kHz, el rizado calienta por `I_rms² · ESR`), y **de baja ESR** (series «low impedance», «for switching power supplies») para fuentes conmutadas. Es el componente que **limita la vida** del equipo: en una fuente de pared que falla a los 4 años, es él.

**Para cada uso, la respuesta corta**:

- Desacoplo de chips: 100 nF X7R 0402/0603 por pin, 16 V; + 1-10 µF X5R/X7R por grupo.
- Entrada/salida de reguladores conmutados: cerámicos X5R/X7R 10-22 µF 0805/1206 con *derating* comprobado, y si la capacidad efectiva requerida es > 50 µF, polímero en paralelo (nunca electrolítico solo en la salida de un buck de > 500 kHz: su ESR domina el rizado).
- Salida de LDO: lo que diga la hoja de datos (algunos necesitan una ESR mínima y oscilan con cerámico puro; los modernos son «ceramic stable»).
- Filtros y temporización de precisión: C0G hasta 100 nF; película (PP) por encima.
- Acoplo de audio: película o electrolítico bipolar; nunca X7R en el camino de la señal.
- Snubber y alta tensión: película PP, de la tensión de pico ×1,5.
- Depósito de energía a 50/100 Hz: electrolítico de 105 °C, baja ESR, con vida calculada.
- Respaldo de RTC: supercondensador o batería; electrolítico grande solo si bastan horas.

**Verificación**: con un medidor LCR (los de 30-60 € miden C y ESR a 100 Hz-100 kHz) comprueba la capacidad **a la frecuencia y, si puedes, con la polarización** de trabajo de los cerámicos grandes; mide el rizado de salida de la fuente con y sin el condensador «extra» que creías necesario; y, en producto, calcula la vida del electrolítico con la temperatura medida en su cuerpo con la placa caliente, no con la ambiente.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un lazo de control en una fuente conmutada y por qué mi buck oscila o responde mal a los escalones de carga? ¿Cómo lo compenso?"},
            {
                "role": "assistant",
                "content": """Un buck es un sistema **realimentado**: la salida se compara con una referencia, el error pasa por un **compensador** (amplificador con una red RC) que genera la señal de control, esa señal fija el ciclo de trabajo del interruptor, y la etapa de potencia (bobina + condensador) convierte el ciclo en tensión de salida. Como cualquier lazo, puede ser **inestable** (oscila) o **mal amortiguado** (sobreoscila en los escalones de carga) si la ganancia y la fase no están bien ajustadas en la frecuencia donde la ganancia del lazo cruza 1 (0 dB). «Oscila a unos kHz con un rizado grande que no es la frecuencia de conmutación» y «la salida se hunde y rebota 200 mV en un escalón de carga» son los dos síntomas del mismo problema.

**Lo que hay en el lazo**, para saber dónde tocar:

1. **Etapa de potencia (filtro LC)**: en control de **tensión** (*voltage mode*), es un paso bajo de 2.º orden con resonancia en `f_LC = 1/(2π·√(L·C))` (típicamente 1-20 kHz) que resta hasta **180°** de fase: es lo que hay que compensar. En control de **corriente de pico** (*peak current mode*, el más usado en bucks integrados), el lazo interno de corriente convierte la bobina en una fuente de corriente controlada, y la etapa pasa a ser de **1.er orden** (`f_p = 1/(2π·R_carga·C_out)`): mucho más fácil de compensar. La hoja de datos del controlador dice cuál usa.
2. **El cero de la ESR del condensador de salida**: `f_ESR = 1/(2π·ESR·C_out)`. Con electrolíticos (ESR 50-200 mΩ) está en 5-30 kHz y **ayuda** (devuelve fase); con cerámicos (ESR 2-5 mΩ) está en MHz y no cuenta. Cambiar un electrolítico por un cerámico «mejor» en una fuente compensada para electrolítico la **desestabiliza**: es una causa clásica.
3. **El compensador**: tipo II (un polo en el origen + un cero + un polo) para *current mode*; tipo III (un polo en el origen + dos ceros + dos polos) para *voltage mode* con cerámicos. Son las redes RC alrededor del amplificador de error (`COMP` pin) o, en bucks integrados, fijas internamente con un rango de `L` y `C_out` permitido.
4. **Retardos**: el muestreo de la modulación PWM añade un retardo de medio periodo de conmutación (resta fase: a `f_sw/10` ya son ~18°); por eso el **ancho de banda del lazo (`f_c`)** se diseña en **`f_sw/10` a `f_sw/5`** (un buck a 500 kHz: 50-100 kHz). Más alto, no queda fase; más bajo, respuesta lenta a los escalones.
5. **El divisor de realimentación** y su posible condensador de adelanto (*feed-forward*, en paralelo con la resistencia superior): añade un cero que da fase barata.

**Criterios de un lazo bien compensado**: cruce `f_c` en `f_sw/10..f_sw/5`; **margen de fase 45-60°** (menos de 45° sobreoscila mucho; más de 70° es lento); **margen de ganancia > 8-10 dB**; la ganancia cae con pendiente −20 dB/década al cruzar (−40 es inestable).

**Diagnóstico**: la medida de referencia es el **Bode del lazo** con un analizador de red o de respuesta en frecuencia (inyectando una perturbación de 20-50 mV por un transformador o una resistencia de 10-50 Ω insertada en la realimentación, y midiendo la relación salida/entrada en los dos lados). Si no tienes analizador, la **prueba de escalón de carga** dice casi lo mismo:

- Escalón de carga del 10 % al 90 % (o del 50 %) con flancos rápidos (un MOSFET y una resistencia conmutados a 100 Hz-1 kHz; un cargador electrónico con *slew* de ≥ 1 A/µs).
- Osciloscopio en la salida, acoplamiento AC, 20 mV/div, disparo en el flanco de carga.
- **Una sobreoscilación y asentamiento sin oscilar**: bien (margen de fase ~55-65°). **2-3 oscilaciones decrecientes**: margen bajo (30-40°), funcional pero al límite. **Oscilación sostenida o que crece**: inestable. **Sin sobreoscilación pero recuperación lenta (cientos de µs) con hundimiento grande**: lazo demasiado lento (`f_c` bajo).
- La **frecuencia de la oscilación** amortiguada ≈ `f_c`: si ves 20 kHz, el cruce está ahí.

**Qué ajustar**, según el síntoma:

| Síntoma | Causa probable | Ajuste |
|---|---|---|
| Oscila a baja frecuencia (1-20 kHz) con cerámicos tras cambiar un electrolítico | el cero ESR desapareció | compensación tipo III (añadir el segundo cero), o `C_out` mayor, o un cerámico + electrolítico en paralelo |
| Oscila tras subir `C_out` mucho | el polo de salida bajó y el cruce se movió a una zona sin fase | bajar la ganancia del compensador (`R_comp`), mover el cero (`C_comp` mayor) |
| Sobreoscilación grande, 2-3 ciclos | margen de fase < 40° | bajar `f_c` (menos `R_comp` o más `C_comp`) o añadir el condensador de adelanto en el divisor (`C_ff`: un cero en `1/(2π·R_top·C_ff)` colocado en `f_c/2..f_c`) |
| Hundimiento grande, recuperación lenta y sin oscilar | `f_c` demasiado bajo | subir la ganancia (`R_comp` mayor), o más `C_out` para el hundimiento inicial (que es `ΔI · t / C` hasta que el lazo responde) |
| Inestable solo con poca carga | en *current mode* el polo de salida (`1/(2π·R_carga·C)`) se mueve con la carga; o modo PFM/burst entrando | compensar para el peor caso (carga mínima); o aceptar el rizado de PFM, que no es inestabilidad |
| Rizado subarmónico (el rizado alterna grande/pequeño cada dos ciclos) a `D > 0,5` | falta rampa de compensación de pendiente en *current mode* | aumentar la *slope compensation* (resistencia en el pin correspondiente, o bobina mayor) |

**Para un buck integrado con compensación interna**: no puedes tocar la red; lo que tienes es el **rango de `L` y `C_out`** que la hoja de datos permite (y, a menudo, una tabla de combinaciones). Si tu `C_out` efectivo (con *derating* de cerámicos) está fuera de la ventana, el lazo se desestabiliza: calcula el `C` real a la tensión de salida, no el nominal. El `C_ff` en el divisor suele ser el único ajuste disponible, y es efectivo.

**Herramientas**: las hojas de cálculo y simuladores de los fabricantes (TI WEBENCH/Power Designer, ADI LTpowerCAD, los modelos SIMPLIS) calculan la compensación y muestran el Bode y el escalón; úsalos para los valores iniciales. Un analizador de lazo asequible (hay de 500-1500 €, o un osciloscopio con generador y función de Bode) es la inversión que separa «funciona en el banco» de «funciona en todas las unidades y temperaturas». Y la verificación final siempre con la **carga real**, a tensión de entrada mínima y máxima y en frío y en caliente: los márgenes se mueven con todo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño un sensor de temperatura con un NTC y lo convierto a grados con precisión en un microcontrolador?"},
            {
                "role": "assistant",
                "content": """Un NTC es una resistencia que cae exponencialmente con la temperatura (un 10 kΩ a 25 °C vale ~33 kΩ a 0 °C y ~3,6 kΩ a 50 °C). El diseño tiene tres partes: el **circuito** (que decide resolución y autocalentamiento), la **conversión** a temperatura (Steinhart-Hart o beta, y cómo calcularla sin coma flotante si hace falta) y los **errores** (que casi nunca son del NTC).

**1. Circuito: divisor con resistencia fija**

```
V_ref ──R_fija──┬── ADC (+ 100 nF a GND)
                │
               NTC
                │
               GND
```

(o al revés, NTC arriba: entonces la tensión sube con la temperatura).

- **Alimenta el divisor desde la misma referencia del ADC** (`V_ref`): la medida se vuelve **ratiométrica**: el ADC mide `V_adc / V_ref = R_ntc / (R_fija + R_ntc)` y la tensión real se cancela. Un regulador con 2 % de error no afecta; el ruido lento de la alimentación tampoco.
- **`R_fija` ≈ resistencia del NTC en el centro del rango** que te interesa: maximiza la sensibilidad (mV/°C) ahí. Para −10..60 °C con un NTC de 10 kΩ, `R_fija = 10 kΩ` (centro en 25 °C); para 60..120 °C, 2,2-3,3 kΩ. Con 10 kΩ y 12 bits, la resolución es ~0,03-0,05 °C en el centro y ~0,1-0,2 °C en los extremos.
- **Autocalentamiento**: la corriente por el NTC lo calienta: `P = V² · R_ntc / (R_fija + R_ntc)²`. A 3,3 V con 10k/10k son 0,27 mW; con una constante de disipación de 1-2 mW/°C (NTC de 0603 al aire) son 0,15-0,3 °C de error. Para eliminarlo: `R_fija` mayor (y menos sensibilidad), o **alimentar el divisor desde un pin del micro solo durante la medida** (unos ms), que además ahorra batería.
- Condensador de 100 nF en el nodo del ADC: filtra ruido y baja la impedancia de fuente para el muestreo.
- Para **cables largos** (sonda a 2 m), el ruido de 50 Hz entra: baja `R_fija`, condensador de 1 µF, promedia un múltiplo de 20 ms, y cable apantallado o par trenzado.

**2. Conversión a temperatura**

De la lectura del ADC (12 bits, `N`):
`R_ntc = R_fija · N / (4095 − N)` (con el NTC abajo).

Luego, dos modelos:

- **Ecuación beta** (dos parámetros: `R_25` y `B`, que da la hoja de datos, por ejemplo `B_25/85 = 3950 K`): `1/T = 1/T_25 + (1/B) · ln(R_ntc / R_25)`, con T en kelvin. Error típico ±0,5-1 °C en 0..70 °C, peor fuera (la B no es constante).
- **Steinhart-Hart** (tres coeficientes `A, B, C`): `1/T = A + B·ln(R) + C·(ln R)³`. Error < 0,1 °C en todo el rango si los coeficientes son los del fabricante para esa referencia (o los calculas con tres puntos de la tabla R-T de la hoja de datos). Es lo que debes usar si quieres precisión.

```c
#include <math.h>
#define R_FIJA   10000.0f
#define ADC_MAX  4095.0f
/* Coeficientes Steinhart-Hart del fabricante para el NTC concreto (ejemplo típico de 10k B3950): */
#define SH_A  1.009249522e-03f
#define SH_B  2.378405444e-04f
#define SH_C  2.019202697e-07f

float ntc_a_celsius(uint16_t n) {
    if (n == 0 || n >= 4095) return NAN;                 /* sonda en corto o abierta: no inventar un valor */
    float r   = R_FIJA * (float)n / (ADC_MAX - (float)n);
    float lnr = logf(r);
    float inv_t = SH_A + SH_B * lnr + SH_C * lnr * lnr * lnr;
    return 1.0f / inv_t - 273.15f;
}
```

En un micro **sin FPU ni espacio para `logf`** (AVR pequeño), una **tabla de consulta** con interpolación lineal: 32-64 pares (lectura ADC → temperatura en décimas de grado) generados en el PC con Steinhart-Hart, en flash, y una interpolación entera. Error añadido < 0,1 °C con 64 puntos; ejecuta en microsegundos.

```python
# Generador de la tabla (PC): temperatura en décimas de °C para lecturas ADC equiespaciadas
import numpy as np
A, B, C = 1.009249522e-03, 2.378405444e-04, 2.019202697e-07
R_FIJA, PUNTOS = 10000.0, 64
n = np.linspace(64, 4095 - 64, PUNTOS)               # evitar los extremos (división por ~0)
r = R_FIJA * n / (4095 - n)
t = 1.0 / (A + B * np.log(r) + C * np.log(r) ** 3) - 273.15
print(", ".join(str(int(round(x * 10))) for x in t))  # pegar en un const int16_t tabla[64] PROGMEM
```

**3. Los errores reales, de mayor a menor**

| Fuente | Magnitud típica | Cómo reducirla |
|---|---|---|
| **Tolerancia del NTC** | ±1 % en R_25 → ±0,25 °C; ±1-3 % en B → ±0,5-1,5 °C en los extremos | NTC de ±0,5 % o «1 % intercambiable» (±0,2 °C en el rango), o calibrar |
| **Tolerancia de `R_fija`** | 1 % → ±0,25 °C | 0,1 % (cuesta céntimos más) |
| **Autocalentamiento** | 0,1-0,5 °C | medir en pulsos; `R_fija` mayor |
| **Deriva térmica de `R_fija`** | 100 ppm/°C → despreciable | 25-50 ppm si buscas 0,1 °C |
| **ADC** (offset, linealidad) | 1-3 LSB → 0,05-0,1 °C | promediar; calibración del offset del ADC |
| **Acoplamiento térmico** | el NTC mide **su** temperatura, no la del objeto: una sonda al aire a 2 cm de un chip caliente, o un NTC en la PCB junto a un regulador, se equivocan grados | colocarlo donde está lo que quieres medir, lejos de fuentes de calor, con pasta o contacto si mide una superficie; el error de colocación suele ser 10× mayor que todo lo anterior |
| **Constante de tiempo** | un NTC encapsulado tarda 10-30 s en seguir un cambio; uno en la PCB, minutos | tamaño pequeño, buen contacto; en software no filtres más de lo necesario |

**Calibración**: con un NTC del 1 % y `R_fija` del 0,1 % tienes ±0,3-0,5 °C sin calibrar. Para ±0,1 °C: un punto de calibración (offset) con un termómetro de referencia a temperatura ambiente mejora al rango cercano; dos puntos (hielo fundente a 0,0 °C y ambiente, o un baño) corrigen también la pendiente. Guardar los coeficientes en memoria no volátil por unidad.

**Verificación**: lectura con la sonda en un vaso de **hielo picado con un poco de agua** (0,0 °C ± 0,1 si está bien hecho: hielo triturado, saturado, removido) y en agua a temperatura ambiente comparada con un termómetro de referencia de ±0,1 °C: debes estar dentro de la tolerancia esperada en ambos. Después, deja el equipo encendido una hora y comprueba que la lectura no sube lentamente: si lo hace, es autocalentamiento o calor de la propia placa llegando al NTC.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es la masa (GND) de verdad, por qué hay tantas masas (analógica, digital, chasis, tierra) y cómo las conecto?"},
            {
                "role": "assistant",
                "content": """«Masa» es solo **el nodo que eliges como referencia de 0 V** y, al mismo tiempo, **el camino por el que vuelve la corriente**. Las dos funciones chocan: las corrientes de retorno producen caídas de tensión en el camino (`V = I·R` en continua, `V = L·dI/dt` en alta frecuencia), así que dos puntos de «la misma masa» **no están al mismo potencial**. Todo el asunto de las distintas masas consiste en controlar **por dónde vuelve cada corriente** para que las caídas que producen no se sumen a las señales que no deben.

**Los nombres y lo que significan**:

- **Masa de señal / analógica (AGND)**: la referencia de las señales pequeñas: ADC, operacionales, sensores. Lo que quieres es que **ninguna corriente grande o pulsante** circule por ella.
- **Masa digital (DGND)**: por donde vuelven los pulsos de los chips lógicos y los reguladores: ruidosa por naturaleza.
- **Masa de potencia (PGND)**: retornos de motores, drivers, etapas de salida de fuentes: corrientes de amperios con flancos.
- **Chasis / caja**: la carcasa metálica. Su función es de **blindaje** (EMI) y **seguridad**; no debería llevar corrientes de retorno de señal.
- **Tierra (PE, *earth*)**: el conductor de protección de la instalación eléctrica. Existe para que, si un fallo pone tensión de red en la carcasa, salte la protección. Es seguridad, no referencia de señal, y su potencial respecto a otros «tierras» de otros edificios o tomas puede diferir en voltios.

**El error clásico y por qué**: dividir el plano de masa en «analógico» y «digital» con una ranura y unirlos en un punto, pensando que así se aíslan. En alta frecuencia, la corriente de retorno quiere ir **justo debajo de su pista de ida** (la ruta de mínima inductancia); si una pista digital cruza la ranura, su retorno tiene que rodearla: un lazo enorme que radia y que acopla a todo lo que hay en la ranura. El plano dividido suele **empeorar** las cosas. Lo que funciona:

**1. Un plano de masa continuo** en toda la placa, sin ranuras. Es la referencia de menor impedancia posible y las corrientes de retorno van automáticamente donde deben: debajo de su señal.

**2. Separar por colocación, no por cortes**: lo analógico en una zona, lo digital en otra, la potencia en otra, de forma que las **rutas de retorno no se solapen**. Las corrientes de retorno del micro se quedan bajo el micro; las del ADC, bajo el ADC. Si trazas las pistas de forma que ninguna señal digital cruce la zona analógica, sus retornos tampoco la cruzan. El plano es uno, pero las corrientes no se mezclan.

**3. Pistas de retorno dedicadas donde haya corriente grande**: la masa de potencia de un motor o de una etapa de salida con amperios pulsantes **sí** puede ser una pista o zona propia que vaya directa al condensador de la fuente, uniéndose al plano general en **un punto** junto a ese condensador. Así los amperios no circulan por el plano bajo el ADC. Lo mismo para el retorno de LED de potencia o de bobinas de relé.

**4. Chips mixtos (ADC, DAC, códecs)** tienen pines `AGND` y `DGND`: **únelos ambos al mismo plano**, justo debajo del chip. Los fabricantes lo dicen en sus guías (Analog Devices, TI): los pines separados sirven para que el ruido del chip no entre a su parte analógica **por dentro** del encapsulado, y para eso basta que ambos vayan al plano. No pongas una ranura entre ellos salvo que la guía del chip lo pida expresamente.

**5. Chasis**: la carcasa se une a la masa de la placa en **un punto** (o varios cercanos a los conectores de E/S, que es donde las corrientes de EMI deben salir hacia el chasis y no entrar a la placa). Los conectores metálicos (USB, Ethernet, D-sub) al chasis; su masa de señal al plano; y el **punto de unión** chasis-plano junto a los conectores. En equipos con problemas de ESD o de emisiones, un condensador de 1-10 nF más una resistencia de 1 MΩ en paralelo entre chasis y masa (unión en alta frecuencia sin lazo de continua) permite que el chasis sea un blindaje sin convertir la placa en parte de un lazo de tierra.

**6. Tierra (PE)**: la carcasa metálica de un equipo conectado a la red **debe** ir a PE (seguridad). Si la masa de la placa va al chasis y el chasis a PE, tu masa está a tierra: bien para la seguridad y para la EMI de modo común; mal si otro equipo conectado por un cable de señal (RS-232, RS-485, audio, USB) tiene **su** masa a otra tierra: la diferencia de potencial entre tierras (milivoltios a voltios con la red; decenas de voltios en una tormenta) circula por el cable de señal: zumbidos de 50 Hz en audio, errores en RS-485, puertos USB quemados. La solución para cables de señal entre equipos lejanos o con alimentaciones distintas es **aislamiento galvánico** (transceptores aislados, optoacopladores, transformadores de audio o Ethernet, DC-DC aislados), no «desconectar la tierra» (eso es inseguro e ilegal en equipos clase I).

**7. Masa en cables y conectores**: para cada señal que sale de la placa por un cable, su retorno en el **mismo cable**, al lado (par trenzado o conductor adyacente), nunca «por el chasis» o por otro camino. Un cable plano con una masa cada 2-3 señales; un coaxial o par trenzado para señales rápidas; y para corrientes grandes, ida y vuelta juntas (lazo pequeño).

**Comprobación del diseño**: antes de fabricar, para las 5-10 señales más sensibles (entradas de ADC, referencia, cristal del reloj) y las 5 más ruidosas (nodo de conmutación, reloj, drivers), dibuja dónde iría la corriente de retorno de cada una por el plano: si una sensible y una ruidosa comparten camino de retorno o cruzan la misma zona, recoloca. Después de fabricar: la medida de ruido en la entrada del ADC con la entrada en corto a su masa local (ruido propio del sistema), con todo lo demás funcionando a pleno rendimiento: lo que veas ahí es el acoplamiento por masa, y cambia visiblemente al mover la unión chasis-plano o al desconectar los cables externos, lo que te dice cuál es el camino culpable.""",
            },
        ]
    },
]
