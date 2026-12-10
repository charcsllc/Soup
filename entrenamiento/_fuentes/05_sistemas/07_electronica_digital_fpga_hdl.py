"""05_sistemas/07: electrónica digital, FPGA y HDL (Verilog/VHDL, temporización, metaestabilidad, FSM, síntesis, depuración)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Mi diseño en Verilog funciona en simulación pero en la FPGA falla de forma aleatoria. Un botón externo controla una máquina de estados. ¿Qué puede ser?"},
            {
                "role": "assistant",
                "content": """Un botón externo que entra directamente en una máquina de estados tiene **dos** problemas, y los dos producen exactamente «funciona en simulación, falla aleatorio en hardware»: **metaestabilidad** (la señal es asíncrona al reloj) y **rebotes** (el contacto mecánico oscila durante milisegundos). La simulación no modela ninguno de los dos.

**1. Metaestabilidad.** El botón cambia en cualquier instante respecto al reloj. Si cambia justo dentro de la ventana de *setup/hold* del *flip-flop* que lo muestrea, la salida de ese *flip-flop* queda un tiempo indeterminado en un valor intermedio antes de resolverse a 0 o 1. Si esa señal alimenta **varios** *flip-flops* (la lógica de estado siguiente de tu FSM, por ejemplo), unos pueden verla como 1 y otros como 0 **en el mismo ciclo**: la FSM salta a un estado ilegal o se queda colgada. Es aleatorio porque depende de la fase del botón respecto al reloj.

Arreglo: un **sincronizador de dos etapas** antes de que la señal toque nada:

```verilog
reg [1:0] boton_sync;
always @(posedge clk) boton_sync <= {boton_sync[0], boton_crudo};
wire boton_s = boton_sync[1];   // esta es la única señal que la lógica puede usar
```

La primera etapa puede quedar metaestable; en un ciclo se resuelve con probabilidad altísima (MTBF de años para relojes de decenas de MHz), y la segunda etapa entrega un valor limpio. Si el reloj es rápido (> 200 MHz) o quieres margen, tres etapas. Y **nunca** uses `boton_crudo` en más de un sitio ni como reset asíncrono.

**2. Rebotes.** Al pulsar, el contacto cierra y abre varias veces durante 1-20 ms. Tu FSM, a 50 MHz, ve decenas de flancos: avanza varios estados por pulsación. Arreglo: un **antirrebote** por tiempo, tras el sincronizador:

```verilog
// Acepta el nuevo nivel solo si se mantiene estable 10 ms (a 50 MHz: 500_000 ciclos)
localparam ESTABLE = 500_000;
reg [18:0] cuenta;
reg boton_limpio;
always @(posedge clk) begin
    if (boton_s == boton_limpio) cuenta <= 0;
    else if (cuenta == ESTABLE - 1) begin boton_limpio <= boton_s; cuenta <= 0; end
    else cuenta <= cuenta + 1;
end
// Detector de flanco: un pulso de un ciclo por pulsación
reg boton_prev;
always @(posedge clk) boton_prev <= boton_limpio;
wire pulsado = boton_limpio & ~boton_prev;
```

La FSM consume `pulsado`, que es un pulso de un ciclo, sincrónico y sin rebotes.

**3. Mientras lo arreglas, haz la FSM robusta** a estados ilegales: con codificación *one-hot* o binaria, un estado no previsto debe tener un `default` que vuelva a `IDLE`; sin él, el sintetizador puede optimizar la lógica suponiendo que nunca ocurre, y cuando ocurre, la FSM se queda ahí para siempre.

```verilog
always @(posedge clk) begin
    if (rst) estado <= IDLE;
    else case (estado)
        IDLE:    if (pulsado) estado <= ARMADO;
        ARMADO:  ...
        default: estado <= IDLE;
    endcase
end
```

**4. Otras causas de «simulación sí, hardware no»** que conviene descartar, por si el botón no es lo único:

- **Reset asíncrono sin sincronizar** (`always @(posedge clk or negedge rst_n)` con `rst_n` desde un pin): mismo problema de metaestabilidad al **soltar** el reset. Sincroniza el reset con dos *flip-flops* también (*reset synchronizer*).
- **Violaciones de temporización ignoradas**: mira el informe de *timing* de la herramienta (Vivado: *Report Timing Summary*, WNS negativo; Quartus: *TimeQuest*, *slack* negativo). Un diseño con *slack* negativo funciona a veces, según la temperatura y la tensión. Añade la restricción del reloj (`create_clock`) si no la tienes: sin ella, la herramienta no comprueba nada y te dice que todo está bien.
- **Señales sin inicializar** que en simulación valen `x` y las ves, y en hardware arrancan en 0 o 1 según el dispositivo: busca `x` en la simulación en el instante 0.
- **Latches inferidos** por un `always @*` con una asignación que falta en alguna rama (`if` sin `else`, `case` sin `default`): la herramienta avisa («inferred latch»); léelo.
- **Cruce de dominios de reloj** entre dos relojes distintos sin FIFO ni *handshake*: igual que el botón, pero con un bus entero.

**Cómo verlo en hardware**: con un analizador lógico integrado (ILA en Vivado, SignalTap en Quartus) muestreando `boton_crudo`, `boton_s`, `boton_limpio`, `pulsado` y `estado`. Verás los rebotes en la señal cruda, y la FSM saltando. Tras el arreglo, un pulso de un ciclo por pulsación y la FSM avanzando un paso.

