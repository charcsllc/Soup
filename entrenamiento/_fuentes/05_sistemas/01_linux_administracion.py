"""05_sistemas/01: administración de Linux (systemd, permisos, almacenamiento, rendimiento, red del host, automatización)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Tengo una API en Python (uvicorn) que arranco a mano con nohup en un servidor Ubuntu 24.04. Quiero que arranque sola al reiniciar y que se levante si se cae. ¿Cómo hago el servicio bien?"},
            {
                "role": "assistant",
                "content": """Con una unidad de systemd propia, como usuario sin privilegios y con reinicio automático. Nada de `nohup` ni de `rc.local`.

Asumo que el código está en `/opt/miapi`, el entorno virtual en `/opt/miapi/.venv` y que creas un usuario de servicio:

```bash
sudo useradd --system --home /opt/miapi --shell /usr/sbin/nologin miapi
sudo chown -R miapi:miapi /opt/miapi
```

Unidad en `/etc/systemd/system/miapi.service`:

```ini
[Unit]
Description=API miapi (uvicorn)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=miapi
Group=miapi
WorkingDirectory=/opt/miapi
EnvironmentFile=/opt/miapi/.env
ExecStart=/opt/miapi/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=on-failure
RestartSec=3
# Endurecimiento básico: no cuesta nada y limita el daño si la app se compromete
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/opt/miapi/datos

[Install]
WantedBy=multi-user.target
```

