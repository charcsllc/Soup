"""05_sistemas/04: internos de sistemas operativos (procesos, memoria, planificación, E/S, sistemas de archivos, llamadas al sistema)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "En top veo que un proceso usa 12 GB de VIRT pero solo 300 MB de RES. ¿Está gastando 12 GB o no? ¿Qué diferencia hay con SHR?"},
            {
                "role": "assistant",
                "content": """No está gastando 12 GB. `VIRT` es el **espacio de direcciones reservado**: todo lo que el proceso ha mapeado, lo haya tocado o no. `RES` es lo que de verdad está en RAM física ahora. `SHR` es la parte de `RES` que comparte con otros procesos (bibliotecas, memoria compartida, archivos mapeados).

Por qué `VIRT` se infla sin coste real:

- **`malloc` reserva, el kernel no asigna hasta que se escribe.** Reservar 10 GB con `malloc` o `mmap` cuesta nada; cada página (4 KB) se materializa en la primera escritura (*demand paging*). Java con `-Xmx8g` reserva 8 GB de golpe y los va tocando.
- **Hilos**: cada uno reserva su pila (8 MB por defecto en Linux). 200 hilos son 1,6 GB de VIRT y unos pocos KB de RES por hilo.
- **Bibliotecas compartidas mapeadas** enteras (libc, libstdc++, la JVM): se mapean completas pero solo se cargan las páginas que se ejecutan.
- **Archivos mapeados** con `mmap` (bases de datos, SQLite, LMDB): el archivo entero cuenta en VIRT; en RAM solo lo que se ha leído, y además es *page cache* que el kernel puede soltar.
- El asignador de glibc crea **arenas** por hilo de 64 MB de reserva cada una; con muchos hilos, cientos de MB de VIRT vacío.

**Lo que importa para saber si te vas a quedar sin memoria** no es `RES` tampoco, sino la memoria que *no se puede recuperar* sin matar al proceso. El desglose fino está en `/proc`:

```bash
grep -E 'VmRSS|RssAnon|RssFile|RssShmem|VmSwap' /proc/PID/status
```

- `RssAnon`: memoria anónima (heap, pilas, datos). Es la que cuesta de verdad; si hay presión, solo puede ir a swap.
- `RssFile`: páginas de archivos mapeados (binario, bibliotecas, mmap de archivos). El kernel las descarta y las relee cuando hace falta; no «cuestan» en el sentido de agotar la RAM.
- `RssShmem`: memoria compartida (tmpfs, `shm_open`, SysV). Se cuenta en cada proceso que la mapea, así que sumar `RES` de todos los procesos exagera.

Para el total honesto por proceso, la métrica es **PSS** (*proportional set size*: la compartida se reparte entre quienes la comparten) y **USS** (*unique*: lo que se liberaría si el proceso muriera):

```bash
sudo smem -P nombre_del_proceso      # columnas USS, PSS, RSS
# o sin instalar nada:
awk '/^Pss:/ {p+=$2} /^Private/ {u+=$2} END {print "PSS", p/1024, "MB · USS", u/1024, "MB"}' /proc/PID/smaps
```

Y para la máquina entera, la columna **`available`** de `free -h` es la única que responde «cuánto más puedo pedir antes de que empiece el swap»: incluye la caché recuperable y excluye lo que no.

