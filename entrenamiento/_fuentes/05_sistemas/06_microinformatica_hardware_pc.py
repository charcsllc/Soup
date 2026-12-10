"""05_sistemas/06: microinformática y hardware de PC (diagnóstico, componentes, firmware, almacenamiento, alimentación, periféricos)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "He montado un PC nuevo, enciendo y los ventiladores giran pero no hay imagen ni pitidos. ¿Por dónde empiezo?"},
            {
                "role": "assistant",
                "content": """Ventiladores girando sin imagen significa que la fuente arranca pero el sistema no completa el POST. El orden que ahorra más tiempo es ir de lo más probable y barato a lo menos:

**1. Mira los LED de diagnóstico de la placa.** Casi todas las placas actuales tienen cuatro LED (CPU, DRAM, VGA, BOOT) o un display de dos dígitos. El que se queda encendido dice en qué etapa se paró; el manual tiene la tabla. Si es DRAM, salta al paso 3; si es VGA, al 5. Si no hay LED, sigue en orden.

**2. Monitor y cable.** Suena absurdo, pero resuelve una de cada cinco: el cable va a la **salida de la gráfica**, no a la de la placa (si la CPU no tiene gráficos integrados, la salida de la placa está muerta). Prueba otro cable y otra entrada del monitor; algunos monitores no detectan la señal hasta que seleccionas la entrada a mano.

**3. Memoria.** La causa número uno en montajes nuevos. Deja **un solo módulo** en la ranura que indica el manual para un módulo (normalmente A2, la segunda desde la CPU). Presiona hasta que **ambas** pestañas hagan clic: un módulo medio insertado es exactamente este síntoma. Si tienes dos, prueba cada uno por separado. Las placas con DDR5 pueden tardar **uno o dos minutos** en el primer arranque entrenando la memoria, con el LED de DRAM encendido: espera cinco minutos antes de dar por fallido ese paso.

**4. Alimentación de la CPU.** El conector de 8 pines (o 4+4, o 8+4) junto al zócalo de la CPU, separado del de 24 pines. Se olvida mucho. Sin él, los ventiladores giran y no hay nada más. Comprueba también que el de 24 pines esté a fondo.

**5. Gráfica.** Conectores de alimentación PCIe enchufados (6+2 u 8 pines, o el de 12V-2x6 en las nuevas, bien a fondo: con los de 16 pines, un conector a medias es un problema serio). Tarjeta encajada hasta el clic de la ranura. Si la CPU tiene gráficos integrados, quita la gráfica y arranca con la salida de la placa: si hay imagen, el problema es la gráfica o su alimentación.

**6. Cortocircuito con la caja.** Saca la placa de la caja o, más rápido, comprueba que no hay un **tornillo separador** (*standoff*) bajo la placa donde no hay agujero, ni un tornillo caído tras la placa. Un separador sobrante en contacto con la cara inferior produce exactamente este síntoma intermitente. La prueba definitiva es arrancar la placa sobre la caja de cartón de la placa, con solo CPU, disipador, un módulo de RAM y la fuente.

**7. Zócalo de la CPU.** Si has llegado aquí: quita el disipador, saca la CPU y mira el zócalo (Intel: pines en la placa; AMD AM5: también en la placa) con luz y una lupa buscando un pin doblado. Y mira la cara inferior de la CPU en AM4 (pines en la CPU). Un pin doblado en una esquina puede dar «no POST» con todo lo demás correcto. La pasta térmica no afecta a este síntoma salvo que la CPU esté sin disipador (entra en protección térmica en segundos).

**8. Firmware demasiado antiguo para la CPU.** Si la placa es de una generación anterior a la CPU (una placa B550 con un Ryzen 5000, una B650 de 2022 con un Ryzen 9000), puede no reconocerla y quedarse así. Las placas con **BIOS Flashback** permiten actualizar sin CPU desde un USB con el archivo renombrado según el manual; si no, necesitas una CPU antigua prestada o que la tienda lo haga.

**9. Fuente.** Es lo último porque si los ventiladores giran, la fuente da al menos 12 V; pero una fuente puede dar 12 V y fallar en 5 V o 3,3 V, o apagarse por protección de sobrecorriente al cargar la gráfica. Si tienes otra, es la prueba más rápida; si no, un medidor de fuentes o el *paperclip test* para confirmar que las tensiones están en rango.

**Reinicio del firmware** entre pasos: quita la pila CR2032 un minuto con la fuente desenchufada, o puentea los pines `CLR_CMOS`. Un ajuste de memoria guardado de un intento anterior puede impedir el POST incluso con el hardware ya correcto.