Regla para no repetirlo: **cualquier señal que entre a la FPGA desde fuera y no venga sincronizada con tu reloj** (botones, interruptores, UART RX, señales de otro chip con su propio reloj) pasa por un sincronizador antes de tocar lógica. Es una línea; sin ella, el fallo aleatorio aparece tarde o temprano.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué diferencia hay entre asignación bloqueante (=) y no bloqueante (<=) en Verilog, y cuándo usar cada una? Mi contador da resultados raros."},
            {
                "role": "assistant",
                "content": """La diferencia es **cuándo toma efecto** la asignación dentro de un bloque `always`, y la regla práctica es tajante: **`<=` para lógica secuencial (dentro de `always @(posedge clk)`), `=` para lógica combinacional (dentro de `always @*`), y nunca mezclarlas en el mismo bloque.** Un contador con resultados raros casi siempre viola esa regla.

**Bloqueante `=`**: se ejecuta en orden, como en un lenguaje de programación: la siguiente sentencia ya ve el nuevo valor.

**No bloqueante `<=`**: la parte derecha se **evalúa** en el momento, pero la asignación se **aplica al final del paso de simulación**, todas a la vez. Todas las sentencias del bloque ven los valores **antiguos**.

Un ejemplo que lo muestra; tres registros en cadena (un *shift register*):

```verilog
// Correcto: no bloqueante. Los tres registros se actualizan a la vez con los valores de antes del flanco.
always @(posedge clk) begin
    a <= entrada;
    b <= a;
    c <= b;
end
// Resultado: un registro de desplazamiento de 3 etapas. c vale lo que entró hace 3 ciclos.

// Incorrecto: bloqueante en lógica secuencial.
always @(posedge clk) begin
    a = entrada;
    b = a;        // ve el NUEVO a → b = entrada
    c = b;        // ve el NUEVO b → c = entrada
end
// Resultado en simulación: a, b y c valen entrada en el mismo ciclo: un solo registro con tres nombres.
// Resultado en síntesis: depende de la herramienta; a menudo distinto de la simulación.
```

Por eso lo de «resultados raros»: con `=` en bloques de reloj, la simulación y el hardware dejan de coincidir, y además el orden de ejecución entre **bloques `always` distintos** no está definido, así que dos bloques que se leen mutuamente con `=` dan resultados que cambian según el simulador.

**Tu contador**, el patrón típico roto y el correcto:

```verilog
// Roto: mezcla y bloqueante
always @(posedge clk) begin
    if (rst) cuenta = 0;
    else begin
        cuenta = cuenta + 1;
        if (cuenta == 10) cuenta = 0;    // compara con el valor YA incrementado: cuenta 0..9 → bien por casualidad...
    end
    desborde = (cuenta == 0);             // ...pero desborde se evalúa con el valor nuevo, en el mismo ciclo: carrera con quien lo lea
end

// Correcto
always @(posedge clk) begin
    if (rst) cuenta <= 0;
    else if (cuenta == 9) cuenta <= 0;     // compara con el valor actual: 0..9
    else cuenta <= cuenta + 1;
end
assign desborde = (cuenta == 9);           // combinacional, derivado del estado actual
```

Con `<=` razonas así: «todo lo que hay a la derecha es el estado **antes** del flanco; todo lo que hay a la izquierda es el estado **después**». Es exactamente lo que hace el hardware.

**Dónde sí va `=`**: en bloques combinacionales, donde quieres el efecto «en cadena» porque no hay registro:

```verilog
always @* begin
    suma = a + b;              // variable intermedia
    resultado = suma >> 1;     // usa el nuevo valor de suma: correcto, es un cable
    if (resultado > 100) saturado = 1; else saturado = 0;
end
```

Con `<=` ahí, la simulación necesitaría varios pasos para estabilizarse y algunos simuladores te darían valores de un paso anterior; funciona por casualidad y confunde.

**Las reglas completas** (de Cliff Cummings, *Nonblocking Assignments in Verilog Synthesis, Coding Styles That Kill!*, el artículo de referencia):

1. Secuencial (`always @(posedge clk)`): solo `<=`.
2. Combinacional (`always @*`): solo `=`.
3. Secuencial **y** combinacional en el mismo bloque: solo `<=`.
4. No mezclar `=` y `<=` en el mismo bloque.
5. No asignar la misma variable desde dos bloques `always` distintos.
6. En *testbenches*, `<=` para estímulos sincronizados con el reloj y `=` para lo demás, con `#` para evitar carreras con el DUT.

Y una comprobación rápida de tu código: con `verilator --lint-only -Wall archivo.v` (o el *linter* de tu herramienta) te avisa de `BLKSEQ` (bloqueante en secuencial) y de `COMBDLY` (no bloqueante en combinacional). Son avisos, no errores, y son exactamente los que buscas.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué significa que mi diseño 'no cumple timing' con un slack de -1.2 ns y cómo lo arreglo? Reloj de 100 MHz en una Artix-7."},
            {
                "role": "assistant",
                "content": """Significa que, en el **camino más lento** entre dos *flip-flops*, la señal necesita 1,2 ns **más** del periodo que tiene disponible. A 100 MHz el periodo son 10 ns; la lógica y el cableado entre esos dos registros tardan unos 11,2 ns (incluido el *setup* del registro destino). En el chip real, con la temperatura y el proceso en el peor caso, ese registro capturará el valor **anterior** en algunos ciclos: resultados erróneos que dependen de la temperatura y de la placa concreta.

**1. Mira qué camino es**, no el número. En Vivado: *Report Timing Summary* → *Worst Negative Slack* → abre el camino. Te dice:

- **Origen y destino**: qué registros, en qué módulo.
- **Niveles de lógica** (*Logic Levels*): cuántas LUT atraviesa. En Artix-7 a 100 MHz, con unos 0,5-0,6 ns por LUT más 0,3-1 ns de cable cada salto, el límite práctico son **8-10 niveles**; 14 niveles no caben.
- **Retardo de lógica frente a retardo de cable** (*logic delay* vs *net delay*): si el cable domina (> 50 %), es un problema de colocación (señal cruzando el chip, *fanout* alto, o un camino que atraviesa un bloque lento como una BRAM o un DSP con sus registros desactivados). Si domina la lógica, hay demasiadas LUT en serie.
- **Fanout** de las señales del camino: una señal que va a 500 destinos tiene retardo grande y la herramienta no puede colocarla cerca de todos.

**2. Las causas habituales y su arreglo, en orden de frecuencia:**

- **Una operación aritmética ancha en un ciclo**: un multiplicador de 32×32 en LUT, una división, un comparador de 64 bits, una suma de 48 bits con acarreo largo. Arreglo: usar los **DSP48** (Vivado lo hace para `*` si los operandos son ≤ 25×18 o si pones `(* use_dsp = "yes" *)`), o **segmentar** (*pipelining*): dividir la operación en etapas con registros en medio. Una multiplicación en 3 etapas pasa de 12 ns a 4 por etapa.
- **Cadena de `if` o `case` anidados que acaba en un mux enorme** (una FSM con 40 estados y decodificación compleja, un *crossbar*): precalcular condiciones en el ciclo anterior (registrarlas), *one-hot* para la FSM (menos lógica de decodificación), o dividir en dos ciclos.
- **Un comparador sobre un contador grande** (`if (cuenta == 99_999_999)`): registrar un `fin` un ciclo antes (`fin <= (cuenta == 99_999_998)`), o usar un contador descendente que compara con cero.
- **Reset sincrónico con fanout de miles**: va a todos los registros y limita el camino. Arreglo: replicar el registro del reset (`(* max_fanout = 100 *)` en la señal, o que la herramienta replique), o quitar el reset de los registros que no lo necesitan (datos en *pipelines*; solo las FSM y los contadores necesitan reset).
- **Memorias (BRAM) o DSP sin su registro de salida**: la salida de una BRAM sin registro tarda ~2 ns más. Activa el registro de salida (un ciclo más de latencia, mucho más margen).
- **Caminos que cruzan dominios de reloj** mal restringidos: si hay una FIFO o un sincronizador, declara esas rutas como `set_false_path` o `set_max_delay -datapath_only`; si no, la herramienta intenta cumplir algo imposible y además deja de centrarse en los caminos reales.
- **Restricciones de E/S que faltan**: un camino que va de un pin de entrada a un registro sin `set_input_delay` se analiza con valores por defecto a veces absurdos. Pon las restricciones reales.

**3. Técnicas de la herramienta** antes de reescribir (dan 0,5-1 ns, no 3):

- Estrategias de implementación más agresivas (Vivado: `Performance_ExplorePostRoutePhysOpt`, `phys_opt_design -directive AggressiveExplore`): más tiempo de compilación, un 5-15 % de mejora.
- `retiming` (Vivado 2019+: `-retiming` en `synth_design`; Quartus: *Hyper-Retiming* en Stratix 10 / *Register Retiming* en otros): mueve registros a lo largo del camino para equilibrar etapas. Funciona cuando ya tienes registros y están mal repartidos.
- Comprueba que no haya `KEEP`/`DONT_TOUCH` innecesarios que impidan optimizar.

**4. Si nada basta**: bajar el reloj (90 MHz te da 1,1 ns; ¿necesitas 100?) o añadir una etapa de *pipeline* al camino crítico, que es la solución honesta. Añadir registros cambia la latencia: todos los caminos paralelos deben retrasarse igual, y es donde aparecen bugs funcionales; vuelve a simular.

**Verificación**: tras cada cambio, *Report Timing Summary* con WNS ≥ 0 **y** WHS ≥ 0 (*hold*), y TNS = 0 (no solo el peor camino: todos). Con un *slack* positivo de 0,2 ns estás al borde; busca 0,5-1 ns de margen, o diseña para 110 MHz y trabaja a 100. Y si el fallo del hardware no desaparece con *timing* limpio, no era *timing*: vuelve a los sincronizadores de las entradas asíncronas y a las restricciones de los pines.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño una máquina de estados finitos en VHDL de forma limpia? ¿Uno o dos procesos? ¿Moore o Mealy?"},
            {
                "role": "assistant",
                "content": """El estilo que menos bugs produce y que las herramientas sintetizan mejor: **dos procesos** (uno secuencial para el registro de estado, uno combinacional para el estado siguiente y las salidas), **tipo enumerado** para el estado, y salidas **Moore registradas** salvo donde necesites reaccionar en el mismo ciclo. Con los detalles que importan:

```vhdl
library ieee;
use ieee.std_logic_1164.all;

entity controlador is
    port (
        clk, rst   : in  std_logic;
        inicio     : in  std_logic;
        listo      : in  std_logic;
        habilitar  : out std_logic;
        hecho      : out std_logic
    );
end entity;

architecture rtl of controlador is
    type estado_t is (REPOSO, ARRANQUE, ESPERA, FIN);
    signal estado, estado_sig : estado_t;
begin
    -- Proceso 1: registro de estado (lo único que tiene reloj)
    registro : process (clk) begin
        if rising_edge(clk) then
            if rst = '1' then
                estado <= REPOSO;
            else
                estado <= estado_sig;
            end if;
        end if;
    end process;

    -- Proceso 2: estado siguiente y salidas (combinacional)
    transiciones : process (estado, inicio, listo) begin
        -- Valores por defecto: evitan latches y cubren todas las ramas
        estado_sig <= estado;
        habilitar  <= '0';
        hecho      <= '0';

        case estado is
            when REPOSO =>
                if inicio = '1' then estado_sig <= ARRANQUE; end if;
            when ARRANQUE =>
                habilitar  <= '1';
                estado_sig <= ESPERA;
            when ESPERA =>
                habilitar <= '1';
                if listo = '1' then estado_sig <= FIN; end if;
            when FIN =>
                hecho      <= '1';
                estado_sig <= REPOSO;
        end case;
    end process;
end architecture;
```

**Por qué cada decisión:**

- **Tipo enumerado**, no constantes `std_logic_vector`: el compilador comprueba que no te dejas estados, el simulador muestra el nombre, y la herramienta elige la codificación (binaria, *one-hot*, Gray) según lo que convenga, con un atributo (`fsm_encoding`) si quieres forzarla. En VHDL un `case` sobre un enumerado **debe** cubrir todos los valores (o tener `when others`): un estado olvidado es un error de compilación, no un bug en el chip.
- **Valores por defecto al principio del proceso combinacional**: la causa número uno de *latches* inferidos es una salida que no se asigna en alguna rama. Con los defaults, cada señal tiene un valor en todos los caminos; luego las ramas solo sobrescriben lo que cambia. Y `estado_sig <= estado` como default hace que «quedarse» sea implícito.
- **Lista de sensibilidad completa** (`estado, inicio, listo`): si falta una entrada, la simulación no reacciona a ella y el hardware sí. En VHDL-2008 escribe `process (all)` y se acabó el problema.
- **Reset sincrónico** dentro de `rising_edge`: en FPGA (Xilinx, Intel) el reset sincrónico es lo nativo y evita problemas de metaestabilidad al soltar el reset. En ASIC se usa más el asíncrono (`if rst = '1' then ... elsif rising_edge(clk)`), con reset sincronizado.

**¿Uno o dos procesos?** Un solo proceso con reloj (estado, siguiente y salidas en el mismo `rising_edge`) es más corto y da **salidas registradas gratis** (sin *glitches*, mejor *timing*), pero las salidas van **un ciclo tarde** respecto al estado y la máquina es más difícil de leer cuando crece. Dos procesos separa claramente «qué hay de estado» de «qué decide», y es lo que piden la mayoría de guías de estilo. Un tercer proceso para registrar las salidas Moore es lo que hacen los diseños de alta frecuencia: estado + lógica + registro de salidas.

**¿Moore o Mealy?** **Moore** (salidas que dependen solo del estado): sin *glitches* si las registras, un ciclo de latencia, fácil de razonar. **Mealy** (salidas que dependen del estado **y** las entradas): reaccionan en el mismo ciclo (un estado menos en muchos casos), pero las salidas combinacionales **tienen *glitches*** cuando las entradas cambian, y pasan directamente a tu *timing* de entrada a salida. Regla: Moore por defecto; Mealy solo cuando la latencia de un ciclo rompe un protocolo (un *handshake* `valid/ready` que debe responder en el mismo ciclo, por ejemplo), y entonces documenta que la salida es combinacional y a dónde va.

**Comprobaciones antes de dar la FSM por buena**:

1. Simula **todos** los estados y todas las transiciones, incluidas las que «nunca pasan»: una entrada inesperada en cada estado no debe dejar la máquina en un sitio raro. Con *coverage* de FSM (GHDL/ModelSim/Questa lo reportan) ves qué transiciones no se han ejercitado.
2. Lee los avisos de síntesis: «latch inferred», «incomplete sensitivity list», «FSM not recognized» (si la herramienta no la reconoce como FSM, pierdes la recodificación automática y los informes).
3. Mira el informe de la FSM (Vivado: *Report FSM*; Quartus: *State Machine Viewer*): la herramienta dibuja los estados y transiciones que **ella** ha entendido. Si no coincide con tu dibujo, uno de los dos está mal.
4. Si el estado puede corromperse (radiación, metaestabilidad de una entrada mal sincronizada), *one-hot* con `when others => estado_sig <= REPOSO` (y un atributo `fsm_safe_state`) hace que recupere en vez de colgarse. En FPGA de uso general es prudencia; en aviónica o espacio, obligatorio.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de hardware digital. Explicas con precisión, das el código mínimo correcto y dices cómo comprobarlo."},
            {"role": "user", "content": "Necesito pasar un bus de 32 bits de un dominio de reloj a 100 MHz a otro a 75 MHz dentro de la FPGA. ¿Cómo lo hago bien?"},
            {
                "role": "assistant",
                "content": """Un bus de 32 bits **nunca** se cruza bit a bit con sincronizadores: cada bit se resolvería en un ciclo distinto y el receptor vería valores mezclados. Las dos soluciones correctas, según el caudal que necesites:

**A. FIFO asíncrona (dual-clock).** Si los datos son un flujo (cada palabra importa, llegan seguidas): es lo que hay que usar. En Xilinx, `xpm_fifo_async` (XPM, sin IP Catalog) o el *FIFO Generator* con «Independent Clocks»; en Intel, `dcfifo`. Lo que hace por dentro: una memoria de doble puerto, un puntero de escritura en el dominio A y uno de lectura en el dominio B, y los punteros cruzan al otro lado en **código Gray** (solo cambia un bit por incremento, así que un sincronizador de dos etapas nunca captura un valor «imposible», solo uno viejo), con lo que las banderas `full`/`empty` son seguras por construcción. Tú escribes:

```verilog
xpm_fifo_async #(
    .FIFO_WRITE_DEPTH(64), .WRITE_DATA_WIDTH(32), .READ_DATA_WIDTH(32),
    .READ_MODE("fwft"),            // first-word-fall-through: dout válido cuando !empty, sin ciclo de latencia de lectura
    .FIFO_READ_LATENCY(0), .CDC_SYNC_STAGES(2), .RELATED_CLOCKS(0)
) fifo (
    .wr_clk(clk_100), .wr_en(valid_100 & ~full), .din(dato_100), .full(full),
    .rd_clk(clk_75),  .rd_en(ready_75 & ~empty), .dout(dato_75),  .empty(empty),
    .rst(rst_100), .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
);
```

Con 100 MHz entrando y 75 saliendo, si el productor escribe cada ciclo el FIFO **se llenará** (100 > 75): necesitas contrapresión (el productor respeta `full`) o un productor que no genere más del 75 % de los ciclos. Dimensiona la profundidad para absorber las ráfagas del productor: profundidad ≥ ráfaga máxima × (1 − 75/100) con margen.

**B. Handshake con registro (*toggle/pulse* + `req/ack`).** Si los datos son esporádicos (un valor de configuración, un resultado cada muchos ciclos) y no quieres una FIFO:

1. El emisor escribe el dato en un registro **que no cambia** mientras no se confirme, y conmuta una señal `req` (un *toggle*, no un pulso).
2. `req` cruza al dominio receptor por un sincronizador de dos etapas; el receptor detecta el cambio (`req_s[1] ^ req_s[2]`), **entonces** lee el dato (que lleva estable al menos dos ciclos del receptor, así que no hay metaestabilidad en el bus porque nadie lo muestrea mientras cambia) y conmuta `ack`.
3. `ack` vuelve por otro sincronizador; cuando el emisor lo ve, puede escribir el siguiente dato.

```verilog
// Emisor (clk_a)
reg req_a; reg [31:0] dato_a;
reg [1:0] ack_sync_a;
always @(posedge clk_a) ack_sync_a <= {ack_sync_a[0], ack_b};
wire libre = (req_a == ack_sync_a[1]);
always @(posedge clk_a) if (enviar && libre) begin dato_a <= dato_nuevo; req_a <= ~req_a; end

// Receptor (clk_b)
reg [2:0] req_sync_b; reg ack_b;
always @(posedge clk_b) req_sync_b <= {req_sync_b[1:0], req_a};
wire llega = req_sync_b[2] ^ req_sync_b[1];
always @(posedge clk_b) if (llega) begin dato_b <= dato_a; ack_b <= ~ack_b; end   // dato_a es estable aquí: lectura segura
```

Caudal: una palabra cada ~4-6 ciclos del reloj más lento. Para más, FIFO.

**Lo que no hagas**: un sincronizador por bit; un solo *flip-flop* en el cruce; usar `dato_a` en el receptor sin el `req` que garantiza estabilidad; cruzar un pulso de un ciclo del reloj rápido al lento (se pierde si el lento no lo muestrea: por eso *toggle*, no pulso).

**Restricciones**, imprescindibles para que la herramienta no intente cumplir *timing* entre los dos relojes (imposible y además oculta los caminos reales):

```tcl
# XDC
set_clock_groups -asynchronous -group [get_clocks clk_100] -group [get_clocks clk_75]
# y, para el handshake, acota el retardo del bus de datos a un ciclo del receptor (sin esto, el bus podría tardar más que el req y llegar tarde):
set_max_delay -datapath_only -from [get_cells dato_a_reg*] -to [get_cells dato_b_reg*] 13.3
```

Para los sincronizadores, `ASYNC_REG = TRUE` en los registros (`(* ASYNC_REG = "TRUE" *) reg [1:0] req_sync_b;`) para que la herramienta los coloque juntos y no los optimice. Las XPM ya lo llevan.

**Comprobar que está bien**: `report_cdc` en Vivado (o *Timing Analyzer → CDC* en Quartus) lista todos los cruces de dominio y los clasifica: deben salir como «safely synchronized» o «multi-bit with handshake» y **ninguno** como «unknown» o «critical». Un cruce sin sincronizar aparece ahí aunque el *timing* diga que todo cumple. En simulación, haz que los dos relojes no tengan relación de fase fija (periodos de 10 y 13,33 ns ya lo consiguen) y comprueba que cada palabra enviada llega una vez, en orden; con un *scoreboard* en el *testbench* que compare la secuencia de salida con la de entrada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo escribo un testbench decente en Verilog/SystemVerilog? Los míos son un montón de #10 y $display y nunca sé si he probado todo."},
            {
                "role": "assistant",
                "content": """Un *testbench* que valga tiene cuatro piezas: **generación de reloj y reset**, **estímulos con tareas** (no `#10` sueltos), un **modelo de referencia o comprobación automática** (el *testbench* decide si pasó, no tú leyendo `$display`), y **cobertura** de lo que has ejercitado. Esqueleto en SystemVerilog con un contador con carga como DUT, que puedes adaptar:

```systemverilog
`timescale 1ns/1ps
module tb_contador;
    // 1. Reloj y reset
    logic clk = 0, rst = 1;
    always #5 clk = ~clk;                      // 100 MHz

    logic        cargar, habilitar;
    logic [7:0]  valor, cuenta;
    contador dut (.clk, .rst, .cargar, .habilitar, .valor, .cuenta);

    // 2. Modelo de referencia: lo que DEBERÍA pasar, escrito de forma independiente
    logic [7:0] esperado;
    always_ff @(posedge clk)
        if (rst)            esperado <= 0;
        else if (cargar)    esperado <= valor;
        else if (habilitar) esperado <= esperado + 1;

    // 3. Comprobación automática en cada ciclo
    int errores = 0, ciclos = 0;
    always_ff @(posedge clk) if (!rst) begin
        ciclos++;
        if (cuenta !== esperado) begin
            errores++;
            $error("ciclo %0d: cuenta=%0d esperado=%0d (cargar=%b hab=%b valor=%0d)", ciclos, cuenta, esperado, cargar, habilitar, valor);
        end
    end

    // Aserciones de propiedades que no dependen del modelo
    property sin_x; @(posedge clk) disable iff (rst) !$isunknown(cuenta); endproperty
    assert property (sin_x) else $error("cuenta tiene X/Z");
    property carga_inmediata; @(posedge clk) disable iff (rst) cargar |=> (cuenta == $past(valor)); endproperty
    assert property (carga_inmediata);

    // 4. Estímulos como tareas: legibles y reutilizables
    task automatic reiniciar();
        rst = 1; cargar = 0; habilitar = 0; valor = 0;
        repeat (3) @(posedge clk);
        rst = 0;
        @(posedge clk);
    endtask

    task automatic cargar_valor(input logic [7:0] v);
        @(negedge clk) begin cargar = 1; valor = v; end       // cambiar en negedge evita carreras con el DUT
        @(negedge clk) cargar = 0;
    endtask

    task automatic contar(input int n);
        @(negedge clk) habilitar = 1;
        repeat (n) @(posedge clk);
        @(negedge clk) habilitar = 0;
    endtask

    // Cobertura funcional: ¿he probado lo que importa?
    covergroup cg @(posedge clk);
        coverpoint cuenta { bins cero = {0}; bins max = {255}; bins resto = default; }
        coverpoint cargar;
        cruce: cross cargar, habilitar;                         // cargar y habilitar a la vez: ¿quién gana?
    endgroup
    cg cob = new();

    // 5. Secuencia de pruebas: dirigidas + aleatorias
    initial begin
        reiniciar();
        // Dirigidas: los casos límite que sabes que importan
        cargar_valor(8'd250); contar(10);                       // desbordamiento 255 → 0
        cargar_valor(8'd0);   contar(3);
        @(negedge clk) begin cargar = 1; habilitar = 1; valor = 8'd42; end   // prioridad cargar vs habilitar
        @(negedge clk) begin cargar = 0; habilitar = 0; end
        // Aleatorias con restricciones: cubren lo que no se te ocurrió
        repeat (2000) begin
            @(negedge clk);
            cargar    = ($urandom_range(0, 9) == 0);            // 10 % de cargas
            habilitar = ($urandom_range(0, 3) != 0);            // 75 % habilitado
            valor     = $urandom;
        end
        @(negedge clk) begin cargar = 0; habilitar = 0; end
        repeat (5) @(posedge clk);

        // 6. Veredicto
        $display("cobertura: %.1f%%", cob.get_coverage());
        if (errores == 0) $display("PASS: %0d ciclos sin errores", ciclos);
        else              $display("FAIL: %0d errores en %0d ciclos", errores, ciclos);
        $finish;
    end

    // Cortafuegos: ningún test cuelga para siempre
    initial begin #1ms; $error("timeout"); $finish; end
endmodule
```

**Las decisiones que marcan la diferencia:**

- **Comprobación automática**, siempre. Un `$display` que tú lees funciona la primera vez y nunca más: a la décima modificación nadie mira la salida. `$error` + contador + `PASS/FAIL` final hacen que el test sea ejecutable en un script y en CI (`iverilog`/`verilator`/`xsim` con código de salida).
- **Modelo de referencia independiente**: escrito de otra forma que el DUT (aquí es trivial; para un filtro, un modelo en coma flotante o en Python vía archivo; para un procesador, un ISS). Si copias la lógica del DUT, pruebas que es igual a sí mismo.
- **Estímulos en `negedge`** (o con `#1` tras el `posedge`) para no competir con el DUT en el mismo flanco; es la carrera clásica de los *testbenches* con `#10`.
- **Aleatorio restringido** después de los casos dirigidos: 2000 ciclos aleatorios encuentran la combinación de `cargar` y `habilitar` en el ciclo del desbordamiento que no se te habría ocurrido. Fija la semilla (`+ntb_random_seed=N` o `$urandom(semilla)`) para poder reproducir el fallo.
- **Aserciones SVA** para propiedades («nunca X», «tras cargar, el valor aparece al ciclo siguiente»): se leen como la especificación y fallan en el ciclo exacto.
- **Cobertura**: `covergroup` para lo funcional («¿he visto 255 → 0?», «¿cargar y habilitar juntos?») y cobertura de código del simulador (líneas, ramas, FSM, *toggle*) para saber qué no se ha ejecutado nunca. Un 100 % de cobertura no demuestra corrección, pero un 60 % demuestra que el 40 % no está probado.

**Herramientas libres que soportan todo esto**: **Verilator** (desde la versión 5, con `--timing` y `--assert`, soporta `always`/tareas con retardos, SVA básicas y `covergroup` parcial, y es rapidísimo), **Icarus** (Verilog-2005 y parte de SV, sin *covergroups*), **cocotb** si prefieres escribir el *testbench* en Python con el DUT en Verilog/VHDL (el modelo de referencia en NumPy es cómodo). Para VHDL, **GHDL** con **VUnit** u **OSVVM** dan la misma estructura (comprobadores, aleatorio, cobertura).

Flujo que funciona: un `Makefile` con `make test` que compila, ejecuta todos los *testbenches* con semilla aleatoria y falla si alguno dice FAIL; corre en cada *commit*. El día que un cambio rompa el desbordamiento del contador, lo sabrás en un minuto en lugar de en la placa.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre una FPGA, un ASIC, un microcontrolador y una CPLD? ¿Cuándo elijo cada uno?"},
            {
                "role": "assistant",
                "content": """Cuatro formas de ejecutar lógica, que se diferencian en **quién decide la estructura del hardware y cuándo**:

| | Microcontrolador | CPLD | FPGA | ASIC |
|---|---|---|---|---|
| Qué es | una CPU fija ejecutando instrucciones en secuencia | lógica programable pequeña: macroceldas con términos producto, configuración en flash | matriz grande de LUT, *flip-flops*, BRAM, DSP, interconexión programable | silicio diseñado a medida para tu función |
| Cómo «programas» | software (C, Rust, MicroPython) | HDL (Verilog/VHDL), ecuaciones | HDL, HLS, bloques IP | HDL → síntesis → *place & route* → fabricación |
| Paralelismo | ninguno real (una instrucción a la vez, salvo periféricos) | total, pero diminuto (decenas a cientos de macroceldas) | total: miles de operaciones por ciclo | total, y a la frecuencia y densidad que el proceso permita |
| Latencia de reacción | microsegundos (interrupción + código) | nanosegundos, determinista | nanosegundos, determinista | nanosegundos |
| Arranque | inmediato | inmediato (flash interna) | milisegundos (carga el *bitstream* desde flash externa), salvo las con flash interna | inmediato |
| Consumo típico | µW a cientos de mW | mW | cientos de mW a decenas de W | el menor posible para la función |
| Coste unitario | 0,3-10 € | 1-10 € | 5-10 000 € | céntimos a decenas de euros... después de pagar 0,5-50 M€ de NRE |
| Cambiar la función después | gratis, por software | reprogramar | reprogramar (incluso en campo) | imposible: nuevo chip |
| Herramientas | gratis y abundantes | gratis | gratis con límites (Vivado, Quartus) o abiertas (Yosys/nextpnr para Lattice/Gowin) | licencias de cientos de miles de euros y un equipo |

**Microcontrolador** cuando la tarea es **secuencial** y la velocidad de un bucle de software basta: leer sensores, protocolos a kb/s o Mb/s con periféricos de hardware (UART, SPI, I²C, CAN, USB), control PID a kHz, interfaz de usuario, conectividad. Es el 95 % de la electrónica embebida. Si un STM32 o un ESP32 puede hacerlo, es la opción más barata, más rápida de desarrollar y más fácil de mantener.

**CPLD** cuando necesitas **un poco de lógica glue** que no puede esperar al software: decodificar direcciones, adaptar niveles o temporizaciones entre dos chips, un contador o un *watchdog* en hardware, multiplexar señales, convertir un protocolo trivial. Arranca al instante y su configuración no vuela al quitar la alimentación. Hoy los sustituyen a menudo FPGA pequeñas con flash integrada (Lattice MachXO, Microchip IGLOO) que valen lo mismo y tienen más recursos.

**FPGA** cuando hay **muchas operaciones por segundo con latencia determinista**: procesado de señal a MHz o GHz de muestras (radar, SDR, ultrasonidos), vídeo en tiempo real (píxeles a 150+ MHz con filtros por píxel), interfaces de alta velocidad a medida (decenas de canales de ADC/DAC, protocolos propietarios, Ethernet a 10-100 Gb/s con procesado en línea), control de motores o convertidores de potencia con bucles a cientos de kHz, aceleradores de cálculo, y **prototipado de un ASIC** antes de fabricarlo. También cuando el volumen es bajo (decenas a miles de unidades) y la función es demasiado rápida para un microcontrolador: un ASIC no se amortiza y la FPGA es la única opción. Su coste es el desarrollo: un diseño FPGA tarda 3-10× lo que el mismo algoritmo en software.

**ASIC** cuando el **volumen** (cientos de miles a millones de unidades) o la **exigencia** (consumo mínimo, frecuencia máxima, tamaño, coste unitario de céntimos) hacen que la inversión de desarrollo y fabricación (NRE) compense. Un ASIC consume 10-50× menos que la misma función en FPGA y cuesta 10-100× menos por unidad... una vez pagados los millones iniciales y asumido que un error en el silicio es un *respin* de meses. Los chips de los teléfonos, los controladores de SSD, los mineros de criptomonedas y los chips de IA son ASIC; los equipos de telecomunicaciones de bajo volumen y los instrumentos de medida son FPGA.

**Los híbridos**, que son lo que más se vende hoy: **SoC FPGA** (Xilinx Zynq, Intel Agilex SoC, Microchip PolarFire SoC) con núcleos ARM o RISC-V al lado de la lógica programable: el software hace lo secuencial y la lógica lo paralelo, hablando por buses AXI. Y los **microcontroladores con lógica programable pequeña** (Cypress PSoC, los PIO del RP2040) para protocolos a medida sin FPGA.

**Regla de decisión en tres preguntas**: ¿Puede un microcontrolador cumplir la latencia y el caudal con margen? → microcontrolador. ¿No puede y el volumen es de miles o menos (o la función cambiará)? → FPGA (o SoC FPGA si hay también mucho software). ¿No puede, el volumen es de cientos de miles y la función es estable? → ASIC, con prototipo en FPGA antes. La CPLD aparece solo para pegamento entre chips que debe funcionar desde el primer nanosegundo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo implemento un divisor de frecuencia o un reloj más lento en una FPGA? ¿Puedo usar la salida de un contador como reloj?"},
            {"role": "assistant", "content": """**No uses la salida de un contador como reloj.** Funciona en simulación y a veces en la placa, y es la fuente de una familia entera de problemas: la señal sale de la lógica general, no de la red de reloj, llega a cada *flip-flop* con un *skew* distinto y grande, tiene *glitches* si hay lógica combinacional en medio, y el analizador de *timing* no puede analizar bien los caminos entre el dominio original y el «derivado». Hay dos formas correctas según lo que quieras:

**A. Lo normal: un solo reloj y una señal de *enable*.** Si quieres que algo ocurra «cada N ciclos» (un contador que avanza a 1 kHz, una UART a 115200 baudios, un LED que parpadea), no necesitas otro reloj: todo sigue a la frecuencia del sistema y un pulso de habilitación marca cuándo actuar.

```verilog
// Tick de 1 kHz desde 50 MHz: un pulso de un ciclo cada 50_000 ciclos
localparam DIVISOR = 50_000;
reg [15:0] cuenta = 0;
reg tick = 0;
always @(posedge clk) begin
    if (cuenta == DIVISOR - 1) begin cuenta <= 0; tick <= 1; end
    else begin cuenta <= cuenta + 1; tick <= 0; end
end

// Todo lo "lento" usa el mismo clk y mira tick:
always @(posedge clk) if (tick) segundos_ms <= segundos_ms + 1;
```

Ventajas: un solo dominio de reloj (sin cruces, sin sincronizadores), análisis de *timing* completo y exacto, los registros van al *clock enable* nativo de la FPGA (gratis, no cuesta lógica), y puedes tener tantos *ticks* como quieras. Es la forma correcta en el 95 % de los casos. Para un ciclo de trabajo del 50 % (un pin de salida que debe ser una onda cuadrada), conmuta un registro con el *tick* y sácalo por el pin: ese pin es una **señal**, no un reloj interno.

**B. Un reloj distinto de verdad: PLL / MMCM.** Si necesitas una frecuencia que no es divisor entero del sistema (por ejemplo, 148,5 MHz para HDMI desde 100 MHz, o 12 MHz para USB desde 50), o varios relojes con relación de fase controlada, o un reloj con *jitter* bajo para una interfaz externa: usa el bloque de reloj dedicado de la FPGA. En Xilinx 7-series/UltraScale es el **MMCM/PLL** (*Clocking Wizard* o la primitiva `MMCME2_BASE`); en Intel, el IP **PLL/IOPLL**; en Lattice, `EHXPLLL`/`PLL`. Multiplica y divide por fracciones, da hasta 6-7 salidas, y sus salidas van por **BUFG** a la red de reloj global con *skew* mínimo. El analizador de *timing* conoce la relación entre los relojes y analiza los cruces como corresponde.

```verilog
// Xilinx 7-series: 100 MHz → 25 MHz y 125 MHz, con MMCME2_BASE (o usa el Clocking Wizard, que genera esto)
MMCME2_BASE #(
    .CLKIN1_PERIOD(10.0),          // 100 MHz
    .CLKFBOUT_MULT_F(10.0),        // VCO = 100 × 10 = 1000 MHz
    .CLKOUT0_DIVIDE_F(40.0),       // 1000 / 40 = 25 MHz
    .CLKOUT1_DIVIDE(8)             // 1000 / 8 = 125 MHz
) mmcm (
    .CLKIN1(clk_100), .CLKFBIN(clkfb), .CLKFBOUT(clkfb),
    .CLKOUT0(clk_25_sin_buf), .CLKOUT1(clk_125_sin_buf),
    .LOCKED(locked), .RST(1'b0), .PWRDWN(1'b0)
);
BUFG b0 (.I(clk_25_sin_buf),  .O(clk_25));
BUFG b1 (.I(clk_125_sin_buf), .O(clk_125));
// Usa `locked` como parte del reset: la lógica de esos dominios espera a que el PLL se estabilice
```

Entre dominios producidos por el mismo PLL con relación entera (25 y 125 aquí), la herramienta analiza los caminos directos como relacionados; es **aun así** buena práctica cruzar con FIFO o *handshake* y restringir con `set_clock_groups -asynchronous` salvo que de verdad necesites el cruce directo y hayas verificado la fase.

**C. Si de todos modos necesitas un reloj dividido por lógica** (FPGA sin PLL libre, o relación que el PLL no da, como /3 con 50 % de ciclo), hazlo con **un solo *flip-flop* conmutando** (sin lógica combinacional después, para que no haya *glitches*), **llévalo a la red de reloj con un BUFG** (`BUFG` en Xilinx, `GLOBAL` en Intel; la herramienta a veces lo hace sola si detecta que la señal se usa como reloj), **decláralo como reloj generado** para que el analizador lo entienda:

```tcl
create_generated_clock -name clk_div4 -source [get_pins contador_reg[1]/C] -divide_by 4 [get_pins contador_reg[1]/Q]
```

y trata el cruce con el reloj original como cruce de dominios (síncrono pero con *skew*: la herramienta lo analiza si está declarado). Esta opción es legítima, pero solo cuando A y B no sirven.

**Comprobación**: en el informe de relojes (*Report Clocks* / *Report Clock Networks* en Vivado), cada reloj de tu diseño debe aparecer con su periodo y venir de un pin de entrada o de un MMCM/PLL. Un reloj que sale de un *flip-flop* sin `create_generated_clock` aparece como «unconstrained» y la herramienta no analiza nada de lo que cuelga de él, que es precisamente el fallo oculto que estás evitando. Si aparece el aviso «clock on a non-clock-capable pin» o «local clock» (Xilinx *DRC* `TIMING-14`, `PDRC-153`), es la señal de que hay un reloj saliendo de lógica sin BUFG."""},
            {"role": "user", "content": "Vale, entonces para una UART a 115200 desde 50 MHz uso un tick. Pero 50e6/115200 = 434.03, no es entero. ¿Cómo lo hago preciso?"},
            {
                "role": "assistant",
                "content": """Con un **acumulador de fase** en vez de un contador a divisor fijo: suma una constante cada ciclo y usa el desbordamiento (o el bit alto) como *tick*. Produce **en promedio** la frecuencia exacta, con un *jitter* de un ciclo del reloj del sistema (20 ns), que a 115200 baudios (8,68 µs por bit) es despreciable: un 0,23 % del tiempo de bit.

Primero cuánto error te daría el divisor entero, para saber si hace falta: con 434 ciclos el baudio real es 50e6/434 = 115 207 (error +0,006 %); con 435, 114 943 (−0,22 %). La UART tolera típicamente ±2-3 % acumulado sobre los 10 bits de un carácter, así que **434 ya es suficientemente preciso** para una UART de 8N1. El acumulador de fase importa cuando el cociente queda lejos de un entero (por ejemplo 50e6/921600 = 54,25 → el error del entero sería 0,46 %, ya cerca del límite si el otro extremo también tiene error) o cuando necesitas una frecuencia de audio o de muestreo exacta.

El acumulador, parametrizable:

```verilog
// tick a F_TICK Hz desde F_CLK Hz con error medio cero
module generador_tick #(
    parameter integer F_CLK  = 50_000_000,
    parameter integer F_TICK = 115_200,
    parameter integer BITS   = 32
) (
    input  wire clk,
    output reg  tick
);
    // incremento = F_TICK / F_CLK * 2^BITS, redondeado; con 32 bits el error es < 1e-9 relativo
    localparam [BITS:0] INCREMENTO = ((1 << BITS) * 1.0 * F_TICK / F_CLK) + 0.5;  // constante calculada en elaboración
    reg [BITS-1:0] acumulador = 0;
    always @(posedge clk) begin
        {tick, acumulador} <= acumulador + INCREMENTO[BITS-1:0];   // tick = acarreo: un pulso cada 2^BITS/INCREMENTO ciclos en promedio
    end
endmodule
```

Con `F_TICK = 115200` y `BITS = 32`, `INCREMENTO = 9 895 604`, y el acarreo se produce cada 434,03 ciclos de media: unas veces a los 434, otras a los 435, con el patrón exacto que hace que la frecuencia media sea 115 200,000 Hz. Es la misma técnica de los sintetizadores digitales directos (DDS) y de los generadores de baudios de muchos microcontroladores («fractional baud rate»).

**Para la UART concretamente**, el patrón habitual es generar el *tick* a **16× el baudio** (1 843 200 Hz; incremento para 16× = 158 329 663 con 32 bits... pero el cociente 50e6/1843200 = 27,13, y el *jitter* de un ciclo ya es un 3,7 % del tiempo de *tick*, lo cual está bien porque solo se usa para **muestrear**): el receptor cuenta 16 *ticks* por bit y muestrea en el *tick* 8 (centro del bit), lo que lo hace tolerante a la fase del bit de inicio; el transmisor cuenta 16 *ticks* por bit y cambia la salida en el 0. Así un solo generador sirve para los dos y el receptor alinea su fase al flanco de inicio sin un PLL.

**Comprobación en simulación**: cuenta los *ticks* en un segundo simulado (50 000 000 ciclos; con Verilator son unos segundos de pared) y comprueba que son exactamente 115 200 ± 1. Y mide el **jitter**: la distancia entre *ticks* consecutivos solo puede ser 434 o 435 ciclos; cualquier otro valor es un bug del acumulador (anchura mal dimensionada, acarreo mal extraído).

**Comprobación en hardware**: con el pin TX enviando `0x55` continuamente (un patrón 0101... que da la frecuencia de bit pura) y un osciloscopio o analizador lógico, el tiempo de bit debe ser 8,68 µs ± 0,02. O más barato: un adaptador USB-UART del PC recibiendo 100 000 caracteres sin un solo error de trama (`stty -F /dev/ttyUSB0 115200 raw` y `cmp` del archivo recibido) a 115200, y luego a una velocidad donde el divisor entero daría > 2 % de error, que es donde se ve que el acumulador hace su trabajo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué recursos tiene una FPGA por dentro (LUT, FF, BRAM, DSP) y cómo sé si mi diseño cabrá antes de comprar la placa?"},
            {
                "role": "assistant",
                "content": """Una FPGA es una matriz de bloques repetidos conectados por una red de interconexión programable. Los recursos que cuentan en la hoja de datos y lo que cada uno significa para tu diseño:

**LUT (*look-up table*)**: la unidad de lógica combinacional. Una LUT de 6 entradas (Xilinx 7-series/UltraScale, Intel ALM equivalente) implementa **cualquier** función booleana de 6 entradas: es una memoria de 64 bits con 6 bits de dirección. Las funciones con más entradas se encadenan (y cada nivel añade retardo). Cuenta aproximada: cada bit de un sumador, 1 LUT; un comparador de 32 bits, ~11 LUT; un mux 4:1 de 1 bit, 1 LUT; un mux 32:1 de 8 bits, ~80 LUT; una FSM de 20 estados, 30-60 LUT. También pueden actuar como **memoria distribuida** (64 bits por LUT) o como registro de desplazamiento (SRL).

**FF (*flip-flops*)**: los registros. Hay 1-2 por LUT en la matriz; raramente se agotan antes que las LUT, salvo en diseños muy segmentados (*pipelines* profundos) o con muchos sincronizadores. La relación FF/LUT de tu diseño dice cómo está construido: 0,5 es lógica pesada, 1,5 es *pipeline* denso.

**BRAM**: memorias dedicadas de 18 o 36 kb (Xilinx) / 20 kb M20K (Intel), con dos puertos independientes, configurables en anchura (1 a 72 bits) y profundidad. Para buffers, FIFO, tablas de consulta grandes, memoria de un procesador blando. Si necesitas 100 kB de buffer, son ~23 BRAM de 36 kb. Cuidado: una memoria de 1 kb de 1 bit de ancho ocupa una BRAM entera igual que una de 36 kb; empaquetar mal multiplica el consumo. Las FPGA grandes añaden **UltraRAM** (288 kb) o **eSRAM**.

**DSP**: multiplicadores-acumuladores dedicados (DSP48E1: 25×18 bits con pre-sumador y acumulador de 48 bits; DSP48E2: 27×18; Intel: 18×19 o 27×27 con modo flotante). Un filtro FIR de 64 coeficientes a una muestra por ciclo son 64 DSP (o 64/N si multiplexas en el tiempo a N× la frecuencia de muestreo). Los multiplicadores en LUT son posibles pero caros (un 18×18 son ~350 LUT) y lentos.

**Otros, que a veces son el límite real**: **pines de E/S** (y cuántos en cada banco con la tensión que necesitas: LVDS, 1,8 V para DDR...), **transceptores serie** (GTP/GTX/GTH para PCIe, 10GbE, SATA: 4-8 Gb/s, 12,5 Gb/s, 16 Gb/s), **PLL/MMCM** (uno por región de reloj), **controladores de DDR por hardware** (solo en algunas familias; en otras el controlador se construye con lógica y consume miles de LUT), y en SoC, los **núcleos ARM** y sus periféricos.

**Cómo saber si cabe antes de comprar**: con las herramientas, que son gratis para las familias pequeñas y medianas.

1. Escribe el diseño (o su parte dura) y **sintetízalo** apuntando a la FPGA candidata: Vivado (gratis para Artix-7, Spartan-7, Zynq-7000 pequeñas, Kintex-7 hasta 325T con WebPACK), Quartus Lite (Cyclone IV/V/10 LP, MAX 10), Lattice Radiant/Diamond (iCE40, ECP5, CertusPro), Gowin EDA, o **Yosys** (abierto; da estimaciones de LUT/FF/BRAM/DSP para iCE40, ECP5, Gowin y, con `synth_xilinx`/`synth_intel`, cifras aproximadas para esas). La síntesis tarda minutos y el informe de utilización es la respuesta. No necesitas la placa.
2. Mira **utilización tras implementación** (*place & route*), no solo síntesis: la implementación puede añadir un 10-20 % y, si estás por encima del **70-80 % de LUT**, la herramienta empezará a tener problemas de *timing* y de enrutado aunque «quepa». Diseña para quedarte por debajo del 70 %; el 80-85 % es el límite práctico.
3. Si aún no tienes el diseño, **estima por componentes** con las cifras de arriba y los informes de los bloques IP que vayas a usar (cada IP documenta su utilización por configuración: un MicroBlaze son 1,5-3 k LUT; un controlador Ethernet 1G, 2-4 k; un controlador DDR3 por lógica, 5-10 k; un núcleo RISC-V como VexRiscv o PicoRV32, 1-4 k). Suma, multiplica por 1,5 de margen.
4. Los **pines**: cuéntalos con las tensiones por banco; es lo que más veces obliga a subir de modelo, no la lógica.

**Tamaños orientativos** para calibrar:

| FPGA | LUT | BRAM | DSP | Para qué da |
|---|---|---|---|---|
| iCE40UP5K | 5,3 k | 120 kb + 1 Mb SPRAM | 8 | pegamento, sensores, un RISC-V pequeño sin SO |
| Artix-7 35T / ECP5-25 | 20-25 k | 1,8 Mb / 1 Mb | 90 / 28 | vídeo 720p, DSP de audio, RISC-V con periféricos |
| Artix-7 100T / Cyclone V 5CEBA4 | 63 k / 50 k | 4,9 Mb / 3 Mb | 240 / 66 | vídeo 1080p con procesado, SDR, Linux en RISC-V/NIOS |
| Artix-7 200T / Kintex-7 160T | 134 k / 101 k | 13 / 11,7 Mb | 740 / 600 | varios canales de ADC a cientos de MSPS, aceleración |
| Zynq-7020 | 53 k + 2×A9 | 4,9 Mb | 220 | SoC: Linux en ARM + lógica a medida |

Y la regla que ahorra el segundo pedido: **compra una talla más de la que el informe dice que necesitas** si el proyecto va a crecer (siempre crece), y comprueba que la placa expone los pines que vas a usar en los bancos y conectores adecuados (los *dev kits* conectan muchos pines a periféricos fijos y dejan pocos libres en los conectores PMOD/FMC; mira el esquema, no la foto).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué son los glitches en lógica combinacional y por qué me dicen que nunca use una salida combinacional como reloj o como reset?"},
            {
                "role": "assistant",
                "content": """Un *glitch* es un pulso **breve y espurio** en la salida de un circuito combinacional mientras sus entradas cambian: durante unos cientos de picosegundos a algunos nanosegundos, la salida toma un valor que no corresponde ni al estado de antes ni al de después. Ocurre porque las distintas entradas llegan por caminos con retardos distintos, y en el intervalo entre que llega la primera y la última, la función se evalúa con una mezcla de valores viejos y nuevos.

Ejemplo clásico: `y = a & ~a` lógicamente es siempre 0. Físicamente, cuando `a` pasa de 0 a 1, la señal `~a` tarda un inversor más en cambiar; durante ese retardo, `a = 1` y `~a = 1`, y `y = 1` durante medio nanosegundo. Lo mismo pasa, con menos obviedad, en un decodificador de estado: `estado == 3` (`011` → `100` en binario) pasa por `111` o `000` un instante según qué bit cambie primero, y una salida `estado == 7` da un pulso falso. En una FPGA la lógica se implementa en LUT y la salida de **una** LUT es *glitch-free* si solo cambia una entrada; con varias entradas cambiando a la vez o con varias LUT en cascada, los *glitches* son la norma.

**Por qué en lógica sincrónica normal no importan**: los *flip-flops* solo miran su entrada en el flanco de reloj. Si el *glitch* ocurre en mitad del ciclo y la señal está estable antes del *setup*, el registro no lo ve. El análisis de *timing* garantiza exactamente eso: la salida combinacional está estable en el flanco. Todo el diseño sincrónico se apoya en que a los registros **no les importa** lo que pasa entre flancos.

**Por qué sí importan en un reloj**: un *flip-flop* reacciona a **cada flanco** de su entrada de reloj, en cualquier momento. Un *glitch* de 500 ps en una señal de reloj es un ciclo de reloj extra: el registro captura un valor a mitad de ciclo, el contador avanza dos veces, la FSM salta. Y además:

- La red de reloj dedicada (BUFG, árbol de reloj) está diseñada para *skew* bajo; una señal combinacional enrutada por la lógica general llega a cada registro en un instante distinto, y dos registros del «mismo dominio» pueden ver flancos separados por nanosegundos: uno captura el valor nuevo de una señal y el otro el viejo.
- El analizador de *timing* no puede analizar bien un reloj que es una función de otras señales; o no lo analiza y no te avisa, o lo analiza mal.

De ahí la regla: **un reloj viene de un pin, de un PLL/MMCM, o como mucho de un único *flip-flop* sin lógica después, y siempre por un búfer de reloj**. Si necesitas «reloj cuando pase X», lo que necesitas es un *clock enable*: `always @(posedge clk) if (habilitar) ...`, donde `habilitar` puede ser todo lo combinacional que quieras, porque solo se muestrea en el flanco.

**Por qué importan en un reset asíncrono**: `always @(posedge clk or posedge rst)` responde a `rst` **de inmediato**, sin esperar al reloj. Un *glitch* en `rst` resetea el registro durante medio nanosegundo, y el resultado es un registro a cero sin que nadie lo pidiera. Peor: si el *glitch* termina justo en el flanco de reloj, el registro queda metaestable (*recovery/removal time* violado). Lo mismo para cualquier otra entrada asíncrona (*set*, *clear*, *enable* asíncrono de algunas primitivas).

Regla: el reset asíncrono viene de **un registro** (el último de un sincronizador de reset), nunca de lógica; y si la condición de reset es lógica (`rst_externo | error_interno`), haz que esa lógica alimente un *flip-flop* y usa su salida como reset. O, en FPGA, usa **reset sincrónico** (`if (rst)` dentro de `always @(posedge clk)`) y el problema desaparece: el reset se muestrea en el flanco como cualquier otra señal.

**Otros sitios donde los glitches muerden**:

- **Pines de salida que van a otro chip** con entradas asíncronas: una señal de *chip select*, un *strobe*, un *latch enable* de un ADC/DAC. Si la generas combinacionalmente, el otro chip ve el *glitch*. Siempre **registra las salidas** (un *flip-flop* en el IOB) antes de sacarlas.
- **Memorias con escritura asíncrona** o *latches*: un *glitch* en `we` escribe basura.
- **Lógica de cruce de dominios**: un *glitch* en la señal que cruza se propaga como un dato legítimo al otro lado si la pilla el flanco.
- **Osciladores en anillo o retardos por lógica** a propósito: ahí los *glitches* son el diseño, y hay que marcar la lógica con `KEEP`/`DONT_TOUCH` para que la herramienta no la optimice, pero eso es ya diseño analógico-digital, no RTL.

**Verlo**: en simulación RTL **no** se ven (los retardos son cero o uniformes); hacen falta simulación con retardos post-implementación (*post-route timing simulation*) o, mejor, un osciloscopio rápido en un pin con la señal sospechosa; con 1-2 GHz de ancho de banda, un *glitch* de 500 ps se ve como un pico pequeño. El síntoma típico en la placa es un contador que avanza «a veces» de dos en dos o una FSM que se resetea esporádicamente, sin relación con la temperatura o la tensión (que es como se distingue de un problema de *timing*, que sí depende de ellas).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo depuro un diseño que ya está en la FPGA sin osciloscopio de 16 canales? Vivado tiene algo que se llama ILA."},
            {
                "role": "assistant",
                "content": """El **ILA** (*Integrated Logic Analyzer*) es un analizador lógico que se instancia **dentro** de la FPGA: muestrea las señales internas que elijas en cada ciclo de un reloj, las guarda en BRAM, y cuando se cumple una condición de disparo te sube la captura al PC por el mismo cable JTAG de programación. Lo mismo existe en Intel como **SignalTap**, en Lattice como **Reveal**, y en herramientas abiertas hay equivalentes caseros. Es la herramienta de depuración principal en FPGA; el osciloscopio queda para lo que sale por los pines.

**Cómo usarlo en Vivado, la forma menos intrusiva** (marcar señales en el RTL y dejar que la herramienta inserte el núcleo):

1. En el código, marca las señales que quieres ver con el atributo `mark_debug`:

```verilog
(* mark_debug = "true" *) reg [3:0] estado;
(* mark_debug = "true" *) wire       valid, ready;
(* mark_debug = "true" *) reg [31:0] dato;
```

También puedes hacerlo sin tocar el código, en el XDC (`set_property MARK_DEBUG true [get_nets {estado[*] valid ready}]`) o desde la GUI tras la síntesis (*Open Synthesized Design → Set Up Debug*).

2. Sintetiza, abre el diseño sintetizado, **Tools → Set Up Debug**: te lista las redes marcadas, les asigna un reloj (el del dominio donde viven; señales de dominios distintos van a ILA distintos) y crea un núcleo `ILA` con la profundidad que pidas (1024-131072 muestras, cada una ocupa BRAM: 16 señales × 4096 muestras son 64 kb, 2 BRAM).

3. Implementa, genera el *bitstream*, programa. En **Hardware Manager** aparece el ILA: configura el **disparo** (*trigger*) con condiciones sobre las señales (`estado == 4'h3 && valid == 1`, con comparadores `==`, `!=`, `<`, `>` y combinaciones AND/OR; o una **secuencia** de hasta 16 estados si lo activaste), la posición del disparo en la ventana (para ver qué pasó **antes**: ponlo al 50-90 %), y **Run Trigger**. Cuando la condición ocurre, la forma de onda aparece como en un simulador, con el ciclo de disparo marcado.

**Lo que hace que una sesión de ILA sea útil en vez de una pérdida de tiempo**:

- **Elige el disparo pensando en el fallo**, no en «a ver qué pasa». Si la FSM se cuelga, dispara en el estado donde se queda (o en `estado == ILEGAL`); si pierdes paquetes, dispara en `valid && !ready` o en la bandera de error del receptor. La captura anterior al disparo (*pre-trigger*) te enseña la causa.
- **Captura con *capture control***: en vez de guardar todos los ciclos, guarda solo los que cumplen una condición (`valid == 1`, por ejemplo). Así 4096 muestras son 4096 transacciones, no 4096 ciclos de los que 3900 son espera.
- **Añade señales de ayuda** para depurar: contadores de eventos, una bandera `error_visto` que se queda a 1, el ciclo en que ocurrió. Tres `reg` extra valen más que diez señales de datos.
- **Un ILA por dominio de reloj**; nunca muestrees una señal de otro dominio (verás basura metaestable y pensarás que es un bug del diseño).
- **El ILA cambia el diseño**: añade lógica y rutas, puede cambiar el *timing* (un diseño al borde puede dejar de cumplir, o empezar a cumplir, y el fallo cambiar). Marca las señales tras asegurarte de que el *timing* sigue limpio con el ILA dentro; y recuerda quitarlo al terminar (`mark_debug` se puede dejar a `false` o quitar las propiedades del XDC).
- **Las señales optimizadas desaparecen**: si marcas una señal que la síntesis absorbe o renombra, no la encontrarás. `mark_debug` la preserva (equivale a `keep`), pero si marcas algo tras la síntesis, los nombres pueden haber cambiado (`estado_reg[2]`, `dato_reg_n_0`); búscalos por el nombre del registro.

**Lo que ILA no puede hacer**: ver señales fuera de la FPGA (ahí sí osciloscopio), capturar durante horas (la memoria es finita: para «un fallo cada hora», usa disparo + captura condicional, o un contador de eventos que leas por **VIO**), ni muestrear más rápido que el reloj del dominio (las señales combinacionales con *glitches* no se ven).

**VIO** (*Virtual Input/Output*) es su hermano: registros que lees y escribes desde el PC en tiempo real: para forzar un reset, cambiar un parámetro, o leer un contador de errores sin recompilar. Y para leer memoria o registros por un bus, el **JTAG-to-AXI Master** te deja hacer lecturas y escrituras AXI desde la consola Tcl de Vivado.

**Si usas herramientas abiertas** (Yosys/nextpnr en ECP5, iCE40, Gowin), no hay ILA de fábrica, pero hay dos caminos que funcionan: una **UART de depuración** con un buffer circular en BRAM que vuelcas al PC cuando ocurre el disparo (un módulo de 100 líneas que vale la pena tener en tu biblioteca), o proyectos como *litescope* (de LiteX) que implementan un analizador lógico embebido con interfaz por UART/Ethernet/PCIe y visor en el PC.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo implemento un filtro FIR en una FPGA y qué decisiones de aritmética de punto fijo tengo que tomar?"},
            {
                "role": "assistant",
                "content": """Un FIR es una suma de productos: `y[n] = Σ h[k]·x[n−k]` para k de 0 a N−1. En FPGA la implementación depende del cociente entre la **frecuencia de reloj** y la **frecuencia de muestreo**, y la aritmética la decide el **rango dinámico** que necesitas a la salida. Las decisiones en orden:

**1. Arquitectura según `f_clk / f_muestreo`:**

- **Totalmente paralela** (una muestra por ciclo): N multiplicadores, N−1 sumadores, N registros de retardo. Para `f_muestreo = f_clk` (por ejemplo, 100 MSPS a 100 MHz). Un FIR de 64 coeficientes son 64 DSP. Con **coeficientes simétricos** (los filtros lineales en fase lo son) puedes sumar `x[n−k] + x[n−N+1+k]` antes de multiplicar y usar N/2 DSP; el pre-sumador del DSP48 lo hace gratis.
- **Multiplexada en el tiempo** (*multi-cycle* / *folded*): un DSP hace M multiplicaciones por muestra. Para `f_clk / f_muestreo = M` (audio a 48 kHz con reloj de 100 MHz: M = 2083, así que **un solo DSP** basta para 2000 coeficientes). Coeficientes y muestras en BRAM, un acumulador, un contador de fase.
- **Sistólica** (*transposed form*): cada DSP48 multiplica y suma con la salida del anterior en cadena (`PCIN/PCOUT`), sin árbol de sumadores: corre a la frecuencia máxima del DSP (400-500 MHz en 7-series) con latencia N. Es lo que genera el **FIR Compiler** de Vivado y es la forma correcta de la paralela.

**2. Formato de las muestras de entrada**: lo fija el ADC o el formato previo: 12, 14, 16 bits en complemento a dos. Llámalo `Q1.(B−1)` (un bit de signo, el resto fracción, rango [−1, 1)).

**3. Coeficientes**: los diseñas en coma flotante (SciPy `firwin`/`remez`, MATLAB `fir1`) y los cuantificas a `C` bits. La cuantificación cambia la respuesta (sube el suelo de la banda atenuada): **C = 16-18 bits** es lo habitual y cabe en el puerto de 18 del DSP48; comprueba la respuesta cuantificada antes de seguir:

```python
import numpy as np
from scipy.signal import firwin, freqz
h = firwin(63, 0.2)                              # 63 coeficientes, corte a 0.2·fs/2
C = 18
escala = 2 ** (C - 1)
hq = np.round(h * escala).astype(np.int64)       # enteros en Q1.17
hq = np.clip(hq, -escala, escala - 1)            # el máximo es 1 - 2^-17, no 1
w, H  = freqz(h);  w, Hq = freqz(hq / escala)
print("atenuación mínima banda rechazada (dB): flotante", 20*np.log10(abs(H[w > 0.3*np.pi]).max()),
      "cuantificada", 20*np.log10(abs(Hq[w > 0.3*np.pi]).max()))
print("suma |h| =", np.abs(hq).sum() / escala)   # ganancia máxima posible: dice cuántos bits de crecimiento necesitas
```

Si la atenuación cuantificada no llega a lo que pides, sube C (o usa coeficientes sin signo escalados si todos son positivos; o diseña con un algoritmo que optimice en entero).

**4. Anchura del acumulador**: cada producto `B × C` bits ocupa `B + C` bits (sin pérdida). Sumar N de ellos crece hasta `log2(N)` bits más en el peor caso; pero el crecimiento **real** lo acota `Σ|h[k]|` (la ganancia máxima del filtro): con `Σ|h| ≤ 2^G`, el acumulador necesita `B + C + G` bits. Para un paso bajo típico `Σ|h| ≈ 1,2-1,5` → G = 1. El acumulador de 48 bits del DSP48 cubre `16 + 18 + 1 = 35` de sobra. Nunca satures ni truncues dentro de la cadena: hazlo una vez, a la salida.

**5. Salida**: tienes un acumulador de ~35 bits en formato `Q2.33` o similar y necesitas, digamos, 16 bits para el DAC o la siguiente etapa. Eso es **redondear** (no truncar: el truncamiento introduce un sesgo de −0,5 LSB de media que se acumula en etapas siguientes) y **saturar** (no dejar que desborde: el desbordamiento en complemento a dos convierte un pico positivo en un negativo enorme, y suena/se ve mucho peor que un recorte).

```verilog
// Acumulador de 35 bits (Q2.33) → salida de 16 bits (Q1.15): quitar 18 bits de fracción con redondeo y saturación
localparam DESPL = 18;
wire signed [34:0] acc;
wire signed [34:0] acc_redondeado = acc + (35'sd1 << (DESPL - 1));   // suma medio LSB de salida
wire signed [16:0] acc_recortado  = acc_redondeado >>> DESPL;        // 17 bits: 2 de entero (Q2) + 15 de fracción
wire signed [15:0] salida =
    (acc_recortado > 17'sd32767)  ? 16'sd32767 :
    (acc_recortado < -17'sd32768) ? -16'sd32768 :
    acc_recortado[15:0];
```

Si el filtro tiene ganancia < 1 y lo has comprobado (`Σ|h| < 1`), la saturación nunca actúa, pero déjala: cuesta una LUT por bit y evita el peor fallo posible. Y haz que el redondeo sea «al más cercano, empates al par» (*convergent rounding*; el DSP48E2 lo soporta en hardware) si vas a encadenar muchas etapas y te importa el sesgo residual.

**6. Verificación**: un modelo en Python **de la misma aritmética en entero** (no en flotante) es tu referencia: la salida del RTL debe coincidir **bit a bit** con ese modelo para cualquier entrada. Escribe el modelo con los mismos anchos, el mismo redondeo y la misma saturación, genera 10 000 muestras de ruido más un seno a plena escala (para disparar la saturación), pasa los dos y compara. Si difieren en 1 LSB en algunas muestras, es casi siempre el redondeo (`>>>` sin sumar medio LSB, o redondeo distinto en Python: `np.round` redondea empates al par, `int(x + 0.5)` no). La respuesta en frecuencia la verificas una vez con el modelo; la equivalencia bit a bit es lo que verificas en cada cambio.

**Decisiones que no debes tomar «por si acaso»**: usar coma flotante en la FPGA (los DSP de 7-series no la tienen; cada operación son decenas de DSP y LUT, y no la necesitas si dimensionas el punto fijo), sobredimensionar los coeficientes a 32 bits (dobla los DSP sin mejorar lo audible/visible), o truncar «porque es más simple» (el sesgo aparece en la siguiente etapa como un *offset* que nadie entiende).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un pull-up, cuándo lo necesito y qué valor pongo? Tengo un botón y un bus I2C en una placa con un microcontrolador."},
            {
                "role": "assistant",
                "content": """Un *pull-up* es una resistencia entre una señal y la alimentación que **define el nivel por defecto** cuando nadie está conduciendo la línea: sin él, una entrada «al aire» flota, capta ruido y puede leerse como 0 o 1 al azar (y consume más, porque la etapa de entrada CMOS oscila). Lo necesitas en dos situaciones distintas con criterios de valor distintos: el botón y el I²C son exactamente las dos.

**Botón (entrada que a veces está conectada a tierra y a veces a nada)**

El botón, pulsado, une el pin a GND; sin pulsar, deja el pin sin conexión. El *pull-up* tira del pin a VCC cuando está suelto: el pin lee 1 en reposo y 0 pulsado.

Valor: entre **4,7 kΩ y 100 kΩ**; 10 kΩ es el estándar. Los criterios:

- **Muy bajo** (< 1 kΩ): consume corriente en vano mientras está pulsado (VCC/R: 3,3 mA a 3,3 V con 1 kΩ), y en baterías importa.
- **Muy alto** (> 100 kΩ): la entrada queda sensible al ruido y a la corriente de fuga del pin (1 µA de fuga en 1 MΩ son 1 V de caída: puede no llegar a leerse como 1), y si hay un condensador de antirrebote, la constante RC crece y la respuesta se hace lenta.
- Con **antirrebote RC** (100 nF en paralelo con el botón, hacia GND): con 10 kΩ, τ = 1 ms; 5τ = 5 ms antes de leer el nivel estable, suficiente para la mayoría de botones. Un *Schmitt trigger* (o la histéresis que traen muchas entradas de microcontrolador) ayuda a que la transición lenta no produzca múltiples flancos.

Casi todos los microcontroladores tienen *pull-ups* **internos** (20-50 kΩ en AVR, 30-50 kΩ en STM32, 45 kΩ en ESP32). Para un botón sirven sin resistencia externa (`pinMode(pin, INPUT_PULLUP)`; `GPIO_PULLUP` en HAL), con dos salvedades: su valor es alto y poco preciso (menos inmunidad a ruido en cables largos), y se pierden si el pin se reconfigura o en algunos modos de bajo consumo. Para un botón en la propia placa, interno; para un botón a 50 cm de cable, externo de 4,7-10 kΩ.

**I²C (bus con drenador abierto)**

En I²C, nadie conduce la línea a 1: todos los dispositivos solo pueden **tirar a 0** (salida de drenador abierto); el *pull-up* es lo que lleva la línea a 1 cuando todos la sueltan. Sin resistencias, el bus no funciona en absoluto (SDA y SCL se quedan a 0 o indefinidas). Y aquí el valor es un **compromiso real** entre velocidad y corriente:

- **Límite inferior** (la resistencia no puede ser tan baja que el dispositivo no pueda tirar a 0): el estándar exige que un dispositivo baje la línea a ≤ 0,4 V con 3 mA. `R_min = (VCC − 0,4) / 3 mA` → a 3,3 V, **≈ 970 Ω**; a 5 V, ≈ 1,5 kΩ.
- **Límite superior** (la subida de 0 a 1 la hace la resistencia cargando la capacidad del bus, y el tiempo de subida está acotado por la especificación: 1000 ns en modo estándar 100 kHz, 300 ns en *fast mode* 400 kHz, 120 ns en 1 MHz): `t_subida ≈ 0,85 · R · C_bus` (del 30 % al 70 %). Con C_bus la suma de los pines y la pista: típicamente 50-150 pF en una placa con 3-4 dispositivos; 400 pF es el máximo de la especificación. Para 400 kHz con 100 pF: `R_max = 300 ns / (0,85 · 100 pF) ≈ 3,5 kΩ`. Para 100 kHz con 100 pF, hasta ≈ 12 kΩ.

Valores prácticos: **4,7 kΩ** para 100 kHz con pocos dispositivos y pistas cortas; **2,2 kΩ** para 400 kHz o buses con varios dispositivos; **1-1,5 kΩ** para 1 MHz o buses con capacidad alta (cables). Y **cuenta las que ya hay**: muchos módulos (sensores de Adafruit, Sparkfun, pantallas OLED) llevan sus propias de 4,7 o 10 kΩ; cuatro módulos con 4,7 kΩ en paralelo son 1,2 kΩ en total, y si el microcontrolador tiene además el *pull-up* interno activado, puedes acabar por debajo del límite inferior. Suma las paralelas y, si hace falta, quita las de los módulos.

**Cómo comprobar el bus con el osciloscopio** (una vez, al diseñar): mira SCL y SDA. Los flancos de bajada son rápidos y verticales (los conducen los transistores); los de **subida** son exponenciales y su velocidad es tu RC. Si la señal parece un diente de sierra que no llega a VCC antes del siguiente flanco de bajada, la resistencia es demasiado alta para esa velocidad (o la capacidad del bus es alta): baja R o baja la frecuencia. Si el nivel bajo no llega a < 0,4 V, R es demasiado baja (o algún dispositivo es débil). Sin osciloscopio, el síntoma de *pull-ups* mal dimensionados es un bus que funciona a 100 kHz y da NACK o datos corruptos a 400, o que funciona con un dispositivo y falla al añadir el tercero.

**Otros casos donde hace falta un *pull-up* (o *pull-down*)** y es fácil olvidarlo: líneas de **reset** (`nRST`) y *chip select* (`nCS`) de los periféricos, para que estén en el nivel inactivo durante el arranque, antes de que el microcontrolador configure sus pines (los pines arrancan como entradas flotantes: sin *pull-up*, el periférico puede recibir un *chip select* fantasma); **pines de modo de arranque** (`BOOT0` en STM32, `GPIO0` en ESP32); **salidas de drenador abierto** de sensores (interrupciones, alertas); y los **pines no usados** de un microcontrolador, que es mejor configurar como salida o entrada con *pull* interno que dejar flotando.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es una BRAM de doble puerto y qué pasa si leo y escribo la misma dirección en el mismo ciclo? Mi FIFO devuelve datos viejos a veces."},
            {
                "role": "assistant",
                "content": """Una BRAM de **doble puerto** (*true dual-port*) tiene dos puertos independientes, A y B, cada uno con su dirección, sus datos, su habilitación de escritura y su reloj; ambos pueden leer o escribir en el mismo ciclo. La *simple dual-port* es el caso particular con un puerto solo de escritura y otro solo de lectura, que es exactamente lo que necesita una FIFO. La pregunta de qué pasa cuando los dos puertos tocan la misma dirección a la vez tiene una respuesta precisa, y «datos viejos a veces» suena a que te está afectando.

**Mismo puerto, lectura y escritura a la misma dirección en el mismo ciclo**: lo decide el **modo de escritura** del puerto, que configuras al instanciar (Xilinx `WRITE_MODE`; Intel «read-during-write»):

- `WRITE_FIRST` (o *new data*): la lectura devuelve el dato **nuevo** que se está escribiendo.
- `READ_FIRST` (o *old data*): la lectura devuelve el dato **viejo** que había antes de escribir.
- `NO_CHANGE`: la salida de lectura **no cambia** durante una escritura (mantiene el valor anterior de la salida).

Los tres son válidos y deterministas; `READ_FIRST` suele ser el más rápido en Xilinx. Pero tu RTL **debe pedir el mismo comportamiento** que la primitiva: si escribes un `always` que lee «el viejo» y la BRAM se configura en `WRITE_FIRST`, la simulación RTL y el hardware difieren.

**Puertos distintos, misma dirección en el mismo ciclo** (una colisión): aquí la hoja de datos dice **«indeterminado»** para la lectura en el puerto que lee mientras el otro escribe (Xilinx UG473: «the read data is invalid» si los relojes son distintos o si no se respeta el *setup* de colisión; con el **mismo reloj** y `WRITE_FIRST` en el puerto escritor, la lectura por el otro puerto devuelve el dato **viejo**; con `READ_FIRST`, también viejo; y con relojes distintos, no hay garantía). Dos escrituras simultáneas a la misma dirección por ambos puertos dejan la celda **corrupta** (el contenido no es ninguno de los dos valores de forma garantizada). El analizador de *timing* no comprueba esto; la simulación con el modelo de la primitiva (`UNISIM`) sí avisa con «Memory Collision Error» si lo activas (`SIM_COLLISION_CHECK`).

**Por qué una FIFO bien diseñada no tiene este problema** y la tuya puede tenerlo: en una FIFO, el puerto de escritura escribe en `wr_ptr` y el de lectura lee en `rd_ptr`. Son la misma dirección **solo** cuando la FIFO está **vacía** (escribo en la posición que el lector querría leer) o **llena** (lector y escritor en la misma posición con el escritor una vuelta por delante). Pero en esos casos el protocolo **impide la operación conflictiva**: cuando está vacía, `empty = 1` y el lector **no debe leer**; cuando está llena, `full = 1` y el escritor no debe escribir. Si tu FIFO devuelve datos viejos, una de estas cosas pasa:

1. **El lector lee con `empty = 1`** (o el ciclo justo en que `empty` baja), es decir, lee la posición que se está escribiendo en ese mismo ciclo: por el otro puerto, obtiene el dato viejo. Comprueba que `rd_en` está siempre en AND con `~empty`, y que `empty` se calcula de forma que **el dato escrito está en la BRAM antes** de que `empty` baje: en una FIFO sincrónica, `empty` debe bajar **un ciclo después** de la escritura si la BRAM tiene un ciclo de latencia de lectura (o debes registrar el dato de salida y usar *first-word-fall-through*).
2. **La latencia de lectura de la BRAM no está contada**: la BRAM entrega el dato un ciclo después de la dirección (dos si activas el registro de salida). Si tu lógica toma `dout` en el mismo ciclo que `rd_en`, está leyendo la posición **anterior**. Síntoma exacto: «el dato llega una posición retrasado» que se percibe como «viejo».
3. **FIFO asíncrona con punteros mal sincronizados**: si los relojes son distintos y los punteros cruzan sin Gray o sin sincronizador, `empty` puede bajar antes de que el dato esté escrito (lectura de dato viejo) o `full` subir tarde (sobrescritura). Usa la FIFO de la biblioteca (`xpm_fifo_async`, `dcfifo`) salvo que tengas una razón fuerte para escribir la tuya.
4. **Escrituras y lecturas en el mismo ciclo con la FIFO con un solo elemento**: el caso límite donde `wr_ptr == rd_ptr + 1`; si `empty` se calcula combinacionalmente desde los punteros y la lectura es *fall-through*, hay que verificar el ciclo exacto. Simula explícitamente: escribir uno, leer en el mismo ciclo que se escribe el segundo, y así.

**Cómo encontrarlo**: en el *testbench*, un *scoreboard* que compare cada dato leído con el que se escribió en esa posición (una cola en el *testbench* que empuja en cada `wr_en & ~full` y saca en cada `rd_en & ~empty`), con escrituras y lecturas aleatorias e independientes, incluyendo el patrón «escribe y lee en el mismo ciclo con la FIFO casi vacía». Con 100 000 operaciones aleatorias, un error de un ciclo en `empty` aparece en segundos. En hardware, un ILA disparando en `rd_en && empty` (que nunca debería ocurrir) o en `dout != esperado` si puedes generar el esperado (un contador como dato de prueba hace que el «esperado» sea el dato anterior + 1).

**Regla para escribir memorias en RTL que la síntesis reconozca como BRAM con el modo que quieres**:

```verilog
// Simple dual-port, lectura registrada (1 ciclo), el modo de colisión del mismo puerto no aplica porque cada puerto hace una sola cosa
reg [31:0] mem [0:1023];
always @(posedge clk) if (we) mem[wr_addr] <= din;         // puerto A: solo escribe
always @(posedge clk) dout <= mem[rd_addr];                 // puerto B: solo lee, con 1 ciclo de latencia
// Colisión wr_addr == rd_addr en el mismo ciclo: dout es el dato VIEJO (Xilinx, mismo reloj). Tu lógica debe asumirlo o evitarlo.
```

Si la herramienta no lo mapea a BRAM (lo verás en el informe de utilización como miles de LUT/FF en vez de una BRAM), suele ser por un reset sobre `dout` o la memoria, o por una lectura asíncrona (`assign dout = mem[rd_addr]` sin registro): las BRAM no tienen reset del contenido ni lectura asíncrona.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "How do I bring up a brand-new FPGA board for the first time? I have the board, Vivado installed, and no idea where to start."},
            {
                "role": "assistant",
                "content": """Bring-up is a sequence of small, independently verifiable steps where each one proves one thing: the tools see the board, the clock runs, you control a pin, you read a pin, and only then real logic. Skipping to the real design and debugging everything at once is how a first week gets lost.

**0. Read two documents before touching anything.** The board's **reference manual / user guide** (which FPGA part exactly, which pin the clock comes in on and at what frequency, which pins are LEDs, buttons, switches, and the I/O voltage of each bank) and its **master XDC/constraints file** (the vendor publishes one listing every pin; copy from it, never type pin names by hand). Note the JTAG interface: on-board USB-JTAG (FTDI or Digilent) or an external programmer header.

**1. Tools see the board.** Plug in USB, power on. In Vivado: *Open Hardware Manager → Open target → Auto Connect*. The device must appear (e.g. `xc7a35t_0`). If it does not: on Linux, install the cable drivers (`<Vivado>/data/xicom/cable_drivers/lin64/install_script/install_drivers/install_drivers`, which adds udev rules) and re-plug; check `lsusb` shows the FTDI/Digilent device; make sure you are in the right group or the rules give access. On Windows, the drivers install with Vivado. If the board uses an FTDI chip with a Digilent license (Arty, Basys, Nexys), Vivado recognizes it directly; generic FTDI boards need `openFPGALoader` or the vendor's utility instead.

**2. Blink an LED from the clock.** The smallest design that proves clock, constraints and programming all at once:

```verilog
module top (input wire clk, output wire [3:0] led);
    reg [26:0] cnt = 0;
    always @(posedge clk) cnt <= cnt + 1;
    assign led = cnt[26:23];        // at 100 MHz, bit 26 toggles at ~0.75 Hz
endmodule
```

Constraints (copy pin names and I/O standards from the master XDC; this shape is for an Artix-7 board with a 100 MHz oscillator):

```tcl
set_property -dict {PACKAGE_PIN E3  IOSTANDARD LVCMOS33} [get_ports clk]
create_clock -period 10.000 -name sys_clk [get_ports clk]
set_property -dict {PACKAGE_PIN H5  IOSTANDARD LVCMOS33} [get_ports {led[0]}]
set_property -dict {PACKAGE_PIN J5  IOSTANDARD LVCMOS33} [get_ports {led[1]}]
set_property -dict {PACKAGE_PIN T9  IOSTANDARD LVCMOS33} [get_ports {led[2]}]
set_property -dict {PACKAGE_PIN T10 IOSTANDARD LVCMOS33} [get_ports {led[3]}]
```

Create the project for the **exact part and package** on the chip (speed grade included), add both files, *Generate Bitstream*, then *Program Device*. LEDs counting in binary = the oscillator runs at the expected frequency (time one blink with a phone: bit 26 at 100 MHz is 1.34 s per period; if it is twice as slow, the clock is 50 MHz and the manual was for another revision), the pins are right, and the flow works end to end. Keep this project; you will come back to it every time something is unclear.

**3. Read an input.** Add a button or switch to the design and have it do something visible (`assign led[0] = btn;`). This proves input constraints and pin direction, and is where you add your first **synchronizer** if the input feeds any logic.

**4. Check the timing report even for the blinker.** *Open Implemented Design → Report Timing Summary*: WNS and WHS positive, and **no unconstrained paths you did not expect**. Learn to read it now, when there is one clock and one path, not later with twenty.

**5. Program the flash so the board boots on its own.** The bitstream from JTAG is lost at power-off. Generate a `.bin`/`.mcs` (`write_cfgmem -format mcs -interface spix4 -size 16 -loadbit "up 0x0 top.bit" top.mcs`, with the interface and size from the board manual), *Add Configuration Memory Device* in Hardware Manager (the exact flash part is in the manual), program it, set the board's mode jumper to QSPI, power-cycle. LEDs blink without the PC: done.

**6. Now the first real peripheral, one at a time.** In the usual order of difficulty: UART (TX first: send `0x55` in a loop, watch it in a terminal at the right baud; then RX echo), then SPI/I²C to an on-board sensor, then the on-board DDR via the vendor's **MIG** IP (use their example design for the board first, unchanged, and confirm its self-test passes before touching anything), then Ethernet or video. Each step: a tiny design that does only that, with an ILA on the key signals.

**7. Set up a reproducible flow before the project grows.** A Tcl script that recreates the project from sources (`write_project_tcl`, or a hand-written `build.tcl` with `read_verilog`, `read_xdc`, `synth_design`, `opt_design`, `place_design`, `route_design`, `write_bitstream`), sources in git, generated files ignored. And a `tb/` with a simulation for every module before it goes on the board; **xsim** ships with Vivado, Verilator or Icarus work too.

**Things that bite on day one:**

- **Wrong part or speed grade** in the project: the bitstream programs but behaves oddly or Vivado refuses to program. Read the marking on the chip.
- **I/O voltage mismatch**: a bank powered at 1.8 V with `LVCMOS33` constraints gives a DRC error at best, a damaged bank at worst. The manual lists bank voltages; some boards have jumpers to change them.
- **Unused pins**: by default they are pulled down; some boards need `set_property BITSTREAM.CONFIG.UNUSEDPIN Pullup [current_design]` or specific values for the flash or the FTDI to stay happy. The master XDC says.
- **Configuration voltage**: `set_property CFGBVS VCCO [current_design]` and `CONFIG_VOLTAGE 3.3` warnings need to match the board, or the bitstream generation fails or the flash programming does.
- **A design with no `create_clock`** passes implementation with nothing checked; add it in step 2 and never remove it.

By the end of step 5 you have a board that boots your logic, a known-good constraints file, a known-good flow, and a reference point for every "is it the board or is it me?" question afterwards. Everything else is RTL.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia práctica hay entre Verilog, SystemVerilog y VHDL? Tengo que elegir para un proyecto nuevo con dos personas más."},
            {
                "role": "assistant",
                "content": """Los tres sintetizan al mismo hardware y las herramientas los aceptan todos; la elección es de **productividad, verificación y equipo**, no de lo que puede hacer el chip. Para un proyecto nuevo con tres personas, la recomendación es **SystemVerilog para el diseño y el *testbench*** si el equipo viene de C/software o del mundo Xilinx/Intel, y **VHDL-2008** si el equipo ya lo conoce, trabaja en defensa/aeroespacial/ferrocarril o valora que el compilador le pare más errores. Lo que hay detrás:

**Verilog (2001/2005)**: sintaxis tipo C, conciso, laxo con los tipos (una conexión de 8 bits a un puerto de 16 compila con un aviso y se extiende con ceros; un `wire` que no has declarado se crea solo con 1 bit). Rápido de escribir, fácil de equivocarse en silencio. Hoy no tiene sentido empezar un proyecto en Verilog puro: todo lo que lo acepta, acepta SystemVerilog.

**SystemVerilog (IEEE 1800)**: Verilog más tipos fuertes opcionales (`logic`, `enum`, `struct`, `typedef`, `interface`), bloques con intención explícita (`always_ff`, `always_comb`, `always_latch`: el compilador avisa si el contenido no corresponde), `unique`/`priority case`, y un lenguaje de **verificación** completo: clases, aleatorización con restricciones, aserciones temporales (SVA), *covergroups*, y la metodología UVM encima. Para el **RTL**, la parte útil es pequeña y la soportan todas las herramientas de síntesis (Vivado, Quartus, Yosys con `read_slang` o `-sv`, Synplify, Design Compiler). Para la **verificación**, el soporte completo (clases, UVM, restricciones) solo está en los simuladores comerciales (Questa, VCS, Xcelium) y en Verilator parcialmente; Icarus y xsim cubren lo básico.

**VHDL (93/2008/2019)**: sintaxis tipo Ada, verbosa, **fuertemente tipada**: no conectas un `unsigned(7 downto 0)` a un `std_logic_vector` sin conversión explícita, no sumas enteros y vectores sin decirlo, y un puerto de anchura distinta es un error, no un aviso. El 80 % de los errores que en Verilog aparecen en simulación (o en la placa), en VHDL aparecen al compilar. VHDL-2008 quitó la mayor parte de la verbosidad antigua (`process (all)`, operadores condicionales en expresiones, `std_logic_vector` con aritmética con `numeric_std_unsigned`, genéricos de tipo y paquetes genéricos) y las herramientas lo soportan bien hoy (Vivado desde 2019, Quartus Pro, GHDL totalmente). Para verificación, **OSVVM** y **UVVM** (bibliotecas abiertas) dan aleatorización, cobertura y *scoreboards* en VHDL puro, con menos potencia que UVM pero suficientes para la mayoría de proyectos FPGA; y **VUnit** da el marco de ejecución de tests y CI para ambos lenguajes.

**Lo que de verdad cambia según elijas**:

| Aspecto | SystemVerilog | VHDL-2008 |
|---|---|---|
| Líneas para el mismo módulo | 1× | 1,5-2× |
| Errores de anchura y tipo | avisos, fácil ignorarlos | errores de compilación |
| Interfaces de bus (AXI, etc.) | `interface` + `modport` lo hacen limpio | *records* (VHDL-2019 con modos por campo; en 2008, dos *records*, uno por dirección) |
| Parametrización compleja | `parameter type`, `generate`, `$clog2` | genéricos de tipo, `generate`, funciones en elaboración: más potente para bibliotecas |
| *Testbench* sin herramientas comerciales | Verilator (rápido, SV parcial), cocotb en Python | GHDL + OSVVM/UVVM/VUnit (completo y libre) |
| Herramientas abiertas (Yosys, nextpnr) | bien (Yosys + slang) | bien (GHDL + ghdl-yosys-plugin) |
| Quién lo usa | Xilinx/Intel/ASIC en EE. UU. y Asia; industria de semiconductores | Europa, defensa, espacio, ferrocarril, mucha academia europea |
| Mezclar ambos | todas las herramientas lo permiten a nivel de módulo/entidad | |

**Mi recomendación concreta para tres personas en un proyecto nuevo**:

1. Si al menos dos conocen bien uno de los dos, **ese**. La curva de aprendizaje de un lenguaje de hardware es de meses hasta escribirlo bien; no vale la pena pagarla en un proyecto con plazo.
2. Si nadie tiene preferencia fuerte: **SystemVerilog para RTL** (`logic`, `always_ff/comb`, `enum` para FSM, `struct packed` para buses, `interface` para AXI), con un **lint** obligatorio desde el día uno (`verilator --lint-only -Wall` en CI) que recupera la mayor parte de la disciplina de tipos que VHDL da gratis. Y el *testbench* en **cocotb** (Python) o SystemVerilog con Verilator, según lo que el equipo escriba más cómodo.
3. Si el dominio exige evidencias de verificación (DO-254, EN 50128, ECSS): **VHDL-2008 con OSVVM o UVVM**, que es lo que los auditores y los proveedores de ese sector conocen, y los informes de cobertura salen directamente.

Lo que no debes hacer: mezclar los dos lenguajes en el **mismo nivel** de diseño por capricho (sí es razonable usar un IP en otro lenguaje), o elegir Verilog-2001 «porque es más simple»: lo que ahorras en teclas lo pagas en errores de anchura que no verás hasta la placa. Y sea cual sea: una guía de estilo de dos páginas acordada antes de escribir la primera línea (nombres, reset sincrónico, un reloj por módulo, cómo se escriben las FSM, convención de `valid/ready`) evita más discusiones que la elección del lenguaje.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo conecto una FPGA a un microcontrolador o a una CPU para intercambiar datos? Tengo un Zynq y también una placa Artix con un STM32 al lado."},
            {
                "role": "assistant",
                "content": """Son dos situaciones distintas: en el **Zynq** la CPU está dentro del mismo chip y hablan por buses internos; con el **Artix + STM32** son dos chips y necesitas una interfaz física. En ambos casos el patrón que funciona es el mismo: la lógica expone **registros mapeados en memoria** (y, si hay caudal, una **FIFO o DMA**) y el software los lee y escribe como direcciones.

**Zynq (o cualquier SoC FPGA: Intel SoC, PolarFire SoC)**

Los núcleos ARM (PS) y la lógica (PL) se conectan por **AXI**. Para empezar:

1. En el *block design* de Vivado, añade el **Zynq Processing System**, configúralo con el *preset* de tu placa (relojes, DDR, periféricos), y activa un puerto maestro **M_AXI_GP0** (el PS escribe/lee registros en el PL) y, si vas a mover datos grandes, un puerto esclavo **S_AXI_HP0** (el PL escribe/lee la DDR directamente, 64 bits, cientos de MB/s).
2. Añade tu lógica como un **IP con interfaz AXI4-Lite** para registros: *Tools → Create and Package New IP → AXI4 peripheral* genera un esqueleto con N registros de 32 bits; sustituyes la lógica interna por la tuya y dejas la máquina de estados AXI tal cual. El **AXI Interconnect** / **SmartConnect** se añade solo con *Run Connection Automation*, y el *Address Editor* te da la dirección base (por ejemplo `0x43C0_0000`).
3. Para caudal (muestras de un ADC, vídeo, resultados en bloque): **AXI DMA** (modo simple o *scatter-gather*) entre tu lógica con **AXI4-Stream** (`tdata/tvalid/tready/tlast`) y la DDR por el puerto HP. El software programa el DMA con una dirección y una longitud y recibe una interrupción al terminar.

Software, de más simple a más completo:

- **Bare metal** (Vitis, *standalone*): `Xil_Out32(0x43C00000 + 4*reg, valor)` y `Xil_In32(...)`. Diez minutos para ver tu primer registro.
- **Linux (PetaLinux o una distribución como Ubuntu para Zynq)**: `devmem 0x43C00000 32 0x1234` desde la línea de comandos para probar; en un programa, `mmap` de `/dev/mem` (rápido pero sin protección) o, bien hecho, el controlador **UIO** (`uio_pdrv_genirq` en el *device tree* con `compatible = "generic-uio"`): te da `/dev/uio0` que mapeas con `mmap` y un `read()` que bloquea hasta la interrupción. Para DMA en Linux, el controlador `xilinx_dma` con `dmaengine`, o la biblioteca **u-dma-buf** para reservar memoria contigua que tu lógica escribe y el usuario lee.

El flujo de datos y de control queda así: el software escribe la configuración en los registros AXI-Lite → arranca la lógica → la lógica produce un *stream* → el DMA lo deja en DDR → interrupción → el software procesa el buffer. Latencias: un acceso a registro desde Linux por UIO, ~100-200 ns; el DMA mueve a 600-1200 MB/s por puerto HP.

**Artix + STM32 (dos chips)**

La interfaz la elige el **caudal** y los **pines** disponibles:

| Interfaz | Caudal práctico | Pines | Cuándo |
|---|---|---|---|
| **SPI** (FPGA esclavo) | 10-50 Mb/s (el STM32 llega a 50 MHz de SCK en algunas series) | 4 | configuración y lectura de estado; muestras a pocos kSPS |
| **UART** | 1-10 Mb/s | 2 | depuración, comandos de texto |
| **Bus paralelo con FSMC/FMC** del STM32 (memoria externa) | 50-200 MB/s | 16-40 | el STM32 ve la FPGA como una SRAM: `*(volatile uint32_t*)(0x60000000 + reg) = x`. La forma más cómoda si tienes pines |
| **QSPI/OSPI** del STM32 en modo memoria mapeada | 50-100 MB/s | 6-10 | igual que FMC con menos pines, solo lectura mapeada fácil |
| **SDIO** o **USB HS** con la FPGA emulando | complejo | | rara vez vale la pena |
| **Ethernet** con PHY en cada lado | 100 Mb/s - 1 Gb/s | muchos + PHY | si están lejos o ya hay red |

Para la mayoría de proyectos: **SPI para control** (registros de 8/16/32 bits: el primer byte es dirección+bit de lectura/escritura, los siguientes el dato; en la FPGA, un módulo esclavo SPI de 60 líneas con un sincronizador en SCK, MOSI y CS, decodificando en el dominio del reloj de la FPGA, nunca usando SCK como reloj interno) y, si hay caudal de datos, **el bus FMC** del STM32 (`FMC_NE1` como *chip select*, `NOE`/`NWE`, 16 bits de datos, 8-16 de dirección) con una FIFO en la FPGA que el STM32 lee a ráfagas con DMA. El STM32 configura los *timings* del FMC (`AddressSetupTime`, `DataSetupTime`) para que la FPGA, a 100 MHz, pueda registrar la dirección y responder; con 3-4 ciclos del AHB de margen va cómodo.

En cualquiera de las dos: **sincroniza** todas las señales que entran en la FPGA desde el STM32 (están en otro dominio), **registra** todo lo que sale, y define un **mapa de registros escrito** (dirección, nombre, bits, lectura/escritura, valor tras reset) que compartan el RTL (como `localparam`), el software (como `#define` o `struct`) y la documentación; generarlos los tres desde un único archivo YAML/JSON con un script de 50 líneas evita la clase de bug más tonta del proyecto (el software escribe en el registro 5 lo que el RTL espera en el 6).

**Primera prueba** en ambos casos, antes de nada: un registro de **identificación** de solo lectura con un valor fijo (`32'hCAFE_0001`) y un registro de **scratch** de lectura/escritura. Lee el primero (prueba el camino de lectura y el mapa de direcciones), escribe un patrón en el segundo y léelo (prueba la escritura), escribe `0x55555555` y `0xAAAAAAAA` (prueba cada bit del bus de datos). Hasta que esos tres pasen, no toques la lógica real. Después, un contador libre en la FPGA que el software lea dos veces separadas por 1 ms: te dice la frecuencia real del reloj de la FPGA y que las lecturas son coherentes (sin bits que cambian a mitad de lectura: si los ves, falta registrar el valor antes de ponerlo en el bus).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es la síntesis de alto nivel (HLS) y merece la pena frente a escribir RTL? Tengo un algoritmo en C++ que quiero acelerar."},
            {
                "role": "assistant",
                "content": """HLS (*high-level synthesis*: Vitis HLS, Intel HLS Compiler, Catapult, Bambu) toma una función en C/C++ y genera RTL sintetizable: cada bucle se convierte en una máquina de estados o en un *pipeline*, cada array en memoria (BRAM o registros), cada operación aritmética en una unidad de hardware, y la herramienta planifica en qué ciclo ocurre cada cosa. Con **directivas** (`#pragma HLS pipeline`, `unroll`, `array_partition`, `interface`) le dices cómo repartir paralelismo y memoria. Funciona bien, pero no es «compilar C a hardware» sin pensar en el hardware.

**Cuándo HLS merece la pena**:

- **Algoritmos de flujo de datos** con estructura regular: filtros, FFT, transformaciones de imagen, codificación/descodificación, álgebra lineal, redes neuronales, procesado de paquetes. Es donde el *pipelining* automático y el desenrollado de bucles brillan, y donde escribir el RTL a mano son semanas de *pipelines* y FIFO que HLS genera en horas.
- **Exploración de arquitecturas**: cambiar el paralelismo (procesar 4 o 16 píxeles por ciclo), el tamaño de las memorias locales o el *trade-off* latencia/recursos es cambiar una directiva y volver a sintetizar, no reescribir módulos.
- **Equipos con más gente de software que de hardware**, y algoritmos que ya existen en C++ y cambian a menudo.
- El modelo en C **es** el *testbench*: simulas en C (segundos), y la **co-simulación** C/RTL verifica que el RTL generado hace exactamente lo mismo, sin escribir un *testbench* en HDL.

**Cuándo RTL sigue siendo la respuesta**:

- **Interfaces con temporización exacta a nivel de ciclo**: protocolos externos (DDR, Ethernet MAC, SPI/I²C a medida, LVDS, controladores de ADC), lógica de control fina, cualquier cosa donde «qué pasa en el ciclo 3» es parte de la especificación. HLS puede hacerlo con `ap_ctrl_none` y código muy forzado, pero acabas escribiendo RTL en C++ sin las ventajas de ninguno de los dos.
- **Máxima frecuencia y mínimos recursos**: un diseñador experimentado saca 20-40 % menos recursos y más MHz que HLS en el mismo algoritmo, porque conoce las primitivas (DSP48 con sus pre-sumadores, SRL, BRAM en modos concretos). Si el presupuesto de área o el reloj están al límite, RTL.
- Cuando el **algoritmo tal como está escrito** no se puede paralelizar: punteros, recursión, asignación dinámica, estructuras de datos enlazadas, bucles con límites dependientes de datos. HLS no lo acepta o genera algo lento; hay que **reescribir** el algoritmo con arrays de tamaño fijo, bucles acotados y acceso a memoria regular. Esa reescritura es el trabajo real, y a veces es más de la mitad.

**Lo que no te dicen al empezar con HLS**:

1. **El C++ que sintetiza bien no es tu C++**: sin `malloc`, sin recursión, sin punteros a punteros, sin `std::vector`; tipos de anchura arbitraria (`ap_int<13>`, `ap_fixed<16,4>`) en vez de `float`/`double` si quieres recursos razonables (la coma flotante sintetiza, pero cada operación son decenas de DSP y varios ciclos de latencia); funciones con interfaz explícita (`#pragma HLS interface axis port=in`).
2. **La calidad depende de las directivas**, y elegirlas exige entender el hardware que generan: `pipeline II=1` en un bucle con una dependencia de datos entre iteraciones (un acumulador) no se consigue sin reestructurar (varios acumuladores parciales); `array_partition` convierte una BRAM en registros y puede disparar la utilización.
3. **Los informes son tu herramienta de diseño**: el *schedule viewer* y el informe de latencia/II por bucle te dicen dónde la herramienta no pudo paralelizar y por qué (dependencia de memoria, puerto de BRAM ocupado, cadena de operaciones demasiado larga). Iterar sobre eso es el ciclo de trabajo.
4. **La integración es RTL**: lo que sale es un IP con interfaces AXI/AXI-Stream que conectas en un *block design* a DMA, memoria y procesador. Alguien del equipo tiene que saber hacer eso y leer el informe de *timing* del sistema completo.

**Camino que recomiendo para tu algoritmo en C++**:

1. Perfílalo y aísla la **función caliente** (el *kernel*). Si es el 90 % del tiempo y es un bucle regular sobre arrays, es candidato. Si es el 30 % o depende de estructuras enlazadas, la aceleración no compensa el trabajo.
2. Reescribe el kernel en **C++ sintetizable** con un *testbench* en C que compare con la versión original sobre datos reales. Solo esto ya mejora la versión de CPU a menudo (acceso a memoria regular).
3. Vitis HLS con la plataforma de tu FPGA: `csim` (funciona), `csynth` (informe: latencia, II, recursos), itera con directivas hasta que el II y los recursos sean los que necesitas, `cosim` (el RTL coincide), exporta el IP.
4. Mide en la placa con datos reales, contando el **transporte**: muchas aceleraciones espectaculares del kernel desaparecen porque mover los datos por DMA a la FPGA y traerlos de vuelta cuesta más que calcularlo en la CPU. Regla: la aceleración compensa si el cálculo por byte movido es alto (filtros grandes, muchas iteraciones por dato) y no si es bajo (una suma por elemento).

Si tras el paso 1 la función caliente resulta ser un bucle de 20 líneas, considera también escribirlo en RTL directamente: para un kernel pequeño y regular, el RTL es una tarde y HLS no te ahorra mucho. HLS gana cuando el kernel son 500-5000 líneas de procesado con muchos bucles anidados; ahí el RTL a mano son meses.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Explícame el funcionamiento interno de una LUT y de un flip-flop D a nivel de transistores/puertas. Quiero entender qué estoy configurando de verdad cuando programo una FPGA."},
            {
                "role": "assistant",
                "content": """Cuando programas una FPGA, lo que haces es cargar millones de bits en **celdas SRAM de configuración**. Cada bit controla un interruptor o define una entrada de una tabla. Las dos piezas básicas que esos bits configuran:

**LUT: una memoria pequeña usada como función lógica**

Una LUT de K entradas es una **SRAM de 2^K bits** con un **multiplexor 2^K:1** cuyas líneas de selección son las K entradas de la función. Para K = 4: 16 bits de SRAM (escritos durante la configuración con la tabla de verdad de la función que quieres) y un mux de 16 a 1 que, según el valor de las 4 entradas, deja pasar el bit correspondiente a la salida.

```
entradas a,b,c,d ──► mux 16:1 ──► salida
                       ▲
     16 celdas SRAM ───┘   (una por combinación de a,b,c,d)
```

Si quieres `y = (a & b) | ~c`, el *bitstream* escribe en las 16 celdas el valor de esa expresión para cada combinación; después, el hardware no «calcula» nada: **lee**. Por eso cualquier función de K entradas cuesta lo mismo (una LUT) y por eso el retardo de una LUT es casi independiente de la función (es el retardo del mux, unos 100-300 ps en un proceso de 28 nm). El mux 16:1 se construye como un árbol de 4 niveles de muxes 2:1, y cada mux 2:1 son dos transistores de paso (o una puerta de transmisión CMOS) y un inversor de restauración cada pocos niveles. La celda SRAM de configuración son los 6 transistores clásicos (dos inversores cruzados + dos de acceso), sin actividad durante el funcionamiento: solo mantienen el bit.

Las LUT de 6 entradas de Xilinx (7-series, UltraScale) y las ALM de Intel son en realidad **dos LUT de 5 entradas** con un mux final controlado por la sexta entrada, y las dos salidas intermedias también están disponibles: por eso una LUT6 puede implementar una función de 6 entradas **o** dos funciones de 5 entradas que compartan entradas. Y la misma SRAM puede usarse como **memoria distribuida** (64 bits escribibles en funcionamiento, con lógica extra de escritura) o como **registro de desplazamiento** de 32 bits (SRL32): es la misma celda, con un camino de escritura añadido.

**Flip-flop D: dos *latches* en cascada**

El *flip-flop* captura la entrada D en el flanco de reloj y la mantiene hasta el siguiente. La implementación clásica (*master-slave*):

```
        ┌──────────┐      ┌──────────┐
  D ───►│ latch M  ├─────►│ latch S  ├───► Q
        │ (maestro)│      │ (esclavo)│
        └────▲─────┘      └────▲─────┘
           ~clk               clk
```

- Un **latch** es un elemento que **sigue** la entrada mientras su habilitación está activa y **retiene** el valor cuando se desactiva. Se construye con una puerta de transmisión (dos transistores) a la entrada y dos inversores en bucle que mantienen el valor (4 transistores), más otra puerta de transmisión que cierra el bucle solo cuando el latch retiene: unos 8 transistores.
- El **maestro** está habilitado con `clk = 0`: sigue a D. El **esclavo** está habilitado con `clk = 1`: sigue al maestro.
- En el **flanco de subida** del reloj: el maestro se cierra (congela lo último que vio de D) y el esclavo se abre (copia el valor del maestro a Q). Durante el resto del ciclo, aunque D cambie, el maestro ya no lo transmite, y en la bajada, el esclavo se cierra antes de que el maestro vuelva a abrirse.

De esta estructura salen directamente los tres parámetros de temporización que ves en los informes:

- **Setup**: D tiene que estar estable **antes** del flanco el tiempo que tarda en propagarse por la puerta de transmisión del maestro hasta el bucle de inversores (~50-100 ps). Si D cambia más tarde, el maestro congela un valor a medias.
- **Hold**: D debe seguir estable un poco **después** del flanco, el tiempo que tarda la puerta de transmisión del maestro en cerrarse de verdad (el reloj no es instantáneo). Normalmente pequeño o negativo.
- **Clock-to-Q**: desde el flanco hasta que Q refleja el valor: la apertura del esclavo y dos inversores (~100-200 ps).

Y la **metaestabilidad** es física aquí: si D cambia **justo** cuando el maestro se cierra, el bucle de inversores recibe un valor intermedio (ni 0 ni 1), y como dos inversores en bucle son un amplificador con realimentación positiva en un punto de equilibrio inestable, tardan un tiempo **exponencialmente distribuido** en caer a un lado u otro. El sincronizador de dos etapas funciona porque da al primer *flip-flop* un ciclo completo para resolverse antes de que el segundo lo mire; la probabilidad de que siga indeciso tras un ciclo es `e^(−t/τ)` con τ de decenas de picosegundos, de ahí los MTBF de siglos.

Los *flip-flops* de una FPGA tienen además: una entrada de **clock enable** (un mux 2:1 delante de D que elige entre D y Q: por eso `if (en)` en RTL es gratis), **set/reset** sincrónico o asíncrono (transistores adicionales que fuerzan el bucle), y un bit de configuración que fija el **valor inicial** al cargar el *bitstream* (por eso `reg x = 1'b1;` funciona en FPGA y no es necesario un reset para los valores iniciales, aunque sí para volver a ellos después).

**La tercera pieza que configuras: la interconexión.** Entre LUT y *flip-flops* hay una red de **segmentos de cable** de distintas longitudes (que saltan 1, 2, 6, 12 bloques), conectados por **matrices de conmutación**: cada cruce es una puerta de transmisión controlada por un bit SRAM, o un mux de varias entradas con sus bits de selección. La mayor parte de los bits del *bitstream* (60-80 %) y la mayor parte del retardo y del consumo de una FPGA están aquí, no en la lógica: cada salto por una matriz de conmutación son 100-300 ps y una capacidad que cargar. Por eso el *place & route* importa tanto y por eso dos LUT «vecinas» en el código pueden estar lejos en el chip si la herramienta no las ha colocado juntas.

Así que el *bitstream* es: tablas de verdad para cada LUT, bits de modo para cada *flip-flop* y cada bloque (BRAM, DSP, E/S), y el estado de millones de interruptores de la interconexión. Cuando la herramienta dice «utilización 40 % de LUT», está contando cuántas de esas pequeñas SRAM-con-mux tienen una función que no es «salida = 0».""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi diseño consume demasiada potencia en la FPGA y se calienta. ¿Qué consume en una FPGA y cómo lo reduzco?"},
            {
                "role": "assistant",
                "content": """El consumo de una FPGA tiene dos partes: **estática** (fugas de los transistores con el chip encendido y parado; depende del tamaño del chip, el proceso, la temperatura y la tensión, y no de tu diseño) y **dinámica** (cargar y descargar capacidades cada vez que una señal cambia). La dinámica es `P ≈ Σ C·V²·f·α`: capacidad de cada nodo, tensión al cuadrado, frecuencia del reloj y **actividad** α (fracción de ciclos en que la señal cambia). Tú controlas α, f, y cuántos nodos (C) tiene tu diseño; V y la estática, el fabricante.

**Primero, mide dónde se va**, no adivines: Vivado **Report Power** (o Intel *Power Analyzer*) después de la implementación. Con **actividad real** (un archivo SAIF o VCD de una simulación post-implementación con estímulos representativos; sin él, la herramienta supone un 12,5 % de actividad por defecto y se equivoca en un factor 2 fácilmente). El informe desglosa: estática, relojes, lógica, señales (interconexión), BRAM, DSP, E/S, transceptores, MMCM. Los culpables habituales:

- **Relojes**: la red de reloj conmuta cada ciclo (α = 2, el peor caso posible) y llega a todos los *flip-flops*. En un diseño con mucho registro suele ser el 20-40 % del dinámico.
- **Interconexión (signals)**: las rutas largas tienen mucha capacidad; un diseño «esparcido» consume más que uno compacto.
- **BRAM**: cada acceso cuesta; una BRAM habilitada cada ciclo sin necesidad consume igual que si se leyera.
- **E/S**: salidas que conducen señales de alta frecuencia a cargas externas (buses DDR, LVDS), y terminaciones DCI/paralelas que consumen continuamente.
- **Transceptores** (GTX, etc.): 100-200 mW cada uno activo, estén o no transmitiendo datos útiles.

**Reducciones por orden de efecto/esfuerzo**:

1. **Clock gating por región / clock enable masivo.** Los *flip-flops* con *clock enable* a 0 no cambian, pero el reloj les sigue llegando. En FPGA no se recomienda insertar lógica en el reloj, pero sí **apagar el reloj a bloques enteros** con los búferes de reloj con habilitación (`BUFGCE`, `BUFHCE` en Xilinx; `clkctrl` con `ena` en Intel): cuando un bloque (un acelerador, un canal) no trabaja, su reloj se detiene y su consumo dinámico cae a cero. Es la medida más efectiva en diseños con bloques que trabajan a ráfagas.

2. **Bajar la frecuencia donde no hace falta.** Si un bloque procesa una muestra cada 10 ciclos a 200 MHz, puede ir a 20 MHz. Dominios de reloj separados para la parte rápida (interfaz) y la lenta (control, procesado a baja tasa), con FIFO entre ellos. El consumo baja linealmente con f; y a frecuencia menor la herramienta puede usar menos *pipeline* (menos registros, menos reloj).

3. **Reducir actividad inútil**:
   - Deshabilita las BRAM (`ENA/ENB = 0`) cuando no se accede: una BRAM con `EN = 1` y dirección fija consume mucho menos que con una dirección que cambia, y nada con `EN = 0`.
   - No dejes que los datos basura se propaguen: un *pipeline* de procesado que sigue conmutando con datos no válidos consume como si trabajara; registra la entrada con `valid` como *enable* para que las etapas se queden quietas cuando no hay dato.
   - Contadores libres grandes que no se usan, patrones de prueba, LFSR de depuración: quítalos del *bitstream* de producción.
   - Codificación de estados y buses con menos conmutaciones (Gray en contadores que alimentan muchas cosas, *one-hot* para FSM pequeñas).
   - Reset sincrónico distribuido a miles de registros de datos que no lo necesitan: cada reset es una red enorme que consume y complica el *timing*; quítalo de los *pipelines* de datos.

4. **Compactar el diseño**: menos niveles de lógica y menos rutas largas. Menos *pipeline* del necesario, las optimizaciones de área (`-directive AreaOptimized_high` en síntesis), y colocación con restricciones de región (`Pblock`) para que un bloque no se esparza por el chip. El informe de potencia muestra el consumo por jerarquía: compara antes y después.

5. **E/S**: estándares de menor consumo (LVCMOS a 1,8 V en vez de 3,3 V donde el otro chip lo acepta), *drive strength* y *slew* mínimos que cumplan la integridad de señal, quitar las terminaciones internas (`IN_TERM`/DCI) donde no hacen falta, dejar los pines no usados con `PULLDOWN` o sin *pull* en vez de `PULLUP` (consumo continuo diminuto, pero por 200 pines).

6. **Transceptores y MMCM no usados**: apágalos (`PWRDWN`) o no los instancies; un GTX instanciado «por si acaso» en el ejemplo consume aunque no lleve datos.

7. **Estática**: solo puedes influir en la **temperatura** (la fuga crece exponencialmente con ella: de 25 a 85 °C puede duplicarse o más) y en el **tamaño del chip** (una FPGA más pequeña que quepa justa fuga menos que una grande medio vacía; las series de bajo consumo, como Artix-7 `-1L` o Spartan-7, o las de Lattice, tienen la estática como argumento de venta). Un disipador que baje la temperatura del *die* 20 °C baja la estática un 20-40 % y, de paso, alarga la vida del chip.

**Cómo saber que has mejorado**: el **informe de potencia con el mismo SAIF** antes y después para la parte dinámica (si cambias los estímulos, no comparas nada), y la **medida real** en la placa: la mayoría de kits traen monitores de corriente en los reguladores (`INA226`/`INA3221` leíbles por I²C o por el *System Monitor*; Vivado Hardware Manager los muestra en kits de evaluación), o un amperímetro en la entrada de 12 V. La estimación de la herramienta es ±20 %; la placa es la verdad. Y mide la **temperatura del *die*** con el **XADC/System Monitor** (`Hardware Manager → XADC → Temp`): es lo que decide si necesitas disipador o si has resuelto el problema.""",
            },
        ]
    },
]