Regla práctica para tu caso: 300 MB de RES con 12 GB de VIRT es un proceso con mucho reservado y poco usado, normal en una JVM, en Go o en cualquier cosa con muchos hilos. Preocúpate si `RssAnon` crece sin parar entre dos lecturas separadas por horas con la misma carga: eso es una fuga. `VIRT` alto y estable no significa nada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Qué diferencia hay entre un proceso zombi y uno huérfano? Tengo un contenedor que acumula zombis y acaba sin poder crear procesos."},
            {
                "role": "assistant",
                "content": """Un **huérfano** es un proceso vivo cuyo padre murió; el kernel lo reasigna a `init` (PID 1) o a un *subreaper*, y sigue funcionando sin más. Un **zombi** es un proceso que ya terminó pero cuya entrada en la tabla de procesos sigue ahí porque **su padre no ha llamado a `wait()`** para recoger su código de salida. No consume CPU ni memoria de usuario, solo un PID y unos bytes de kernel; el problema es que los PID son finitos (`/proc/sys/kernel/pid_max`, 32768 o 4194304) y al agotarse no se puede crear nada.

Aparecen en `ps` con estado `Z` y la etiqueta `<defunct>`:

```bash
ps -eo pid,ppid,stat,comm | awk '$3 ~ /^Z/'
```

La columna `ppid` dice **quién tiene la culpa**: el padre que no recoge a sus hijos. No se puede matar un zombi (ya está muerto); se arregla matando o arreglando al padre, o haciendo que algo recoja al zombi.

**Por qué pasa en contenedores:** en un contenedor, el PID 1 es tu aplicación (o un script), no `init`. Cuando un proceso intermedio muere, sus hijos huérfanos pasan a ser hijos del PID 1, y la mayoría de aplicaciones no están escritas para hacer `wait()` de hijos que no crearon. Si tu PID 1 lanza procesos (un servidor que hace `fork` para cada tarea, un script que llama a comandos externos) y no espera a todos, cada uno acaba como zombi colgando del PID 1.

**Arreglo correcto: un `init` mínimo como PID 1** que haga de *reaper*. Tres formas equivalentes:

```bash
docker run --init imagen          # Docker inyecta tini como PID 1
```

O en el Dockerfile, explícito:

```dockerfile
RUN apt-get update && apt-get install -y --no-install-recommends tini
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "servidor.py"]
```

O en Kubernetes, `shareProcessNamespace: true` en el pod hace que el PID 1 sea el `pause` de la infraestructura, que sí recoge zombis.

`tini` además reenvía señales (`SIGTERM` al parar el contenedor) al proceso hijo, cosa que un script de shell como PID 1 tampoco hace bien: un `docker stop` esperaría 10 s y mataría con `SIGKILL`.

**Si no puedes cambiar el PID 1**, en el código del padre: instalar un manejador de `SIGCHLD` que haga `waitpid(-1, WNOHANG)` en bucle, o `signal(SIGCHLD, SIG_IGN)`, que en Linux hace que los hijos se recojan solos sin dejar zombi. En Python, `subprocess.Popen` sin `.wait()`/`.communicate()` ni `.poll()` deja zombis hasta que el objeto se recolecta; usa `with subprocess.Popen(...) as p:` o `subprocess.run`. En Node, `child_process.spawn` sin escuchar el evento `'exit'`/`'close'` tiene el mismo efecto hasta que el *event loop* los recoge.

**Verificar la solución:** lanza en el contenedor algo que deje huérfanos a propósito (`sh -c 'sleep 1 & exit'` desde tu aplicación) y comprueba `ps -eo stat | grep -c Z` pasado un segundo: con `tini` debe ser 0; sin él, sube con cada ejecución.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Por qué dicen que 'fork es barato' si copia todo el proceso? Un proceso de 4 GB tarda lo mismo en hacer fork que uno de 10 MB?"},
            {
                "role": "assistant",
                "content": """Porque `fork` **no copia la memoria**: copia las **tablas de páginas** y marca todas las páginas como *copy-on-write* (COW). Padre e hijo comparten físicamente las mismas páginas; solo cuando uno de los dos **escribe** en una página, el kernel la duplica en ese momento. Un proceso que hace `fork` y enseguida `exec` apenas toca nada, así que casi no se copia nada.

Lo que sí cuesta y crece con el tamaño del proceso: recorrer y copiar las tablas de páginas. Para 4 GB con páginas de 4 KB son un millón de entradas (unos 8 MB de tablas); eso tarda **milisegundos**, no segundos, pero no es gratis. Mide:

```c
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    size_t mb = argc > 1 ? strtoul(argv[1], NULL, 10) : 10;
    char *buf = malloc(mb << 20);
    memset(buf, 1, mb << 20);               /* tocarla: si no, ni siquiera está asignada */
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    pid_t pid = fork();
    clock_gettime(CLOCK_MONOTONIC, &b);
    if (pid == 0) _exit(0);
    waitpid(pid, NULL, 0);
    printf("%zu MB: fork en %.3f ms\\n", mb, (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6);
    return 0;
}
```

Resultados típicos en un portátil: 10 MB → 0,1 ms; 4096 MB → 20-40 ms. Crece con el tamaño pero sigue siendo barato comparado con copiar 4 GB (que serían segundos).

**Dónde sí duele el COW**, y es lo que hay que saber:

1. **Un proceso grande que hace `fork` y el hijo sigue vivo escribiendo**: cada página que toque cualquiera de los dos se duplica. Redis hace exactamente esto para guardar a disco (`BGSAVE`): el hijo lee el conjunto de datos congelado mientras el padre sigue escribiendo; en un pico de escrituras la memoria puede duplicarse. Por eso Redis recomienda `vm.overcommit_memory = 1`: sin él, el kernel puede negar el `fork` de un proceso de 8 GB en una máquina con 12 GB «por si acaso» hubiera que copiarlo todo.
2. **Hilos**: `fork` solo duplica el hilo que lo llama. Si otro hilo tenía un bloqueo tomado (el del `malloc`, por ejemplo), en el hijo ese bloqueo queda tomado para siempre. Regla: tras `fork` en un programa con hilos, solo llamadas *async-signal-safe* y `exec` inmediato.
3. **Páginas enormes (THP)**: con *transparent huge pages* una página son 2 MB; el primer byte escrito copia 2 MB. Procesos con mucha memoria y escrituras dispersas tras `fork` sufren; es otra razón por la que las bases de datos piden desactivar THP.

**Alternativas cuando `fork` es demasiado:**

- `vfork` o, mejor, `posix_spawn`: para «lanzar otro programa» sin copiar tablas de páginas. glibc implementa `posix_spawn` con `clone(CLONE_VM|CLONE_VFORK)`, que comparte la memoria hasta el `exec`. Python usa `posix_spawn` o `vfork` desde 3.8/3.10 en `subprocess` cuando puede, por esto mismo.
- Preparar los trabajadores **antes** de cargar datos (*pre-fork*), que es lo que hacen gunicorn, nginx y PostgreSQL: el padre es pequeño cuando hace `fork`.

Resumen a tu pregunta: no tarda lo mismo (escala con las tablas de páginas), pero son milisegundos en ambos casos; la trampa no está en el `fork`, está en lo que se escribe después.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo un servidor con 64 GB de RAM y free dice que solo hay 2 GB libres. No hay ningún proceso grande. ¿Se está fugando memoria el kernel?"},
            {
                "role": "assistant",
                "content": """Casi seguro que no: esos 60 GB son **caché de páginas** (archivos leídos recientemente) y el kernel la usa a propósito porque la RAM vacía no sirve para nada. Mira la columna correcta:

```bash
free -h
#               total        used        free      shared  buff/cache   available
# Mem:           62Gi       4.1Gi       2.0Gi       1.0Gi        56Gi        57Gi
```

`available` (57 GB) es lo que puedes pedir sin provocar swap: el kernel soltará la caché a medida que haga falta. `free` bajo con `available` alto es un sistema sano. Si `available` fuera bajo también, entonces sí habría que buscar.

**Confirmar qué es exactamente el `buff/cache`:**

```bash
grep -E '^(Cached|Buffers|Shmem|SReclaimable|SUnreclaim|Slab|AnonPages|Mapped):' /proc/meminfo
```

- `Cached` − `Shmem`: caché de archivos descartable. Lo grande, en tu caso.
- `Shmem`: tmpfs (`/tmp`, `/dev/shm`, `/run`) y memoria compartida. **No** se descarta por presión; si es grande, algo escribió mucho en un tmpfs (`df -h -t tmpfs` lo muestra).
- `SReclaimable`: cachés del kernel que sí se liberan (dentries, inodos). `SUnreclaim`: memoria del kernel que no. Un `SUnreclaim` de varios GB creciendo con el tiempo sí sería una fuga del kernel o de un módulo; es raro y suele ser un controlador.

**Si quieres ver cómo la caché se libera** (no hace falta en producción, pero convence):

```bash
sync; echo 1 | sudo tee /proc/sys/vm/drop_caches
free -h
```

`free` subirá y, en cuanto algo lea disco, bajará otra vez. Es solo una demostración: hacerlo en producción provoca que todo relea del disco durante un rato. No es un «arreglo».

**Cuándo preocuparse de verdad**, con sus comprobaciones:

| Síntoma | Comprobación | Causa habitual |
|---|---|---|
| `available` bajo y `AnonPages` alto | `ps -eo rss,comm --sort=-rss | head` | un proceso con heap grande |
| `available` bajo y `Shmem` alto | `df -h -t tmpfs`, `ipcs -m` | tmpfs lleno, memoria compartida de una BD |
| `SUnreclaim` crece durante días | `slabtop -o -s c | head -20` | fuga en un módulo del kernel (el nombre del slab lo delata) |
| Swap en uso con `available` alto | `vmstat 1` columnas `si`/`so` a 0 | restos de un pico antiguo; no es problema si no hay actividad |

Para procesos con mucha memoria anónima, `smem` o `ps` con `rss` ordenado; para quién llenó un tmpfs, `du -sh /dev/shm /tmp /run 2>/dev/null`.

Y una regla de interpretación que ahorra alarmas falsas: en un servidor dedicado a una base de datos o a archivos, lo deseable es que `buff/cache` ocupe **toda** la RAM que la aplicación no usa. Una base de datos con sus datos en caché del sistema responde desde memoria; `free` alto significaría que acabas de reiniciar o que algo va mal. El indicador para alertas es `available` por debajo de un 10-15 % del total, o actividad de swap sostenida (`so` distinto de cero durante minutos), no `free`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de sistemas que explica internos del kernel con claridad y comprueba con comandos."},
            {"role": "user", "content": "Explícame qué hace realmente el planificador de Linux con nice y por qué poner un proceso a nice 19 no lo frena cuando la máquina está ociosa."},
            {
                "role": "assistant",
                "content": """Porque `nice` no limita el uso de CPU: fija **la proporción que recibe cuando hay competencia**. En una máquina ociosa no hay competencia, así que un proceso a `nice 19` consume el 100 % de un núcleo igual que a `nice 0`. Es lo correcto: una CPU parada no ahorra nada a nadie.

**Cómo lo implementa CFS** (el planificador de procesos normales desde 2007; en 6.6 lo sustituye EEVDF con la misma semántica de pesos):

- Cada valor de `nice` se traduce en un **peso**: `nice 0` = 1024, y cada paso multiplica o divide por aproximadamente 1,25. `nice 19` = 15, `nice -20` = 88761. La tabla es fija en el kernel (`sched_prio_to_weight`).
- Cada tarea acumula **tiempo virtual de ejecución** (`vruntime`) a un ritmo inversamente proporcional a su peso: a un proceso con peso 15 el tiempo le «cuenta» 68 veces más deprisa que a uno con peso 1024. El planificador ejecuta siempre al que tiene menor `vruntime`.
- Resultado: dos procesos compitiendo por un núcleo, uno a `nice 0` y otro a `nice 19`, reparten la CPU 1024:15, es decir, el segundo recibe el **1,5 %**. Dos a `nice 0` y `nice 5` reparten 1024:335, unos 75/25.

Compruébalo:

```bash
taskset -c 0 nice -n 0  sh -c 'while :; do :; done' &
taskset -c 0 nice -n 19 sh -c 'while :; do :; done' &
sleep 5; top -b -n1 -p $(pgrep -d, -f 'while :') | tail -2
kill %1 %2
```

Verás ~98 % y ~1,5 % mientras los dos están en el mismo núcleo. Quita el `taskset` y cada uno tendrá su núcleo y ambos irán al 100 %: eso es exactamente tu observación.

**Si lo que quieres es que un proceso no pase de cierta CPU aunque la máquina esté ociosa**, eso es una **cuota**, y se hace con cgroups, no con `nice`:

```bash
systemd-run --scope -p CPUQuota=25% comando_pesado          # para algo que lanzas ahora
# o en una unidad:
# [Service]
# CPUQuota=25%
```

`CPUQuota=25%` limita a un cuarto de núcleo por periodo (100 ms de periodo, 25 ms de ejecución) y lo frena incluso en vacío. Para «dar prioridad baja pero sin techo» en un servicio, lo equivalente moderno a `nice` es `CPUWeight=` (1 a 10000, 100 por defecto), que reparte entre cgroups con la misma lógica de pesos.

**Lo que `nice` no toca:**

- E/S a disco: tiene su propia prioridad (`ionice`, o `IOWeight=`/`IOSchedulingClass=` en systemd). Un proceso a `nice 19` que lee a toda velocidad sigue saturando el disco.
- Procesos de **tiempo real** (`SCHED_FIFO`, `SCHED_RR`): están por encima de cualquier `nice` y se gestionan con `chrt`. Un proceso FIFO que entra en bucle deja al sistema sin CPU; por eso no se da ese privilegio a cualquier cosa.
- `SCHED_IDLE` (`chrt -i 0 comando`): aún más bajo que `nice 19`, solo corre cuando nada más quiere la CPU. Para tareas de fondo que no deben notarse, es mejor que `nice 19`.

Resumen operativo: `nice`/`CPUWeight` para repartir cuando hay disputa, `CPUQuota` para poner un techo absoluto, `ionice`/`IOWeight` para el disco, y `SCHED_IDLE` para lo que debe ser invisible.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "He borrado un archivo de log de 20 GB con rm y el espacio no se libera. Entiendo lo del proceso que lo tiene abierto, pero ¿qué pasa exactamente en el sistema de archivos para que ocurra eso?"},
            {
                "role": "assistant",
                "content": """Pasa que en Unix el **nombre y los datos son cosas distintas**, con un recuento de referencias en medio.

El archivo son dos piezas:

1. El **inodo**: la estructura que contiene los metadatos (tamaño, permisos, fechas) y los punteros a los bloques de datos. Tiene un número, no un nombre.
2. Las **entradas de directorio**: pares «nombre → número de inodo». Un inodo puede tener varias (enlaces duros). El inodo lleva la cuenta de cuántas en el campo `nlink`.

Y hay una tercera referencia que no se ve en el disco: cada **descriptor abierto** por un proceso mantiene una referencia al inodo en memoria.

`rm archivo` hace la llamada `unlink()`: borra la entrada del directorio y decrementa `nlink`. El kernel solo libera los bloques cuando **`nlink` llega a 0 y no queda ningún descriptor abierto**. Si un proceso tiene el archivo abierto, se cumple lo primero pero no lo segundo: el archivo ya no tiene nombre (no aparece en `ls`, `du` no lo cuenta) pero sus bloques siguen asignados (`df` los cuenta) y el proceso sigue escribiendo en ellos felizmente.

Puedes verlo:

```bash
ls -li /var/log/app.log          # número de inodo y nlink
sudo lsof -p PID | grep app.log  # el descriptor, con la ruta
rm /var/log/app.log
sudo lsof -p PID | grep deleted  # misma entrada, ahora marcada "(deleted)"
ls -l /proc/PID/fd/              # el enlace del descriptor apunta a "/var/log/app.log (deleted)"
stat -L /proc/PID/fd/N           # Links: 0, pero Size sigue siendo 20 GB
```

De ahí los dos remedios que ya conoces: vaciar el contenido a través del descriptor (`: > /proc/PID/fd/N`, que hace `truncate` sobre el inodo, no sobre un nombre) o hacer que el proceso cierre y reabra el archivo (reiniciarlo, o enviarle la señal que use para rotar logs, `SIGHUP` o `SIGUSR1` según el programa).

**Por qué está diseñado así** y no es un error: permite patrones muy útiles. Un programa puede crear un archivo temporal, hacerle `unlink` inmediatamente y seguir usándolo; si el programa muere, el archivo desaparece solo, sin basura. `tmpfile()` de la biblioteca de C funciona exactamente así, y `O_TMPFILE` lo hace sin que el nombre exista ni un instante. También permite actualizar un binario en ejecución: `cp nuevo /usr/bin/prog` falla con «Text file busy», pero `mv nuevo /usr/bin/prog` funciona porque reemplaza el nombre y deja al proceso viejo con su inodo viejo hasta que termine.

**Windows es distinto** y de ahí la confusión frecuente: NTFS tampoco borra hasta que se cierran los identificadores, pero por defecto un archivo abierto **no se puede borrar** (`ERROR_SHARING_VIOLATION`) a menos que se haya abierto con `FILE_SHARE_DELETE`. Es la razón de los «el archivo está en uso» al desinstalar y de que tantas cosas pidan reiniciar.

Dos consecuencias prácticas más allá de los logs:

- `du` y `df` **nunca** van a coincidir exactamente en un sistema vivo, y la diferencia son archivos borrados abiertos más la reserva de root más metadatos.
- Una copia de seguridad que recorre nombres no ve esos datos; si un proceso guarda su estado en un archivo que mantiene «borrado pero abierto», no se copia nunca. Rara vez pasa a propósito; cuando pasa, es un bug.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es exactamente una llamada al sistema y por qué es 'cara'? Mi programa hace millones de write() de pocos bytes y va lento."},
            {
                "role": "assistant",
                "content": """Una llamada al sistema es la única forma que tiene un programa de usuario de pedirle algo al kernel: escribir en un archivo, enviar por red, pedir memoria, crear un hilo. El proceso coloca el número de la llamada y sus argumentos en registros, ejecuta la instrucción `syscall` (x86-64; `svc` en ARM), el procesador salta a **modo kernel** en un punto de entrada fijo, el kernel comprueba los argumentos, hace el trabajo y vuelve a modo usuario con el resultado.

Lo que cuesta no es «hacer el trabajo», es **el viaje**:

- El cambio de modo: guardar y restaurar registros, cambiar de pila, y desde 2018 las mitigaciones de Spectre/Meltdown (KPTI) que cambian tablas de páginas y vacían cachés. Entre 100 y 1000 ns por llamada, según CPU y mitigaciones. Para comparar: una llamada a función normal son 1-2 ns.
- La validación: cada puntero que pasas se comprueba; cada byte que escribes se **copia** del espacio de usuario al del kernel (`copy_from_user`).
- Efectos sobre caché y predicción de saltos: el código del kernel desaloja parte del tuyo.

Mídelo en tu programa:

```bash
strace -c -p PID        # cuenta llamadas y tiempo por tipo, durante unos segundos; Ctrl+C
perf stat -e 'syscalls:sys_enter_write' -p PID sleep 10
```

Si `strace -c` muestra millones de `write` con 4-16 bytes cada uno, ahí se va el tiempo: un millón de llamadas a 500 ns son medio segundo de pura sobrecarga, sin contar que cada `write` pequeño también es ineficiente para el sistema de archivos.

**El arreglo es siempre el mismo: menos llamadas, más grandes.**

1. **Búfer en espacio de usuario.** En C, `fwrite` sobre un `FILE*` ya lo hace (búfer de 4-8 KB; `setvbuf` para agrandarlo). Si usas `write(2)` directamente, acumula en un búfer propio de 64 KB y vacíalo cuando se llene o al terminar. En Python, `open()` ya es con búfer; el problema aparece cuando alguien hace `flush()` tras cada línea o abre con `buffering=0`. En Java, `BufferedOutputStream`/`BufferedWriter` alrededor del flujo crudo. En Go, `bufio.Writer`.

2. **`writev`** para escribir varios trozos no contiguos en una sola llamada (cabecera + cuerpo, por ejemplo), sin copiarlos primero a un búfer.

3. Para redes, lo mismo aplica a `send`: agrupar mensajes pequeños, o `TCP_CORK`/`MSG_MORE` para que el kernel los junte en un segmento. Y `io_uring` si de verdad necesitas cientos de miles de operaciones por segundo: envías lotes de operaciones al kernel sin una llamada por cada una.

**Lo que NO hace falta:** `fsync` tras cada escritura (eso sí es carísimo, milisegundos, porque espera al disco) salvo que necesites durabilidad por operación; y escribir sin búfer «para no perder datos si el programa muere»: si el programa muere, el kernel ya tiene lo que `write` entregó; el búfer de usuario solo se pierde si no lo vaciaste, y para eso están `flush` al terminar y en los puntos que importan.

Comprobación tras el cambio: `strace -c` debe mostrar entre 100 y 1000 veces menos llamadas `write`, y el tiempo total del programa caer en proporción a lo que la sobrecarga pesaba. Si no baja, el cuello de botella era otro (el disco, un `fsync`, o CPU en tu propio código), y `perf top` lo dirá.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia hay entre hilos y procesos a nivel de kernel en Linux? He leído que 'en Linux los hilos son procesos'."},
            {"role": "assistant", "content": """Es casi literal. Para el planificador de Linux solo existe una cosa: la **tarea** (`task_struct`). Un «proceso» con cuatro hilos son cuatro tareas que **comparten** ciertos recursos; un proceso de un solo hilo es una tarea que no los comparte con nadie. La diferencia está en qué se comparte, y eso lo decide `clone()` con sus flags al crear la tarea:

| Recurso | `fork()` (proceso nuevo) | `pthread_create()` (hilo) |
|---|---|---|
| Espacio de direcciones (memoria) | copia COW | compartido (`CLONE_VM`) |
| Tabla de descriptores abiertos | copia | compartida (`CLONE_FILES`) |
| Manejadores de señales | copia | compartidos (`CLONE_SIGHAND`) |
| Directorio actual, raíz, umask | copia | compartidos (`CLONE_FS`) |
| Grupo de hilos (`tgid`) | nuevo | el mismo (`CLONE_THREAD`) |
| Pila, registros, `pid` del kernel | propios | propios |

Lo que llamamos PID de un proceso es el **TGID** (*thread group id*): el `pid` de la primera tarea. Cada hilo tiene además su propio identificador de tarea, que `gettid()` devuelve y que ves en `ps -L` o en `top -H`:

```bash
ps -eLo pid,tid,comm | awk '$1 != $2' | head    # tareas cuyo tid ≠ pid: son hilos no principales
ls /proc/PID/task/                              # un directorio por hilo
```

Consecuencias prácticas de que sean tareas iguales:

- El planificador reparte CPU **entre tareas**, no entre procesos. Un proceso con 16 hilos ocupados recibe 16 veces más CPU que uno con 1, a igual `nice`. Si quieres repartir por aplicación, cgroups (`CPUWeight`).
- Un hilo que hace `exit()` (la llamada al sistema, no `pthread_exit`) mata al grupo entero; una señal fatal (`SIGSEGV`) en cualquier hilo termina el proceso completo.
- `kill` a un TID funciona (`tgkill` es lo que usa pthreads para señales dirigidas), y `/proc/PID/task/TID/status` tiene el estado de cada hilo por separado.
- Los límites de `ulimit -u` («procesos» máximos por usuario) cuentan tareas: 10 procesos con 100 hilos son 1000.

Lo que no comparten y suele sorprender: cada hilo tiene su **propio `nice`** (`setpriority` sobre un TID), su propia afinidad de CPU (`taskset -p TID`) y su propio estado de planificación. Por eso se puede poner a un hilo de E/S en `SCHED_FIFO` y dejar los demás normales."""},
            {"role": "user", "content": "Entonces, ¿cuándo me conviene usar procesos y cuándo hilos, si al final son lo mismo para el kernel?"},
            {
                "role": "assistant",
                "content": """Para el kernel son lo mismo; para **tu programa** no, y la decisión la marca lo que comparten.

**Hilos cuando:**

- Las tareas necesitan **ver y modificar los mismos datos** con frecuencia (una caché compartida, una cola en memoria, un grafo). Compartir memoria entre procesos existe (`mmap` con `MAP_SHARED`, `shm_open`) pero es más incómodo y no sirve para estructuras con punteros.
- La latencia de arranque importa: crear un hilo son decenas de microsegundos; un proceso, cientos (y más si el padre es grande).
- Necesitas paralelismo en un lenguaje sin GIL o en código nativo (C, C++, Rust, Go con sus *goroutines*, Java). En Python, los hilos solo paralelizan E/S y llamadas nativas que liberen el GIL; para CPU en Python, procesos (`multiprocessing`) o la versión sin GIL (3.13+ experimental).

**Procesos cuando:**

- Quieres **aislamiento de fallos**: un `SIGSEGV`, un `abort()` o una fuga de memoria en un trabajador no se lleva a los demás. nginx, PostgreSQL, Chrome y gunicorn eligen procesos por esto. Con hilos, un bug en uno es un bug en todos.
- Quieres **aislamiento de seguridad**: distintos usuarios, `seccomp`, *namespaces*, límites de cgroup por trabajador. Un hilo no puede tener menos privilegios que su vecino de forma fiable.
- El trabajo es **independiente y de grano grueso** (una petición HTTP completa, un archivo a procesar): no hay nada que compartir salvo el resultado, que viaja por un *pipe* o un socket. Aquí los hilos solo añaden la posibilidad de carreras sin aportar nada.
- Vas a llamar a **bibliotecas que no son seguras con hilos** (muchas de C antiguas, algunas de ciencia de datos) o a hacer `fork`+`exec` a menudo (recuerda el problema de los bloqueos tras `fork` en programas con hilos).

**La combinación habitual en servidores**: N procesos (uno por núcleo o por par de núcleos) y, dentro de cada uno, hilos o un bucle de eventos para la E/S. Así un fallo cuesta un proceso, no el servicio, y la CPU se aprovecha. Es el modelo de gunicorn con `--workers N --threads M`, de uvicorn con `--workers`, de PHP-FPM, de Puma.

**Y lo que no debe decidir la elección**: el rendimiento del cambio de contexto. Entre dos hilos del mismo proceso el cambio es algo más barato (no se cambia la tabla de páginas ni se pierde el TLB tanto), pero la diferencia es de cientos de nanosegundos; si tu diseño cambia de contexto tantas veces por segundo que eso importa, el problema es el diseño (demasiados hilos activos), no el tipo de tarea.

Regla corta: **comparten estado → hilos; deben sobrevivir unos a otros → procesos; ambas cosas → procesos con memoria compartida explícita y pocos puntos de contacto.**""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Mi aplicación hace fsync después de cada transacción y es lentísima en un disco que anuncia 500 MB/s. ¿Por qué? ¿Es seguro quitar el fsync?"},
            {
                "role": "assistant",
                "content": """Porque 500 MB/s mide **caudal secuencial**, y `fsync` mide **latencia**: cuánto tarda el disco en confirmar que un dato está en el medio no volátil. Son magnitudes independientes. Un SSD SATA de consumo hace un `fsync` en 1-5 ms (unas 200-1000 transacciones por segundo si cada una espera la suya); un NVMe de servidor con condensadores de respaldo, en 20-50 µs; un disco duro mecánico, 10-20 ms (50-100 por segundo). Nada de eso tiene que ver con los 500 MB/s.

Lo que `fsync` obliga a hacer: vaciar la caché de páginas del kernel al dispositivo **y** enviar un comando de *flush* para que el dispositivo vacíe su propia caché volátil al medio. Es el segundo paso el que marca la latencia, y en un SSD de consumo implica escribir en la NAND y actualizar sus tablas.

**Medir lo que da tu disco antes de decidir:**

```bash
fio --name=fsync --rw=write --bs=4k --size=256m --fdatasync=1 --ioengine=sync --runtime=20 --time_based --filename=/ruta/en/ese/disco/prueba
```

Mira `iops` (transacciones por segundo que soporta con durabilidad real) y `fsync/fdatasync` latencias (p50, p99). Si da 400 IOPS, tu aplicación no superará 400 transacciones por segundo con un `fsync` por transacción, por mucha CPU o caudal que tenga. También se puede sacar de `pg_test_fsync` si tienes PostgreSQL instalado.

**Quitar el `fsync` sí es inseguro**: sin él, el dato está en RAM (del kernel y del disco) y un corte de luz o un cuelgue del sistema lo pierde aunque la aplicación ya haya dicho «guardado». La pregunta correcta no es si quitarlo, sino **qué necesitas garantizar y por operación o por lote**:

1. **Agrupar transacciones** (*group commit*): acumular N transacciones o hasta X ms y hacer un solo `fsync` para todas. Es lo que hacen todas las bases de datos serias. El coste pasa de un `fsync` por transacción a uno por lote; la latencia individual sube unos milisegundos, el caudal se multiplica por el tamaño del lote. Si usas una base de datos, ya lo hace; mira su configuración (`commit_delay` en PostgreSQL, `innodb_flush_log_at_trx_commit` en MySQL, `synchronous=NORMAL` con WAL en SQLite).
2. **`fdatasync` en vez de `fsync`**: no espera a los metadatos (fecha de modificación) si no cambiaron; ahorra una escritura de inodo en algunos sistemas de archivos.
3. **Un registro de escritura anticipada (WAL)**: `fsync` solo sobre el log secuencial; los datos se aplican después sin sincronizar cada vez. Es lo que convierte muchas escrituras aleatorias en una secuencial.
4. **Hardware que hace el *flush* barato**: SSD empresariales con protección contra pérdida de energía (PLP) confirman el `flush` desde su caché respaldada por condensadores, en decenas de microsegundos. Es la diferencia de precio entre consumo y «data center», y es exactamente por esto.

**Lo que no debes hacer**: montar con `nobarrier` o desactivar la caché de escritura del disco «para que vaya rápido» en el sentido contrario, ni usar `eatmydata`/`libeatmydata` en producción. Esas opciones valen para una máquina de pruebas donde perder todo tras un apagón es aceptable, y para nada más.

Verificación de que el cambio conserva la durabilidad: con la aplicación escribiendo, corta la alimentación de la máquina de pruebas (no `reboot`: un apagado limpio vacía las cachés y no demuestra nada). Al arrancar, todo lo que la aplicación confirmó debe estar; si falta algo, el `fsync` no estaba donde hacía falta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es la memoria virtual y para qué sirve si tengo RAM de sobra y nunca uso swap?"},
            {
                "role": "assistant",
                "content": """La memoria virtual no es el swap. El swap es un uso **secundario** de la memoria virtual; lo principal es que **cada proceso ve su propio espacio de direcciones** y el hardware traduce esas direcciones a las físicas en cada acceso. Con RAM de sobra y sin swap, la sigues usando en cada instrucción.

Lo que te da aunque nunca intercambies a disco:

1. **Aislamiento.** El proceso A no puede leer ni escribir la memoria de B porque la dirección `0x7f3a...` de A y la misma de B apuntan a páginas físicas distintas (o a ninguna). Sin memoria virtual, un puntero descontrolado en un programa corrompería otros o el kernel; con ella, da `SIGSEGV` y muere solo él.
2. **Direcciones estables.** Todo programa cree que empieza en la misma dirección y que su pila está donde siempre; el enlazador y el cargador no tienen que reubicar nada en función de qué más esté cargado.
3. **Compartir sin copiar.** Una biblioteca (libc, 2 MB) está una vez en RAM y mapeada en cientos de procesos. Lo mismo para el código de un binario lanzado 50 veces. Sin esto, 50 instancias serían 50 copias.
4. **Copia perezosa y asignación perezosa.** `fork` con COW y `malloc` que no gasta RAM hasta la primera escritura existen porque las páginas se pueden marcar como «aún no», y la primera escritura dispara un *fallo de página* que el kernel resuelve en ese momento.
5. **Archivos como memoria.** `mmap` de un archivo de 10 GB en una máquina con 4 GB: lo recorres como un array y el kernel trae y suelta páginas según las toques. Bases de datos, cargadores de modelos y `grep` sobre archivos enormes dependen de esto.
6. **Protección por página.** Código solo ejecutable, datos no ejecutables (NX), páginas de guarda al final de cada pila que convierten un desbordamiento en un fallo limpio.

**Cómo funciona por debajo**, en una frase por pieza: la dirección virtual se divide en índices de una **tabla de páginas** multinivel (4 niveles en x86-64 con páginas de 4 KB, 5 opcionalmente) más un desplazamiento; la **MMU** recorre la tabla para obtener la dirección física; como recorrerla en cada acceso sería lento, el resultado se guarda en la **TLB**, una caché de traducciones de unos cientos a miles de entradas. Un acceso que falla en la TLB cuesta decenas de ciclos; uno que falla en la tabla (página no presente) dispara una excepción que atiende el kernel.

Puedes verlo en cualquier proceso:

```bash
cat /proc/self/maps        # cada línea: un rango virtual, permisos (rwxp), y qué hay detrás (archivo, [heap], [stack], biblioteca)
grep -i tlb /proc/cpuinfo  # o: cpuid | grep -i tlb, para el tamaño de la TLB
perf stat -e dTLB-load-misses,page-faults ./programa
```

**Dónde se nota en rendimiento** sin swap: un programa que recorre cientos de MB de forma aleatoria falla en la TLB constantemente; con **páginas enormes** (2 MB) necesita 512 veces menos entradas y acelera un 10-30 % en cargas así (bases de datos, JVM con heap grande, cálculo numérico). `cat /sys/kernel/mm/transparent_hugepage/enabled` dice si el kernel las usa solo; `grep AnonHugePages /proc/meminfo`, cuántas hay ahora.

Así que el swap es la parte prescindible. La traducción, el aislamiento y la carga perezosa son lo que hace que el sistema que tienes delante funcione, con RAM de sobra o sin ella.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Por qué select/poll tienen mala fama y epoll es mejor? Mi servidor usa poll con 5000 conexiones y la CPU está alta aunque haya poco tráfico."},
            {
                "role": "assistant",
                "content": """Porque `poll` (y `select`) tiene coste **O(n) en cada llamada**, con n el número de descriptores vigilados, aunque solo uno tenga actividad. Con 5000 conexiones mayormente inactivas, cada vez que llega un byte a una, tu proceso:

1. Copia al kernel un array de 5000 `struct pollfd` (40 KB).
2. El kernel registra una espera en cada uno de los 5000 sockets.
3. Al despertar, recorre los 5000 para marcar cuáles están listos y copia el array de vuelta.
4. Tu código recorre los 5000 para encontrar el que tiene `revents` distinto de cero.

Con poco tráfico la CPU sube igual porque el trabajo es proporcional a las conexiones, no a los eventos. `select` es peor: además tiene el límite de 1024 descriptores (`FD_SETSIZE`) y pasar un descriptor mayor corrompe memoria.

**`epoll` invierte el modelo**: registras cada socket **una vez** (`epoll_ctl(EPOLL_CTL_ADD)`), el kernel mantiene la lista de interés y una lista de listos que rellena cuando llega un evento, y `epoll_wait` te devuelve **solo los que tienen algo**. El coste por despertar es proporcional a los eventos, no a las conexiones: O(1) por evento.

Esqueleto en C:

```c
int ep = epoll_create1(EPOLL_CLOEXEC);
struct epoll_event ev = { .events = EPOLLIN, .data.fd = escucha };
epoll_ctl(ep, EPOLL_CTL_ADD, escucha, &ev);

struct epoll_event listos[256];
for (;;) {
    int n = epoll_wait(ep, listos, 256, -1);
    for (int i = 0; i < n; i++) {
        int fd = listos[i].data.fd;
        if (fd == escucha) {
            int c = accept4(escucha, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
            struct epoll_event cev = { .events = EPOLLIN | EPOLLRDHUP, .data.fd = c };
            epoll_ctl(ep, EPOLL_CTL_ADD, c, &cev);
        } else if (listos[i].events & (EPOLLRDHUP | EPOLLHUP | EPOLLERR)) {
            close(fd);                       /* epoll lo quita solo al cerrar */
        } else {
            atender(fd);                     /* leer hasta EAGAIN si usas EPOLLET */
        }
    }
}
```

Decisiones que importan:

- **Nivel (`level-triggered`, por defecto) frente a flanco (`EPOLLET`)**: con nivel, `epoll_wait` sigue devolviendo el socket mientras quede algo por leer; con flanco solo avisa cuando llega algo nuevo, así que debes leer hasta `EAGAIN` o perderás datos en el búfer. Flanco ahorra despertares con mucho tráfico; nivel es más difícil de usar mal. Empieza con nivel.
- `EPOLLRDHUP` para detectar el cierre del otro extremo sin tener que leer 0 bytes.
- Sockets **no bloqueantes** siempre (`SOCK_NONBLOCK`); un `read` bloqueante en un socket listo que otro hilo ya vació te para el bucle entero.
- Varios hilos con un `epoll` compartido: `EPOLLEXCLUSIVE` o `EPOLLONESHOT` evitan que dos hilos despierten por el mismo socket.

**Medir la mejora**: `strace -c -p PID` antes y después. Con `poll` verás tantas llamadas `poll` como eventos, cada una con 5000 descriptores; con `epoll`, `epoll_wait` devolviendo pocos eventos. Y `perf top` debe dejar de mostrar `do_poll`/`poll_schedule_timeout` arriba. En términos de CPU, con 5000 conexiones inactivas y 100 eventos por segundo, pasar de `poll` a `epoll` suele bajar del 20-40 % a menos del 1 %.

**Si no quieres escribirlo tú**: libuv (lo que usa Node), libevent, Boost.Asio, Tokio en Rust, el bucle de eventos de asyncio y netty hacen todo esto y además `kqueue` en BSD/macOS e IOCP en Windows, que son los equivalentes allí. Y la siguiente etapa cuando `epoll` ya no basta (cientos de miles de operaciones por segundo) es `io_uring`, que elimina también la llamada al sistema por operación de lectura y escritura.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Un servidor con 32 núcleos ejecuta mi servicio con 32 hilos, pero el rendimiento es peor que con 8. perf muestra mucho tiempo en 'native_queued_spin_lock_slowpath'. ¿Qué pasa?"},
            {
                "role": "assistant",
                "content": """Pasa que los hilos están peleando por un **bloqueo compartido**, y con 32 contendientes el tiempo se va en esperar y en el tráfico de coherencia de caché, no en trabajar. `native_queued_spin_lock_slowpath` es el camino lento del *spinlock* del kernel: aparece cuando muchas CPU quieren el mismo bloqueo **dentro del kernel**, lo que apunta a que tus hilos hacen a la vez una llamada al sistema que toma un bloqueo común.

**1. Qué bloqueo y desde dónde.** `perf` con la pila completa te dice qué llamada al sistema lleva ahí:

```bash
sudo perf record -g -p PID -- sleep 10
sudo perf report --no-children --sort symbol | head -40
```

Expande (o usa `perf report -g caller`) la entrada del *spinlock*: la cadena de llamadas por encima nombra al culpable. Los habituales:

- `__fget` / `fput` / `do_dup2` / `__close_fd`: todos los hilos abren y cierran descriptores sin parar; la tabla de descriptores del proceso tiene un bloqueo único (`files->file_lock`). Solución: abrir una vez, reutilizar (pools de conexiones), o un proceso por grupo de hilos.
- `futex_wake` / `futex_wait`: un mutex o variable de condición **tuyo** con contención altísima (cola única de trabajo con un solo bloqueo, un contador global, un logger sincronizado). El `spinlock` es el de la cola de espera del *futex*; el problema es el diseño de tu bloqueo.
- `__alloc_pages` / `zone->lock`: asignación de memoria masiva en paralelo (muchos `malloc` grandes que acaban en `mmap`/`brk`). Solución: asignador por hilo con cachés (jemalloc, mimalloc, tcmalloc) o reutilizar búferes.
- `ep_poll` / `ep_scan_ready_list` con `ep->lock`: 32 hilos en el mismo `epoll_wait`. Solución: un `epoll` por hilo, o `EPOLLEXCLUSIVE`.
- `tcp_v4_rcv` / `inet_csk_accept` / `sk->sk_lock`: 32 hilos haciendo `accept` sobre un mismo socket de escucha, o escribiendo en el mismo socket. `SO_REUSEPORT` con un socket de escucha por hilo reparte las conexiones sin disputa.

**2. Confirmar la contención en tu propio código** (si la cadena pasa por `futex`):

```bash
sudo perf lock record -p PID -- sleep 10      # kernels recientes con perf lock contention
sudo perf lock contention
# o, en espacio de usuario, con mutrace / el perfilador de tu lenguaje (async-profiler para la JVM muestra "lock" events)
```

**3. Diseños que escalan a 32 núcleos**, por orden de esfuerzo:

- **Particionar**: una cola, un asignador, un `epoll`, un contador **por hilo**, y agregar al final. Es la receta general; el bloqueo compartido pasa de 32 contendientes a 1.
- **Reducir la frecuencia del bloqueo**: procesar en lotes (tomar 64 elementos de la cola de una vez), registros de log con búfer por hilo vaciado cada N ms.
- **Estructuras sin bloqueo** solo para lo pequeño (contadores con `fetch_add`, colas MPSC probadas de biblioteca); escribir las tuyas es donde aparecen los bugs de un fin de semana.
- **Afinidad y NUMA**: con 32 núcleos probablemente hay dos *sockets*; un bloqueo que viaja entre ellos cuesta el doble. `numactl --hardware` dice cuántos nodos; `numactl --cpunodebind=0 --membind=0` para probar si confinar a un nodo cambia los números. Si cambia mucho, reparte el trabajo por nodo.

**4. Medir que has mejorado**: el objetivo no es que desaparezca `spin_lock_slowpath`, es que el **caudal** suba al añadir hilos. Mide con 8, 16, 24 y 32 hilos; si de 16 a 32 no gana nada, aún hay un cuello compartido y `perf` te dirá cuál es el siguiente. Un servicio bien particionado escala casi lineal hasta el número de núcleos físicos (los lógicos de *hyperthreading* suman un 20-30 %, no el doble).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo arranca un Linux moderno desde que pulso el botón hasta que sale el login? Quiero entender dónde mirar cuando el arranque falla."},
            {
                "role": "assistant",
                "content": """Son seis etapas, cada una con su responsable y su forma de fallar. Saber en cuál estás acota el diagnóstico a una herramienta.

**1. Firmware (UEFI, o BIOS en equipos viejos).** Inicializa CPU, memoria y dispositivos (POST), y busca algo que arrancar: en UEFI, una entrada de arranque que apunta a un archivo `.efi` en la partición EFI (FAT32, `/boot/efi`). Fallo típico: «No bootable device», entrada perdida tras cambiar discos o una actualización de Windows que sobrescribió el orden. Herramienta: el menú del firmware (F2/Supr) y, desde un Linux vivo, `efibootmgr -v`.

**2. Gestor de arranque (GRUB, systemd-boot).** El firmware carga `grubx64.efi` (o `shimx64.efi` con Secure Boot), que lee `/boot/grub/grub.cfg`, muestra el menú y carga el **kernel** (`vmlinuz-6.x`) y el **initramfs** en memoria. Fallo típico: pantalla `grub rescue>` o «error: file not found» porque `/boot` cambió de UUID o se borró el kernel. Herramienta: la consola de GRUB (`ls`, `set root=`, `linux`, `initrd`, `boot`) y después `update-grub`/`grub-mkconfig` desde un sistema vivo con `chroot`.

**3. Kernel.** Descomprime, inicializa el hardware que tiene compilado dentro, monta el initramfs como raíz temporal y ejecuta `/init` de ese initramfs. Fallo típico: *kernel panic* nada más empezar (kernel incompatible con la CPU, memoria mala) o cuelgue sin mensajes porque falta `console=`. Herramienta: quitar `quiet splash` de la línea del kernel en GRUB para ver los mensajes; `dmesg` después si llegó a arrancar.

**4. initramfs.** Un sistema mínimo en RAM cuyo trabajo es **encontrar y montar la raíz real**: cargar módulos de disco y de sistema de archivos, ensamblar RAID/LVM, pedir la contraseña de LUKS, resolver `root=UUID=...` y hacer `switch_root`. Fallo típico: `(initramfs)` o `dracut:/#` con «Unable to find root device» o «Gave up waiting for root»: el UUID de `root=` no existe (disco cambiado, clonado), falta el módulo del controlador (initramfs generado en otra máquina), LVM no se activó. Herramienta: en esa shell, `blkid`, `lvm vgchange -ay`, `cat /proc/cmdline`; luego regenerar el initramfs (`update-initramfs -u` en Debian/Ubuntu, `dracut -f` en RHEL/Fedora) desde un sistema vivo con `chroot`.

**5. init (systemd como PID 1).** Monta el resto de `/etc/fstab`, arranca servicios según dependencias en paralelo hasta llegar al *target* por defecto (`graphical.target` o `multi-user.target`). Fallo típico: se queda esperando a un dispositivo de `fstab` («A start job is running for dev-disk-by…», 90 s) o entra en **modo emergencia** por un montaje fallido o un `fsck` que necesita intervención. Herramienta: `journalctl -xb` (el registro de este arranque con explicaciones), `systemctl --failed`, `systemd-analyze blame` y `systemd-analyze critical-chain` para ver qué tardó y qué bloqueó.

**6. Sesión.** `getty` en las consolas o el gestor de pantalla (gdm, sddm) muestran el login. Fallo típico: pantalla negra con el cursor parpadeando porque el controlador gráfico (NVIDIA tras una actualización de kernel sin recompilar el módulo) falló. Herramienta: `Ctrl+Alt+F3` para una consola de texto, `journalctl -b -u gdm` y `dkms status`.

**Regla para ubicar el fallo en segundos**: lo último que viste en pantalla te dice la etapa.

- Logo del fabricante y nada más → 1.
- Menú de GRUB o `grub rescue>` → 2.
- Texto del kernel y luego panic o cuelgue → 3.
- Prompt `(initramfs)` → 4.
- Texto de systemd, «emergency mode» o espera larga → 5.
- Login gráfico que no aparece o se cierra → 6.

Y lo que conviene tener **antes** de que falle: una entrada de GRUB con el kernel anterior (las distribuciones la dejan en «Opciones avanzadas»), un USB vivo de la misma distribución, y `journalctl` persistente (`Storage=persistent` en `/etc/systemd/journald.conf`) para poder leer el arranque fallido desde el siguiente que sí funcione (`journalctl -b -1`).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué pasa exactamente cuando un proceso hace un acceso a memoria y la página no está? Mi programa tiene muchos 'page faults' según perf y no sé si es malo."},
            {
                "role": "assistant",
                "content": """Depende de qué tipo de fallo sean. Hay tres, y solo uno es «malo» en el sentido de lento. El número de `page-faults` que da `perf stat` mezcla los tres.

**Qué ocurre en un fallo de página**, paso a paso: la CPU intenta traducir la dirección virtual, la entrada de la tabla de páginas dice «no presente» (o «sin permiso de escritura»), la CPU lanza una excepción, el kernel entra en `handle_mm_fault`, decide qué hacer según el tipo de mapeo, actualiza la tabla de páginas y vuelve a la instrucción, que ahora sí encuentra la página. Todo esto son unos microsegundos **si no hay que ir a disco**.

**Los tres tipos:**

1. **Fallo menor (minor fault)**: la página no estaba en la tabla de este proceso pero **sí en RAM**. Casos: primera escritura en memoria recién asignada por `malloc`/`mmap` anónimo (el kernel asigna una página a cero), primera lectura de una biblioteca compartida que otro proceso ya tiene cargada, copia tras `fork` (COW). Coste: 1-5 µs. Son normales y muchos al arrancar un programa; un millón de fallos menores son 1-5 s de CPU, lo que empieza a notarse si tu programa asigna y libera memoria grande en bucle.

2. **Fallo mayor (major fault)**: la página hay que **leerla de disco**: una parte del binario o de una biblioteca que no estaba en caché, un archivo `mmap`-eado, o una página que se fue a swap. Coste: 50-200 µs en NVMe, 100 µs-10 ms en SSD/HDD según colas. Estos son los que arruinan el rendimiento; miles por segundo significan que el programa está esperando al disco.

3. **Fallo inválido**: acceso a una dirección sin mapeo o sin permiso. El kernel envía `SIGSEGV`. No es rendimiento; es un bug.

**Separarlos con `perf`:**

```bash
perf stat -e minor-faults,major-faults,page-faults ./programa
# o en un proceso vivo:
ps -o min_flt,maj_flt,comm -p PID        # acumulados desde el inicio
pidstat -r -p PID 1                      # minflt/s y majflt/s cada segundo
```

Y para saber **dónde** en tu código ocurren los menores (si son demasiados):

```bash
perf record -e page-faults -g ./programa
perf report --no-children
```

**Qué hacer según lo que veas:**

- Muchos menores durante toda la ejecución, concentrados en `malloc`/`free` o en crear/destruir búferes grandes: la memoria se devuelve al kernel (`munmap` o `brk` hacia atrás) y se vuelve a pedir. Arreglo: reutilizar búferes, subir `M_MMAP_THRESHOLD`/`M_TRIM_THRESHOLD` (`mallopt`) o usar un asignador que retenga (jemalloc). Un `MAP_POPULATE` en el `mmap` prefalla todas las páginas de golpe si vas a usarlas todas.
- Muchos menores al principio y luego nada: normal. Es el arranque.
- Mayores sostenidos sin swap: el programa lee de disco a través de `mmap` o su binario es más grande que la RAM disponible en caché. Arreglo: más RAM, `madvise(MADV_WILLNEED)`/`readahead` para pedir por adelantado, o leer con `read` en bloques grandes en vez de `mmap` si el acceso es secuencial.
- Mayores con swap activo (`vmstat` muestra `si` > 0): la máquina está corta de memoria; el programa no es el culpable, es la víctima. Mira quién ocupa la RAM.

Resumen: muchos fallos **menores** son un coste de CPU que suele poder bajarse reutilizando memoria; muchos **mayores** son esperas de disco y son el problema real. Un programa que procesa datos a buen ritmo con cero fallos mayores y unos miles de menores por segundo está bien.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Why does my container see all 64 cores and 256 GB of the host even though I set CPU and memory limits? And does Java respect those limits?"},
            {
                "role": "assistant",
                "content": """Because limits and visibility are two different mechanisms. **cgroups** enforce how much CPU time and memory the container may use; **namespaces** hide things like PIDs, mounts and network interfaces. There is no namespace for hardware: `/proc/cpuinfo`, `/proc/meminfo` and `nproc` read host-wide kernel data, so the container sees 64 cores and 256 GB while being throttled or OOM-killed at its limit.

**What the limits actually are**, from inside the container (cgroup v2, which is what current Docker, Podman and Kubernetes nodes use):

```bash
cat /sys/fs/cgroup/cpu.max          # "200000 100000" means 2 CPUs: 200 ms of CPU time per 100 ms period; "max 100000" = unlimited
cat /sys/fs/cgroup/memory.max       # bytes, or "max"
cat /sys/fs/cgroup/memory.current   # what you're using now
cat /sys/fs/cgroup/cpu.stat         # nr_throttled / throttled_usec: how often you hit the quota
```

If `nr_throttled` grows while your service is latency-sensitive, the CPU limit is biting: a multithreaded process can burn its whole 100 ms quota in the first 20 ms across many threads and then sleep 80 ms. That is the classic "container is slow but CPU graph shows 40 %" symptom. Options: raise the limit, lower thread counts to match the quota, or (Kubernetes) drop the CPU *limit* and keep only the *request*, which gives weight without a hard ceiling.

**Does Java respect them?** Since JDK 10 (and backported to 8u191), yes: the JVM reads the cgroup limits and uses them for `availableProcessors()` and for the default heap (`MaxRAMPercentage`, 25 % of the container's memory by default). Check what it decided:

```bash
java -XX:+PrintFlagsFinal -version 2>/dev/null | grep -E 'MaxHeapSize|ActiveProcessorCount|UseContainerSupport'
java -Xlog:os+container=info -version      # JDK 17+: prints the cgroup values it detected
```

Two things still go wrong in practice:

1. The default 25 % heap is wasteful in a container that runs only the JVM. Set `-XX:MaxRAMPercentage=70` (leave room for metaspace, thread stacks, direct buffers and the code cache, which all live outside the heap) rather than a fixed `-Xmx` that breaks when someone resizes the pod.
2. Memory *limit* includes **page cache** charged to the cgroup. A JVM that reads lots of files can be OOM-killed with a heap well below the limit, because `memory.current` counts cached file pages until the kernel reclaims them. Watch `memory.stat` (`anon` vs `file`) before blaming a leak; the kernel normally reclaims `file` pages before killing, but a tight limit leaves little margin.

**Other runtimes**: Go reads the CPU quota for `GOMAXPROCS` only since 1.25; before that you need `go.uber.org/automaxprocs` or set `GOMAXPROCS` yourself, and for memory `GOMEMLIMIT` (Go 1.19+). .NET respects both since Core 3.0. Node and Python do not look at cgroups at all: a worker pool sized with `os.cpu_count()` will create 64 workers on a 2-CPU container, so size it from `cpu.max` or from an environment variable you pass explicitly (Kubernetes: the Downward API can expose `resources.limits.cpu`).

**Verifying the whole thing**: run a CPU burner (`stress-ng --cpu 8 --timeout 30s`) inside the container with a 2-CPU limit and watch `cpu.stat`: `usage_usec` should grow at ~2 s per second of wall time and `nr_throttled` should climb. Then allocate past the memory limit (`stress-ng --vm 1 --vm-bytes 3G` with a 2 GB limit) and confirm it is the stress process, and only it, that gets killed (`dmesg` on the host shows `Memory cgroup out of memory`). If the whole container restarts instead, PID 1 was the one killed or your orchestrator restarts on any OOM; both are worth knowing before production does the experiment for you.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia práctica hay entre ext4, XFS y Btrfs para un servidor? Tengo que elegir para un servidor de archivos con 20 TB y otro de bases de datos."},
            {
                "role": "assistant",
                "content": """Los tres son maduros y los tres sirven; la diferencia está en lo que cada uno hace bien y en qué te deja hacer después. Respuesta corta primero: **XFS para la base de datos, Btrfs o XFS para el servidor de archivos según si quieres instantáneas**, y ext4 cuando no haya razón para otra cosa.

| | ext4 | XFS | Btrfs |
|---|---|---|---|
| Tamaño máximo práctico | 1 EB (volumen), 16 TB por archivo | 8 EB, archivos de 8 EB | 16 EB |
| Crecer en caliente | sí | sí | sí |
| **Reducir** | sí (desmontado) | **no** | sí (montado) |
| Instantáneas | no (necesita LVM debajo) | no (LVM) | sí, nativas y baratas |
| Sumas de verificación de **datos** | no (solo metadatos con `metadata_csum`) | no (solo metadatos) | sí: detecta corrupción silenciosa y, con RAID propio, la repara |
| Compresión transparente | no | no | sí (zstd) |
| Rendimiento con archivos grandes y E/S paralela | bueno | el mejor | bueno, salvo escrituras aleatorias en archivos grandes (COW) |
| Muchos archivos pequeños | bueno | bueno | aceptable |
| RAID 5/6 propio | n/a | n/a | **no recomendado** (usa mdadm debajo o RAID1/10 de Btrfs) |
| Reparación | `fsck.ext4`, maduro | `xfs_repair`, maduro y rápido | `btrfs check`, menos fiable; la defensa es `scrub` y las copias |

**Servidor de bases de datos → XFS.** Las bases de datos hacen escrituras aleatorias sobre archivos grandes que gestionan ellas mismas; un sistema de archivos COW (Btrfs) las fragmenta y les quita rendimiento, y las instantáneas por debajo de una BD se hacen mejor con las herramientas de la BD. XFS tiene asignación por extensiones, grupos de asignación que escalan con los núcleos y es la recomendación de PostgreSQL, MySQL y RHEL para esta carga. Monta con `noatime` y deja el resto por defecto. Si usas Btrfs por algún motivo, `chattr +C` (sin COW) en el directorio de datos antes de crearlos.

**Servidor de archivos de 20 TB:**

- Si quieres **instantáneas para «recuperar la versión de ayer»** sin otra capa, sumas de verificación de datos (a 20 TB la corrupción silenciosa deja de ser teórica) y compresión para lo que comprime: **Btrfs**, con sus datos en RAID1 o RAID10 propio si hay varios discos (nunca RAID5/6 de Btrfs). Programa `btrfs scrub start` mensual y vigila `btrfs device stats`.
- Si prefieres máxima estabilidad operativa y rendimiento con archivos grandes, y ya tienes LVM o un RAID por hardware debajo: **XFS**, con instantáneas de LVM si hacen falta (más caras y sin suma de verificación). Ten en cuenta que **no se puede reducir**: dimensiona pensando que solo crecerá.
- **ext4** no está mal aquí, pero no te da nada que XFS no dé igual o mejor a ese tamaño, salvo la posibilidad de reducir.

Lo que importa más que el sistema de archivos a 20 TB: **las copias de seguridad fuera del equipo** (ni Btrfs ni nada sustituye eso), monitorización SMART, y una prueba de restauración real. Las instantáneas de Btrfs protegen de borrados accidentales, no de un controlador que escribe basura en los dos discos.

Comandos de creación con las opciones que yo usaría:

```bash
mkfs.xfs -L datos /dev/vg0/datos                         # XFS: los valores por defecto están bien afinados
mkfs.btrfs -L archivos -d raid1 -m raid1 /dev/sdb /dev/sdc
mount -o noatime,compress=zstd:3 /dev/sdb /srv/archivos  # Btrfs: compresión moderada
mkfs.ext4 -L sistema -E lazy_itable_init=0 /dev/vg0/raiz  # ext4: inicializa las tablas de inodos ya, no en segundo plano
```

Y verifica la elección con tu carga real antes de llenar los 20 TB: `fio` con un perfil parecido (archivos grandes secuenciales para el servidor de archivos; 8K aleatorio con `fsync` para la BD) sobre cada opción en el mismo hardware. Media hora de pruebas evita años de convivir con una decisión equivocada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Tengo un deadlock en un programa en C con pthreads. Se cuelga de vez en cuando y no sé cómo cazarlo."},
            {
                "role": "assistant",
                "content": """Un interbloqueo es la única clase de bug que, cuando ocurre, **se queda quieto esperándote**. Lo que tienes que hacer es engancharte al proceso colgado y leer quién espera a quién.

**1. Cuando se cuelgue, no lo mates: adjunta gdb.**

```bash
gdb -p PID
(gdb) thread apply all bt
```

Busca los hilos parados en `__lll_lock_wait` / `pthread_mutex_lock` / `pthread_cond_wait`. Para cada uno, el marco de arriba de tu código dice **qué bloqueo intenta tomar**; el estado del mutex dice **quién lo tiene**:

```
(gdb) thread 3
(gdb) frame 2                          # el marco de tu código con el pthread_mutex_lock
(gdb) print *mutex                     # o print cola->lock, según se llame
$1 = {__data = {__lock = 2, __count = 0, __owner = 12345, ...}}
(gdb) info threads                     # ¿qué hilo tiene el LWP 12345?
```

`__owner` es el identificador de hilo del kernel (LWP) del dueño. Si el hilo 3 espera un mutex cuyo dueño es el hilo 7, y el hilo 7 espera uno cuyo dueño es el hilo 3, ahí está el ciclo. Con dos minutos de gdb tienes el diagrama completo.

**2. Si no puedes esperar a que ocurra en vivo**, prepárate para que ocurra:

- Compila con `-g` y sin quitar símbolos, también en producción (no cuestan rendimiento, solo disco).
- Captura un volcado cuando se cuelgue: `gcore PID` genera un *core* sin matar el proceso; lo analizas después con `gdb programa core` y los mismos comandos.
- Un «perro guardián»: un hilo que incrementa un contador por cada vuelta de trabajo; una tarea externa que, si el contador no cambia en 60 s, ejecuta `gcore` y después reinicia. Convierte un cuelgue silencioso en un volcado con la evidencia.

**3. Encuéntralo antes de que pase**, con las herramientas que detectan el ciclo aunque no se produzca:

```bash
# ThreadSanitizer: detecta carreras de datos e inversión de orden de bloqueos en tiempo de ejecución
gcc -fsanitize=thread -g -O1 programa.c -o programa_tsan && ./programa_tsan
# Helgrind (Valgrind): lo mismo, más lento, sin recompilar
valgrind --tool=helgrind ./programa
```

TSan avisa de «lock-order-inversion» en cuanto dos hilos toman dos mutex en orden distinto, aunque en esa ejecución no se hayan bloqueado. Pásalo en tus tests de integración; es donde más deadlocks se cazan.

**4. Las causas, para saber qué buscar en el código:**

- **Orden de adquisición inconsistente**: el hilo A toma `m1` y luego `m2`; el B, `m2` y luego `m1`. Regla: un orden global (por dirección, por nivel, por documentación) y respetarlo siempre. `pthread_mutex_trylock` con retroceso solo como último recurso.
- **Volver a tomar un mutex no recursivo** desde una función llamada con él ya tomado (una función pública que llama a otra pública). Síntoma: `__owner` igual al propio hilo que espera. Arreglo: funciones internas `_sin_bloqueo` que suponen el bloqueo tomado, y las públicas que lo toman y las llaman.
- **`pthread_cond_wait` con predicado mal** (sin bucle `while`, o señalando antes de que el otro esté esperando): no es un interbloqueo clásico pero cuelga igual. Siempre `while (!condicion) pthread_cond_wait(&cv, &m);` y `pthread_cond_signal` **después** de cambiar la condición, con el mutex tomado.
- **Esperar a un hilo que espera al que lo espera** (`pthread_join` cruzado) o esperar E/S con un bloqueo tomado (el otro extremo de la E/S necesita ese bloqueo).

**5. Verificar el arreglo**: reproduce la carga que lo provocaba con TSan activo durante horas y sin avisos; y deja el perro guardián en producción, porque la segunda pregunta tras arreglar un deadlock es siempre si había otro.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Para qué sirve el ASLR y cómo sé si está activo? Un compañero dice que lo desactivó 'para depurar' y no sé si lo volvió a poner."},
            {
                "role": "assistant",
                "content": """ASLR (*address space layout randomization*) coloca en direcciones aleatorias, en cada ejecución, la pila, el heap, las bibliotecas y (si el binario es PIE) el propio código. Su función es defensiva: un fallo de memoria que permite escribir donde no se debe deja de ser explotable de forma fiable si el atacante no sabe dónde están las cosas. No arregla el fallo; le quita el mapa.

**Comprobar el estado global:**

```bash
cat /proc/sys/kernel/randomize_va_space
```

- `2`: todo aleatorio, incluido el heap (`brk`). Es el valor correcto y el que trae cualquier distribución.
- `1`: aleatoriza pila, bibliotecas y mmap, pero no el heap.
- `0`: desactivado. Es lo que habrá puesto tu compañero con `sysctl -w kernel.randomize_va_space=0`.

Si está a 0, vuelve a 2 y comprueba que no lo dejó persistente:

```bash
sudo sysctl -w kernel.randomize_va_space=2
grep -r randomize_va_space /etc/sysctl.conf /etc/sysctl.d/
```

**Verlo con tus ojos**: ejecuta dos veces algo y compara dónde cae la pila y la libc:

```bash
for i in 1 2; do cat /proc/self/maps | grep -E '\\[stack\\]|libc' ; echo; done
```

Con ASLR activo las direcciones cambian entre ejecuciones; a 0 son idénticas.

**Lo que tu compañero necesitaba de verdad** era desactivarlo **para un proceso**, no para la máquina. Hay dos formas que no tocan al resto del sistema:

```bash
setarch $(uname -m) -R ./programa        # -R: ADDR_NO_RANDOMIZE solo para este proceso y sus hijos
gdb ./programa                            # gdb ya desactiva ASLR por defecto para que las direcciones se repitan entre sesiones
(gdb) show disable-randomization          # "on"; set disable-randomization off para depurar con ASLR
```

También con `personality(ADDR_NO_RANDOMIZE)` desde el propio programa si quieres un modo de depuración.

**La parte que depende del binario**: para que el código también sea aleatorio, el ejecutable tiene que ser **PIE** (*position independent executable*). Las distribuciones compilan así por defecto desde hace años, pero un `Makefile` antiguo con `-no-pie` o un binario de terceros puede no serlo:

```bash
file ./programa          # "ELF 64-bit LSB pie executable" frente a "LSB executable"
checksec --file=./programa   # paquete checksec: muestra PIE, NX, RELRO, canary, Fortify en una tabla
```

Si tu binario no es PIE, con ASLR a 2 se aleatorizan pila y bibliotecas pero su código y sus datos globales están siempre en la misma dirección, y eso es suficiente para construir cadenas ROP. Compila con `-fPIE -pie` (gcc y clang lo hacen por defecto en Debian, Ubuntu, Fedora y RHEL desde 2017-2018).

**Dónde ASLR no llega y qué lo complementa**: no protege contra fugas de información (si el programa imprime un puntero, el atacante ya tiene la base); por eso va junto con pilas no ejecutables (NX), canarios de pila (`-fstack-protector-strong`), RELRO completo (`-Wl,-z,relro,-z,now`) y `_FORTIFY_SOURCE=2`. Son las cinco banderas de `checksec`; un binario de producción debería tenerlas todas en verde, y un `randomize_va_space` a 2 en la máquina.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Explícame qué hace el kernel con un paquete de red desde que llega a la tarjeta hasta que mi programa lo lee con recv(). Quiero entender dónde se pierde tiempo."},
            {
                "role": "assistant",
                "content": """Son cinco tramos. En cada uno hay un contador que dice si ahí se pierden paquetes o tiempo.

**1. Tarjeta → memoria (DMA).** La NIC recibe la trama, la escribe por DMA en un búfer que el controlador le dejó preparado en un **anillo de recepción** (RX ring) y genera una interrupción. Si el anillo está lleno porque el sistema no vacía a tiempo, el paquete se descarta **en la tarjeta**: `ethtool -S eth0 | grep -iE 'rx_(missed|no_buffer|fifo|drop)'`. Arreglo: anillo más grande (`ethtool -G eth0 rx 4096`) y más colas (`ethtool -L eth0 combined 8`), una por núcleo.

**2. Interrupción → softirq (NAPI).** La interrupción solo dice «hay trabajo»; el controlador desactiva más interrupciones y el kernel procesa el anillo en lotes desde un **softirq** (`NET_RX`), hasta 64 paquetes o 2 ms por turno (`netdev_budget`, `netdev_budget_usecs`). Si no da tiempo, los deja para la siguiente vuelta y suma a `/proc/net/softnet_stat` (tercera columna, `time_squeeze`). Qué CPU atiende cada cola lo decide la afinidad de la IRQ (`/proc/interrupts`, `irqbalance`); con RSS/RPS los flujos se reparten entre núcleos. Aquí es donde `ksoftirqd/N` al 100 % en `top` dice que un núcleo no puede con su cola.

**3. Pila de protocolos.** Para cada paquete: capa Ethernet, netfilter (reglas de `nftables`/`iptables`: cada regla cuesta; miles de reglas cuestan mucho), IP (comprobación, enrutamiento), TCP (localizar el socket en la tabla hash, comprobar secuencia, ACK, ventana) y encolado en el **búfer de recepción del socket**. Los descartes aquí salen en `nstat -az | grep -iE 'drop|overflow|prune'` (`TcpExtTCPBacklogDrop`, `TcpExtListenOverflows` para colas de `accept` llenas, `TcpExtPruneCalled` cuando el búfer del socket se queda sin memoria).

**4. Búfer del socket → despertar al proceso.** El dato ya está en la cola del socket (`ss -tm` muestra `rb` tamaño y `r` ocupación). El kernel marca el socket como legible y despierta a quien estuviera bloqueado en `recv`, `poll` o `epoll_wait`. **Si tu proceso no estaba esperando** (estaba ocupado con otra cosa), el paquete espera aquí sin perderse, hasta que el búfer se llena y TCP cierra la ventana al emisor. Un `Recv-Q` alto en `ss -tn` es exactamente tu aplicación no leyendo lo bastante rápido.

**5. `recv()`.** Copia los datos del búfer del kernel al búfer de tu programa (`copy_to_user`) y devuelve. Cuesta la llamada al sistema (microsegundo) más la copia; `recv` de pocos bytes en bucle es el mismo problema que `write` pequeños.

**Dónde se pierde tiempo**, con su síntoma:

| Tramo | Síntoma | Comando |
|---|---|---|
| 1 | descartes en la NIC con CPU libre | `ethtool -S` (rx_missed) |
| 2 | `ksoftirqd` alto en un núcleo, `time_squeeze` sube | `top -H`, `/proc/net/softnet_stat` |
| 3 | muchas reglas de cortafuegos, conntrack lleno (`nf_conntrack: table full`) | `nft list ruleset | wc -l`, `dmesg`, `sysctl net.netfilter.nf_conntrack_count` |
| 4 | `Recv-Q` alto, el emisor ve ventana cero | `ss -tn`, `nstat | grep ZeroWindow` |
| 5 | muchas llamadas pequeñas | `strace -c` |

Y para ver la latencia real de cada paquete entre llegada y lectura: `perf trace --no-syscalls -e 'net:netif_receive_skb,syscalls:sys_exit_recvfrom'` o, más fino, `bpftrace`/BCC (`tcprtt`, `tcplife`, `softirqs`) que miden tiempos en el kernel sin modificar nada.

**Las dos optimizaciones que más suelen cambiar las cosas**: una cola de recepción por núcleo con la IRQ fijada a ese núcleo y la aplicación atendiendo esa cola en ese mismo núcleo (afinidad de hilo + `SO_INCOMING_CPU`/`SO_REUSEPORT`); y aplicaciones que leen en bloques grandes con `epoll` en vez de un `recv` por mensaje. Lo que casi nunca cambia nada: subir `rmem_max` a ciegas sin haber visto `Recv-Q` lleno.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué hace realmente `sync` y por qué apagar de golpe pierde datos si el programa ya hizo write() y terminó?"},
            {
                "role": "assistant",
                "content": """Porque `write()` **no escribe en el disco**: escribe en la **caché de páginas** del kernel y vuelve. El kernel se compromete a llevarlo al disco «pronto» (en Linux, los hilos de *writeback* empiezan a los 5 s de que la página se ensucie, `dirty_writeback_centisecs`, y la página puede esperar hasta 30 s, `dirty_expire_centisecs`). Si cortas la luz dentro de esa ventana, ese dato existía solo en RAM.

Que el programa haya terminado no cambia nada: los datos sucios pertenecen a la caché, no al proceso. `exit()` cierra los descriptores, y `close()` tampoco escribe en disco (solo `fsync`/`fdatasync` lo garantizan). Puedes ver cuánto hay pendiente en cualquier momento:

```bash
grep -E '^(Dirty|Writeback):' /proc/meminfo
```

`Dirty` son KB modificados en RAM que aún no se han enviado; `Writeback`, los que están en vuelo hacia el disco. Después de copiar un archivo grande a un USB lento verás cientos de MB en `Dirty` durante bastantes segundos; es exactamente lo que se pierde si lo arrancas «porque la copia ya terminó».

**Lo que hace `sync`:** llama a `sync(2)`, que ordena al kernel escribir **toda** la caché sucia de **todos** los sistemas de archivos y, desde Linux 2.6 (hace mucho), espera a que terminen antes de volver. Después, pide a los dispositivos que vacíen sus propias cachés volátiles. Cuando `sync` devuelve el control, lo que estaba en `Dirty` está en el medio. `syncfs(fd)` hace lo mismo para un solo sistema de archivos, y `fsync(fd)` para un solo archivo (y su directorio si quieres que el *nombre* también sea duradero: `fsync` sobre el descriptor del directorio tras crear o renombrar).

**Por qué el diseño es así y no «escribir siempre al momento»**: la caché de escritura convierte miles de escrituras pequeñas y aleatorias en pocas grandes y ordenadas, permite que un archivo temporal que se crea y borra en un segundo no toque el disco nunca, y absorbe picos. El precio es la ventana de pérdida, y la herramienta para quien no puede aceptarla es `fsync` en el punto exacto donde necesita durabilidad (bases de datos, correo, editores al guardar).

**Lo que sí garantiza un apagado limpio** (`shutdown`, `reboot`, `systemctl poweroff`): systemd para los servicios, desmonta los sistemas de archivos (lo que implica un `sync` de cada uno) y solo entonces corta. Un `reboot -f` o un corte de alimentación se saltan eso. Para medios extraíbles, «expulsar» hace el `sync` y el *flush* del dispositivo; sin expulsar, la luz del pincho apagada no significa nada.

**Opciones de montaje que cambian el riesgo**, para saber lo que tienes:

- `data=ordered` (ext4 por defecto): los metadatos se registran en el diario después de que los datos a los que apuntan estén escritos; tras un corte, no verás un archivo «lleno de ceros» con tamaño correcto salvo que fuera escrito y no sincronizado, y el sistema de archivos queda consistente.
- `sync` (como opción de montaje): cada `write` espera al disco. Hace lo que la gente cree que hace `write`, a un coste enorme; solo para medios donde alguien va a tirar del cable sin avisar.
- `commit=N` (ext4): cada cuántos segundos se escribe el diario; 5 por defecto.

Y la prueba honesta de que tu aplicación está bien: escribe, haz lo que creas que garantiza durabilidad, corta la alimentación de una máquina de pruebas (no `reboot`), arranca y mira. Si falta algo que la aplicación dio por guardado, faltaba un `fsync`, no un `sync` a mano al final del día.""",
            },
        ]
    },
]