Lleva la cuenta de lo que vas probando; cuando llames al soporte o lleves la placa a garantía, «arranca sobre cartón con un módulo en A2 y LED DRAM fijo tras 10 minutos, probados ambos módulos, CMOS reseteado» es la frase que acorta la conversación.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Mi PC se reinicia solo de vez en cuando, sin pantallazo azul, sobre todo jugando. ¿Qué lo provoca y cómo lo acoto?"},
            {
                "role": "assistant",
                "content": """Un reinicio sin pantallazo azul ni mensaje es casi siempre **eléctrico o térmico**, no de software: Windows o Linux no tuvieron tiempo de escribir nada. «Sobre todo jugando» apunta a los momentos de **mayor consumo de la gráfica**, y eso deja tres sospechosos principales por orden de probabilidad: la fuente, la alimentación de la gráfica o la CPU, y el ajuste de memoria.

**Primero, descarta lo rápido con el registro del sistema.** En Windows, Visor de eventos → Sistema, filtra por Kernel-Power (ID 41): si aparece junto a cada reinicio **sin** un evento 1001 (BugCheck) ni volcado en `C:\\Windows\\Minidump`, confirma que fue un corte de alimentación o reinicio forzado por hardware, no un error del sistema. Si hubiera volcados, serían otro problema (controlador) y WinDbg los lee. En Linux, `journalctl -b -1 -e` termina de golpe sin mensaje de apagado; un *kernel panic* dejaría trazas y `pstore` en `/sys/fs/pstore` si está activado.

**1. Fuente de alimentación (lo más frecuente).** Los picos transitorios de una gráfica moderna duran microsegundos y pueden doblar su consumo medio; una fuente justa o envejecida activa su protección (OCP/OPP) y corta un instante: reinicio limpio sin aviso. Pistas: ocurre con escenas pesadas o al cargar un nivel; empeora con los meses. Prueba sin cambiar hardware: limita el consumo de la gráfica un 20 % (en NVIDIA, `nvidia-smi -pl` o el deslizador de *power limit* de MSI Afterburner; en AMD, Adrenalin → ajuste de potencia). Si los reinicios desaparecen, es la fuente (o el cable, siguiente punto). Solución real: una fuente con margen (consulta la potencia recomendada por el fabricante de la gráfica y súmale un 20 %), certificada ATX 3.x si la gráfica es de 2022 en adelante.

**2. Cables y conectores de alimentación.** Un conector PCIe de 8 pines mal asentado o un adaptador de 12VHPWR doblado cerca del conector produce caídas de tensión bajo carga. Reasienta todos los conectores de la gráfica y el de 8 pines de la CPU. **No uses cables modulares de otra fuente** aunque encajen: el patillaje del lado de la fuente no está estandarizado y es una causa documentada de fuentes y placas quemadas.

**3. Memoria con perfil XMP/EXPO inestable.** Un perfil de memoria que no es del todo estable da errores aleatorios que a veces son reinicio directo. Prueba: desactiva XMP/EXPO en el firmware (la RAM irá a la velocidad base) y juega unas horas. Si se arregla, sube el voltaje de la memoria un paso, baja la frecuencia un escalón, o actualiza el firmware (el entrenamiento de memoria mejora mucho entre versiones). Para confirmarlo sin esperar: `memtest86` desde USB una pasada completa, o `y-cruncher`/`TestMem5` dentro del sistema, con el perfil activo.

**4. Temperatura de la CPU/VRM.** Menos habitual como reinicio seco (lo normal es que baje frecuencia), pero algunos firmwares reinician al superar un umbral de los VRM. Registra temperaturas con HWiNFO en segundo plano (sensores de CPU, GPU, VRM, con «registrar a archivo») y mira los valores en el minuto anterior al reinicio.

**5. Cosas que no suelen ser**, para no perder tiempo: el disco (daría cuelgues, no reinicios), la red, el software. Un controlador gráfico corrupto sí puede, pero entonces habrá un BugCheck registrado.

**Orden de pruebas para una semana**, cada una aislada:

| Día | Cambio | Si deja de reiniciarse |
|---|---|---|
| 1-2 | registrar eventos y temperaturas, sin cambiar nada | tienes la línea base |
| 3-4 | *power limit* de la gráfica al 80 % | fuente o cables |
| 5-6 | XMP/EXPO desactivado, *power limit* al 100 % | memoria |
| 7 | reasentar todos los conectores, CMOS reset, firmware actualizado | contacto o firmware |

Y una prueba de fuente que vale más que cualquier software: enchufar el PC a una regleta con medidor de consumo. Si el consumo en pared en juego supera el 85-90 % de la potencia nominal de la fuente, ya tienes la respuesta sin más diagnósticos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre un SSD SATA, uno NVMe PCIe 3.0 y uno PCIe 4.0 en uso real? ¿Se nota para arrancar y para programar?"},
            {
                "role": "assistant",
                "content": """Para arrancar el sistema, abrir programas y compilar, la diferencia entre los tres es **pequeña**, mucho menor de lo que sugieren las cifras de la caja. Las cifras de la caja miden lo que menos se usa.

**Lo que anuncian** son lecturas y escrituras **secuenciales con cola profunda**: copiar un archivo de 50 GB con 32 peticiones en vuelo.

| Interfaz | Secuencial anunciado | Cuello |
|---|---|---|
| SATA III | ~550 MB/s | el bus SATA (6 Gb/s) |
| NVMe PCIe 3.0 x4 | ~3500 MB/s | el bus PCIe 3.0 (~3,9 GB/s) |
| NVMe PCIe 4.0 x4 | ~7000 MB/s | el bus PCIe 4.0 (~7,9 GB/s) |
| NVMe PCIe 5.0 x4 | ~12-14 GB/s | la controladora y su temperatura |

**Lo que usas al arrancar y programar** son **lecturas aleatorias de 4 KB con cola 1**: miles de archivos pequeños (DLL, `.pyc`, `node_modules`, cabeceras), leídos uno tras otro porque el siguiente depende del anterior. Ahí manda la **latencia** del medio, que es NAND en los tres casos: unos 50-100 µs por lectura. En esa métrica (QD1 4K aleatorio), un buen SATA hace 30-40 MB/s, un NVMe 3.0 hace 50-70 MB/s y un 4.0 hace 60-90 MB/s: un factor de 1,5-2, no de 13. Y arrancar Windows, que son unos 15-20 s en SATA, baja a 12-15 en NVMe; abrir un IDE grande pasa de 8 a 6 segundos. Se nota, pero poco.

**Dónde sí se nota la diferencia:**

- Copiar y mover archivos grandes (vídeo, imágenes de máquinas virtuales, datasets): ahí es el factor 6-12 de la tabla.
- Cargar **modelos grandes** o juegos con texturas enormes (10-20 GB de lectura secuencial): de 40 s a 5 s.
- Compilaciones **muy** paralelas (`make -j32`) sobre proyectos enormes, donde la cola de peticiones sí es profunda; pero en esos casos suele estar antes el límite de CPU y RAM.
- Virtualización y bases de datos con muchas peticiones simultáneas.

**Lo que importa más que la interfaz al elegir** para un equipo de desarrollo:

1. **NAND TLC con caché DRAM** frente a QLC sin DRAM. Los SSD baratos (QLC, «DRAM-less») rinden bien hasta que llenas su caché SLC (unos GB) y entonces caen a 100-300 MB/s en escritura sostenida, y su latencia aleatoria empeora al llenarse. Un SSD TLC con DRAM de 2020 en PCIe 3.0 es mejor para programar que un QLC sin DRAM de PCIe 4.0 de 2024.
2. **Capacidad**: los SSD rinden peor por encima del 80-90 % de ocupación (menos espacio para gestionar bloques). Compra el doble de lo que crees que necesitas.
3. **Resistencia (TBW)** y garantía: 600 TBW por TB es lo normal; para un escritorio es irrelevante, para un servidor de compilación continua o una base de datos, no.
4. **Temperatura**: los PCIe 4.0 y 5.0 rápidos **se estrangulan** (*throttling*) sin disipador bajo escritura sostenida. El de la placa suele bastar; en un portátil, no siempre hay opción.

**Qué hacer con lo que tienes**: antes de cambiar el disco, comprueba que el que tienes va como debe:

```bash
# Linux
sudo smartctl -a /dev/nvme0 | grep -E 'Percentage Used|Temperature|Data Units Written'   # desgaste y temperatura
sudo fio --name=qd1 --rw=randread --bs=4k --iodepth=1 --size=1g --runtime=20 --time_based --filename=/ruta/prueba  # latencia real QD1
cat /sys/class/nvme/nvme0/nvme0n1/queue/scheduler   # debería ser "none" para NVMe
```

En Windows, CrystalDiskInfo para salud y temperatura, y CrystalDiskMark con el perfil «RND4K Q1T1» que es el número que te importa. Si tu SATA da 35 MB/s en QD1 y tu alternativa NVMe da 60, ya sabes lo que vas a notar: un 40 % en lo que esperas al disco, que a su vez es una fracción del tiempo total de arrancar o compilar.

Si tu equipo va lento «al abrir cosas» y el disco es un SSD con esos números, el cuello está en otro sitio (RAM insuficiente con swap, antivirus escaneando cada archivo, CPU) y un NVMe 4.0 no lo va a arreglar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cuánta fuente de alimentación necesito y qué significa 80 Plus Gold? Voy a montar un Ryzen 7 con una RTX 4070 Ti."},
            {
                "role": "assistant",
                "content": """Para ese equipo: una fuente de **750 W** de buena calidad con certificación ATX 3.0/3.1 y conector 12VHPWR (12V-2x6) nativo. 650 W funciona; 750 te da margen para picos y para una gráfica futura. Más de 850 no aporta nada salvo que vayas a poner una 4090 o superior.

**Cómo salen esas cifras.** Suma consumos máximos sostenidos:

| Componente | Consumo típico a plena carga |
|---|---|
| Ryzen 7 (7700X / 9700X, 105 W TDP → PPT 142 W) | 140 W |
| RTX 4070 Ti (TGP 285 W) | 285 W |
| Placa, RAM, SSD, ventiladores, USB | 50-70 W |
| **Total sostenido** | **~490 W** |

Luego los **transitorios**: las gráficas modernas tienen picos de microsegundos de hasta **2× su TGP** (la 4070 Ti puede picar a 550-600 W un instante). Las fuentes ATX 3.0 están diseñadas para aguantar picos del 200 % durante 100 µs; las antiguas no, y cortan por protección (reinicios sin aviso). Por eso la certificación ATX 3.x importa más que 100 W arriba o abajo. Con 750 W ATX 3.0 estás cubierto sin sobredimensionar.

**Qué significa 80 Plus Gold.** Es **eficiencia**, no potencia ni calidad: la fuente entrega a los componentes al menos el 87 % (al 20 % de carga), 90 % (al 50 %) y 87 % (al 100 %) de lo que toma de la pared; el resto es calor. Niveles: White (80 %), Bronze (85 % al 50 %), Gold (90 %), Platinum (92 %), Titanium (94 %). Para tu equipo:

- A 490 W de consumo de los componentes, una Gold toma unos 545 W de la pared; una Bronze, unos 575. Son 30 W de diferencia, que al año jugando 3 h/día son unos 33 kWh: unos 8-10 € al precio actual. La Gold se amortiza en 2-4 años frente a la Bronze; la Platinum frente a la Gold, casi nunca en un escritorio.
- Lo que sí da una Gold respecto a una Bronze del mismo precio: en la práctica, las fuentes Gold de marcas serias llevan mejores condensadores y regulación, pero porque están en otro segmento, no porque la certificación lo exija. Hay Gold malas y Bronze buenas.

**Cómo elegir la fuente de verdad**, con lo que importa más que la pegatina:

1. **Plataforma/OEM**: la marca de la caja suele no fabricarla. Seasonic, Super Flower, CWT (sus gamas altas), FSP y Great Wall (gamas altas) son los fabricantes detrás de la mayoría de fuentes buenas. Las reseñas con pruebas de carga (Cybenetics, que mide eficiencia **y** ruido con más resolución que 80 Plus, y las revisiones de laboratorio) dicen cuál es.
2. **Garantía**: 10 años es la norma en fuentes buenas; 3-5 años dice algo.
3. **Protecciones** listadas: OCP, OVP, UVP, OPP, SCP, OTP. Todas.
4. **Conectores**: un 12V-2x6 nativo para la gráfica (evita el adaptador de 3×8 pines, que es más voluminoso y más propenso a mal contacto); dos EPS de 8 pines para la CPU (algunas placas quieren 8+4 u 8+8); suficientes SATA.
5. **Ventilador**: modo semi-pasivo o curva silenciosa si te importa el ruido; una fuente al 50-60 % de carga apenas gira.

**Lo que no hagas**: comprar por vatios máximos a precio mínimo (una «1000 W» de 50 € es peligrosa de verdad), reutilizar cables modulares de otra fuente (el lado de la fuente no está estandarizado; hay placas y SSD quemados por esto), ni doblar el cable 12VHPWR a menos de 3-4 cm del conector o dejarlo a medio enchufar (los daños del conector son casi siempre por eso).

Verificación una vez montado: con un medidor de enchufe, el consumo en pared en juego debería estar entre 450 y 600 W. Si ves más de 650 sostenidos, algo consume más de lo previsto (un *power limit* subido, una CPU con PBO agresivo) y conviene mirar por qué antes de que sea la fuente la que avise.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un técnico de hardware con años de taller. Diagnosticas con método, de lo barato a lo caro, y explicas por qué."},
            {"role": "user", "content": "Un portátil de hace 4 años va lentísimo: tarda minutos en arrancar y el disco está siempre al 100 % en el administrador de tareas. ¿Qué hago antes de reinstalar Windows?"},
            {
                "role": "assistant",
                "content": """«Disco al 100 %» durante minutos en un portátil de 4 años tiene, nueve de cada diez veces, una de estas tres causas, en este orden: **es un disco duro mecánico** (HDD) y el Windows actual simplemente no cabe en su velocidad; **el SSD está muriendo**; o **falta RAM y el sistema vive del archivo de paginación**. Reinstalar no arregla ninguna de las tres. Diez minutos de diagnóstico lo dicen:

**1. Qué disco es y cómo está.** Administrador de tareas → Rendimiento → Disco 0: arriba a la derecha dice **HDD** o **SSD**, y abajo el tiempo medio de respuesta. En un HDD con Windows 10/11, 50-200 ms de respuesta al arrancar es lo normal... y es la razón de los minutos. En un SSD, más de 10-20 ms sostenidos es síntoma de fallo. Confirma la salud:

```powershell
Get-PhysicalDisk | Select FriendlyName, MediaType, HealthStatus, Size
Get-PhysicalDisk | Get-StorageReliabilityCounter | Select Wear, ReadErrorsTotal, Temperature
```

O CrystalDiskInfo: estado «Bueno/Precaución/Malo», y los atributos **Reallocated Sectors (05)**, **Pending Sectors (C5)** y **Uncorrectable (C6)** en un HDD; **Percentage Used** y **Media Errors** en un SSD. Cualquier valor distinto de cero en 05/C5/C6 y el disco va a peor: haz copia **hoy**, y cámbialo.

**2. Memoria.** Mismo panel, Memoria: si «En uso» está pegado al total y «Comprometido» lo supera con holgura, el sistema pagina sin parar al disco (`pagefile.sys`): eso es disco al 100 % sin que el disco tenga nada malo. Con 4 GB, Windows 10/11 actual con un navegador abierto ya está en esa situación; 8 GB es el mínimo utilizable, 16 cómodo. Mira si el portátil admite ampliación (`wmic memorychip get Capacity, Speed, DeviceLocator` para ver ranuras ocupadas; el manual o el modelo exacto en la web del fabricante para saber el máximo y si está soldada).

**3. Qué está usando el disco.** Monitor de recursos (`resmon`) → Disco → ordena por «Total (B/s)». Habituales:

- `System` leyendo/escribiendo `pagefile.sys` → paso 2.
- `MsMpEng.exe` (Defender) → análisis completo en curso, o un tercer antivirus instalado a la vez (quítalo: dos antivirus residentes se pelean y el disco paga).
- `SearchIndexer.exe` → reindexando tras una actualización; pasa en horas, o acota las ubicaciones indexadas.
- `svchost.exe` con `wuauserv` / `TiWorker.exe` → Windows Update instalando o reparando; déjalo terminar conectado a la corriente una noche.
- `OneDrive.exe`, `Dropbox` → sincronizando una carpeta grande o en bucle con un archivo bloqueado.
- Un programa que no reconoces con mucha E/S → mira su ruta (clic derecho → Abrir ubicación); si está en `AppData\\Roaming` o `Temp` con nombre aleatorio, análisis con Malwarebytes antes de nada.

**4. Superfetch/SysMain en HDD.** En un disco mecánico, el servicio SysMain (precarga de aplicaciones) a veces mantiene el disco al 100 % los primeros 10-15 minutos tras arrancar. Detenerlo (`services.msc` → SysMain → Deshabilitado) alivia en HDD; en SSD no toca, no es el problema ahí.

**Lo que resuelve de verdad cada caso:**

- **HDD** → cambiarlo por un SSD SATA de 500 GB-1 TB (30-60 €). Es la mejora más grande que se le puede hacer a cualquier portátil de esa época: el arranque pasa de minutos a 15 s, y «disco al 100 %» desaparece porque el SSD atiende las peticiones pequeñas 50-100 veces más rápido. Clona con Macrium Reflect Free o Clonezilla si quieres conservar todo tal cual; o reinstala limpio **en el SSD**, que entonces sí tiene sentido.
- **SSD dañado** → copia inmediata y cambio.
- **Poca RAM** → ampliar si se puede; si está soldada a 4 GB, el SSD ayuda igualmente (pagina más rápido) pero el portátil seguirá justo.

Reinstalar Windows sobre el mismo HDD saneado te dará un par de meses buenos y volverás al punto de partida en cuanto acumule actualizaciones. Reinstalar sobre un SSD nuevo es otra máquina.

Última comprobación antes de abrir el portátil: busca el modelo exacto (etiqueta inferior) seguido de «SSD upgrade» o «RAM upgrade»; en portátiles de 4 años casi siempre hay un vídeo de 5 minutos con los tornillos exactos, y si lleva M.2 libre además de la bahía de 2,5", puedes añadir el SSD sin quitar el disco antiguo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es el firmware UEFI frente a BIOS, qué es Secure Boot y por qué algunos Linux no arrancan con él activado?"},
            {
                "role": "assistant",
                "content": """**BIOS** es el firmware original del PC (1981): código de 16 bits que inicializa el hardware y carga los primeros 512 bytes del disco (el MBR) para que arranque lo que haya. **UEFI** es su sustituto (estandarizado desde 2005, universal desde 2012): firmware de 32/64 bits con su propio sistema de archivos, controladores, aplicaciones y variables persistentes, que carga un **archivo `.efi`** desde una partición FAT32 (la ESP) en lugar de un sector. La gente sigue diciendo «la BIOS» para referirse al menú de configuración, pero la máquina que tienes delante es UEFI casi seguro; muchas placas incluyen un modo de compatibilidad llamado **CSM** o «Legacy» que emula el BIOS antiguo para discos MBR.

Diferencias que afectan a lo que haces:

| | BIOS (Legacy/CSM) | UEFI |
|---|---|---|
| Tabla de particiones | MBR (máx. 2 TB, 4 primarias) | GPT (sin esos límites) |
| Qué arranca | sector 0 del disco | un `.efi` en la ESP, elegido por variables NVRAM (`efibootmgr`) |
| Varios sistemas | cada uno sobrescribe el MBR; GRUB hace de árbitro | cada sistema tiene su entrada y su carpeta en la ESP; conviven mejor |
| Secure Boot | no existe | verificación de firmas del cargador |
| Modo de CPU al arrancar | 16 bits real | 64 bits, con memoria y controladores (red, USB, GOP gráfico) |
| Tiempo de arranque | lento (inicialización secuencial, BIOS en ROM pequeña) | rápido, con *Fast Boot* que omite partes |

Mezclar los dos es la causa clásica de «he instalado Linux y no aparece»: instalador arrancado en modo UEFI sobre un Windows instalado en modo Legacy (o viceversa). El firmware solo ve uno de los dos según el modo activo. Comprobación: en Linux, existe `/sys/firmware/efi` si arrancaste por UEFI; en Windows, `msinfo32` → «Modo de BIOS». Ambos sistemas tienen que estar en el mismo modo, y hoy ese modo debe ser UEFI.

**Secure Boot** es una cadena de verificación: el firmware solo ejecuta cargadores `.efi` **firmados** con una clave que esté en su base de datos (`db`) y no en la de revocados (`dbx`). La clave que trae de fábrica casi todo PC es la de **Microsoft UEFI CA**, con la que está firmado el cargador de Windows... y también **`shim`**, un cargador diminuto que las distribuciones grandes (Ubuntu, Fedora, Debian, openSUSE, RHEL) hacen firmar por Microsoft. `shim` a su vez verifica GRUB y el kernel con la clave de la distribución, y el kernel con Secure Boot activo exige que los **módulos** estén firmados también.

**Por qué algunos Linux no arrancan con Secure Boot**:

1. **La distribución no tiene `shim` firmado** (distribuciones pequeñas, imágenes caseras, muchos *live* de rescate antiguos). El firmware rechaza el cargador: «Secure Boot Violation» o vuelve al menú sin más.
2. **Módulos de kernel sin firmar**: el controlador propietario de NVIDIA, VirtualBox, VMware, algunos de Wi-Fi fuera del árbol. El sistema arranca pero el módulo no carga («Key was rejected by service», `modprobe: ERROR`), lo que se nota como «sin gráficos aceleradas» o «sin red». Con DKMS, el sistema puede generar una **MOK** (*Machine Owner Key*) y firmarlos: el instalador de Ubuntu te lo propone al instalar el controlador, y en el siguiente arranque `MokManager` pide confirmar la clave con la contraseña que elegiste.
3. **Kernel compilado a mano** o parámetros que el kernel bloquea en modo *lockdown* (acceso a `/dev/mem`, `kexec` sin firma, hibernación sin cifrado en algunas distribuciones).

**Qué hacer según tu caso**:

- Distribución mayoritaria: deja Secure Boot **activado**; funciona, y es lo que Windows 11 exige también. Para NVIDIA, acepta la generación de MOK cuando te la ofrezca (`sudo mokutil --import clave.der` si lo haces a mano; `mokutil --sb-state` dice si está activo).
- Distribución sin `shim` o kernel propio: puedes **inscribir tu propia clave** en el firmware y firmar tu cargador y kernel con `sbctl` (la forma cómoda hoy) o `sbsign`/`efi-updatevar`. Mantienes la protección con tu clave en vez de la de Microsoft. Es media hora de trabajo y la documentación de Arch Wiki sobre «Unified Extensible Firmware Interface/Secure Boot» es la referencia.
- Desactivarlo es la salida rápida y legítima si es tu máquina y no te importa la verificación; ten en cuenta que Windows 11 y algunos juegos con anti-trampas lo exigen activo, y que BitLocker guarda el estado de Secure Boot en su medida: cambiarlo pide la clave de recuperación al siguiente arranque de Windows (tenla a mano antes de tocar nada).

Comprobación final de un arranque dual sano: `efibootmgr -v` lista las dos entradas (`Windows Boot Manager` y la de tu distribución) con sus rutas en la misma ESP, `BootOrder` tiene primero la que quieres, y `mokutil --sb-state` dice `SecureBoot enabled` en Linux mientras Windows informa de lo mismo en `msinfo32`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es exactamente el TDP de una CPU y por qué mi i7 'de 65 W' consume 200 W en el stress test?"},
            {
                "role": "assistant",
                "content": """Porque el **TDP no es el consumo máximo**: es una cifra para dimensionar el disipador que describe la potencia **sostenida** en el escenario que el fabricante decide, y desde 2017 Intel permite al procesador superarla durante un tiempo, y las placas de escritorio permiten superarla **siempre**.

**La definición de Intel** (hasta la 12.ª generación; desde la 12.ª lo llaman *Processor Base Power*): el TDP es la potencia media disipada a la **frecuencia base** con una carga «de alta complejidad» definida por Intel. Tres límites gobiernan el consumo real:

- **PL1** (*Power Limit 1*): la potencia sostenida. Por especificación, igual al TDP: 65 W.
- **PL2**: la potencia que puede mantener durante **Tau** segundos (típicamente 28-56 s) al salir del reposo: en un i7 de 65 W, PL2 es 219 W (12.ª gen) o 154 W (13.ª/14.ª K-less).
- **Tau**: cuánto dura el impulso antes de bajar a PL1.

Con la especificación de Intel, tu stress test consumiría ~200 W durante medio minuto y luego bajaría a 65 W, con la frecuencia que cupiera en 65 W (la frecuencia base o algo más). **Pero los fabricantes de placas de escritorio ponen por defecto PL1 = PL2 = 4095 W y Tau infinito** (lo venden como «Enhanced Turbo», «Multi-Core Enhancement», «Remove all limits»): el procesador se queda en 200 W mientras la temperatura lo permita. Es lo que estás viendo. No es un fallo; es el valor por defecto de la placa.

Verlo:

```bash
# Linux
sudo turbostat --quiet --show PkgWatt,Busy%,Bzy_MHz,CoreTmp --interval 2    # consumo real del paquete y frecuencia
sudo rdmsr -a 0x610                                                          # MSR_PKG_POWER_LIMIT: PL1/PL2/Tau codificados
```

En Windows, HWiNFO64 → sensores: «CPU Package Power», «PL1 Power Limit», «PL2 Power Limit», y los indicadores «Power Limit Exceeded» (*throttling* por potencia) y «Thermal Throttling».

**AMD funciona distinto** pero con la misma idea: el TDP (65/105/170 W) es un valor nominal; el límite real es el **PPT** (*Package Power Tracking*), que es TDP × 1,35: un Ryzen de 65 W puede consumir 88 W, uno de 105 W, 142 W, y con PBO activado la placa puede subir el PPT hasta donde la placa aguante (igual que Intel).

**Consecuencias prácticas:**

1. **El disipador** se elige para el consumo real, no para el TDP. Un i7 «de 65 W» sin límites en una placa de gama media necesita un disipador de 200 W+ (torre doble o AIO de 240 mm) para no estrangularse en cargas sostenidas. Con el disipador de caja de 65 W llegará a 100 °C y bajará frecuencia; funciona, pero más lento y más ruidoso.
2. **La fuente**, igual: cuenta 200-250 W para la CPU, no 65.
3. **Puedes decidir tú**: en el firmware, poner PL1 = 65 W (o 88-125 W como compromiso) y PL2 = 150 W con Tau = 56 s. Pierdes un 5-10 % en cargas sostenidas de todos los núcleos (compilar, renderizar) y nada en juegos ni uso normal; a cambio, el consumo, la temperatura y el ruido caen a la mitad. En Linux también sin tocar el firmware: `intel-rapl` por `/sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw`, o `ryzenadj` para AMD móvil. Es una decisión legítima de eficiencia, no un *underclock* de los malos.
4. **En portátiles** el fabricante **sí** fija PL1/PL2 según su refrigeración, y por eso el mismo i7-13700H rinde distinto en dos portátiles: uno lo deja a 45 W sostenidos y otro a 90.

Para saber qué te conviene, mide tu carga real: si compilas 20 minutos seguidos, compara tiempo total con PL1 a 65, 125 y sin límite; la diferencia entre 125 W y sin límite suele ser un 2-4 % de tiempo por un 40 % menos de consumo. Para la mayoría, PL1 ≈ 1,5-2× el TDP y PL2 por defecto es el punto que mejor equilibra.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre USB 3.0, 3.1, 3.2 Gen 2x2, USB4 y Thunderbolt? Las etiquetas no las entiendo y mi disco externo va lento."},
            {"role": "assistant", "content": """Las etiquetas son un desastre porque el USB-IF renombró lo mismo tres veces. La tabla con los **nombres equivalentes y la velocidad real** es lo único que aclara:

| Velocidad | Nombre original | Renombrado 2013 | Renombrado 2017 (actual) | Etiqueta de marketing | Conector |
|---|---|---|---|---|---|
| 480 Mb/s | USB 2.0 | | | Hi-Speed | A, micro-B, C |
| 5 Gb/s | USB 3.0 | USB 3.1 Gen 1 | **USB 3.2 Gen 1** | SuperSpeed USB 5Gbps | A (azul), micro-B 3.0, C |
| 10 Gb/s | | USB 3.1 Gen 2 | **USB 3.2 Gen 2** | SuperSpeed USB 10Gbps | A (a veces rojo/teal), C |
| 20 Gb/s | | | **USB 3.2 Gen 2x2** | SuperSpeed USB 20Gbps | **solo C** |
| 20/40 Gb/s | | | **USB4** (Gen 2x2 / Gen 3x2) | USB4 20Gbps / 40Gbps | solo C |
| 80 Gb/s | | | USB4 v2 (Gen 4) | USB 80Gbps | solo C |
| 40 Gb/s | Thunderbolt 3 (2015) | | | TB3, rayo en el conector | solo C |
| 40 Gb/s | Thunderbolt 4 (2020) | | | TB4 | solo C |
| 80/120 Gb/s | Thunderbolt 5 (2023) | | | TB5 | solo C |

Las reglas para leerlo:

- **«Gen 1» siempre es 5 Gb/s, «Gen 2» siempre 10, «2x2» significa dos canales de 10 = 20.** El «3.0/3.1/3.2» delante no significa nada sobre la velocidad: un puerto «USB 3.2» puede ser de 5 Gb/s.
- **USB-C es un conector, no una velocidad.** Hay USB-C a 480 Mb/s (muchos teléfonos baratos y cables de carga) y USB-C a 80 Gb/s. El cable también: un cable C-C de carga de 1 € es USB 2.0.
- **Thunderbolt 3/4 son 40 Gb/s con PCIe por dentro** (eGPU, docks con varios 4K, cabinas de discos NVMe). **USB4 es Thunderbolt 3 estandarizado por el USB-IF** con partes opcionales: un puerto USB4 puede ser de 20 Gb/s y no soportar PCIe; **Thunderbolt 4 es USB4 con todo lo opcional obligatorio** (40 Gb/s, PCIe 32 Gb/s, dos pantallas 4K, 15 W). Un dispositivo TB3 funciona en un puerto USB4 de 40 si el puerto soporta PCIe (casi todos los de portátiles con Intel; en AMD depende).
- La **velocidad real** es un 10-25 % menor que la nominal por protocolo: 5 Gb/s → ~450 MB/s, 10 → ~1000 MB/s, 20 → ~2000, 40 → ~2800-3200 (TB limita PCIe a 32 Gb/s).

**Por qué tu disco externo va lento**, en orden de probabilidad:

1. **Negoció USB 2.0.** El síntoma: ~35-40 MB/s máximo. Causa: puerto USB 2.0 (negros, los del frontal de muchas cajas), cable de carga, o un cable C-C sin pines de SuperSpeed. Compruébalo: en Linux, `lsusb -t` muestra `480M`, `5000M`, `10000M` o `20000M` por dispositivo; en Windows, el software del fabricante del disco o `USBTreeView` dicen la velocidad negociada.
2. **Puerto o cable de 5 Gb/s con un SSD de 10.** ~450 MB/s máximo. Cambia a un puerto de 10 (en portátiles, suele ser el C; en placas, los rojos o los que el manual marque como Gen 2) y a un cable certificado para 10 Gb/s.
3. **Puente USB-SATA barato o sin UASP**. Un SSD SATA en una carcasa de 8 € va a 200-300 MB/s con cola 1 y latencia alta; una con chip ASMedia/JMicron reciente y UASP (`lsusb -t` muestra `Driver=uas` en Linux) saca los ~500 del SATA.
4. **Disco mecánico**: 100-160 MB/s secuencial y 1 MB/s en archivos pequeños es lo que da un HDD de 2,5" por cualquier interfaz. No es el USB.
5. **Formato**: exFAT y NTFS sobre USB en Linux van bien hoy; FAT32 fragmenta y tiene el límite de 4 GB por archivo. Y «quitar el dispositivo con seguridad» en Windows desactiva la caché de escritura en discos marcados como extraíbles: copiar muchos archivos pequeños es lento por eso, no por el cable.

Prueba definitiva:

```bash
sudo lsusb -t                                                       # velocidad negociada y driver (uas o usb-storage)
sudo fio --name=sec --rw=read --bs=1M --size=2g --filename=/dev/sdX --direct=1 --runtime=15 --time_based   # lectura secuencial directa
```

Si `lsusb -t` dice `5000M` y `fio` da 420-450 MB/s, el disco está dando todo lo que ese enlace permite; el salto siguiente es un puerto y cable de 10 Gb/s (si el disco los soporta), o una carcasa USB4/TB para NVMe si quieres pasar de 1000 MB/s."""},
            {"role": "user", "content": "Entonces, si compro una carcasa NVMe USB4 y la conecto a mi portátil con 'USB-C 10Gbps', ¿qué velocidad tendré?"},
            {
                "role": "assistant",
                "content": """Unos **1000 MB/s** como máximo, que es lo que da un enlace de 10 Gb/s descontando el protocolo. La carcasa USB4 negociará hacia abajo con el puerto y el cuello será tu portátil, no la carcasa ni el SSD.

Lo que ocurre en la negociación: el puerto anuncia USB 3.2 Gen 2 (10 Gb/s, sin modo USB4/TB); la carcasa USB4 tiene **dos caminos** en su controladora: el túnel USB4/TB con PCIe (40 Gb/s) y un modo de compatibilidad **USB 3.2 Gen 2** sobre el protocolo UASP para puertos antiguos. Entra en el segundo. Casi todas las carcasas USB4 lo tienen (ASMedia ASM2464PD, Intel JHL7440 con puente), pero **compruébalo en la ficha**: alguna carcasa Thunderbolt 3 pura (de 2017-2019, controlador Intel Alpine Ridge sin puente USB) **no funciona en absoluto** en un puerto USB sin Thunderbolt. Si en la caja dice «USB4 / Thunderbolt 4 / USB 3.2 compatible», bien; si solo dice «Thunderbolt 3», confirma antes.

Qué cambia según dónde la conectes, para que decidas si merece la pena:

| Puerto del equipo | Enlace negociado | Lectura secuencial real (SSD PCIe 4.0 dentro) |
|---|---|---|
| USB-C 10 Gb/s (tu portátil) | USB 3.2 Gen 2, UASP | ~1000 MB/s |
| USB-C 20 Gb/s (Gen 2x2) | depende: Gen 2x2 solo si la carcasa lo soporta; muchas USB4 **no** y caen a 10 | ~1000 o ~2000 MB/s |
| USB4 20 Gb/s | USB4 Gen 2x2 con PCIe túnel | ~1600-1900 MB/s |
| USB4 40 / Thunderbolt 3/4 | PCIe sobre túnel, 32 Gb/s útiles | ~2800-3200 MB/s |
| Thunderbolt 5 / USB4 v2 | igual que el anterior salvo que la carcasa sea v2 | ~3000 MB/s (carcasa 40) / 6000+ (carcasa 80) |

Y lo que **no** cambia: la latencia de las lecturas pequeñas (4K Q1) está dominada por el SSD y el puente, no por el enlace: ~50-80 MB/s en cualquiera de las filas. Para arrancar un sistema o compilar desde ese disco externo, el puerto de 10 y el de 40 se parecen mucho más de lo que sugiere la tabla.

Dos consejos antes de comprar:

- Si tu uso es **este portátil**, una carcasa **USB 3.2 Gen 2 de 10 Gb/s** (chip Realtek RTL9210B o ASMedia ASM2362, 20-30 €) da **exactamente lo mismo** que una USB4 de 70-120 €, consume menos y calienta menos. La USB4 solo compensa si tienes o vas a tener un equipo con puerto de 40.
- Sea cual sea: el **SSD interno se calienta** mucho en una carcasa (sin flujo de aire); elige una de aluminio con almohadilla térmica, y para transferencias largas vigila que no estrangule (en Linux, `smartctl -a /dev/nvme0` funciona a través de la mayoría de puentes y muestra la temperatura; `nvme smart-log` también).

Verificación al recibirla: `lsusb -t` debe mostrar `10000M` y `Driver=uas`; con `fio` secuencial de 1 MB debes ver 900-1050 MB/s. Si ves ~450, el cable es de 5 Gb/s (los cables USB4/TB sirven; los «USB-C» genéricos a menudo no); si ves ~40, es un cable de carga.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué es la memoria ECC, la necesito en un equipo de trabajo y por qué los Ryzen 'la soportan' pero las placas no?"},
            {
                "role": "assistant",
                "content": """La memoria **ECC** (*error-correcting code*) guarda, junto a cada palabra de 64 bits, 8 bits de código (72 en total, por eso los módulos tienen un chip más) que permiten al controlador **corregir** un bit erróneo y **detectar** dos. Sin ECC, un bit que se voltea por una partícula alfa del encapsulado, un rayo cósmico o una celda débil pasa inadvertido: se corrompe un dato, un puntero o una instrucción, y el resultado es un cuelgue inexplicable, un archivo corrupto o nada visible hasta que algo lo lee meses después.

**Con qué frecuencia pasa**: los estudios a gran escala (Google en 2009, Facebook en 2015) midieron del orden de **un error corregible por GB y año** en servidores; la mayoría de los módulos no dan ninguno y unos pocos dan cientos (celdas débiles). En un escritorio con 32 GB, estadísticamente unos pocos bits al año, de los cuales la mayoría caen en memoria que no se está usando o en datos que no importan. Por eso un PC sin ECC «funciona». Y por eso un servidor que almacena tus copias de seguridad durante años no debería ir sin ella.

**¿La necesitas en un equipo de trabajo?** Depende de qué te cueste un error silencioso:

- **Sí**, si el equipo hace de servidor de archivos o NAS (sobre todo con ZFS/Btrfs, cuyas sumas de verificación no protegen de datos corrompidos en RAM antes de escribirse), ejecuta cálculos largos cuyos resultados no puedes verificar, virtualiza para otros, o compila/renderiza durante horas donde un cuelgue cuesta un día.
- **Opcional** en una estación de trabajo normal (programación, diseño): el riesgo real es un cuelgue al año que achacarás a cualquier otra cosa. Si el sobrecoste es bajo (20-30 % en módulos UDIMM ECC frente a no-ECC equivalentes), muchos lo pagan por tranquilidad.
- **No** en un equipo de juegos: la latencia de la memoria ECC UDIMM es ligeramente peor, la selección de módulos rápidos casi nula, y un error cada varios meses se parece a cualquier otro fallo del sistema.

**Lo de Ryzen y las placas.** Hay tres piezas que tienen que estar de acuerdo:

1. **La CPU** debe tener el controlador de memoria con ECC. Ryzen de escritorio sin «G» (desde el 1000 hasta el 7000) y los **Ryzen PRO** lo tienen; los APU «G» de consumo (3400G, 5600G) no, salvo los PRO. Intel: históricamente solo Xeon y algunos Core sin «K» con chipset W (W680 para 12.ª-14.ª gen); Core i de consumo con B/Z, no.
2. **La placa** tiene que **tener las pistas** para los 8 bits extra y el firmware debe activar y **reportar** la ECC. AMD dejó la ECC en la CPU como «soportada pero no validada» y en manos de cada fabricante: ASRock y ASUS (en muchas placas) la rutean y la activan; Gigabyte y MSI, en algunas; la documentación suele estar en la lista de memoria compatible (QVL) o en una línea de las especificaciones del tipo «ECC Un-buffered DIMM supported (ECC operation depends on CPU)». Si la placa no tiene las pistas, el módulo ECC funciona como no-ECC y no te enteras.
3. **El módulo**: **UDIMM ECC** (unbuffered) para escritorio; los **RDIMM** (registered) de servidor **no funcionan** en plataformas de escritorio aunque encajen. En DDR5, todos los módulos llevan **ECC interna (on-die ECC)**, que corrige errores dentro del chip pero **no protege el bus ni se reporta al sistema**: no es ECC «de verdad»; la ECC completa en DDR5 sigue siendo con módulos de 80 bits (UDIMM ECC DDR5) y placa que lo soporte.

**Cómo saber si la tienes activa de verdad** (no basta con que el módulo sea ECC):

```bash
sudo dmidecode -t memory | grep -E 'Error Correction|Total Width|Data Width'   # "Multi-bit ECC" y Total Width 72 (DDR4) / 80 (DDR5)
sudo dmesg | grep -i edac                        # "EDAC MC0: Giving out device to module amd64_edac" indica controlador activo
ls /sys/devices/system/edac/mc/mc0/              # existe si EDAC está reportando
sudo edac-util -v                                # errores corregidos/no corregidos acumulados
sudo rasdaemon; ras-mc-ctl --summary             # registro persistente de errores
```

Si `dmidecode` dice `None` en *Error Correction* o `Total Width` es 64, la ECC no está activa aunque el módulo la tenga. En Windows: `wmic memphysical get MemoryErrorCorrection` (6 = Multi-bit ECC, 3 = None).

Y la prueba que lo cierra: hay que **provocar** un error para ver que se corrige y se reporta. Con `echo` al fichero `inject_*` de EDAC (en placas y kernels que lo permiten) o simplemente bajando el voltaje de la memoria hasta que `memtest86` empiece a dar errores corregidos (lo reporta como *ECC corrected*). Si no aparece ningún reporte en esas condiciones, no tienes ECC funcional, por mucho que diga la caja.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "El PC se apaga solo cuando lleva un rato con carga y vuelve a arrancar tras unos minutos. ¿Es la temperatura? ¿Cómo lo confirmo y qué hago?"},
            {
                "role": "assistant",
                "content": """Ese patrón (apagado seco tras un rato de carga, vuelve tras enfriarse) es el de la **protección térmica de la CPU** o, menos a menudo, de la fuente. Se distingue de un reinicio por fuente en que es un **apagado** (no vuelve solo al instante) y en que depende del **tiempo bajo carga**, no de un pico.

**Confirmarlo en diez minutos:**

1. Registra temperaturas mientras repites el fallo. Linux: `sudo apt install lm-sensors && sudo sensors-detect --auto && watch -n1 sensors`; en otra terminal, `stress-ng --cpu $(nproc) --timeout 15m` o `s-tui` que muestra temperatura, frecuencia y potencia en una sola pantalla. Windows: HWiNFO64 con «registro a archivo» activo y luego Cinebench o Prime95 (Small FFT). Mira **CPU Package** o **Tctl/Tdie** y la frecuencia:

   - Temperatura que sube sin parar hasta 95-100 °C y frecuencia que **cae** (de 4,5 a 2 GHz, por ejemplo) antes del apagado: el procesador intenta protegerse bajando reloj y, cuando no basta, el firmware apaga. Confirmado térmico.
   - Temperatura estable en 70-85 °C y apagado igual: no es la CPU; mira la **fuente** (sobrecalentada, ventilador parado) o los **VRM** de la placa (sensor «VRM» o «MOS» en HWiNFO).
   - En el firmware, tras el apagado, busca el registro de eventos (algunas placas lo tienen) o un mensaje «CPU Over Temperature Error!» al rearrancar: ese mensaje confirma.

2. Mira el registro del sistema: en Linux `journalctl -b -1 | grep -iE 'thermal|temperature|critical'`; verás `thermal thermal_zone0: critical temperature reached` si fue el kernel quien apagó (apaga ordenado cuando llega a `trip_point` crítico, normalmente 100-105 °C). Si no hay nada, apagó el firmware o la fuente, más abrupto.

**Causas, de la más frecuente a la menos:**

1. **Disipador mal asentado o pasta térmica degradada.** En equipos de más de 4-5 años, la pasta se seca; en montajes recientes, una fijación con un tornillo sin apretar, o el **plástico protector** del disipador sin quitar (pasa). Síntoma: la temperatura sube a 90+ °C en **segundos** con carga. Arreglo: desmontar, limpiar con alcohol isopropílico, pasta nueva (un guisante en el centro, o una línea en CPU alargadas), montar en cruz apretando por pasos.
2. **Ventilador del disipador parado o lento**: comprobar RPM en `sensors` o en el firmware; un ventilador a 0 RPM o un cable de ventilador desconectado del cabezal `CPU_FAN` (algunas placas no arrancan sin él; otras sí y avisan).
3. **Polvo**: en portátiles y equipos cerca del suelo, un filtro de pelusa entre las aletas y el ventilador. Síntoma: la temperatura sube más despacio que en el caso 1 (minutos) y el ventilador suena a máximo. Aire comprimido con el ventilador bloqueado (que no gire al soplar) y, en portátil, abrir y limpiar la salida de las aletas desde dentro.
4. **Flujo de aire de la caja**: todos los ventiladores soplando hacia dentro, sin salida; o la caja en un armario cerrado. Las temperaturas de GPU y VRM suben también.
5. **Límites de potencia sin tope** en placas de escritorio: la CPU se va a 200-250 W con el disipador de caja. El equipo funcionaba al principio porque el disipador tenía la pasta fresca. Arreglo barato: PL1 al TDP en el firmware; arreglo bueno: disipador acorde.
6. **AIO de agua con la bomba muerta** o aire en la bomba: la temperatura sube rápido y el radiador está frío al tacto. Comprueba RPM de la bomba; si está conectada a un cabezal regulado por PWM, ponlo al 100 %.
7. **Fuente** sobrecalentada: ventilador parado (algunas son semi-pasivas y es normal en reposo, pero debe girar bajo carga), o rejilla de admisión contra la alfombra. Toca la carcasa tras la carga: si quema, es ella.

**Qué no hacer**: subir el umbral térmico en el firmware o desactivar la protección. La protección es lo que impide que el chip se dañe; con pasta nueva y un ventilador funcionando, los Ryzen y Core actuales están diseñados para trabajar a 90-95 °C sostenidos sin problema, pero no para funcionar sin protección.

Verificación tras el arreglo: la misma prueba de 15 minutos a plena carga, la temperatura debe **estabilizarse** (no subir indefinidamente) por debajo del límite del procesador (95 °C en Ryzen 7000/9000 y Core 13.ª/14.ª es el máximo de diseño, 100 °C en Core 12.ª; cuanto más abajo mejor, pero estabilizarse es lo que importa) y la frecuencia debe mantenerse. Si vuelve a estrangularse con el disipador correcto montado bien, el disipador es insuficiente para el consumo configurado, y toca o un disipador mayor o un PL1 más bajo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué son las líneas PCIe y por qué poner un segundo SSD NVMe me ha desactivado dos puertos SATA? ¿Y una gráfica en x8 pierde rendimiento?"},
            {
                "role": "assistant",
                "content": """Las **líneas PCIe** (*lanes*) son canales serie punto a punto; un dispositivo usa 1, 2, 4, 8 o 16 (`x1`...`x16`), y cada línea da un ancho de banda que se dobla con cada generación:

| Generación | Por línea (una dirección) | x4 | x16 |
|---|---|---|---|
| PCIe 3.0 | ~985 MB/s | ~3,9 GB/s | ~15,8 GB/s |
| PCIe 4.0 | ~1,97 GB/s | ~7,9 GB/s | ~31,5 GB/s |
| PCIe 5.0 | ~3,94 GB/s | ~15,8 GB/s | ~63 GB/s |

Las líneas **son finitas** y vienen de dos sitios: la **CPU** (en escritorio, 20-28 líneas: 16 para la gráfica, 4 para el primer M.2, y 4 más hacia el chipset o un segundo M.2 según plataforma) y el **chipset**, que tiene sus propias líneas (8-20 según modelo, de generación igual o inferior) y las reparte entre los demás M.2, los SATA, el USB, la red y las ranuras pequeñas. El chipset se conecta a la CPU por un enlace de x4 (PCIe 4.0 en AMD B650/X670 e Intel 600/700: unos 8 GB/s compartidos por **todo** lo que cuelga de él).

**Por qué el segundo M.2 te quita dos SATA**: el chipset no tiene líneas para todo a la vez, así que **multiplexa**: ciertas líneas sirven al puerto M.2_2 **o** a los puertos SATA 5 y 6, pero no a ambos. Cuando detecta un dispositivo en ese M.2, desconecta los SATA que comparten las líneas. Está en el manual de la placa, en una tabla o una nota del tipo «When M.2_2 is occupied, SATA_5/6 will be disabled» en la página de almacenamiento. Es lo normal en placas de gama media; las de gama alta tienen más líneas de chipset o un conmutador PCIe y comparten menos. También pasa al revés: una tarjeta en la ranura `x4` inferior puede bajar el M.2 secundario a x2, o una gráfica en la segunda ranura `x16` partir la primera a x8/x8.

Soluciones a tu caso: usar un puerto M.2 que **no** comparta (mira la tabla del manual; a veces el M.2 que va directo a la CPU no comparte con nada), mover los discos SATA a los puertos 1-4, o un controlador SATA en una ranura x1 libre (10-15 €) si necesitas los seis.

**Gráfica en x8**: en PCIe 4.0 (y aún más en 5.0), **prácticamente no**. Pruebas de las gráficas de gama alta actuales en x16 frente a x8 de la misma generación dan diferencias del **1-3 %** en juegos, dentro del ruido de medida en la mayoría. La razón: la gráfica carga texturas y datos a la VRAM al inicio de la escena y después trabaja desde su memoria; el bus se usa muy por debajo del máximo casi todo el tiempo. Dónde sí se nota:

- **x8 de PCIe 3.0** con una gráfica de 2023-2024: 5-8 % en algunos juegos, porque el ancho de banda ya es un cuarto del nominal.
- **Gráficas con poca VRAM** (8 GB) en juegos que la desbordan: hacen *streaming* constante por el bus y ahí x8 duele más (10 %+).
- **x4** o menos (por ejemplo una gráfica en la ranura del chipset, o una Radeon de gama baja que solo tiene x4 físico en una placa PCIe 3.0): pérdidas de 10-25 %.
- **Cómputo** (CUDA, OpenCL) que mueve datos sin parar entre CPU y GPU: ahí el bus es el cuello y x16 importa.

Comprueba a qué velocidad está negociado cada dispositivo (ancho **y** generación: una gráfica PCIe 4.0 puede estar funcionando a 3.0 por un cable riser o una ranura de chipset):

```bash
sudo lspci -vv -s $(lspci | grep -i vga | cut -d' ' -f1) | grep -E 'LnkCap|LnkSta'
# LnkCap: Speed 16GT/s, Width x16  ← lo que puede
# LnkSta: Speed 16GT/s, Width x16  ← lo que está negociado ahora (en reposo puede bajar a 2.5GT/s: es ahorro de energía, sube con carga)
sudo lspci -vv | grep -E '^[0-9a-f]|LnkSta:' | grep -B1 LnkSta        # todos los dispositivos
```

`16GT/s` = PCIe 4.0, `8GT/s` = 3.0, `32GT/s` = 5.0. En Windows, GPU-Z muestra «Bus Interface» y, con el signo de interrogación al lado, un test de carga para que negocie a máximo. Si la gráfica aparece en x8 y esperabas x16, mira si hay algo en la ranura compartida (segunda x16, o a veces un M.2 concreto en placas Intel que roba líneas de la gráfica para dar PCIe 5.0 al SSD) y si está bien insertada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo pruebo la RAM de forma fiable? He pasado el diagnóstico de memoria de Windows y dice que no hay errores, pero sigo teniendo pantallazos azules aleatorios con códigos distintos."},
            {
                "role": "assistant",
                "content": """Pantallazos con códigos **distintos cada vez** (`IRQL_NOT_LESS_OR_EQUAL`, `PAGE_FAULT_IN_NONPAGED_AREA`, `KMODE_EXCEPTION_NOT_HANDLED`, `MEMORY_MANAGEMENT`, `SYSTEM_SERVICE_EXCEPTION`, cada día uno) son la firma de la memoria inestable, y el diagnóstico de Windows en su configuración por defecto es **demasiado suave** para encontrarla: una pasada estándar con pocos patrones, sin estresar el controlador ni calentar los módulos. Un «sin errores» ahí descarta un módulo muerto, no uno marginal.

**Prueba de verdad, en dos niveles:**

**1. Desde USB, fuera del sistema: MemTest86 (PassMark, gratis para uso personal) o Memtest86+ 7.x.** Graba el ISO/IMG en un USB, arranca desde él (desactiva Secure Boot si Memtest86+ no arranca; MemTest86 va firmado), y deja **al menos 4 pasadas completas**, mejor una noche entera. Con 32 GB una pasada son 1-2 horas. Lo que importa:

- **Un solo error es un fallo.** No hay «pocos errores aceptables».
- Anota la **dirección** de los errores: si se concentran en un rango, es un módulo o un chip concreto (el programa te dice qué módulo si conoce la topología); si están dispersos, es configuración (frecuencia/tiempos/voltaje) o el controlador de memoria.
- Pasa primero **con el perfil XMP/EXPO activo** (tu configuración real). Si falla, repite con XMP desactivado (JEDEC): si entonces pasa, los módulos están bien y lo que no es estable es el perfil (o la CPU a esa velocidad). Si falla igual, un módulo está mal: prueba **cada módulo solo**, en la misma ranura, para encontrarlo.

**2. Dentro del sistema, con carga real sobre el controlador y la temperatura real: TestMem5 (TM5) con el perfil `1usmus_v3` o `anta777 Extreme`, o `y-cruncher` (prueba de estrés, componentes VST/VT3), o `Karhu RAM Test` (de pago, el más sensible).** Estas encuentran inestabilidades que MemTest86 a veces no, porque la memoria está caliente (los módulos DDR5 a 50-60 °C pierden margen) y el controlador bajo presión de muchos hilos. Mínimo **una hora sin errores**, mejor tres. En Linux, `memtester 28G` como usuario root (deja 3-4 GB al sistema) o `stress-ng --vm 4 --vm-bytes 90% --vm-method all --verify -t 2h`.

**Si todo pasa y los pantallazos siguen**, los culpables siguientes por orden:

- **Controladores**: `C:\\Windows\\Minidump\\*.dmp` abiertos con WinDbg (`!analyze -v`) suelen nombrar el módulo `.sys` culpable cuando es un controlador; códigos distintos pero **siempre el mismo controlador** en la pila es controlador, no RAM. BlueScreenView da una vista rápida.
- **Overclock o PBO/Curve Optimizer** de la CPU: una curva demasiado agresiva da exactamente pantallazos aleatorios al salir del reposo (baja carga, donde el voltaje negativo falla), no bajo estrés. Vuelve todo a valores por defecto en el firmware y observa una semana.
- **Firmware de la placa antiguo** con una CPU nueva: el entrenamiento de memoria y los voltajes por defecto mejoran mucho entre versiones; actualízalo.
- **SSD** con firmware defectuoso o fallando: `MEMORY_MANAGEMENT` y `CRITICAL_PROCESS_DIED` también salen con un disco que devuelve basura; `smartctl`/CrystalDiskInfo y actualizar el firmware del SSD.
- **Fuente** marginal: inestabilidad general en carga.
- **Sistema de archivos / Windows corrupto** por los pantallazos anteriores: `sfc /scannow` y `DISM /Online /Cleanup-Image /RestoreHealth`, pero esto es consecuencia, no causa; hazlo después de estabilizar el hardware.

**Si la memoria falla con XMP y pasa sin él**, no tienes que renunciar a la velocidad: sube un paso el voltaje de la memoria (DDR4: 1,35 → 1,37-1,40 V; DDR5: 1,25/1,35 → +0,02-0,05 V), o el del controlador (VDDIO/VSOC en AMD, VCCSA en Intel, dentro de los límites que el fabricante indique), o baja la frecuencia un escalón (6000 → 5600). Repite la prueba de una hora cada vez. Dos módulos de 16 GB a 6000 estables valen más que cuatro a 6400 que no lo son.

Un último detalle que confunde a muchos: **cuatro módulos** en una placa de escritorio con DDR5 raramente son estables a la velocidad anunciada para dos (el controlador está limitado a 3600-5200 en configuración de 2 módulos por canal según la CPU). Si tienes cuatro, prueba con dos: si se estabiliza, la respuesta es dos módulos más grandes, no «memoria defectuosa».""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "My laptop battery went from 8 hours to 3 in a year. Is it the battery or software? How do I tell, and is there anything I can do about it?"},
            {
                "role": "assistant",
                "content": """Three hours from eight in a year is more than normal wear, so it is probably both: some genuine battery degradation plus something consuming power that did not before. The two are easy to separate because the battery reports its own health, and the power consumption is measurable directly.

**1. Battery health: capacity now vs. design.**

```bash
# Linux
upower -i $(upower -e | grep BAT) | grep -E 'energy-full|energy-full-design|capacity|cycle'
cat /sys/class/power_supply/BAT0/cycle_count
```

```powershell
# Windows: generates an HTML report with design capacity, full charge capacity, cycle count and usage history
powercfg /batteryreport /output "$env:USERPROFILE\\Desktop\\battery.html"
```

macOS: System Settings → Battery → Battery Health, or `system_profiler SPPowerDataType`.

Read **full charge capacity / design capacity**. A healthy one-year-old battery is at 90-95 %. At 80 % the battery alone explains losing about a fifth of the runtime, not more than half. If you see 60-70 % after one year with a low cycle count (< 300), the battery is defective or was kept hot and full; most makers replace under warranty below 80 % in the first year. The Windows report also has a **usage history** table: compare "active runtime at full charge" month by month to see when the drop happened. A sudden step down on a specific month points to software (an update, a new program), a steady slide to the battery.

**2. Power draw: what the machine actually uses now.**

```bash
# Linux, on battery, idle with screen at your usual brightness
cat /sys/class/power_supply/BAT0/power_now      # microwatts; or use powertop
sudo powertop                                   # tab "Overview": top consumers; tab "Tunables"
```

```powershell
# Windows: live power use per process
powercfg /energy /output "$env:USERPROFILE\\Desktop\\energy.html" /duration 60   # 60 s trace; look for "Platform Power Management Capabilities" and processes preventing idle
# Task Manager → Processes → add the "Power usage" and "Power usage trend" columns
```

Idle targets for a modern thin laptop at ~40 % brightness: **4-7 W**. Light browsing: 8-12 W. If idle is 12-15 W, something is keeping the CPU awake. At 8 W a 60 Wh battery gives 7.5 h; at 15 W, 4 h: that difference alone is your symptom.

**Common culprits**, each with a check:

- **Screen brightness** got reset higher by an update or auto-brightness disabled. It is often 30-40 % of total draw at full brightness.
- **A process that never idles**: browsers with many tabs (especially with video or WebGL ads), cloud sync clients re-indexing, Teams/Slack/Discord, an antivirus scan, a crashed updater. Task Manager power columns or `powertop` show it. `powercfg /requests` on Windows lists what is blocking sleep.
- **Windows "Modern Standby" draining while closed**: the laptop stays half awake in the bag. The battery report's "Battery usage" table shows drain during "suspended" periods; if large, disable network during standby (`powercfg /setdcvalueindex SCHEME_CURRENT SUB_NONE CONNECTIVITYINSTANDBY 0`) or use hibernate after 30 min on battery.
- **The discrete GPU staying on** (NVIDIA/AMD laptops): check in Task Manager → Performance → GPU 1 utilization at idle; Optimus settings or a stuck external-display setting. Linux: `cat /sys/bus/pci/devices/<gpu>/power/runtime_status` should say `suspended` at idle.
- **Wi-Fi power saving off, Bluetooth scanning**, or a USB device drawing power (an external SSD, an RGB mouse) through a hub.
- **Linux specifics**: no `tlp` or `power-profiles-daemon` installed, `powertop --auto-tune` not applied, a kernel regression after an update (compare with a live USB of the same distro: if idle draw is much lower there, it is configuration or a driver).
- **Thermal paste/dust** making fans run and CPU stay at higher voltage: fans audibly spinning at idle is the tell.

**3. What you can do about the battery itself.** Lithium cells age with **time at high charge and high temperature**, not only with cycles. To slow it down from here: if the maker's software or firmware offers a **charge limit** (Lenovo Vantage "Conservation mode", Dell "Primarily AC", ASUS "Maximum lifespan 60/80 %", Apple "Optimized charging", Linux `tlp` with `STOP_CHARGE_THRESH_BAT0=80`), set it to 80 % while docked; avoid leaving it at 100 % and hot in a bag; and do not store it empty. None of that recovers lost capacity. Calibration (full discharge then full charge) only fixes the **gauge** reading, not the cells; do it once if the percentage jumps around.

**4. Replacement**: when health is under ~70 % or runtime no longer fits your day. Many "non-replaceable" batteries are a few screws and a connector; check the model's service manual or iFixit. Buy the OEM part number (on the battery label) or a reputable third party with real cell capacity, not a 20 € listing claiming higher Wh than the original.

Order to work through it: battery report first (ten seconds, tells you how much is the battery), then idle power at a known brightness (tells you how much is software), then the per-process list. Usually it ends with one browser extension or one sync client, plus a battery at 85 % that was never the main story.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué pasta térmica y cómo se aplica? ¿Merece la pena el metal líquido o las almohadillas de grafeno?"},
            {
                "role": "assistant",
                "content": """Para una CPU de escritorio con un buen disipador, **cualquier pasta no conductora de gama media o alta** (Arctic MX-4/MX-6, Noctua NT-H1/H2, Thermal Grizzly Kryonaut, Thermalright TF7) da resultados dentro de 2-3 °C unas de otras; lo que separa un montaje bueno de uno malo es la **aplicación y la presión de montaje**, no la marca. Las diferencias entre pastas se exageran en las reseñas porque miden con cargas y diferenciales extremos.

**Cómo aplicar bien** (CPU de escritorio con IHS, el metal que ves):

1. Limpia ambas superficies con alcohol isopropílico ≥ 90 % y un paño sin pelusa hasta que no quede resto. La pasta antigua seca es un aislante.
2. Cantidad: para una CPU cuadrada (Intel LGA1700 es alargada, AMD AM5 cuadrada con el IHS en forma de pulpo) **un guisante de 4-5 mm** en el centro, o **una línea** de 3-4 cm en el eje largo para LGA1700 y para Threadripper/Xeon una X o cinco puntos. El objetivo es que al apretar cubra el 80-100 % del IHS con una capa fina; **sobra que salga un poco por los bordes** si es no conductora; **falta** si al desmontar ves zonas secas sobre los núcleos. Extender con una tarjeta deja burbujas de aire y no es mejor; el método del punto deja que la presión expulse el aire hacia fuera.
3. Montaje: baja el disipador recto, sin deslizarlo, y aprieta los tornillos **en cruz, media vuelta cada uno**, hasta el tope del mecanismo (los disipadores modernos tienen tope de presión; los antiguos con tuercas, apretar hasta firme sin forzar).
4. **No desmontes «para ver»**: cada desmontaje obliga a limpiar y aplicar de nuevo. Comprueba con temperaturas.
5. Sin **curado** de horas ni «rodaje»: con las pastas actuales la temperatura del primer minuto es la definitiva (±1 °C).

Vida útil: 3-5 años en escritorio para pastas de calidad; las baratas con base de silicona se secan en 1-2 años (el síntoma es la temperatura que sube lentamente mes a mes). En portátiles con pasta de fábrica, 2-4 años.

**Metal líquido** (Thermal Grizzly Conductonaut, galio-indio): conduce el calor **10 veces mejor** que la pasta y baja 5-15 °C respecto a una pasta buena... en el único sitio donde el contacto es el cuello: **entre el *die* y el IHS** (*delid*, quitar la tapa de la CPU) o en **portátiles** con disipador directamente sobre el chip desnudo y poco margen térmico. Entre el IHS y un disipador de escritorio, baja 1-3 °C, no más, porque ahí el cuello no es la interfaz. Sus problemas son reales: **es conductor eléctrico** (una gota que caiga en los componentes alrededor del zócalo cortocircuita; hay que proteger con barniz o cinta); **ataca el aluminio** (destruye una base de aluminio en semanas: solo con bases de cobre o níquel); con **níquel** se forma una capa que lo «seca» y pide reaplicar al año; en portátiles **migra** con las vibraciones y la gravedad si no se contiene con una barrera (espuma o esmalte). Reservado a quien sabe lo que hace y necesita esos grados; para una torre normal, no.

**Almohadillas de grafeno / grafito** (Thermal Grizzly KryoSheet, Innovation Cooling Graphite Pad): rendimiento cercano a una pasta buena (1-3 °C peor que una pasta top, al nivel de una pasta media), con la ventaja de que **no se secan nunca** y se pueden desmontar y remontar decenas de veces. Inconvenientes: son **eléctricamente conductoras** (cuidado con los condensadores SMD alrededor del *die* en gráficas y portátiles), necesitan presión alta y superficies planas para rendir, y en IHS cóncavos o disipadores con base muy convexa rinden peor que la pasta. Buenas en gráficas (donde la pasta se degrada rápido por los ciclos térmicos) y en equipos que se abren a menudo; en una CPU de escritorio, una pasta normal es igual de buena y más barata.

**Pastas con cambio de fase** (PTM7950 de Honeywell, lo que usan muchas gráficas y portátiles de fábrica ahora): sólidas en frío, se funden a 45 °C y rellenan perfectamente; **no se secan ni se bombean** fuera de la interfaz con los ciclos térmicos (el problema típico de las gráficas tras un año). En portátiles y gráficas es la mejor relación resultado/duración hoy; en escritorio, equivalente a una pasta buena pero con vida de 5+ años. Es una lámina que se corta y se coloca; se aplica frío (meter en la nevera 10 minutos facilita quitar el film).

Recomendación corta: torre de escritorio → pasta buena no conductora, bien aplicada; gráfica o portátil que vas a repastar → PTM7950; *delid* o portátil extremo con conocimiento → metal líquido con barrera; equipo de pruebas que abres cada semana → almohadilla de grafito.

Verificación: la temperatura en reposo apenas cambia con la pasta; compara **el delta bajo carga** (temperatura CPU menos ambiente, con `stress-ng` o Cinebench 10 minutos) antes y después. Una buena interfaz en una torre con disipador de 150-200 W da deltas de 50-65 °C a plena carga en una CPU de 200 W; si tras repastar el delta no mejora y la pasta estaba seca, revisa la presión de montaje antes de culpar a la pasta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Quiero montar un NAS casero con discos. ¿Qué discos, cuántos, qué RAID, y qué errores típicos debo evitar?"},
            {
                "role": "assistant",
                "content": """Un NAS casero bien planteado para datos que importan: **cuatro discos CMR de clase NAS, en RAID 6 o RAIDZ2 (dos de paridad), con ECC si el presupuesto lo permite, y una copia de seguridad fuera del NAS**. La última parte es la que casi todos se saltan y la que de verdad protege los datos.

**Discos**

- **CMR, no SMR.** Los discos SMR (*shingled*) escriben solapando pistas; en escritura aleatoria sostenida (reconstruir un RAID, por ejemplo) caen a 10-30 MB/s y algunos controladores los expulsan por *timeout*. Los fabricantes los han colado en gamas de consumo y hasta en alguna NAS (WD Red de 2-6 TB en 2020). Comprueba el modelo exacto en las tablas públicas de CMR/SMR de cada fabricante antes de comprar. Los **WD Red Plus / Pro, Seagate IronWolf / IronWolf Pro, Toshiba N300** son CMR.
- **Clase NAS** por tres cosas: *TLER/ERC* (el disco deja de reintentar un sector malo a los 7 s y se lo dice al RAID, en vez de colgarse 2 minutos y que el RAID lo dé por muerto), tolerancia a vibración de los discos vecinos, y garantía de 3-5 años.
- **Mezcla modelos o lotes**: cuatro discos idénticos comprados el mismo día fallan correlacionados. Dos de un fabricante y dos de otro, o compras separadas unas semanas, reducen el riesgo de perder dos durante una reconstrucción.
- **Tamaño**: con discos grandes (16-20 TB) la reconstrucción tarda 1-2 días a plena carga; ese tiempo es la ventana de riesgo. Por eso dos paridades a partir de 8-10 TB por disco.
- **SSD para caché** solo si tienes una razón concreta (metadatos de muchos archivos pequeños, máquinas virtuales); para medios y copias no aporta.

**Cuántos y qué RAID**

| Discos | Opción | Capacidad útil | Tolera | Para |
|---|---|---|---|---|
| 2 | RAID 1 / mirror | 1× | 1 fallo | NAS pequeño, simple |
| 3 | RAID 5 / RAIDZ1 | 2× | 1 fallo | solo con discos ≤ 4 TB y copia externa |
| 4 | **RAID 6 / RAIDZ2** | 2× | 2 fallos | el punto dulce doméstico |
| 4 | RAID 10 / 2 mirrors | 2× | 1 por par | rendimiento, expansión por pares |
| 6-8 | RAIDZ2 | 4-6× | 2 fallos | a partir de aquí ya es un servidor |

RAID 5 con discos grandes es la combinación que más datos ha perdido: un segundo fallo o un sector ilegible (URE) **durante la reconstrucción** y se va todo. Con 4 discos de 8+ TB, dos paridades.

**Sistema**: **ZFS** (TrueNAS SCALE, o Debian/Ubuntu con OpenZFS) es la opción más sólida para un NAS casero: sumas de verificación de todos los datos (detecta y repara corrupción silenciosa con la redundancia), *snapshots* baratos (recuperar la versión de ayer de un archivo o de todo tras un ransomware), compresión transparente, `zfs send` para replicar a otro sitio. Alternativa más flexible para añadir discos de uno en uno: **mdadm + ext4/XFS**, o **Btrfs** en RAID1/RAID10 (no RAID5/6 de Btrfs). Synology/QNAP si prefieres aparato cerrado: SHR de Synology es mdadm+LVM por debajo y funciona bien.

**Memoria ECC**: ZFS no la exige, pero cualquier sistema de archivos escribe lo que hay en RAM; un bit erróneo antes de calcular la suma se guarda «correcto». En un NAS que va a guardar años de datos, 16 GB ECC con una placa que la active de verdad es un sobrecoste pequeño. Si no la tienes, no es motivo para no usar ZFS: sigue siendo mejor que las alternativas sin ella.

**Errores típicos, en orden de daño:**

1. **Creer que el RAID es la copia de seguridad.** El RAID protege de un disco roto. No protege de borrar la carpeta equivocada, de un ransomware, de un rayo, de un robo, de un controlador que escribe basura en todos los discos, ni de un fallo del propio NAS. Regla **3-2-1**: tres copias, dos medios, una fuera de casa. Mínimo: un disco USB externo con copia semanal que vive en otro sitio, o replicación cifrada a un servicio o a un segundo NAS en casa de alguien de confianza (`zfs send | ssh`, `restic`, `borg`, `rclone` a un almacenamiento de objetos).
2. **No hacer *scrubs*.** Un *scrub* mensual (`zpool scrub`, `echo check > /sys/block/md0/md/sync_action`) lee todo y encuentra sectores ilegibles **mientras todavía hay redundancia** para repararlos. Sin *scrubs*, el sector malo se descubre durante una reconstrucción, cuando ya no la hay.
3. **No monitorizar SMART ni avisos.** `smartd` con correo o notificación, alertas de ZFS/mdadm por correo: un disco degradado durante tres meses sin que nadie lo sepa es la crónica de la pérdida de datos. Mira `Reallocated_Sector_Ct`, `Current_Pending_Sector`, `Offline_Uncorrectable`: cualquier aumento y el disco se cambia.
4. **Fuente y alimentación justas**: cuatro discos arrancando a la vez son 8-10 A a 12 V un instante; una fuente mala da fallos «aleatorios» de discos. Un **SAI** pequeño con apagado automático (NUT/apcupsd) evita la corrupción por corte.
5. **Refrigeración**: discos a 50 °C+ fallan más; 30-40 °C en carga es el objetivo. Caja con ventilador delante de los discos.
6. **Llenarlo al 100 %**: ZFS y Btrfs rinden mal y pueden quedarse sin espacio para metadatos por encima del 85-90 %. Pon una cuota o compra con margen.
7. **Expandir mal**: con RAIDZ no se puede añadir un disco a un vdev existente hasta OpenZFS 2.3 (ya posible, pero lento y con capacidad no óptima para datos antiguos); planifica el tamaño final desde el principio o usa mirrors por pares, que crecen cómodamente.

**Comprobaciones antes de confiarle datos**: `badblocks -wsv` (destructivo, 1-2 días por disco) o al menos un SMART *long test* sobre cada disco nuevo antes de meterlo en el RAID (los fallos infantiles aparecen en las primeras 100 horas); una prueba de **restauración real** desde la copia externa; y simular un fallo (sacar un disco con el sistema encendido, mirar que avisa, meterlo y ver que reconstruye) antes de que ocurra de verdad.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Por qué mi monitor 144 Hz va a 60 Hz y cómo sé qué cable necesito para 4K 144 Hz con HDR?"},
            {
                "role": "assistant",
                "content": """Lo primero: casi todos los monitores de alta frecuencia **arrancan a 60 Hz** hasta que se lo cambias en el sistema operativo, aunque el monitor y el cable lo soporten. Windows: Configuración → Sistema → Pantalla → Pantalla avanzada → «Elegir una frecuencia de actualización». Linux: en el panel de pantallas de GNOME/KDE, o `xrandr --output DP-1 --mode 2560x1440 --rate 144` en X11; en Wayland, el ajuste del escritorio. Si ahí no aparece 144 Hz, entonces sí es el cable, el puerto o la configuración, y ahí entran los números.

**Cuánto ancho de banda hace falta.** La fórmula aproximada: píxeles horizontales × verticales × Hz × bits por píxel × ~1,2 de margen de temporización (*blanking*), y luego el enlace debe tener ese caudal **útil** (ya descontada la codificación):

| Modo | Bits de color | Ancho necesario (aprox.) |
|---|---|---|
| 1440p 144 Hz | 8 bpc (24 bits) | ~15 Gb/s |
| 1440p 240 Hz | 8 bpc | ~25 Gb/s |
| 4K 60 Hz | 8 bpc | ~14 Gb/s |
| 4K 120 Hz | 8 bpc | ~28 Gb/s |
| **4K 144 Hz HDR** | **10 bpc (30 bits)** | **~40 Gb/s** sin compresión |
| 4K 144 Hz HDR con DSC | 10 bpc | ~13-20 Gb/s (DSC comprime ~3:1 sin pérdida visible) |

**Qué da cada conexión (caudal útil):**

| Conexión | Útil | 4K 144 HDR |
|---|---|---|
| HDMI 1.4 | ~8,2 Gb/s | no (4K 30 Hz máx.) |
| HDMI 2.0 | ~14,4 Gb/s | no (4K 60 8 bpc; 4K 60 HDR con 4:2:2) |
| **HDMI 2.1** (FRL 48 Gb/s) | ~42 Gb/s | **sí**, sin DSC; con DSC hasta 4K 240 |
| DisplayPort 1.2 (HBR2) | ~17,3 Gb/s | no (4K 60 8 bpc) |
| **DisplayPort 1.4** (HBR3) | ~25,9 Gb/s | **solo con DSC** (y la mayoría de monitores 4K 144 lo usan) |
| DisplayPort 2.1 UHBR13.5 / UHBR20 | ~52 / ~77 Gb/s | sí, sin DSC, de sobra |
| USB-C con DP Alt Mode | igual que el DP que lleve por dentro (normalmente DP 1.4 con 4 líneas, o 2 líneas si comparte con USB 3 → la mitad) | según |
| Thunderbolt 3/4 | DP 1.4 ×2 flujos | sí, con DSC |

Para 4K 144 Hz HDR necesitas: **HDMI 2.1 o DisplayPort 1.4 con DSC (o DP 2.1)** en los **tres** eslabones: puerto de la gráfica, cable, y puerto del monitor. Una gráfica de 2020 en adelante (RTX 30/40/50, RX 6000/7000/9000) tiene HDMI 2.1 y DP 1.4 con DSC; las anteriores (GTX 10/16, RTX 20, RX 5000) tienen DP 1.4 con DSC pero HDMI 2.0, así que ahí ve por DisplayPort. Y la salida de una placa con gráficos integrados suele ser HDMI 2.0 o DP 1.2: ahí 4K 144 no es posible.

**El cable es donde más se engaña:**

- HDMI: busca la certificación **«Ultra High Speed»** (48 Gb/s), con el holograma y el código QR de la HDMI Licensing. «High Speed» es 2.0 (18 Gb/s brutos) y no sirve. Longitud: hasta 2-3 m pasivo; para más, activo o fibra óptica.
- DisplayPort: certificación **VESA DP8K** (HBR3) o **DP40/DP80** (UHBR). Cables «DisplayPort 1.4» sin certificar a menudo no pasan HBR3 a 2 m y dan parpadeos o se caen a HBR2 (y el monitor se queda en 60 Hz o pierde HDR). Hasta 2 m pasivo para HBR3; 1 m es más seguro para UHBR.
- USB-C: debe ser **«USB4 / Thunderbolt» o marcado para DP Alt Mode 4 líneas**; un cable de carga no lleva las líneas de alta velocidad.

**Si ya tienes todo y sigue a 60 Hz** o aparece y desaparece la señal:

1. En el menú del **monitor**, busca «DisplayPort 1.4 / 1.2» o «HDMI 2.1 / 2.0» o «DSC»: muchos vienen en el modo antiguo por compatibilidad y hay que activar el nuevo a mano.
2. En el panel de la gráfica (NVIDIA/AMD), la **profundidad de color** y el **formato**: 10 bpc RGB 4:4:4 para HDR; si el enlace no da, la gráfica cae a 4:2:2 o 8 bpc en silencio. En Windows, activa HDR en Configuración → Pantalla y mira la frecuencia y el formato que quedan.
3. **Dos monitores** por DP 1.4 en modo MST o por un dock USB-C comparten el enlace: 4K 144 en uno ya se lleva casi todo.
4. Cambia el cable por uno certificado antes de buscar más: es la causa en la mayoría de casos de «parpadea a 144 pero no a 120».

Verificación: en Windows, `Configuración → Pantalla avanzada` muestra la frecuencia, resolución, profundidad de bits y formato activos; en Linux, `xrandr --verbose | grep -A5 DP-1` muestra el modo actual, y `cat /sys/class/drm/card*-DP-1/modes` los modos que el monitor anuncia por EDID. Si 3840x2160 a 144 no aparece en la lista de modos del EDID, el monitor no lo anuncia por ese puerto o en ese modo del menú, y no es cuestión de cable.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi PC tarda 3 minutos en pasar el logo de la placa antes de que empiece a cargar el sistema. El sistema arranca rápido después. ¿Qué pasa en esos 3 minutos?"},
            {
                "role": "assistant",
                "content": """Tres minutos en el logo son tres minutos de **POST**: el firmware inicializando hardware antes de pasar el control al cargador. El sistema operativo no interviene. Las causas en orden de frecuencia:

**1. Entrenamiento de memoria en cada arranque.** Con DDR5 (y algunos sistemas DDR4 con XMP agresivo), el firmware **entrena** la memoria (ajusta temporizaciones por línea) en el primer arranque, y guarda el resultado para no repetirlo. Si no consigue guardarlo o decide reentrenar siempre, tienes 1-3 minutos de logo con el LED de DRAM encendido. Activar en el firmware **«Memory Context Restore»** y **«Power Down Enable»** (AMD AM5) o el equivalente en Intel («MRC Fast Boot», «Memory Training Fast Boot») hace que reutilice el entrenamiento guardado: pasa a 10-20 s. Si al activarlos el sistema se vuelve inestable, el perfil XMP/EXPO está justo y el reentrenamiento estaba «salvándote» cada vez: baja un escalón o actualiza el firmware (los primeros firmwares AM5 tardaban eternidades por esto y los de 2023-2024 lo arreglaron).

**2. Un dispositivo de almacenamiento que no responde.** Un disco duro muriendo, un SSD con firmware roto o un lector de tarjetas USB extraño hacen que el firmware espere su *timeout* (30-60 s cada uno) al enumerar. Prueba: desconecta todo lo que no sea el disco del sistema (otros discos, USB, lectores de tarjetas, hubs) y arranca. Si pasa a 10 segundos, vuelve a conectar de uno en uno. Un HDD externo USB sin alimentación suficiente es un clásico.

**3. Enumeración de arranque por red o controladoras adicionales.** Opción «**Network Stack**» / «PXE boot» activada: el firmware carga la pila de red e intenta un DHCP, 30-60 s. Desactívala si no arrancas por red. Lo mismo con una **controladora RAID/SAS** o una tarjeta de red de servidor en una ranura PCIe: su propio firmware (*Option ROM*) hace su POST y escanea discos; se puede desactivar el *Option ROM* de la ranura en el firmware si no arrancas desde esa tarjeta.

**4. CSM / modo Legacy activado** junto con UEFI: el firmware inicializa dos caminos y carga las *Option ROM* legacy de la gráfica y las controladoras. Si todos tus sistemas son UEFI (GPT), desactiva **CSM** y activa **Fast Boot** (que omite la inicialización completa de USB y la comprobación de dispositivos no necesarios; ten en cuenta que con Fast Boot a veces no puedes entrar al firmware con el teclado USB: entra desde el sistema con «reiniciar en configuración de firmware» o manteniendo el botón de encendido).

**5. Periférico USB problemático.** Un teclado o ratón con un controlador USB barato, un hub con muchos dispositivos, un adaptador Bluetooth: el firmware se queda enumerando. Con uno a uno se encuentra.

**6. Un error que el firmware reintenta**: una CMOS con configuración corrupta, una pila CR2032 agotada (síntomas: fecha reseteada, mensaje «CMOS checksum error» o ajustes que no se guardan): el firmware carga valores por defecto y reentrena. Cambia la pila (3 €) y vuelve a configurar.

**7. Hardware degradado**: una gráfica cuyo firmware tarda en responder, una placa con un condensador en mal estado en la zona de VRM que hace que el firmware falle y reintente el arranque silenciosamente (a veces se ve como «arranca dos veces»: los ventiladores giran, paran, giran de nuevo). Esto último en AM5 es **normal si cambiaste algo de memoria** y no normal si pasa cada día.

**Cómo acotar en orden**, cada prueba un reinicio:

```
1. Firmware → Memory Context Restore + Power Down Enable (AMD) / MRC Fast Boot (Intel) → ON
2. Firmware → Network Stack OFF, CSM OFF, Fast Boot ON
3. Desconectar todo USB salvo teclado; todo almacenamiento salvo disco del sistema
4. Pila CR2032 nueva si el equipo tiene más de 3-4 años o la fecha se resetea
5. Actualizar firmware de la placa (BIOS) a la última versión estable
```

Y mide: en Linux, `systemd-analyze` muestra la primera línea `Startup finished in 2min 45.123s (firmware) + 3.4s (loader) + ...`: el tiempo de **firmware** lo mide el propio UEFI y te dice exactamente cuánto es POST frente a cargador y kernel. Con eso puedes comprobar cada cambio con un número en lugar de con un cronómetro. En Windows, el Visor de eventos → Registros de aplicaciones → Microsoft → Windows → Diagnostics-Performance → Operational, evento 100, tiene «BootTime» y los desgloses, pero el firmware no aparece: para eso, cronómetro o la misma línea de `systemd-analyze` desde un USB vivo (que mide el mismo firmware).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un SAI y cuál necesito para un PC de trabajo y un pequeño servidor? ¿Online, line-interactive, qué potencia, y cómo hago que apague el sistema solo?"},
            {
                "role": "assistant",
                "content": """Un **SAI** (UPS) es una batería con un inversor entre el enchufe y tus equipos: cuando falla la red, los mantiene encendidos unos minutos para que se apaguen bien, y mientras hay red filtra picos y, según el tipo, corrige la tensión. Para un PC de trabajo y un servidor pequeño, lo adecuado es un **line-interactive con salida de onda senoidal pura, de 1000-1500 VA**, con puerto USB para que el sistema se apague solo.

**Tipos:**

- **Offline / standby**: enchufe directo a la red; cuando falla, conmuta a batería en 5-10 ms. Barato (60-100 €), onda **escalonada** en batería. Vale para un router y un ordenador con fuente tolerante; **no** para fuentes con PFC activo de calidad (las de cualquier PC moderno) que a veces se apagan o hacen ruido con onda escalonada.
- **Line-interactive**: igual pero con un **autotransformador (AVR)** que corrige subidas y bajadas de tensión sin pasar a batería, y los buenos tienen **salida senoidal pura**. Es el punto dulce doméstico y de pequeña oficina: 150-350 € para 1000-1500 VA. Conmutación 2-6 ms, que cualquier fuente ATX aguanta (la norma exige 16-17 ms de *hold-up*).
- **Online / doble conversión**: la carga siempre se alimenta desde el inversor, 0 ms de conmutación, tensión y frecuencia perfectas, aisla totalmente de la red. Para equipo médico, servidores críticos o redes eléctricas muy malas. Más caro, más ruido (ventilador siempre), 10-15 % de pérdidas. Para tu caso, excesivo.

**Potencia**: dos números, **VA** y **W**; el que importa para no sobrecargar es el de **W** (los fabricantes anuncian VA porque es mayor; el factor de potencia suele ser 0,6-0,9). Suma el consumo real de lo que vas a enchufar:

| Equipo | Consumo típico en carga |
|---|---|
| PC de trabajo (CPU 100 W + gráfica media) | 250-400 W |
| Servidor pequeño (NAS/mini-PC con 4 discos) | 50-100 W |
| Monitor 27" | 30-50 W |
| Router + switch + ONT | 20-30 W |
| **Total** | **~400-550 W** |

Elige un SAI cuyo **W nominal sea 1,3-1,5× tu carga** (para que la batería dure lo razonable y haya margen): 1000 VA / 600 W es justo; **1500 VA / 900-1000 W** es cómodo. Con 500 W de carga en un 1500 VA tendrás **8-15 minutos**; suficiente para que todo se apague ordenadamente. Si quieres «seguir trabajando una hora» necesitas 3000 VA o baterías externas, y es otro presupuesto.

Mide el consumo real con un medidor de enchufe antes de comprar; la mayoría sobreestima mucho.

**Apagado automático**: es la razón de comprarlo. Sin esto, cuando la batería se agota los equipos se apagan de golpe igual que sin SAI, solo que 10 minutos después.

- El SAI va al **servidor** por USB (casi todos los SAI de 1000+ VA de APC, Eaton, CyberPower, Salicru tienen puerto USB con protocolo HID estándar).
- En el servidor, **NUT** (Network UPS Tools) en Linux:

```bash
sudo apt install nut
sudo nut-scanner -U                    # detecta el SAI y te da el bloque [ups] para /etc/nut/ups.conf
# /etc/nut/ups.conf
[sai]
    driver = usbhid-ups
    port = auto
    desc = "Line-interactive 1500"
# /etc/nut/nut.conf → MODE=netserver
# /etc/nut/upsd.users → un usuario con upsmon primary
# /etc/nut/upsmon.conf → MONITOR sai@localhost 1 usuario clave primary
sudo systemctl enable --now nut-server nut-monitor
upsc sai                               # battery.charge, battery.runtime, ups.status (OL = red, OB = batería, LB = batería baja)
```

NUT apaga el servidor cuando el SAI reporta **batería baja** (y puede ordenar al SAI que se apague después, para que al volver la luz rearranque todo: `upsmon` lo hace con `upsdrvctl shutdown`). Configura en el firmware del servidor «**Restore on AC Power Loss: Power On**» para que arranque solo cuando vuelve la red.

- El **PC de trabajo** puede ser **cliente NUT** del servidor por red (`MONITOR sai@servidor 1 usuario clave secondary`), o en Windows usar el software del fabricante (PowerChute, Eaton IPP, PowerPanel) o **WinNUT**. Así un solo SAI apaga todos los equipos ordenadamente. Apaga antes el PC (menos crítico) y el servidor al final, ajustando los umbrales.
- **Prueba el apagado real**: con todo configurado, desenchufa el SAI de la pared con los equipos encendidos y observa: aviso en el servidor (`upsc` cambia a `OB`), minutos después `LB` y apagado ordenado, y rearranque al enchufar. Repite cada 6 meses; es también la prueba de que la batería sigue aguantando.

**Mantenimiento**: las baterías de plomo duran **3-5 años**; el SAI avisa (o `upsc` muestra `battery.charge` que ya no llega al 100 % o `battery.runtime` que cae). Son reemplazables y baratas (30-60 €). Un SAI con batería agotada protege de nada. Y evita enchufarle **impresoras láser** (picos de 1000 W del fusor que lo sobrecargan) o calefactores.

**Marcas y gamas que funcionan bien con NUT y sin sorpresas**: APC Back-UPS Pro (BR1500G, senoidal) y Smart-UPS, Eaton 5E (escalonada, barata) / 5P (senoidal), CyberPower CP1500EPFCLCD (senoidal, buena relación), Salicru SPS Advance/One. Lee en la ficha «onda senoidal pura» y «puerto USB HID»; con esos dos requisitos y 1500 VA, cualquiera de ellas cumple.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diagnostico un portátil que se apaga con la batería al 30-40 % y qué significa que una batería 'tenga celdas desequilibradas'?"},
                {
                "role": "assistant",
                "content": """Apagarse con el indicador al 30-40 % quiere decir que **el medidor cree que queda carga y las celdas no la tienen**: la tensión de alguna celda cae por debajo del umbral de corte bajo carga, la electrónica de la batería (BMS) corta por protección, y el portátil muere sin aviso como si lo desenchufaras. Hay tres explicaciones, de la más benigna a la más seria:

**1. Medidor descalibrado.** La batería estima el porcentaje contando la carga que entra y sale (culombimetría) y corrige en los extremos. Si lleva meses sin ver un ciclo completo, la estimación se desvía y marca más de lo real. Síntoma: el porcentaje baja de forma irregular, salta de 40 a 10, o el apagado ocurre siempre en torno al mismo valor. Arreglo: **un ciclo de calibración**: carga al 100 %, deja enchufado 2 horas más, desenchufa y úsalo hasta que se apague solo (desactiva la hibernación automática o pon el umbral crítico al 1-2 % para que llegue), déjalo 3-5 horas apagado, carga al 100 % sin interrupción. Algunos fabricantes tienen la rutina en su software (Lenovo Vantage «Gauge reset», Dell Power Manager). Si tras calibrar sigue apagándose al 30 %, no era el medidor.

**2. Celdas desequilibradas.** Una batería de portátil son 3-4 celdas (o grupos) en serie, cada una de 3,0-4,2 V. La carga se corta cuando la **suma** llega a la tensión máxima; la descarga se corta cuando **cualquier** celda llega a la mínima. Si una celda ha envejecido más (menos capacidad) o se ha autodescargado más, al descargar llega al mínimo cuando las demás aún tienen un 30-40 %: el BMS corta por **esa** celda, y el medidor, que mira el conjunto, decía 35 %. Los BMS tienen un circuito de **balanceo pasivo** (resistencias que drenan las celdas más llenas durante la carga) pero es lento (decenas de mA) y solo actúa cerca del 100 %: si cargas siempre al 80 % o en cargas cortas, nunca balancea.

Cómo verlo: la mayoría de BMS exponen las tensiones por celda. En Linux no suelen salir por `upower`, pero `cat /sys/class/power_supply/BAT0/uevent` da la tensión total; para celdas individuales, herramientas del fabricante (Lenovo/Dell en Windows) o **BatteryInfoView** (Nirsoft) muestran a veces «Cell voltages». Lo que delata el desequilibrio: con la batería al «40 %», una tensión total **más baja** de lo que correspondería (para 3 celdas, 40 % ≈ 3×3,7 = 11,1 V; si ves 10,2-10,5 V, una celda está al límite) y un apagado seguido de rearranque mostrando un porcentaje distinto.

Arreglo parcial: **dejar el portátil enchufado al 100 % durante toda una noche varias veces** (12+ horas): da tiempo al balanceo pasivo para igualar las celdas. Si la celda débil es solo autodescarga, mejora bastante; si tiene menos capacidad real, el balanceo la iguala al 100 % pero vuelve a quedarse atrás al descargar. En ese caso el desequilibrio es permanente y la batería está al final de su vida aunque el «estado de salud» total diga 80 %.

**3. Resistencia interna alta / celda muerta.** Con la edad, la resistencia interna sube; bajo un pico de consumo (encender la gráfica, arrancar un compilador con todos los núcleos) la tensión cae momentáneamente por debajo del corte aunque en reposo estuviera bien. Síntoma: se apaga **justo al hacer algo pesado**, con porcentajes variables, y en reposo la batería «aguanta» horas. Un portátil que **se apaga al 70-80 % al arrancar un juego** es esto. Sin arreglo: sustitución.

**Cómo distinguirlos en una tarde:**

| Prueba | Medidor descalibrado | Desequilibrio | Resistencia alta |
|---|---|---|---|
| Calibración completa | lo arregla | no cambia o mejora poco | no cambia |
| Noche entera al 100 % enchufado, tres veces | igual | **mejora** notablemente | igual |
| Apagado en reposo frente a en carga pesada | indistinto | en descarga normal | **solo con carga pesada** |
| Tensión total al «40 %» | normal (≈3,7 V/celda) | **baja** | normal en reposo, cae bajo carga |
| Informe de ciclos (`powercfg /batteryreport`, `upower -i`) | — | capacidad plena/diseño > 75 % | suele ir con < 70 % y muchos ciclos |

**Mientras tanto, para no perder trabajo**: sube el umbral de **acción crítica** del sistema al 35-40 % (Windows: opciones de energía avanzadas → Batería → «Nivel de batería crítico» y «Acción»: hibernar; Linux: `PercentageAction=40` en `/etc/UPower/UPower.conf`). Hiberna antes de que la celda débil corte, y tu portátil «de 40 %» se convierte en uno de 60 % útil, en vez de uno que se apaga sin avisar.

**Sustitución**: es la respuesta final en los casos 2 (permanente) y 3. Pide el número de pieza de la etiqueta de la batería; con baterías de terceros, los problemas de desequilibrio aparecen antes porque las celdas son de peor selección. Y lo que no debe hacerse: abrir el pack para «cambiar la celda mala»: las celdas sin igualar y sin el BMS reprogramado son un riesgo de incendio real, y el BMS registra el fallo y a menudo bloquea el pack de forma permanente al detectar manipulación.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué información puedo sacar de un PC desde Linux sin abrirlo (placa, RAM, ranuras, discos, firmware) antes de comprar componentes para ampliarlo?"},
            {
                "role": "assistant",
                "content": """Todo lo que necesitas para comprar bien está en tablas que el firmware y el kernel exponen. Con `sudo` y estas herramientas (`dmidecode`, `lshw`, `pciutils`, `nvme-cli`, `smartmontools`, `inxi`; casi todas vienen o se instalan en un `apt install`), en cinco minutos tienes la ficha completa.

**Resumen de un vistazo:**

```bash
sudo inxi -Fxxxz          # todo: placa, CPU, RAM, GPU, discos, red, con modelos y revisiones
```

**Placa y firmware** (para saber qué zócalo, qué chipset, si hay actualización de firmware):

```bash
sudo dmidecode -t baseboard   # Manufacturer, Product Name, Version → busca ese modelo exacto para el manual y la QVL
sudo dmidecode -t bios        # Vendor, Version, Release Date → compara con la última en la web del fabricante
sudo dmidecode -t system      # para portátiles/OEM: el modelo comercial exacto (Product Name, SKU)
[ -d /sys/firmware/efi ] && echo UEFI || echo Legacy
mokutil --sb-state            # Secure Boot
```

**Memoria** (para saber qué comprar y si cabe):

```bash
sudo dmidecode -t memory
```

Mira en «Physical Memory Array»: `Maximum Capacity` (lo que la placa admite) y `Number Of Devices` (ranuras totales). Después, un bloque «Memory Device» por ranura: las vacías dicen `Size: No Module Installed`; las ocupadas dan `Type: DDR4/DDR5`, `Speed`, `Configured Memory Speed` (la real), `Form Factor` (DIMM o SODIMM), `Manufacturer`, `Part Number` (para comprar el mismo o compatible), `Rank`, `Total Width` (72/80 = ECC activa). Con esto sabes: cuántas ranuras libres, qué tipo y velocidad, y si la RAM está soldada (`Form Factor: Row Of Chips` o sin ranuras).

**CPU** (para saber qué admite y si conviene cambiarla):

```bash
lscpu | grep -E 'Model name|Socket|Core|Thread|MHz|Flags' | head
sudo dmidecode -t processor | grep -E 'Socket|Upgrade|Version|Max Speed'   # "Upgrade: Socket AM5" / "LGA1700"
```

**Ranuras de expansión y qué hay en ellas**:

```bash
sudo dmidecode -t slot        # cada ranura: tipo (x16 PCIe 4.0, M.2...), si está "In Use" o "Available", y el bus al que corresponde
lspci -nn                     # lo que hay realmente conectado, con ID de fabricante:dispositivo
sudo lspci -vv | grep -E '^[0-9a-f]{2}:|LnkCap:|LnkSta:' | grep -B1 -A1 LnkSta   # ancho y generación negociados
```

Ojo: la tabla de `dmidecode -t slot` para M.2 es incompleta en muchas placas; el manual sigue siendo necesario para saber qué M.2 comparte líneas con qué SATA.

**Almacenamiento**:

```bash
lsblk -o NAME,SIZE,TYPE,TRAN,MODEL,SERIAL,ROTA,MOUNTPOINTS   # TRAN: sata/nvme/usb; ROTA 1 = disco mecánico
sudo nvme list                                                # NVMe: modelo, firmware, capacidad
sudo smartctl -i /dev/sda                                     # SATA: modelo, firmware, "SATA Version", "Rotation Rate" (Solid State Device o rpm)
sudo smartctl -H /dev/nvme0 && sudo smartctl -A /dev/nvme0 | grep -E 'Percentage Used|Power On|Data Units Written'   # salud
cat /sys/class/block/nvme0n1/device/transport ; cat /sys/class/nvme/nvme0/device/current_link_speed   # PCIe gen del SSD
```

**Gráfica, pantalla y salidas** (para saber si una gráfica nueva cabrá y qué salidas hay):

```bash
lspci -nn | grep -iE 'vga|3d|display'
sudo lshw -C display | grep -E 'product|width|clock|configuration'
for p in /sys/class/drm/card*-*; do echo "$p: $(cat $p/status) $(cat $p/enabled)"; done   # conectores físicos y cuáles están en uso
```

**Alimentación y refrigeración** (lo que no te dirá el software: la **potencia de la fuente** y el **tamaño de la caja**). `dmidecode -t 39` a veces lista la fuente en equipos OEM; en los montados no. Para lo demás: `sensors` da temperaturas y RPM de ventiladores, y una etiqueta en la fuente es la única fuente fiable de sus vatios. Esto sí requiere abrir o mirar la pegatina.

**Red y USB** (para docks, Wi-Fi, 2,5 GbE):

```bash
lspci -nn | grep -iE 'ethernet|network'
lsusb -t                                                        # controladores USB y velocidad de cada raíz (5000M/10000M/20000M)
sudo dmidecode -t connector | grep -E 'External Reference|Port Type' | paste - - | sort | uniq -c   # puertos externos declarados
```

**Lo que debes apuntar antes de comprar**: modelo exacto de la placa (para manual y QVL), tipo/velocidad/formato de la RAM y ranuras libres, zócalo de CPU y versión del firmware (una CPU nueva puede exigir actualizarlo **antes** de instalarla), ranuras M.2 libres y qué comparten, generación PCIe de la ranura de la gráfica, y vatios de la fuente leídos de su etiqueta. Un bloque `sudo inxi -Fxxxz` guardado en un archivo (`inxi -Fxxxz > ficha.txt`) es lo que un técnico pediría para aconsejarte, y tarda un segundo.

Si es un **portátil o un OEM** (Dell, HP, Lenovo), `dmidecode -t system` te da el modelo y número de serie o *service tag*: con eso, la web de soporte del fabricante lista exactamente las ampliaciones admitidas, el máximo de RAM, y si hay bahía M.2 o 2,5" libre, que es más fiable que deducirlo.""",
            },
        ]
    },
]