Activar y comprobar:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now miapi.service
systemctl status miapi.service
journalctl -u miapi.service -f
```

Tres decisiones que importan:

- **`Restart=on-failure` y no `always`.** Si paras el servicio a mano (`systemctl stop`) no quieres que vuelva; si muere con código distinto de cero o por señal, sí. `RestartSec=3` evita un bucle de reinicios a toda velocidad. Si quieres rendirte tras varios fallos seguidos, añade en `[Unit]` `StartLimitIntervalSec=60` y `StartLimitBurst=5`.
- **`EnvironmentFile`** en vez de `Environment=` con secretos en la unidad: la unidad es legible por todo el mundo; el `.env` lo dejas con `chmod 600` y dueño `miapi`.
- **`ProtectSystem=strict`** monta todo el sistema de archivos como solo lectura para el proceso. Por eso hace falta `ReadWritePaths` para la carpeta donde la app sí escribe. Si al arrancar ves `Read-only file system` en el log, es eso: añade la ruta, no quites la protección.

Verificación de que de verdad se recupera: mátalo y mira que vuelve.

```bash
sudo systemctl kill -s SIGKILL miapi.service
sleep 4 && systemctl is-active miapi.service   # debe imprimir "active"
```

Y `systemd-analyze security miapi.service` te da una nota de exposición; con lo de arriba suele bajar de 9 (muy expuesto) a 4-5.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "df -h dice que /var está al 100 % pero du -sh /var me da 12 GB de un disco de 50. ¿Dónde están los otros 38 GB?"},
            {
                "role": "assistant",
                "content": """Casi seguro en **archivos borrados que algún proceso todavía tiene abiertos**. `du` recorre nombres en el árbol de directorios; `df` pregunta al sistema de archivos por bloques ocupados. Un archivo sin nombre (unlink) pero con un descriptor abierto sigue ocupando bloques hasta que el proceso lo cierre.

**Confirmarlo:**

```bash
sudo lsof +L1 | sort -k7 -n -r | head
```

`+L1` lista archivos con menos de un enlace, es decir, borrados pero abiertos. La columna `SIZE/OFF` te dice cuánto ocupa cada uno. El caso típico: un log de 30 GB que alguien hizo `rm` mientras el servicio seguía escribiendo.

**Arreglarlo sin reiniciar el servicio:** vacía el contenido a través de `/proc`, que sí tiene un nombre para ese descriptor.

```bash
# PID y FD salen de la salida de lsof (columnas PID y FD, por ejemplo 1234 y 7w)
: | sudo tee /proc/1234/fd/7 > /dev/null
```

Eso trunca el archivo a cero sin cerrar el descriptor; el proceso sigue escribiendo y `df` baja al instante. Si puedes permitirte reiniciar el servicio, `systemctl restart` también lo libera.

**Si `lsof +L1` no muestra nada**, hay dos sospechosos más, en este orden:

1. **Un punto de montaje que tapa datos.** Si antes montaste algo encima de `/var/algo` y hay archivos debajo, `du` no los ve pero el disco sí los tiene. Compruébalo con `findmnt -R /var` y, si hace falta, monta la raíz del dispositivo en otro sitio con `mount --bind / /mnt/raiz` y mira `du -sh /mnt/raiz/var`.
2. **Reserva para root.** ext4 reserva por defecto un 5 % de los bloques para root; en 50 GB son 2,5 GB que `df` cuenta como usados para usuarios normales. `tune2fs -l /dev/sdX | grep -i reserved` lo muestra; en un disco de datos puro puedes bajarlo con `tune2fs -m 1`.

Y comprueba también los inodos: `df -i /var`. Si el porcentaje de inodos está al 100 % con bloques libres, el problema son millones de archivos pequeños (sesiones de PHP, colas de correo, caché), no tamaño.

**Para que no se repita:** nunca `rm` un log vivo; usa `truncate -s 0 archivo.log` o configura `logrotate` con `copytruncate` para los procesos que no reabren el archivo al recibir señal.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Necesito una carpeta /srv/proyecto donde tres usuarios (del grupo dev) puedan crear y editar archivos entre ellos. Les di chmod 775 pero cuando uno crea un archivo los demás no pueden escribirlo."},
            {
                "role": "assistant",
                "content": """El 775 está bien para la carpeta; el problema es lo que heredan los archivos nuevos. Cada archivo nace con el **grupo primario del creador** (no `dev`) y con permisos recortados por la `umask` (normalmente 022, que quita la escritura al grupo). Hay dos arreglos; el segundo es el definitivo.

**1. Bit setgid en el directorio** para que todo lo que se cree dentro pertenezca al grupo `dev`:

```bash
sudo chgrp -R dev /srv/proyecto
sudo chmod 2775 /srv/proyecto
sudo find /srv/proyecto -type d -exec chmod 2775 {} +
```

El `2` delante es el setgid: aparece como `s` en la posición de ejecución del grupo (`drwxrwsr-x`). Resuelve el grupo, pero no la `umask`: los archivos seguirán naciendo `rw-r--r--`.

**2. ACL por defecto**, que fija los permisos que heredan los archivos nuevos independientemente de la `umask` de cada usuario:

```bash
sudo apt install acl   # ya viene en la mayoría de instalaciones
sudo setfacl -R -m g:dev:rwx /srv/proyecto
sudo setfacl -R -d -m g:dev:rwx /srv/proyecto
```

La primera línea da permisos a lo que ya existe; la segunda (`-d`, *default*) define la ACL que heredará lo nuevo. Verifícalo creando un archivo con uno de los usuarios:

```bash
sudo -u ana touch /srv/proyecto/prueba.txt
getfacl /srv/proyecto/prueba.txt
# group:dev:rw-   <- heredado de la ACL por defecto
sudo -u luis bash -c 'echo hola >> /srv/proyecto/prueba.txt' && echo "escritura OK"
```

Por qué no basta con cambiar la `umask` global a 002: afecta a todo lo que hagan esos usuarios en cualquier sitio (su `$HOME`, `/tmp`), y basta con que uno lo cambie en su `.bashrc` para romper el acuerdo. La ACL por defecto vive en el directorio, que es donde está la regla.

Un detalle que suele morder después: el sistema de archivos tiene que soportar ACL. ext4 y xfs las traen activadas por defecto; si `setfacl` responde `Operation not supported`, es un montaje antiguo con `noacl` o un NFS sin ACL, y entonces te quedas con la opción 1 más una `umask 002` en el perfil de esos tres usuarios.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "El servidor va lentísimo, load average 18 en una máquina de 4 cores, pero top dice 5 % de CPU. No entiendo nada."},
            {
                "role": "assistant",
                "content": """La carga no mide CPU: mide **procesos ejecutándose o esperando algo**, y en Linux «algo» incluye disco y red (estado D, *uninterruptible sleep*). Load 18 con 5 % de CPU dice que hay unos 18 procesos atascados esperando E/S. El cuello de botella es el disco (o un NFS) y el orden de diagnóstico es este.

**1. Confirmar que es E/S.**

```bash
vmstat 1 5
```

Mira las columnas `b` (procesos bloqueados) y `wa` (porcentaje de CPU en *iowait*). Un `wa` de 60-90 % con `b` alto cierra el diagnóstico. Y lista quién está en estado D:

```bash
ps -eo pid,stat,wchan:32,comm | awk '$2 ~ /D/'
```

`wchan` dice en qué función del kernel esperan: `rq_qos_wait` o `io_schedule` es disco local; `nfs_wait_bit_killable` o `rpc_wait_bit_killable` es un NFS que no responde.

**2. Qué dispositivo y quién lo satura.**

```bash
iostat -xz 1 5          # paquete sysstat
sudo iotop -oPa         # procesos ordenados por E/S acumulada
```

En `iostat`, `%util` cerca de 100 y `aqu-sz` (cola) alto señalan el dispositivo; `r_await`/`w_await` en decenas o cientos de ms confirman la latencia. En `iotop` sale el culpable: una copia de seguridad, un `updatedb`, una base de datos haciendo *checkpoint*, o `kswapd0` si el problema de fondo es memoria.

**3. Caso especial: memoria.** Si en `vmstat` las columnas `si`/`so` (swap in/out) no son cero, no es un problema de disco sino de RAM agotada que fuerza swap, y el disco solo es la víctima. `free -h` y `dmesg -T | grep -i oom` lo confirman.

**Arreglos según causa:**

- Proceso batch que no debería competir: `ionice -c3 -p PID` (clase *idle*) o, para el futuro, `IOSchedulingClass=idle` en su unidad de systemd.
- Base de datos: revisa su configuración de *checkpoints*/*fsync*, no el disco.
- NFS colgado: el servidor remoto. Hasta que vuelva, los procesos en D no se pueden matar ni con `kill -9`; es normal.
- Disco realmente insuficiente: `smartctl -a /dev/sdX` para descartar un disco muriéndose (sectores reasignados, errores de lectura) antes de culpar al rendimiento.

Verificación: cuando el `load average` baje al número de cores o menos y `wa` esté en un dígito, el sistema vuelve. Si la carga baja pero la latencia percibida no, mide la aplicación, que ya es otro problema.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "A mi servicio lo mata el sistema de vez en cuando. En el log solo sale 'Main process exited, code=killed, status=9/KILL'. Yo no lo mato."},
            {
                "role": "assistant",
                "content": """Un SIGKILL que no mandas tú y que llega sin patrón es, nueve de cada diez veces, el **OOM killer** del kernel: la máquina se quedó sin memoria y eligió tu proceso. La prueba está en el log del kernel, no en el del servicio:

```bash
sudo journalctl -k --since "-2 days" | grep -i -A5 "out of memory"
# o, si el sistema no usa journald persistente:
sudo dmesg -T | grep -i -B2 -A10 oom
```

Verás líneas como `Out of memory: Killed process 4321 (mi-servicio) total-vm:..., anon-rss:3900000kB` y, justo encima, una tabla con el `oom_score_adj` y el RSS de cada candidato. Con eso sabes dos cosas: cuánto consumía tu proceso cuando murió y quién más estaba comiendo memoria.

**Si el log confirma OOM**, decide según el caso:

1. **Tu proceso tiene una fuga o un pico legítimo demasiado grande.** Ponle un techo en su unidad para que falle de forma controlada y reinicie, en lugar de arrastrar a toda la máquina:

   ```ini
   [Service]
   MemoryMax=2G
   MemoryHigh=1800M
   Restart=on-failure
   ```

   `MemoryHigh` empieza a frenar (reclamar) antes de llegar al límite; `MemoryMax` mata solo a ese cgroup. `systemctl show mi-servicio -p MemoryCurrent` te dice cuánto usa ahora mismo; `systemd-cgtop` lo muestra en vivo.

2. **Otro proceso es el que se dispara y el kernel elige mal.** El OOM killer prefiere al de mayor RSS, pero puedes protegerte: `OOMScoreAdjust=-500` en tu unidad (y `+500` en el proceso prescindible) cambia la prioridad. No lo pongas en `-1000` salvo que de verdad prefieras que caiga cualquier otra cosa antes.

3. **Simplemente falta RAM.** Mide antes de comprar: `sar -r` (sysstat) o `vmstat 60` durante un día te dicen si hay picos o un crecimiento constante. Un *swapfile* pequeño (1-2 GB) no sustituye RAM, pero amortigua picos cortos y da tiempo a que `MemoryHigh` actúe.

**Si el log del kernel no dice nada de OOM**, el SIGKILL vino de usuario: un `systemctl stop` con `TimeoutStopSec` agotado (systemd envía SIGTERM y, pasados 90 s por defecto, SIGKILL; eso sí deja rastro: `State 'stop-sigterm' timed out. Killing.`), un supervisor duplicado, o alguien con `kill -9`. `journalctl _COMM=systemd -g "mi-servicio"` y `last -x` para ver quién estaba conectado a esa hora.

Comprobación tras el arreglo: provoca el pico en un entorno de pruebas (`stress-ng --vm 1 --vm-bytes 3G`, por ejemplo) y confirma que muere solo tu cgroup y que `Restart` lo levanta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero dejar de entrar por SSH con contraseña y usar solo claves. ¿Pasos exactos para no quedarme fuera del servidor?"},
            {
                "role": "assistant",
                "content": """La regla que te salva: **no cierres la sesión actual hasta haber comprobado desde otra terminal que la clave funciona**. Con eso, el orden es:

**1. Generar la clave en tu equipo** (si no la tienes). Ed25519, con frase de paso:

```bash
ssh-keygen -t ed25519 -C "portatil-ana"
```

**2. Copiarla al servidor** usando todavía la contraseña:

```bash
ssh-copy-id usuario@servidor
```

Si no tienes `ssh-copy-id` (Windows sin Git Bash), hazlo a mano: pega el contenido de `~/.ssh/id_ed25519.pub` en una línea de `~/.ssh/authorized_keys` del servidor y asegura permisos, porque sshd ignora el archivo si están abiertos:

```bash
chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys
```

**3. Probar desde una terminal nueva**, sin cerrar la vieja:

```bash
ssh -o PasswordAuthentication=no usuario@servidor
```

Si entra, la clave está bien. Si pide contraseña o falla, revisa en el servidor `sudo journalctl -u ssh -n 20` (suele ser permisos del `.ssh` o del `$HOME`).

**4. Desactivar contraseñas**, en un archivo propio en vez de editar el principal (Ubuntu incluye `/etc/ssh/sshd_config.d/*.conf`):

```bash
sudo tee /etc/ssh/sshd_config.d/10-solo-claves.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitRootLogin prohibit-password
EOF
sudo sshd -t && sudo systemctl reload ssh
```

`sshd -t` valida la sintaxis antes de recargar: un error ahí dejaría el demonio sin arrancar en el próximo reinicio, aunque la sesión actual siga viva. Y es `reload`, no `restart`: las sesiones abiertas no se tocan.

**5. Verificar que la contraseña ya no vale**, otra vez desde una terminal nueva:

```bash
ssh -o PubkeyAuthentication=no usuario@servidor
# Esperado: Permission denied (publickey).
```

Solo entonces cierras la sesión antigua.

Dos cosas más que merecen el minuto que cuestan: en Ubuntu 22.10 o posterior el socket `ssh.socket` puede ignorar un `Port` cambiado en la configuración (hay que ajustarlo con `systemctl edit ssh.socket`), y si usas un proveedor de nube, deja habilitada su consola serie o de rescate: es tu plan B si algún día una clave se pierde.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un administrador de sistemas senior. Respondes con comandos reales y explicas qué comprueba cada uno."},
            {"role": "user", "content": "Me he quedado sin espacio en /var/lib/postgresql. El disco es LVM y el grupo de volúmenes tiene 200 GB libres. ¿Cómo lo amplío en caliente?"},
            {
                "role": "assistant",
                "content": """Con LVM es una operación en caliente y sin desmontar, siempre que el sistema de archivos sea ext4 o xfs (ambos crecen montados). Son cuatro comandos; el peligro está en equivocarse de volumen, así que primero identifica.

**1. Identificar el volumen lógico que respalda esa ruta:**

```bash
findmnt -T /var/lib/postgresql
# TARGET  SOURCE                      FSTYPE
# /var    /dev/mapper/vg0-var         ext4
sudo vgs            # VFree debe mostrar los ~200 GB libres
sudo lvs -o lv_name,vg_name,lv_size
```

Anota el nombre completo (`/dev/vg0/var`) y el tipo de sistema de archivos: para xfs el comando de ampliar es distinto.

**2. Ampliar el volumen y el sistema de archivos en un solo paso:**

```bash
sudo lvextend -L +100G -r /dev/vg0/var
```

`-r` (`--resizefs`) llama a `resize2fs` (ext4) o `xfs_growfs` (xfs) según corresponda. Si prefieres usar todo lo libre: `-l +100%FREE` en lugar de `-L +100G`. Yo dejaría margen: el día que otro volumen lo necesite agradecerás no haberlo gastado todo.

**3. Comprobar:**

```bash
df -h /var/lib/postgresql
sudo lvs /dev/vg0/var
```

El tamaño nuevo tiene que verse en ambos. Si `lvs` muestra el nuevo tamaño pero `df` no, el sistema de archivos no creció: ejecuta a mano `sudo resize2fs /dev/vg0/var` (ext4) o `sudo xfs_growfs /var` (xfs, recibe el punto de montaje, no el dispositivo).

**Si `vgs` dijera que no hay espacio libre** (VFree a 0), el camino es añadir un disco al grupo primero: `pvcreate /dev/sdc` y `vgextend vg0 /dev/sdc`, y luego el `lvextend` de arriba. En máquinas virtuales, tras agrandar el disco en el hipervisor, el kernel tiene que enterarse (`echo 1 | sudo tee /sys/class/block/sda/device/rescan`), y después `pvresize /dev/sda3` si el PV ocupa una partición que también has crecido con `growpart`.

PostgreSQL no necesita reiniciarse ni enterarse de nada: escribe en el mismo punto de montaje, que ahora tiene más bloques. Verifícalo con una escritura real: `sudo -u postgres psql -c "CHECKPOINT;"` y mira que no haya errores de espacio en `journalctl -u postgresql -n 20`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cron o timers de systemd para una tarea diaria de limpieza? Me dicen que cron está obsoleto pero no veo qué gano con el cambio."},
            {
                "role": "assistant",
                "content": """Cron no está obsoleto y para una línea sencilla sigue siendo perfectamente válido. Lo que ganas con un *timer* de systemd es concreto, y decide por ti si te hace falta:

| Necesidad | cron | timer de systemd |
|---|---|---|
| Ejecutar lo que se perdió mientras la máquina estaba apagada | no (salvo anacron) | `Persistent=true` |
| Ver la última ejecución, su salida y su código de retorno | mirar `/var/log/syslog` y rezar | `systemctl status`, `journalctl -u` |
| Evitar dos ejecuciones solapadas si una tarda demasiado | hay que hacerlo a mano (`flock`) | de serie: un servicio no arranca si ya está activo |
| Limitar recursos (CPU, E/S, memoria) o endurecer el entorno | no | `Nice=`, `IOSchedulingClass=`, `MemoryMax=`, `ProtectSystem=` |
| Entorno de ejecución | mínimo y distinto al de tu sesión (el clásico «funciona a mano, no en cron») | el mismo que cualquier servicio, explícito en la unidad |

Si necesitas una sola de las dos primeras filas, el timer compensa. Así queda una limpieza diaria a las 03:30:

`/etc/systemd/system/limpieza.service`:

```ini
[Unit]
Description=Borrar temporales de más de 7 días

[Service]
Type=oneshot
ExecStart=/usr/bin/find /srv/tmp -type f -mtime +7 -delete
Nice=10
IOSchedulingClass=idle
```

`/etc/systemd/system/limpieza.timer`:

```ini
[Unit]
Description=Limpieza diaria

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
RandomizedDelaySec=15min

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now limpieza.timer
systemctl list-timers limpieza.timer      # NEXT, LAST, PASSED
```

Antes de confiar en la expresión de calendario, pídele a systemd que te la traduzca:

```bash
systemd-analyze calendar "*-*-* 03:30:00" --iterations 3
```

Imprime las tres próximas ejecuciones en hora local y UTC; es la forma de no descubrir el lunes que querías decir otra cosa. Para probar el servicio sin esperar a las 03:30: `sudo systemctl start limpieza.service` y `journalctl -u limpieza.service`.

`RandomizedDelaySec` es un detalle de buen vecino: si tienes veinte máquinas con el mismo timer, no golpean el almacenamiento compartido en el mismo segundo.

Cuándo me quedaría con cron: una tarea de un usuario sin privilegios en una máquina donde no quieres gestionar unidades (ahí `crontab -e` y, si acaso, `flock -n /tmp/limpieza.lock comando` para evitar solapes). En todo lo demás, timer.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Ubuntu Server 24.04: quiero IP fija 192.168.10.20/24, gateway 192.168.10.1 y DNS 192.168.10.1 y 1.1.1.1. La interfaz se llama enp3s0. ¿Cómo lo dejo persistente y cómo lo aplico sin perder la sesión SSH?"},
            {
                "role": "assistant",
                "content": """En Ubuntu Server la red la gestiona netplan sobre systemd-networkd. La configuración va en `/etc/netplan/` y la clave para no quedarte fuera es `netplan try`, que revierte solo si no confirmas.

**1. Mira qué archivo existe** (no crees uno nuevo si ya hay uno que gestiona la interfaz, porque se fusionan y confunden):

```bash
ls /etc/netplan/
ip -br addr show enp3s0      # confirma el nombre y la IP actual
```

**2. Escribe la configuración** (normalmente `/etc/netplan/50-cloud-init.yaml` o `00-installer-config.yaml`; si es cloud-init, desactívalo primero creando `/etc/cloud/cloud.cfg.d/99-disable-network-config.cfg` con `network: {config: disabled}`):

```yaml
network:
  version: 2
  ethernets:
    enp3s0:
      dhcp4: false
      addresses:
        - 192.168.10.20/24
      routes:
        - to: default
          via: 192.168.10.1
      nameservers:
        addresses: [192.168.10.1, 1.1.1.1]
        search: [casa.lan]
```

`gateway4` está obsoleto desde netplan 0.103; la forma actual es la ruta `to: default`. Permisos: netplan avisa si el archivo es legible por otros; déjalo en `sudo chmod 600`.

**3. Aplicar con red de seguridad:**

```bash
sudo netplan generate          # valida sintaxis y genera las unidades de networkd
sudo netplan try --timeout 60
```

`try` aplica y espera 60 s a que pulses Enter. Si la nueva IP te cortó la sesión, no podrás pulsarlo y revierte solo. Si la IP nueva es la misma por la que ya estás conectado, no notarás nada; si cambia, vuelve a conectar a la nueva y pulsa Enter antes del tiempo límite (o repite con `netplan apply` una vez confirmado que funciona).

**4. Verificar lo que importa, por capas:**

```bash
ip -br addr show enp3s0                 # 192.168.10.20/24 UP
ip route show default                   # default via 192.168.10.1 dev enp3s0
resolvectl status enp3s0                # DNS Servers: 192.168.10.1 1.1.1.1
ping -c 2 192.168.10.1 && ping -c 2 1.1.1.1 && resolvectl query ubuntu.com
```

El último comando separa los fallos: si llega al gateway pero no a 1.1.1.1, es la ruta por defecto; si llega a 1.1.1.1 pero no resuelve, es DNS.

Un error frecuente: dejar `dhcp4: true` junto con `addresses`. Funciona, pero tendrás dos IPs y dos rutas por defecto con métricas distintas y comportamientos raros según el tiempo de concesión. Una u otra.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Mi app escribe a /var/log/miapp/app.log y el archivo ya pesa 9 GB. Quiero rotarlo cada día y guardar 14 días comprimidos. La app no sabe reabrir el archivo."},
            {
                "role": "assistant",
                "content": """Con `logrotate`, que ya se ejecuta a diario en Debian/Ubuntu mediante el timer `logrotate.timer`. Como la app no reabre el archivo al recibir una señal, necesitas `copytruncate`; si no, tras renombrar el archivo la app seguiría escribiendo en el inodo viejo (el renombrado) y `app.log` nuevo se quedaría vacío.

`/etc/logrotate.d/miapp`:

```
/var/log/miapp/app.log {
    daily
    rotate 14
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
    dateext
    su miapp miapp
}
```

Qué hace cada línea que no es evidente:

- `copytruncate`: copia el contenido a `app.log-AAAAMMDD` y trunca el original a cero sin cambiar su inodo. La app no se entera. Precio: las líneas escritas durante los milisegundos de la copia pueden perderse; para un log de aplicación es aceptable, para auditoría no.
- `delaycompress`: comprime en la rotación siguiente, no en la misma. Con `copytruncate` da margen a lo que aún tuviera el búfer.
- `su miapp miapp`: logrotate se niega a rotar en directorios que no son de root y son escribibles por otros si no le dices con qué usuario hacerlo.
- `dateext`: `app.log-20250317` en vez de `app.log.1`, que es lo que quieres cuando alguien pregunte «qué pasó el martes».

**Probar sin esperar a mañana:**

```bash
sudo logrotate -d /etc/logrotate.d/miapp      # modo debug: dice qué haría, no toca nada
sudo logrotate -f /etc/logrotate.d/miapp      # fuerza una rotación real
ls -la /var/log/miapp/
```

**Sobre los 9 GB actuales:** la primera rotación los copia (necesitas 9 GB libres durante unos segundos) y luego los comprimirá al día siguiente. Si no tienes ese espacio, trunca a mano antes: `sudo truncate -s 0 /var/log/miapp/app.log` (pierdes el histórico, pero no rompes nada) y deja que logrotate se encargue a partir de ahí.

La solución estructural, cuando toques la app: que escriba a stdout/stderr y la ejecute systemd. journald rota, comprime, indexa y limita el tamaño por ti (`SystemMaxUse=2G` en `/etc/systemd/journald.conf`), y `journalctl -u miapp --since yesterday` sustituye a buscar en archivos. Mientras tanto, lo de arriba te quita el problema hoy.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo un script de backup que funciona perfecto si lo lanzo a mano, pero el servicio de systemd que lo ejecuta al arrancar falla con 'command not found' dentro del script. ¿Por qué?"},
            {"role": "assistant", "content": """Porque el entorno de un servicio no es el de tu sesión interactiva. Cuando lo lanzas a mano, tu shell ha cargado `.bashrc`/`.profile`: `PATH` incluye `/usr/local/bin`, `~/.local/bin`, lo que haya añadido pyenv, nvm o Homebrew. systemd arranca el servicio con un `PATH` mínimo (`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`) y sin `HOME` ni variables de tu perfil.

Comprueba qué comando falta: `journalctl -u backup.service -n 30` te da la línea exacta. Luego, en el script, `command -v restic` (o el que sea) desde tu sesión te dirá dónde vive. Si es `/home/ana/.local/bin/restic` o `/opt/algo/bin/restic`, ya está explicado.

Dos arreglos correctos, en orden de preferencia:

1. **Rutas absolutas en el script** para todo lo que no esté en el `PATH` estándar. Es lo más robusto: el script dice exactamente qué ejecuta.
2. **Declarar el entorno en la unidad**, si son muchos comandos:

   ```ini
   [Service]
   Environment="PATH=/opt/herramientas/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
   Environment="HOME=/var/lib/backup"
   ```

Lo que no debes hacer: `ExecStart=/bin/bash -lc 'script.sh'` para forzar un *login shell*. Funciona, pero hace que el servicio dependa de archivos de perfil de un usuario, que cambian sin que nadie revise la unidad."""},
            {"role": "user", "content": "Vale, era restic en /usr/local/bin... pero ese sí está en el PATH que dices. Ahora falla con 'unable to open config file: repository does not exist' aunque la variable RESTIC_REPOSITORY está exportada en mi .bashrc."},
            {
                "role": "assistant",
                "content": """Mismo problema, segunda capa: `.bashrc` no se ejecuta para el servicio, así que `RESTIC_REPOSITORY` y `RESTIC_PASSWORD_FILE` no existen y restic busca un repositorio en el directorio actual. El «command not found» del principio era probablemente otro binario del script; el de restic se tapaba detrás.

La solución correcta es un archivo de entorno propio del servicio, con los secretos fuera del `.bashrc` de una persona:

```bash
sudo install -o root -g root -m 600 /dev/null /etc/backup/restic.env
sudo tee /etc/backup/restic.env <<'EOF'
RESTIC_REPOSITORY=sftp:backup@nas:/repos/servidor
RESTIC_PASSWORD_FILE=/etc/backup/restic.pass
EOF
```

Y en la unidad:

```ini
[Service]
Type=oneshot
EnvironmentFile=/etc/backup/restic.env
ExecStart=/usr/local/bin/backup.sh
```

Si el repositorio es por SFTP, hay una tercera capa que caerá en cuanto arregles esta: la clave SSH. Como root (o el `User=` de la unidad) no es tu usuario, no tiene tu `~/.ssh/id_ed25519` ni tu `known_hosts`. Define el host en el `~/.ssh/config` del usuario del servicio o pasa las opciones explícitas:

```
RESTIC_REPOSITORY=sftp:backup@nas:/repos/servidor
```

con `/root/.ssh/config`:

```
Host nas
    HostName 192.168.10.5
    User backup
    IdentityFile /etc/backup/id_ed25519
    StrictHostKeyChecking accept-new
```

Prueba de que lo tienes todo sin esperar al próximo arranque, reproduciendo el entorno del servicio y no el tuyo:

```bash
sudo systemd-run --wait --pipe -p EnvironmentFile=/etc/backup/restic.env /usr/local/bin/backup.sh
```

`systemd-run` ejecuta el comando como una unidad transitoria: mismo `PATH`, mismo usuario, mismas restricciones. Si pasa ahí, pasará al arrancar. La lección general: un servicio no hereda nada de nadie; todo lo que necesite tiene que estar en la unidad o en archivos que la unidad nombra.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero borrar los archivos de más de 30 días en /srv/subidas pero algunos nombres tienen espacios y hasta saltos de línea (los suben usuarios). Mi `find ... | xargs rm` ha borrado cosas que no debía."},
            {
                "role": "assistant",
                "content": """El fallo está en la tubería: `xargs` separa por espacios y saltos de línea, así que un archivo `informe final.pdf` se convirtió en dos argumentos, `informe` y `final.pdf`, y si existía algo con esos nombres, se fue. La solución es que `find` y `xargs` se hablen con separador NUL, que es el único byte que no puede aparecer en un nombre de archivo.

**Versión segura:**

```bash
find /srv/subidas -type f -mtime +30 -print0 | xargs -0 -r rm --
```

- `-print0` / `-0`: separador NUL en ambos lados.
- `-r`: si `find` no encuentra nada, `xargs` no ejecuta `rm` con cero argumentos (evita un error inútil y, con otros comandos, sorpresas).
- `--`: fin de opciones, para que un archivo que empiece por `-` no se interprete como flag de `rm`.

**Versión aún más simple**, sin tubería, que es la que yo usaría:

```bash
find /srv/subidas -type f -mtime +30 -delete
```

`-delete` lo hace `find` directamente, sin pasar nombres por ningún sitio. Ojo con el orden: `-delete` debe ir al final; `find -delete -name x` borraría todo antes de filtrar (find avisa de eso en versiones recientes, pero no cuentes con ello).

**Antes de borrar, mira qué se va a borrar.** Sustituye la acción por un listado y cuenta:

```bash
find /srv/subidas -type f -mtime +30 -printf '%TY-%Tm-%Td %s %p\n' | sort | head -50
find /srv/subidas -type f -mtime +30 | wc -l
```

Dos detalles de `-mtime +30` que confunden: cuenta periodos de 24 h completos, así que `+30` significa «modificado hace más de 31 días»; y mira la fecha de modificación, no la de subida. Si el usuario subió hoy un archivo con fecha de 2019 conservada, se borrará. Si eso importa, usa `-newermt` con una referencia o la fecha de cambio de estado (`-ctime`), que sí refleja cuándo apareció en tu disco.

Y limita el daño por diseño: ejecuta la limpieza como un usuario que solo tenga permisos en `/srv/subidas`, o desde una unidad con `ReadWritePaths=/srv/subidas` y `ProtectSystem=strict`. Un `find` con la ruta mal escrita hace muy poco daño cuando no puede escribir fuera de su carpeta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Un proceso Java está al 100 % de CPU desde hace horas y no responde peticiones. ¿Cómo averiguo qué hace sin matarlo? Es producción."},
            {
                "role": "assistant",
                "content": """Sin matarlo y de menos a más intrusivo. Cada paso te da una pista distinta; con los tres primeros suele bastar.

**1. Qué hilo quema la CPU.** `top` por hilos, ordenado por CPU:

```bash
top -H -p PID
```

Anota el TID (columna PID en modo `-H`) del hilo o hilos al 100 %. Si es uno solo, probable bucle infinito o espera activa; si son todos los hilos del *garbage collector*, es memoria.

**2. Qué hace ese hilo en la JVM.** El volcado de hilos no detiene el proceso más que unos milisegundos:

```bash
jcmd PID Thread.print > /tmp/hilos.txt      # o: kill -3 PID, que lo escribe en stdout de la JVM
printf '%x\n' TID                           # el TID en hexadecimal
grep -A 30 "nid=0x<hex>" /tmp/hilos.txt
```

Las trazas de Java traen `nid=0x...`, el id nativo del hilo. Con eso lees exactamente en qué método está. Si en el volcado ves `"GC Thread"` o `"G1 Conc"` al 100 %, confírmalo con `jstat -gcutil PID 1000 5`: si la columna `FGC` (full GC) crece cada segundo y `O` (old gen) está al 99 %, la aplicación está estrangulada por falta de heap, no en un bucle.

**3. Si no es Java el que gira, sino el kernel por su culpa.** `strace` en un hilo concreto:

```bash
sudo strace -f -p TID -c -w     # resumen de syscalls durante unos segundos; Ctrl+C para parar
```

Miles de `futex` por segundo indican contención de bloqueos; `read`/`write` en bucle con `EAGAIN`, un descriptor no bloqueante mal manejado. `strace` ralentiza al proceso mientras está enganchado; úsalo pocos segundos.

**4. Perfil nativo sin pausar.** Para ver dónde en la pila nativa y del kernel se gasta el tiempo:

```bash
sudo perf top -p PID
```

Si todo el tiempo está en el espacio de usuario dentro de `libjvm.so`, vuelve al punto 2. Si está en el kernel (`spin_lock`, red, sistema de archivos), el problema es de E/S o de un recurso compartido.

**Qué hacer con lo que encuentres:**

- Bucle en código propio: ya tienes método y línea; el arreglo es de código, y mientras tanto decide con negocio si reiniciar es aceptable.
- GC al límite: `jcmd PID GC.heap_dump /tmp/heap.hprof` antes de reiniciar, para analizar la fuga con calma (ojo: el volcado pausa el proceso unos segundos y ocupa tanto disco como el heap). Después, reinicio con más `-Xmx` solo si el análisis dice que el consumo es legítimo.
- Contención: el volcado de hilos muestra decenas de hilos `BLOCKED` esperando el mismo monitor; el dueño del bloqueo (`locked <0x...>`) es el culpable.

Guarda siempre los volcados antes de reiniciar. Reiniciar «arregla» y borra la única evidencia; la próxima vez estarás igual.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi herramienta de desarrollo falla con 'ENOSPC: System limit for number of file watchers reached'. El disco tiene espacio de sobra."},
            {
                "role": "assistant",
                "content": """El mensaje engaña: ese `ENOSPC` no es de disco, es el límite de **observadores de inotify** por usuario. Las herramientas que vigilan cambios (webpack, Vite, VS Code, `cargo watch`) registran un *watch* por cada archivo o directorio, y con `node_modules` dentro del árbol se superan los 8192 (o 65536) que trae el sistema por defecto.

Ver el límite actual y cuántos usas:

```bash
cat /proc/sys/fs/inotify/max_user_watches
find /proc/*/fd -lname anon_inode:inotify -printf '%h\n' 2>/dev/null | cut -d/ -f3 | xargs -I{} sh -c 'echo "$(cat /proc/{}/comm) $(grep -c inotify /proc/{}/fdinfo/* 2>/dev/null)"' | sort | uniq -c | sort -rn | head
```

Subirlo de forma persistente, en un archivo propio de sysctl:

```bash
echo 'fs.inotify.max_user_watches = 524288' | sudo tee /etc/sysctl.d/60-inotify.conf
sudo sysctl --system
sysctl fs.inotify.max_user_watches     # debe devolver 524288
```

`sysctl --system` relee todos los archivos de `/etc/sysctl.d/` en orden, igual que hace el arranque; así compruebas que el archivo se aplica y no solo el valor en caliente. Cada *watch* cuesta alrededor de 1 KB de memoria del kernel: medio millón son unos 500 MB *como máximo* y solo si de verdad se usan, así que en un equipo de desarrollo es un valor razonable. `max_user_instances` (número de descriptores inotify, 128 por defecto) rara vez hay que tocarlo.

El arreglo de raíz, además del límite: que la herramienta no vigile lo que no cambia. En Vite, `server.watch.ignored`; en VS Code, `files.watcherExclude` con `**/node_modules/**` y `**/.git/objects/**`; en webpack, `watchOptions.ignored`. Con eso un proyecto grande pasa de 200 000 watches a unos miles, y el arranque de la herramienta se nota más rápido.

El mismo patrón de nombre engañoso vale para otros errores con `ENOSPC` o `EMFILE` que no hablan de disco: `ulimit -n` (archivos abiertos) y `fs.file-max` son los otros dos límites que suelen aparecer disfrazados.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero que un usuario pueda reiniciar nginx con sudo pero nada más. ¿Cómo lo pongo en sudoers sin romper el archivo?"},
            {
                "role": "assistant",
                "content": """Con un archivo propio en `/etc/sudoers.d/` editado con `visudo`, que valida la sintaxis antes de guardar. Un error en sudoers deja a todo el mundo sin `sudo`, incluido tú; `visudo` es lo que te protege.

```bash
sudo visudo -f /etc/sudoers.d/nginx-operador
```

Contenido:

```
Cmnd_Alias NGINX_CTL = /usr/bin/systemctl restart nginx.service, \
                       /usr/bin/systemctl reload nginx.service, \
                       /usr/bin/systemctl status nginx.service
ana ALL=(root) NOPASSWD: NGINX_CTL
```

Detalles que marcan la diferencia entre «funciona» y «es seguro»:

- **Rutas absolutas y argumentos exactos.** `systemctl restart nginx.service` permite solo eso. Si escribieras `/usr/bin/systemctl restart *`, el comodín dejaría reiniciar cualquier servicio, incluido `ssh`.
- **Nada de `/usr/bin/systemctl` a pelo** (sin argumentos): daría control total sobre todos los servicios y, con `systemctl edit`, un editor como root.
- Comprueba la ruta real del binario con `command -v systemctl`; en Debian/Ubuntu modernos es `/usr/bin/systemctl` (`/bin` es un enlace a `/usr/bin`, pero sudoers compara la cadena que escribe el usuario con la de la regla, así que conviene que coincidan).

Verificación desde la cuenta del usuario:

```bash
sudo -l                                   # lista lo permitido
sudo systemctl reload nginx.service       # debe funcionar sin contraseña
sudo systemctl restart ssh.service        # debe denegar: "no está autorizado"
```

Y una comprobación general del conjunto, útil después de cualquier cambio: `sudo visudo -c` valida todos los archivos de sudoers y de `sudoers.d`.

Si en vez de una persona es un proceso (un *webhook* de despliegue, por ejemplo), prefiero no usar sudo: una unidad de systemd con `PolicyKit` o, más simple, un *socket* o *path unit* que el proceso dispara creando un archivo en una carpeta donde sí puede escribir. Así el proceso no tiene ninguna capacidad de root, ni siquiera acotada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Las conexiones TLS desde un servidor a una API externa fallan con 'certificate is not yet valid' desde esta mañana. El certificado del proveedor es correcto."},
            {
                "role": "assistant",
                "content": """Si el certificado es correcto y «todavía no es válido», el que está mal es **el reloj del servidor**: va atrasado, probablemente horas o días. TLS compara las fechas del certificado con la hora local; con el reloj en el pasado, un certificado emitido esta noche parece del futuro. Kerberos, firmas de la nube (AWS exige menos de 5 minutos de desvío), tokens JWT y 2FA fallan por lo mismo.

**Confirmar:**

```bash
timedatectl
```

Fíjate en tres líneas: `Local time` (compárala con tu móvil), `System clock synchronized: no` y `NTP service: inactive` o `active`. Un `no` con el servicio activo significa que no consigue alcanzar los servidores NTP (cortafuegos bloqueando UDP/123 es lo habitual en redes corporativas).

**Arreglar según lo que uses:**

- systemd-timesyncd (Ubuntu por defecto):

  ```bash
  sudo timedatectl set-ntp true
  timedatectl timesync-status      # muestra servidor, offset y si llegan respuestas
  ```

  Si el servidor público no responde, apunta a uno interno en `/etc/systemd/timesyncd.conf` (`NTP=ntp.empresa.lan`) y `systemctl restart systemd-timesyncd`.

- chrony (Debian, RHEL, servidores con exigencias de precisión):

  ```bash
  chronyc tracking      # "Leap status: Normal", "System time ... slow/fast by X seconds"
  chronyc sources -v    # qué fuentes responden (^* es la elegida)
  sudo chronyc makestep # corrige de golpe si el desvío es grande
  ```

Si el reloj está muy desviado (horas), timesyncd hace un salto al arrancar pero chrony por defecto solo corrige a saltos los tres primeros ajustes (`makestep 1.0 3` en `chrony.conf`); de ahí el `makestep` manual.

**Verificar:** `timedatectl` debe decir `synchronized: yes` y la prueba real:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://api.proveedor.example/salud
```

**Por qué pasó y cómo evitarlo:** en una máquina virtual o un portátil que estuvo apagado, el reloj de hardware (RTC) arranca con la hora que tenía o con la del hipervisor; sin NTP alcanzable, nadie lo corrige. Deja NTP monitorizado igual que el disco: una alerta si `synchronized` pasa a `no` durante más de una hora. Y comprueba `hwclock --show` frente a `date`: si el RTC está en hora local en vez de UTC (`timedatectl` lo avisa con *RTC in local TZ: yes*), cada cambio de horario de verano te volverá a desviar una hora.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un asistente experto en administración de sistemas. Respondes en español, con precisión y sin relleno."},
            {"role": "user", "content": "Tengo 15 servidores Ubuntu y me da miedo actualizar paquetes porque una vez se me reinició un servicio y hubo caída. ¿Cómo gestiono las actualizaciones de forma segura?"},
            {
                "role": "assistant",
                "content": """Separa tres cosas que ahora mismo tienes mezcladas: **actualizaciones de seguridad** (automáticas, siempre), **actualizaciones del resto** (programadas y por oleadas) y **reinicios de servicios** (controlados por ti). Lo que te asustó fue lo tercero, y tiene solución independiente.

**1. Seguridad en automático con `unattended-upgrades`**, que en Ubuntu Server ya viene instalado. Revisa `/etc/apt/apt.conf.d/50unattended-upgrades`:

```
Unattended-Upgrade::Allowed-Origins {
    "${distro_id}:${distro_codename}-security";
    "${distro_id}ESMApps:${distro_codename}-apps-security";
};
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Mail "ops@empresa.example";
Unattended-Upgrade::MailReport "on-change";
```

Solo el origen `-security`. El reinicio automático desactivado: un *kernel* nuevo esperará a que tú decidas. Prueba la configuración sin aplicar nada: `sudo unattended-upgrade --dry-run --debug`.

**2. El resto, por oleadas.** Una vez al mes, primero en 2 servidores no críticos, al día siguiente en 5, luego el resto:

```bash
sudo apt update
apt list --upgradable
sudo apt upgrade -y          # nunca dist-upgrade/full-upgrade en automático
```

Si un paquete concreto no debe moverse (una versión de PostgreSQL que la app exige): `sudo apt-mark hold postgresql-16` y `apt-mark showhold` para no olvidarte de que existe.

**3. Reinicios controlados.** Después de actualizar, pregunta qué servicios cargan bibliotecas viejas:

```bash
sudo needrestart -r l       # lista, sin reiniciar nada
```

`needrestart` también se ejecuta solo tras `apt` y, en modo interactivo, te deja elegir. Para los servidores, fija en `/etc/needrestart/needrestart.conf`:

```perl
$nrconf{restart} = 'l';   # solo listar, nunca reiniciar por su cuenta
```

Así la actualización no toca servicios; tú los reinicias en la ventana que elijas, uno por uno, y con `systemctl status` después de cada uno. Para el kernel, `needrestart -k` te dice si el que corre es el instalado.

**Lo que te protege de verdad:** una instantánea o copia de seguridad antes de la oleada (en máquinas virtuales, *snapshot* del hipervisor; con LVM, `lvcreate -s`), y una lista escrita de qué comprobar tras cada servidor (un `curl` a su salud, un `systemctl --failed`). `systemctl --failed` vacío y la comprobación de la aplicación en verde son el criterio de «este servidor está hecho»; sin eso no pasas al siguiente.

Para 15 máquinas aún compensa hacerlo a mano con una sesión por servidor; a partir de 30, Ansible con `serial: 20%` y `any_errors_fatal: true` hace exactamente estas oleadas y se detiene al primer fallo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi servicio Node necesita escuchar en el puerto 80 pero no quiero ejecutarlo como root. ¿Qué opciones tengo?"},
            {"role": "assistant", "content": """Tres, de más a menos recomendable para un servicio web:

**1. Un proxy inverso delante** (nginx o Caddy) que escucha en 80/443 como servicio del sistema y reenvía a tu Node en `127.0.0.1:3000`. Es lo habitual en producción porque además te da TLS, compresión, límites de conexión y logs de acceso sin tocar la app.

**2. Darle solo la capacidad de puertos privilegiados**, si quieres que Node escuche directamente. En la unidad de systemd:

```ini
[Service]
User=nodeapp
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ExecStart=/usr/bin/node /opt/app/server.js
```

El proceso sigue siendo un usuario normal; solo tiene permiso para `bind()` en puertos bajos. `NoNewPrivileges` evita que lo escale con un binario setuid.

**3. Bajar el umbral de puerto privilegiado** en el kernel:

```bash
echo 'net.ipv4.ip_unprivileged_port_start = 80' | sudo tee /etc/sysctl.d/60-puertos.conf
sudo sysctl --system
```

Afecta a todos los usuarios de la máquina: cualquiera podría ocupar el 80. Solo tiene sentido en un contenedor o en una máquina dedicada a ese servicio.

Lo que no haría: `setcap cap_net_bind_service=+ep /usr/bin/node`. Funciona, pero da la capacidad a *todos* los procesos de Node de la máquina y se pierde cada vez que el paquete se actualiza."""},
            {"role": "user", "content": "He puesto la opción 2 y arranca, pero cuando la app intenta leer /etc/ssl/private/clave.pem da EACCES. Antes como root funcionaba."},
            {
                "role": "assistant",
                "content": """Correcto y esperado: `CAP_NET_BIND_SERVICE` solo afecta a abrir puertos. Leer `/etc/ssl/private/` requiere permiso de archivo, y ese directorio es `drwx--x---  root ssl-cert` por diseño: solo root y el grupo `ssl-cert` entran.

Dos formas limpias; elige por quién gestiona la clave.

**a) Añadir el usuario al grupo `ssl-cert`**, que existe en Debian/Ubuntu justamente para esto:

```bash
sudo usermod -aG ssl-cert nodeapp
sudo chgrp ssl-cert /etc/ssl/private/clave.pem
sudo chmod 640 /etc/ssl/private/clave.pem
sudo systemctl restart nodeapp.service
```

Comprueba desde el usuario del servicio, que es lo que importa: `sudo -u nodeapp cat /etc/ssl/private/clave.pem > /dev/null && echo OK`. Si la unidad tiene `Group=` o `DynamicUser=`, los grupos suplementarios no se aplican solos: añade `SupplementaryGroups=ssl-cert` en `[Service]`.

**b) Que systemd le pase la clave sin que el usuario pueda leerla del disco**, con credenciales de servicio (systemd 250 o posterior, Ubuntu 22.04 en adelante):

```ini
[Service]
LoadCredential=clave.pem:/etc/ssl/private/clave.pem
```

systemd lee el archivo como root y lo expone al proceso en `$CREDENTIALS_DIRECTORY/clave.pem`, en un sistema de archivos en memoria accesible solo para ese servicio. En la app: `fs.readFileSync(path.join(process.env.CREDENTIALS_DIRECTORY, 'clave.pem'))`. Ventaja: el usuario `nodeapp` no obtiene acceso permanente a `/etc/ssl/private`; si la app se compromete, el atacante solo ve esa clave y solo mientras el servicio corre.

Yo usaría (b) para una app nueva y (a) si no quieres tocar código hoy. En ambos casos, revisa que la clave no esté también en un lugar legible por todos (`find / -name 'clave.pem' -perm -o=r 2>/dev/null`): es el error que suele acompañar a «antes funcionaba como root».""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Añadí un disco de datos nuevo al fstab y al reiniciar el servidor se quedó en modo emergencia. Tuve que ir físicamente. ¿Qué hice mal y cómo evito que vuelva a pasar?"},
            {
                "role": "assistant",
                "content": """Pasaron dos cosas a la vez: la entrada tenía algo mal (nombre de dispositivo, UUID, tipo o punto de montaje) y, como no llevaba `nofail`, systemd trató el fallo de montaje como fatal y paró el arranque. La primera es un error puntual; la segunda es la que convierte un error puntual en una visita al centro de datos.

**Cómo escribir la entrada para que no vuelva a ocurrir:**

```
UUID=3f1c2a9e-...   /srv/datos   ext4   defaults,nofail,x-systemd.device-timeout=10s   0   2
```

- **`UUID=`** en vez de `/dev/sdb1`. Las letras cambian si añades o quitas discos, o si el controlador los enumera en otro orden; el UUID no. Obténlo con `lsblk -f` o `blkid /dev/sdb1`.
- **`nofail`**: si el disco no aparece, el arranque sigue sin él. Imprescindible para cualquier disco que no sea `/`, `/usr` o `/var`.
- **`x-systemd.device-timeout=10s`**: cuánto espera al dispositivo antes de rendirse; por defecto son 90 s de pantalla aparentemente colgada.
- El `2` final: `fsck` después de la raíz. Pon `0` si es xfs o si el sistema de archivos lo gestiona otro (btrfs, zfs).

**Validar antes de reiniciar**, que es lo que faltó:

```bash
sudo findmnt --verify --verbose      # analiza fstab entrada por entrada y señala errores
sudo mount -a                        # monta todo lo que no esté montado; si algo falla, lo dice ahora
sudo systemctl daemon-reload         # regenera las unidades .mount a partir del fstab
findmnt /srv/datos
```

`findmnt --verify` detecta UUID inexistentes, tipos de sistema de archivos sin soporte y puntos de montaje que no son directorios. `mount -a` es la prueba real: si pasa, el arranque también pasará (con la salvedad del orden de dependencias, que `nofail` ya desarma).

**Si vuelve a pasar**, no hace falta ir: en el modo emergencia, la contraseña de root te da una shell; `journalctl -xb` muestra qué unidad `.mount` falló y por qué, y `mount -o remount,rw /` seguido de editar `/etc/fstab` lo arregla. Para servidores sin acceso físico cómodo, deja un *out-of-band* (IPMI/iDRAC/consola serie del hipervisor) probado; un fstab es la causa más tonta y más frecuente de necesitarlo.

Para discos que se montan solo cuando se usan (un almacenamiento de copias, por ejemplo), `noauto,x-systemd.automount` los monta a demanda al primer acceso y nunca retrasan el arranque.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Our Nginx + Node setup started returning 502s under load and the Node logs are full of 'EMFILE: too many open files'. The box has plenty of RAM. What's going on and how do I fix it properly on a systemd-managed service?"},
            {
                "role": "assistant",
                "content": """`EMFILE` means the process hit its **per-process limit of open file descriptors**, not a system-wide shortage. Every socket, every open file, every pipe counts. Under load, Node is holding thousands of client connections plus upstream connections to your database or APIs, and the default soft limit on most distributions is 1024. Nginx then sees the upstream refuse or reset connections and answers 502.

**Confirm it on the live process** instead of guessing:

```bash
PID=$(systemctl show -p MainPID --value nodeapp.service)
grep 'open files' /proc/$PID/limits          # Soft Limit / Hard Limit in effect for THIS process
ls /proc/$PID/fd | wc -l                     # how many it currently holds
ss -tnp | grep -c "pid=$PID"                 # how many of those are TCP sockets
```

If the soft limit reads 1024 and the fd count sits right below it during the incident, that is your culprit.

**Fix it where the service is defined.** Editing `/etc/security/limits.conf` does nothing for systemd services: PAM limits apply to login sessions, not to units. Use a drop-in:

```bash
sudo systemctl edit nodeapp.service
```

```ini
[Service]
LimitNOFILE=65536
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart nodeapp.service
grep 'open files' /proc/$(systemctl show -p MainPID --value nodeapp.service)/limits
```

The last command should now print 65536 for both columns. Pick a number from measurement, not folklore: if peak concurrency is 8k connections and each needs roughly two descriptors (client + upstream), 32k leaves headroom; 65536 is a comfortable ceiling for a single Node process.

**Check the two layers around it**, because the limit tends to be hit elsewhere once Node stops being the bottleneck:

- Nginx has its own: `worker_rlimit_nofile 65536;` in the main context and `worker_connections 16384;` inside `events`. Nginx needs two descriptors per proxied request (client + upstream).
- The kernel's global ceiling: `sysctl fs.file-max` (usually in the millions on modern kernels; `cat /proc/sys/fs/file-nr` shows allocated/free/max). Rarely the problem, but worth one glance.

**Then ask why so many descriptors are open.** A limit raise is correct, but if `ls /proc/$PID/fd | wc -l` keeps growing while traffic is flat, you have a leak: sockets never closed on error paths, or an HTTP agent with `keepAlive` and no `maxSockets`. `ss -tnp state close-wait | grep -c "pid=$PID"` is a quick tell: hundreds of `CLOSE-WAIT` sockets mean the peer hung up and your code never called `end()`/`destroy()`. Raising the limit buys time; fixing the leak removes the incident.""",
            },
        ]
    },
]
