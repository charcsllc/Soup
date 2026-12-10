"""05_sistemas/03: redes y protocolos (direccionamiento, conmutación, enrutamiento, DNS, TCP, diagnóstico, VPN, Wi-Fi)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Tengo la red 10.40.0.0/22 y necesito dividirla en una subred para 400 equipos de oficina, otra para 120 cámaras, otra para 50 servidores y una para 10 enlaces de gestión. ¿Cómo la parto?"},
            {
                "role": "assistant",
                "content": """Un /22 son 1024 direcciones (10.40.0.0 a 10.40.3.255). Se parte por tamaño, de mayor a menor, redondeando cada necesidad a la potencia de 2 que la cubre **contando las dos direcciones que no se usan** (red y difusión) y, si hay puerta de enlace, una más.

| Uso | Hosts necesarios | Bloque mínimo | Prefijo | Rango |
|---|---|---|---|---|
| Oficina | 400 (+1 gateway) | 512 | /23 | 10.40.0.0 – 10.40.1.255 |
| Cámaras | 120 (+1) | 128 | /25 | 10.40.2.0 – 10.40.2.127 |
| Servidores | 50 (+1) | 64 | /26 | 10.40.2.128 – 10.40.2.191 |
| Gestión | 10 (+1) | 16 | /28 | 10.40.2.192 – 10.40.2.207 |
| Libre | | | | 10.40.2.208 – 10.40.3.255 |

Por qué cada prefijo:

- 400 + 1 + 2 = 403 → la potencia de 2 siguiente es 512 → 32 − log₂(512) = 32 − 9 = **/23**. Un /24 (254 útiles) no llega.
- 120 + 1 + 2 = 123 → 128 → **/25** (126 útiles; justo, pero vale; si prevés crecer, /24).
- 50 + 1 + 2 = 53 → 64 → **/26** (62 útiles).
- 10 + 1 + 2 = 13 → 16 → **/28** (14 útiles).

El orden importa: al asignar primero el bloque más grande, los siguientes caen automáticamente en límites alineados (un /25 debe empezar en múltiplo de 128 dentro del tercer octeto, un /26 en múltiplo de 64...). Si asignaras la gestión primero en 10.40.0.0/28, el /23 ya no cabría alineado.

**Verificación por un segundo camino**, sumando: 512 + 128 + 64 + 16 = 720 direcciones usadas de 1024; quedan 304 (10.40.2.208–10.40.3.255: 48 del resto del tercer octeto más 256 del cuarto bloque /24 completo). Y comprobando que ningún rango se solapa: el final de cada uno es exactamente el anterior al inicio del siguiente.

Puertas de enlace y máscaras para configurar:

- Oficina: gateway 10.40.0.1, máscara 255.255.254.0, difusión 10.40.1.255.
- Cámaras: 10.40.2.1, 255.255.255.128, difusión 10.40.2.127.
- Servidores: 10.40.2.129, 255.255.255.192, difusión 10.40.2.191.
- Gestión: 10.40.2.193, 255.255.255.240, difusión 10.40.2.207.

Un consejo de diseño que no es aritmética: deja las cámaras en su propia VLAN sin ruta hacia la oficina salvo hacia el grabador. Son los dispositivos peor mantenidos de cualquier red, y la subred separada solo protege si el enrutamiento entre ellas también está restringido.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "He creado la VLAN 20 en dos switches Cisco pero los equipos de la VLAN 20 de un switch no ven a los del otro. Entre switches hay un cable en el puerto Gi1/0/24 de cada uno."},
            {
                "role": "assistant",
                "content": """Lo más probable: el enlace entre switches está en modo acceso (por defecto en la VLAN 1) y no transporta la VLAN 20. Tiene que ser un **troncal** que permita esa VLAN en ambos extremos, y la VLAN 20 tiene que existir en los dos switches.

**1. Mira cómo está el puerto en cada switch:**

```
show interfaces Gi1/0/24 switchport
show interfaces trunk
show vlan brief
```

En `switchport` busca `Administrative Mode` y `Operational Mode`: si dice `static access`, ahí está. En `show vlan brief` comprueba que la VLAN 20 existe en **ambos** (un troncal no crea la VLAN en el otro lado; VTP podría, pero no asumas que está configurado).

**2. Configura el troncal en los dos switches, idéntico:**

```
configure terminal
vlan 20
 name Oficina
exit
interface Gi1/0/24
 description Troncal hacia SW2
 switchport trunk encapsulation dot1q      ! solo en modelos que aún lo piden (3560/3750); en 2960/9200 no existe
 switchport mode trunk
 switchport trunk allowed vlan 1,10,20
 switchport trunk native vlan 1
 switchport nonegotiate
end
write memory
```

- `allowed vlan` explícito: un troncal que permite todo (el valor por defecto) es cómodo hoy y una fuga de tráfico mañana. Para añadir una VLAN sin borrar la lista: `switchport trunk allowed vlan add 30` (sin `add` sustituye la lista entera; es el error clásico).
- `native vlan` igual en los dos extremos; si no coincide, el switch avisa (`%CDP-4-NATIVE_VLAN_MISMATCH`) y el tráfico sin etiqueta cae en VLAN distintas a cada lado.
- `nonegotiate` desactiva DTP, que no necesitas entre dos switches tuyos y es una vía de ataque conocida.

**3. Verificar:**

```
show interfaces trunk
```

Deben aparecer Gi1/0/24 con `Mode: on`, `Encapsulation: 802.1q`, y la VLAN 20 en las tres listas: *allowed*, *allowed and active* y *in spanning tree forwarding state and not pruned*. Si está en *allowed* pero no en *active*, la VLAN no existe en ese switch; si está en *active* pero no en *forwarding*, STP la tiene bloqueada (`show spanning-tree vlan 20`).

Y la prueba de verdad: desde un equipo de la VLAN 20 en SW1, `ping` a uno de la VLAN 20 en SW2. Si falla todavía, `show mac address-table vlan 20` en los dos switches: la MAC del equipo remoto debe aprenderse por Gi1/0/24. Si no aparece, el tráfico no cruza; si aparece y el ping falla, el problema es del host (cortafuegos de Windows, que por defecto bloquea ICMP de entrada en perfil público).

**Nota sobre los puertos de acceso:** los equipos deben estar en puertos con `switchport mode access` y `switchport access vlan 20`; `spanning-tree portfast` en esos puertos acelera el enlace al conectar. No pongas `portfast` ni `bpduguard disable` en el troncal.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Los equipos de la VLAN 30 no reciben IP por DHCP. El servidor DHCP está en la VLAN 10 y funciona bien para esa VLAN."},
            {
                "role": "assistant",
                "content": """DHCP funciona por difusión y la difusión no cruza VLAN. El servidor en la VLAN 10 nunca oye el `DISCOVER` de la VLAN 30 a menos que el router (o switch de capa 3) que tiene la puerta de enlace de la VLAN 30 lo reenvíe como unidifusión: eso es el **agente de retransmisión DHCP**, y es lo que falta.

**En el dispositivo que enruta la VLAN 30** (la interfaz SVI o subinterfaz con su gateway):

Cisco IOS:

```
interface Vlan30
 ip address 10.30.0.1 255.255.255.0
 ip helper-address 10.10.0.5
```

`ip helper-address` toma las difusiones UDP de esa interfaz (por defecto DHCP 67, DNS 53, TFTP 69, NetBIOS 137/138, TACACS 49 y alguna más) y las envía como unidifusión al servidor, poniendo en el campo `giaddr` la dirección de la interfaz de entrada (10.30.0.1). Con `giaddr` el servidor sabe de qué ámbito dar la dirección. Para no reenviar los otros protocolos: `no ip forward-protocol udp tftp`, etc.

Linux con `dhcrelay` (isc-dhcp-relay) o con un router MikroTik, pfSense u otro: la opción se llama «DHCP relay» y pide lo mismo: interfaz de escucha y dirección del servidor.

**En el servidor DHCP**, tiene que existir un ámbito que **contenga a `giaddr`**: 10.30.0.0/24 con rango, máscara y opción 3 (router) = 10.30.0.1. Si el ámbito no existe o está desactivado, el servidor ignora la petición en silencio (en Windows aparece el evento 1046 o un rechazo en el log de auditoría de DHCP).

**Verificar por capas, en orden:**

1. En el equipo cliente: `ipconfig /renew` (Windows) o `sudo dhclient -v eth0` (Linux, muestra los DISCOVER/OFFER).
2. En el router: `debug ip dhcp server packet` (Cisco; úsalo con cuidado en producción) o un contador de retransmitidos `show ip dhcp relay statistics` donde exista. Debes ver la petición entrar por Vlan30 y salir hacia 10.10.0.5.
3. En el servidor: captura con `tcpdump -ni eth0 udp port 67` (o Wireshark con filtro `bootp`). Debe llegar un DISCOVER con `giaddr = 10.30.0.1` y salir un OFFER hacia 10.30.0.1. Si llega y no sale, es el ámbito; si no llega, el camino entre el router y el servidor (ruta de vuelta, cortafuegos que bloquea UDP/67 desde 10.30.0.1).
4. La ruta de vuelta: el servidor tiene que saber llegar a 10.30.0.1 (`route print` o `ip route`). Si el servidor tiene como gateway un cortafuegos que no conoce la VLAN 30, el OFFER se pierde.

Un detalle que engaña: con `ip helper-address`, el cliente puede recibir dirección pero con **puerta de enlace equivocada** si copiaste el ámbito de la VLAN 10 y dejaste la opción 3 en 10.10.0.1. El `ipconfig` del cliente lo delata: pide IP de la 30 y gateway de la 10, y navega hasta que intenta salir.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Un dominio concreto no resuelve desde la oficina (SERVFAIL) pero desde mi móvil con datos sí. Otros dominios funcionan. ¿Dónde está el problema?"},
            {
                "role": "assistant",
                "content": """`SERVFAIL` es distinto de `NXDOMAIN`: no dice «no existe», dice «no he podido resolverlo». Suele ser un fallo de validación DNSSEC o un problema entre tu resolutor y los servidores autoritativos de ese dominio. La forma de localizarlo es preguntar a distintos resolutores y luego recorrer la cadena.

**1. ¿Es tu resolutor o el dominio?** Pregunta a tres sitios:

```bash
dig ejemplo.com A                       # tu resolutor (el de la oficina)
dig @1.1.1.1 ejemplo.com A              # Cloudflare
dig @8.8.8.8 ejemplo.com A +cd          # Google con "checking disabled": salta la validación DNSSEC
```

- Si los públicos responden y el tuyo da SERVFAIL: el problema es tu resolutor (caché envenenada o vieja, reenviador roto, DNSSEC).
- Si todos dan SERVFAIL salvo el `+cd`: el dominio tiene **DNSSEC roto** (firmas caducadas, DS en el padre que no coincide con la clave). Lo confirma `dig ejemplo.com +dnssec` mostrando `SERVFAIL` y https://dnsviz.net lo dibuja. No es tu red: el dueño del dominio tiene que arreglarlo; tu móvil funciona porque el resolutor de la operadora no valida.
- Si todos fallan incluso con `+cd`: los autoritativos del dominio están caídos o mal delegados.

**2. Si es tu resolutor**, recorre la cadena desde la raíz saltándote la caché:

```bash
dig +trace ejemplo.com A
```

Verás la delegación raíz → `.com` → servidores NS de `ejemplo.com` → respuesta. Donde se corta la traza está el fallo. Casos típicos: tu cortafuegos bloquea respuestas DNS de más de 512 bytes o fragmentadas (DNSSEC las hace grandes) y el resolutor no consigue hablar con los autoritativos; `dig +trace +bufsize=1232` suele pasar y confirma el diagnóstico (1232 es el tamaño que evita fragmentación).

**3. Mira el resolutor por dentro.** Si es un Windows Server DNS, `Get-DnsServerCache | Where-Object HostName -like "*ejemplo*"` y `Clear-DnsServerCache` para descartar caché; si reenvía a un proveedor, `Get-DnsServerForwarder` y prueba cada reenviador con `dig @reenviador`. Si es Unbound o BIND, `unbound-control lookup ejemplo.com` o el log con `querylog` y `dnssec` muestran el motivo exacto del SERVFAIL (`validation failure`, `all servers failed`).

**4. Arreglo según causa:**

- Caché: `Clear-DnsServerCache` o `rndc flushname ejemplo.com` / `unbound-control flush_zone ejemplo.com`. Vuelve a resolver.
- Reenviador caído: cambia el orden o añade uno; verifica con `dig @cada_uno`.
- Cortafuegos y tamaño de paquete: permite UDP/53 con respuestas grandes y fragmentos, o fuerza EDNS buffer a 1232 en el resolutor (`edns-buffer-size: 1232` en Unbound; es el valor recomendado desde 2020).
- DNSSEC roto en el dominio ajeno: puedes añadir una excepción temporal de validación (`domain-insecure: "ejemplo.com"` en Unbound; *Negative Trust Anchor* en el DNS de Windows con `Add-DnsServerTrustAnchor`... no: en Windows la vía es desactivar la validación solo para ese nombre con una zona de reenvío condicional sin DNSSEC). Avisa al dueño del dominio; la excepción debe caducar.

Para no repetir el diagnóstico la próxima vez: monitoriza la resolución de tus dominios críticos desde el resolutor interno **y** desde uno externo. Que difieran es la señal.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de redes. Explicas el porqué y das los comandos exactos."},
            {"role": "user", "content": "Desde que montamos una VPN site-to-site, las webs cargan a medias y SSH funciona pero scp de archivos grandes se cuelga. Ping funciona perfecto."},
            {
                "role": "assistant",
                "content": """Síntoma de libro de **MTU**: los paquetes pequeños (ping, el intercambio de claves de SSH, las cabeceras HTTP) pasan; los grandes (datos de scp, cuerpos de página) no caben en el túnel con las cabeceras añadidas, y en algún punto se descartan sin avisar. Cuando el mensaje ICMP «fragmentación necesaria» no llega al emisor (un cortafuegos lo bloquea), el *Path MTU Discovery* falla y las conexiones se quedan colgadas en vez de adaptarse.

**1. Medir el MTU real del camino** desde un equipo de un lado hacia uno del otro:

```bash
# Linux: -M do prohíbe fragmentar; -s es el tamaño de datos ICMP (sin las 28 bytes de cabeceras)
ping -M do -s 1472 10.2.0.10      # 1472 + 28 = 1500: ¿pasa?
ping -M do -s 1400 10.2.0.10
ping -M do -s 1372 10.2.0.10      # 1400 bytes totales
```

```
rem Windows
ping -f -l 1472 10.2.0.10
ping -f -l 1372 10.2.0.10
```

Baja el tamaño hasta que responda. El mayor que pasa más 28 es el MTU del camino. Con IPsec en modo túnel sobre IPv4 suelen quedar entre 1400 y 1440; con WireGuard, 1420 por defecto; con PPPoE debajo, menos.

**2. Dos arreglos, y conviene aplicar ambos:**

**a) MSS clamping** en los extremos del túnel: el router reescribe el tamaño máximo de segmento TCP en el SYN para que los hosts nunca generen segmentos que no quepan. No depende de que el ICMP llegue a nadie.

- Cisco IOS, en la interfaz del túnel (o en la interna): `ip tcp adjust-mss 1360`.
- Linux con nftables:

  ```
  table inet mangle {
      chain forward {
          type filter hook forward priority mangle;
          oifname "wg0" tcp flags syn tcp option maxseg size set rt mtu
      }
  }
  ```

  (`set rt mtu` usa el MTU de la ruta de salida; con iptables: `-A FORWARD -o wg0 -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`).
- pfSense/OPNsense: en la configuración del túnel, campo MSS; MikroTik: `change-mss` en mangle.

El MSS correcto es MTU del túnel − 40 (20 de IP + 20 de TCP). Si el MTU medido es 1400, MSS 1360.

**b) Dejar pasar ICMP tipo 3 código 4** («fragmentation needed») en los cortafuegos de ambos lados, para que el PMTUD funcione también con UDP, QUIC y todo lo que no sea TCP. Bloquear todo ICMP «por seguridad» es la causa de la mitad de estos casos.

**3. Verificar:**

```bash
scp archivo_de_200MB usuario@10.2.0.10:/tmp/      # debe completarse a velocidad normal
curl -o /dev/null -s -w '%{size_download} %{time_total}\\n' http://10.2.0.20/pagina-grande
```

Y en una captura en el router (`tcpdump -ni wg0 'tcp[tcpflags] & tcp-syn != 0'`), los SYN deben llevar `mss 1360` tras el clamping.

Por qué el ping «funciona perfecto» y engaña: un ping por defecto lleva 56 bytes de datos (84 totales en Linux, 60 en Windows); nunca se acerca al límite. Por eso el primer paso del diagnóstico es siempre un ping grande con la fragmentación prohibida, no un ping normal.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "netstat me muestra cientos de conexiones en CLOSE_WAIT hacia mi servicio y va creciendo hasta que deja de aceptar conexiones. ¿Es la red o es mi programa?"},
                {
                "role": "assistant",
                "content": """Es tu programa. `CLOSE_WAIT` significa que **el otro extremo ya cerró** (envió FIN, tu kernel lo confirmó) y tu proceso **todavía no ha llamado a `close()`** sobre ese socket. El kernel no puede terminar la conexión por ti; espera a que la aplicación cierre el descriptor. Si crecen sin parar, hay un camino en el código donde el socket se queda sin cerrar, y acabas en «too many open files».

Los estados, para no confundirlos:

| Estado | Quién cerró primero | Quién lo tiene | Normal? |
|---|---|---|---|
| `TIME_WAIT` | tú (cierre activo) | el kernel, 60 s en Linux | sí, miles son normales en un servidor con mucho tráfico |
| `CLOSE_WAIT` | el otro | tu aplicación, hasta que haga `close()` | no si se acumulan |
| `FIN_WAIT_2` | tú, y el otro no responde | el kernel, con tiempo límite | pocas, normales |
| `SYN_RECV` | nadie, apretón de manos a medias | el kernel | muchas = SYN flood o clientes que no completan |

**Confirmar quién las tiene:**

```bash
ss -tanp state close-wait | awk '{print $NF}' | sort | uniq -c | sort -rn | head
```

Saldrá tu proceso con su PID. Si fueran de otro proceso (un proxy delante, por ejemplo), el responsable es ese.

**Encontrar el camino sin cierre.** Los patrones habituales:

- Una excepción entre `accept()` y `close()` que salta el cierre: falta un `try/finally` o un `with`. En Python, `with conn:` sobre el socket aceptado; en Java, *try-with-resources*; en Go, `defer conn.Close()` justo después del `Accept`.
- Un cliente HTTP con *keep-alive* cuyas conexiones el servidor remoto cierra por inactividad y que tu código no retira del pool hasta que lo intenta usar (y entonces falla con «connection reset»). Configura el tiempo de vida máximo de las conexiones del pool por debajo del tiempo de inactividad del servidor.
- Un servidor asíncrono que registra el socket en el bucle de eventos pero no maneja el evento de «fin de lectura» (`read()` devuelve 0 bytes o EOF): sin ese manejo, nadie cierra.

Para localizarlo en caliente: `ss -tanp state close-wait` muestra el puerto remoto; correlaciona con los logs de tu aplicación en el momento en que esas conexiones se abrieron (`ss -o` añade temporizadores). Un volcado de pilas del proceso (`py-spy dump --pid`, `jstack`, `kill -QUIT` en Go) en ese estado señala los hilos que tienen el socket y lo que están esperando.

**Mitigar mientras arreglas el código**, sin esconder el problema:

- Sube `LimitNOFILE` en la unidad de systemd para ganar tiempo.
- Un *timeout* de inactividad en tu servidor que cierre sockets sin tráfico (`SO_RCVTIMEO` o el `idle_timeout` del framework) convierte el CLOSE_WAIT eterno en uno de 60 s.

Lo que **no** sirve: tocar `tcp_fin_timeout` o `tcp_tw_reuse`. Esos parámetros afectan a `FIN_WAIT_2` y `TIME_WAIT`, estados del kernel; `CLOSE_WAIT` depende únicamente de que tu proceso cierre el descriptor. Es el parámetro que todo el mundo cambia y que nunca arregla este síntoma.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué filtro de tcpdump uso para ver solo las peticiones HTTP de un cliente concreto a mi servidor, y cómo lo guardo para abrirlo con Wireshark?"},
            {
                "role": "assistant",
                "content": """```bash
sudo tcpdump -ni eth0 -s0 -w /tmp/http-cliente.pcap 'host 10.0.5.23 and tcp port 80'
```

Opción por opción:

- `-n`: no resuelve nombres (más rápido y no genera consultas DNS que ensucian la captura); `-i eth0` la interfaz (`-i any` captura en todas, con cabecera Linux cooked que Wireshark entiende).
- `-s0`: paquetes completos. Sin esto, versiones antiguas recortaban a 68 o 262 bytes y perdías el cuerpo HTTP; en las modernas el valor por defecto ya es 262144, pero es un hábito que no cuesta.
- `-w archivo.pcap`: guarda en binario, sin interpretar. Wireshark lo abre directamente. Para ver algo en pantalla a la vez, no lo hagas con `-w`; lanza otra captura con `-A` (ASCII) o abre el archivo después.
- Filtro BPF: `host 10.0.5.23` (origen o destino) `and tcp port 80`. Si el servidor también atiende HTTPS: `tcp port 80 or tcp port 443`. Si quieres solo el sentido cliente→servidor: `src host 10.0.5.23 and dst port 80`.

**Solo las peticiones, no todo el flujo:** HTTP va dentro de TCP y tcpdump no mira la capa de aplicación, pero puedes pedir «segmentos TCP con datos» (saltando SYN, ACK vacíos y FIN):

```bash
sudo tcpdump -ni eth0 -A 'host 10.0.5.23 and tcp port 80 and (tcp[tcpflags] & tcp-push != 0)'
```

O exactamente los que empiezan por `GET ` o `POST`:

```bash
sudo tcpdump -ni eth0 -A 'host 10.0.5.23 and tcp dst port 80 and (tcp[((tcp[12:1] & 0xf0) >> 2):4] = 0x47455420 or tcp[((tcp[12:1] & 0xf0) >> 2):4] = 0x504f5354)'
```

(`tcp[12:1] & 0xf0 >> 2` calcula el desplazamiento de los datos a partir de la longitud de la cabecera TCP; `0x47455420` es `GET ` en ASCII y `0x504f5354` es `POST`). Funciona, pero para análisis de aplicación es más cómodo capturar el flujo entero y filtrar en Wireshark con `http.request && ip.src == 10.0.5.23`.

**Capturas largas sin llenar el disco**, rotando archivos:

```bash
sudo tcpdump -ni eth0 -s0 -w /var/tmp/cap-%Y%m%d-%H%M.pcap -G 300 -W 12 'tcp port 80'
```

`-G 300` abre un archivo nuevo cada 5 minutos, `-W 12` conserva los 12 últimos (una hora). Para limitar por tamaño en vez de tiempo: `-C 100 -W 10` (100 MB por archivo, 10 archivos).

**Si el tráfico es HTTPS**, la captura te dará el apretón de manos TLS (SNI con el nombre del sitio, versión, cifrado) pero no el contenido. Para ver el contenido en Wireshark necesitas las claves de sesión: en el cliente, exporta `SSLKEYLOGFILE=/ruta/claves.log` antes de lanzar el navegador o `curl`, y en Wireshark → Preferencias → Protocols → TLS → (Pre)-Master-Secret log filename. Solo vale para tráfico del cliente que tú controlas, que es como debe ser.

Comprobación rápida de que la captura es la buena antes de pasarla a nadie: `tcpdump -nr /tmp/http-cliente.pcap | head` y `capinfos /tmp/http-cliente.pcap` (número de paquetes, duración, tamaño). Y recuerda que una captura con cuerpos HTTP contiene credenciales y datos personales: trátala como el secreto que es.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "En un traceroute hacia un servidor salen varios saltos con asteriscos en medio pero el último responde. ¿Significa que hay un problema en esos routers?"},
            {
                "role": "assistant",
                "content": """Casi nunca. Un asterisco significa que **ese router no te devolvió el ICMP «tiempo excedido»** dentro del plazo, no que el tráfico no pase por él. Si los saltos posteriores y el destino responden, el camino funciona; esos routers simplemente no responden a tus sondas o lo hacen con límite de tasa.

Las razones habituales, de más a menos frecuente:

1. **Limitación de tasa de ICMP** en el plano de control del router. Los routers generan los «tiempo excedido» en la CPU, no en los ASIC, y la protegen limitando cuántos generan por segundo. Tres sondas en el mismo milisegundo pueden caer. Repite el traceroute: los asteriscos cambian de sitio; eso confirma que es tasa, no fallo.
2. **Política de no responder** a sondas (filtran ICMP saliente o `TTL exceeded`) en redes de tránsito o en cortafuegos. Siempre asterisco, siempre el mismo salto.
3. **MPLS** sin propagación de TTL: los routers internos del operador son invisibles y el tramo entero aparece como uno o varios asteriscos.
4. **Rutas asimétricas**: el camino de vuelta de la respuesta ICMP es otro, y puede estar filtrado aunque el de ida esté bien.

**Cómo saber si hay problema de verdad.** Lo que importa no es si un salto responde, sino si la **latencia y la pérdida se mantienen hasta el destino**:

```bash
mtr -rwzbc 100 servidor.ejemplo.com
```

`mtr` repite el traceroute en bucle (`-c 100` sondas) y muestra pérdida y latencias por salto. Se lee así:

- Un salto con 20 % de pérdida pero **los siguientes con 0 %**: ese router descarta las sondas dirigidas a él, pero reenvía las que lo atraviesan. No es un problema.
- Pérdida que **empieza en un salto y se mantiene en todos los siguientes hasta el destino**: ahí sí hay algo (congestión o fallo) en ese tramo o justo después.
- Latencia que sube en un salto y baja en el siguiente: el router tardó en generar la respuesta (CPU ocupada), el tránsito no es lento.
- Latencia que sube y **se queda alta**: ese enlace es el que añade retardo (distancia, cola, satélite).

**Cambia el tipo de sonda** si sospechas filtrado: por defecto Linux usa UDP a puertos altos, Windows usa ICMP eco. Los cortafuegos tratan distinto cada uno:

```bash
traceroute -I servidor        # ICMP
traceroute -T -p 443 servidor # TCP SYN al puerto 443: lo que un cortafuegos sí deja pasar hacia un servidor web
mtr -T -P 443 servidor
```

Un traceroute TCP al puerto del servicio es la medida que más se parece a lo que sufre el usuario: si llega con latencia estable y sin pérdida sostenida, la red está bien y el problema es otra cosa.

Lo que sí es diagnóstico de fallo: el traceroute termina en asteriscos **sin llegar nunca al destino** mientras la conexión al servicio falla. Entonces el último salto que respondió es el último conocido antes del corte, y es lo que le das al operador (con la hora, tu IP origen y el destino) para que lo revise.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "De repente la red de toda una planta se cae a trompicones: los switches se ponen al 100 % de uso de puertos y los equipos pierden conexión unos segundos cada poco. Empezó cuando alguien conectó 'un switch pequeño' en una sala."},
            {
                "role": "assistant",
                "content": """Eso es un **bucle de capa 2**: el switch pequeño tiene dos cables hacia tu red (o uno hacia la red y otro que vuelve a sí mismo), no habla Spanning Tree bien o no lo habla, y cada trama de difusión da vueltas infinitas multiplicándose. Las luces de todos los puertos parpadeando al unísono y las tablas MAC «saltando» son la firma.

**1. Confirmarlo en un switch gestionado de la planta:**

```
show mac address-table count                          ! número de MAC anormal, o lleno
show logging | include FLAP|MACFLAP|LOOP
show interfaces | include line protocol|input rate     ! puertos con entrada en el límite del enlace
show spanning-tree detail | include occurr|from|is exec
```

`%SW_MATM-4-MACFLAP_NOTIF: Host xxxx.xxxx.xxxx in vlan 20 is flapping between port Gi1/0/5 and port Gi1/0/17` es la prueba: la misma MAC se aprende por dos puertos porque las tramas llegan por los dos lados del bucle. El `show spanning-tree detail` te dice si la topología está cambiando cada pocos segundos (`Number of topology changes` subiendo, `last change occurred 00:00:03 ago`).

**2. Cortar el bucle ahora.** Desconecta el switch pequeño (o apaga administrativamente el puerto por donde cuelga: `interface Gi1/0/5` → `shutdown`). La red se recupera en segundos. Si no sabes por qué puerto entra, los dos puertos del MACFLAP son los candidatos; apaga uno.

**3. Evitar que vuelva a pasar**, porque volverá:

- **BPDU Guard en todos los puertos de acceso** (donde van PC, teléfonos, impresoras): si un puerto de acceso recibe una BPDU (es decir, hay un switch al otro lado), se apaga solo y registra el evento.

  ```
  spanning-tree portfast bpduguard default        ! global: en todos los puertos con portfast
  interface range Gi1/0/1 - 20
   spanning-tree portfast
   spanning-tree bpduguard enable
  errdisable recovery cause bpduguard
  errdisable recovery interval 300                ! vuelve a intentar a los 5 min; sin esto, el puerto queda apagado hasta que lo toques
  ```

- **Storm control** como red de seguridad para los bucles que no envían BPDU (switches no gestionados que las descartan, hubs):

  ```
  interface range Gi1/0/1 - 20
   storm-control broadcast level 5.00
   storm-control action shutdown
  ```

  Si la difusión supera el 5 % del ancho de banda del puerto, lo apaga. Un puerto de acceso normal no se acerca al 1 %.

- **Loop Guard / UDLD** en los enlaces entre switches para detectar enlaces unidireccionales (fibra con un hilo roto), que también crean bucles.

- Y la medida que no es de configuración: **puertos no usados apagados** (`shutdown`) y una VLAN de cuarentena para los que tengan que estar activos sin uso. Un switch de 8 puertos de una tienda que alguien enchufa a dos rosetas de la pared es el escenario más repetido de la historia de las redes.

**4. Verificación después de aplicar:** conecta un switch pequeño de pruebas con dos cables a dos puertos de acceso. En menos de un segundo deben caer en `err-disabled` (`show interfaces status err-disabled`) y el log debe mostrar `BPDUGUARD_ERRDISABLE`. El resto de la planta no debe notar nada. Si lo notara, revisa que el `portfast`/`bpduguard` esté en los puertos correctos y que el switch raíz de STP sea el que tú quieres (`show spanning-tree root`), no el pequeño que alguien trajo de casa, que por defecto tiene prioridad 32768 igual que los tuyos y gana si su MAC es menor.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Un servidor Linux tiene dos tarjetas de 1 Gb hacia el mismo switch y quiero sumarlas. ¿Bonding o teaming, qué modo, y qué configuro en el switch?"},
            {
                "role": "assistant",
                "content": """**LACP (802.3ad)** en los dos lados. Es el único modo que negocia con el switch, detecta un cable mal pinchado en el puerto equivocado y no requiere adivinar; los modos sin negociación (`balance-rr`, `balance-xor` con el switch en *static channel*) funcionan hasta que alguien mueve un cable.

Dos expectativas que conviene ajustar antes:

- **Una conexión TCP no superará 1 Gb/s.** La agregación reparte conexiones distintas entre enlaces por un *hash* (MAC, IP o puerto); un solo flujo va siempre por el mismo enlace. Ganas 2 Gb/s agregados con muchos clientes y redundancia si cae un cable.
- Para que el reparto sea bueno, el hash debe mirar más que la MAC: con `layer3+4` (IP + puerto) se reparten conexiones de un mismo cliente; con `layer2` todo lo de una misma MAC de destino (tu router) va por un enlace.

**En Linux con NetworkManager** (RHEL, Ubuntu de escritorio) o systemd-networkd (Ubuntu Server con netplan). Con netplan, `/etc/netplan/60-bond.yaml`:

```yaml
network:
  version: 2
  ethernets:
    enp1s0f0: {dhcp4: false}
    enp1s0f1: {dhcp4: false}
  bonds:
    bond0:
      interfaces: [enp1s0f0, enp1s0f1]
      parameters:
        mode: 802.3ad
        lacp-rate: fast
        mii-monitor-interval: 100
        transmit-hash-policy: layer3+4
      addresses: [10.0.20.15/24]
      routes:
        - to: default
          via: 10.0.20.1
      nameservers:
        addresses: [10.0.20.2]
```

`sudo netplan try` y luego comprueba el estado del enlace agregado:

```bash
cat /proc/net/bonding/bond0
```

Deben aparecer `Bonding Mode: IEEE 802.3ad Dynamic link aggregation`, `MII Status: up` en las dos *slave interfaces* y, en la sección LACP, `Partner Mac Address` distinto de `00:00:00:00:00:00`: eso confirma que el switch está negociando. Si el partner es ceros, el switch no tiene LACP en esos puertos y el bond está funcionando con un solo enlace activo.

**En el switch (Cisco IOS):**

```
interface range Gi1/0/11 - 12
 description Servidor NAS01 bond0
 switchport mode access
 switchport access vlan 20
 channel-group 5 mode active
interface Port-channel5
 switchport mode access
 switchport access vlan 20
port-channel load-balance src-dst-ip
```

`mode active` es LACP (frente a `on`, que es estático sin negociación y lo que no quieres). La configuración de VLAN va igual en los puertos físicos y en el *port-channel*; si difieren, el canal no se forma. `show etherchannel summary` debe mostrar `Po5(SU)` con `Gi1/0/11(P) Gi1/0/12(P)`: `P` = *bundled in port-channel*; `s`/`I` indican suspendido o independiente, es decir, algo no coincide.

**Prueba de redundancia:** quita un cable. `cat /proc/net/bonding/bond0` muestra ese enlace `down`, un `ping` continuo desde otro equipo no debe perder más de un paquete, y al reconectar vuelve a `up` sin intervención. **Prueba de agregación:** `iperf3 -c servidor -P 8` desde dos clientes a la vez debería acercarse a 1,9 Gb/s sumados; con un solo cliente y una sola conexión, ~940 Mb/s, que es lo esperado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero montar una VPN entre mi casa y un servidor para acceder a mi red doméstica desde fuera. He leído que WireGuard es lo más simple. ¿Config mínima correcta?"},
            {"role": "assistant", "content": """WireGuard: un par de claves por extremo, un archivo por extremo, un puerto UDP. Asumo que el servidor es un Linux en tu red doméstica (10.0.0.0/24) con IP pública o un puerto redirigido en el router, y que el cliente es tu portátil.

**1. Claves, en cada extremo** (la privada nunca viaja):

```bash
umask 077
wg genkey | tee privada.key | wg pubkey > publica.key
```

**2. Servidor**, `/etc/wireguard/wg0.conf`:

```ini
[Interface]
Address = 10.8.0.1/24
ListenPort = 51820
PrivateKey = <privada del servidor>
# Reenviar hacia la LAN y hacer NAT para que los equipos de casa respondan al túnel
PostUp   = sysctl -w net.ipv4.ip_forward=1; iptables -t nat -A POSTROUTING -s 10.8.0.0/24 -o eth0 -j MASQUERADE
PostDown = iptables -t nat -D POSTROUTING -s 10.8.0.0/24 -o eth0 -j MASQUERADE

[Peer]
# Portátil
PublicKey = <pública del portátil>
AllowedIPs = 10.8.0.2/32
```

**3. Portátil**, `wg0.conf`:

```ini
[Interface]
Address = 10.8.0.2/24
PrivateKey = <privada del portátil>
DNS = 10.0.0.1

[Peer]
PublicKey = <pública del servidor>
Endpoint = tu-dominio-dinamico.example:51820
AllowedIPs = 10.8.0.0/24, 10.0.0.0/24
PersistentKeepalive = 25
```

**4. Arrancar y dejar persistente** en el servidor: `sudo systemctl enable --now wg-quick@wg0`. En el router de casa, redirige UDP 51820 a la IP del servidor. En el portátil, importas el archivo en la app de WireGuard o `wg-quick up wg0`.

Lo que significa cada decisión:

- `AllowedIPs` es a la vez **tabla de rutas** (qué destinos van por el túnel) y **filtro de origen** (qué direcciones se aceptan de ese par). En el servidor, `10.8.0.2/32` dice «solo acepto tramas de ese par con esa IP de túnel». En el cliente, `10.0.0.0/24` manda a casa solo el tráfico hacia tu LAN; el resto de Internet sale por tu conexión normal. Si quisieras que todo tu tráfico fuera por casa: `AllowedIPs = 0.0.0.0/0, ::/0`.
- `PersistentKeepalive = 25` en el cliente mantiene vivo el mapeo NAT del router de donde estés; sin él, tras un rato sin tráfico, el servidor no puede iniciar nada hacia ti (tú sí hacia él).
- `DNS = 10.0.0.1` solo si quieres resolver nombres de tu LAN; si no, quítalo.

**5. Verificar:** `sudo wg show` en ambos: debe aparecer `latest handshake` con segundos y `transfer` subiendo. Desde el portátil: `ping 10.8.0.1` (el túnel), `ping 10.0.0.1` (la LAN, prueba el reenvío y el NAT). Si el *handshake* no aparece nunca: puerto no redirigido, clave pública equivocada o reloj muy desviado (WireGuard rechaza *handshakes* con marcas de tiempo anteriores a la última vista)."""},
            {"role": "user", "content": "Funciona el ping a 10.8.0.1 pero no a 10.0.0.1 ni a ningún equipo de casa."},
            {
                "role": "assistant",
                "content": """El túnel está bien (el *handshake* y el ping a 10.8.0.1 lo prueban); lo que falla es el **paso del túnel a la LAN**. Son tres cosas en el servidor, en este orden, y una posible cuarta en el router.

**1. ¿Está activo el reenvío?**

```bash
sysctl net.ipv4.ip_forward     # debe ser 1
```

Si es 0, el `PostUp` no se ejecutó (mira `journalctl -u wg-quick@wg0`) o algo lo revirtió. Hazlo persistente fuera de wg-quick: `echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-wireguard.conf && sudo sysctl --system`.

**2. ¿Está la regla NAT y el nombre de interfaz es el correcto?**

```bash
ip -br link                                   # ¿la interfaz hacia la LAN es eth0, o es enp3s0 / ens18?
sudo iptables -t nat -S POSTROUTING
```

Si la interfaz real no es `eth0`, la regla `MASQUERADE -o eth0` no aplica a nada. Corrige el nombre en `PostUp`/`PostDown` y reinicia el túnel (`wg-quick down wg0 && wg-quick up wg0`).

**3. ¿Hay un cortafuegos que filtra FORWARD?** Ubuntu con ufw, por ejemplo, tiene la política de reenvío en DROP:

```bash
sudo iptables -S FORWARD | head -3          # -P FORWARD DROP es el culpable típico
```

Con ufw: en `/etc/default/ufw` pon `DEFAULT_FORWARD_POLICY="ACCEPT"` (o, más fino, `sudo ufw route allow in on wg0 out on eth0`) y `sudo ufw reload`. Con nftables directamente, una regla `iifname "wg0" accept` en la cadena forward.

**Confirmar cuál de las tres es** sin adivinar: desde el portátil deja un `ping 10.0.0.1` corriendo y en el servidor:

```bash
sudo tcpdump -ni wg0 icmp        # ¿llegan los echo request por el túnel? Si no, es AllowedIPs del cliente
sudo tcpdump -ni eth0 icmp       # ¿salen hacia la LAN con origen 10.0.0.x (NAT) y vuelven las respuestas?
```

- Llegan a `wg0` pero no salen por `eth0`: reenvío o FORWARD (puntos 1 y 3).
- Salen por `eth0` con origen **10.8.0.2** (sin traducir): la regla NAT no aplica (punto 2). Las respuestas se pierden porque 10.0.0.1 no sabe volver a 10.8.0.0/24.
- Salen con origen 10.0.0.x y **no vuelve respuesta**: el destino no responde a ICMP (un Windows con cortafuegos) o la interfaz LAN del servidor no es por donde se llega a 10.0.0.1. Prueba otro destino: `curl http://10.0.0.1` o `ping` al propio servidor por su IP de LAN.

**4. La alternativa sin NAT**, más limpia si controlas el router de casa: quita el `MASQUERADE` y añade en el router una ruta estática `10.8.0.0/24 → IP LAN del servidor`. Así los equipos de casa ven la IP real del túnel (útil para reglas por cliente) y no dependes de iptables. Pero para «acceder desde fuera» el NAT es perfectamente válido y es lo que se configura en el 90 % de los casos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Necesito IPv6 en una red de oficina normal? Mi proveedor me lo da pero no sé si activarlo o desactivarlo en todo."},
            {
                "role": "assistant",
                "content": """Actívalo bien o desactívalo del todo; lo peor es lo que probablemente tienes ahora: **medio activado**. Los equipos modernos prefieren IPv6 por defecto; si hay anuncios de router (RA) en tu LAN pero la salida IPv6 no funciona o el cortafuegos no la filtra, obtienes dos problemas: lentitud al abrir webs (el navegador prueba IPv6 y espera antes de caer a IPv4; *Happy Eyeballs* lo mitiga, pero no en todas las aplicaciones) y un camino sin filtrar que nadie vigila.

**Decidir:**

- **Activar** si quieres evitar NAT en la salida, si algún servicio o cliente lo requiere (algunos operadores móviles son solo IPv6 con traducción), o si simplemente quieres que la red esté donde está Internet. Es la opción correcta a medio plazo.
- **Desactivar en el borde** (no en cada equipo) si no tienes tiempo para hacerlo bien ahora. En el router, no anuncies RA ni asignes prefijo; sin RA, los equipos solo tienen la dirección de enlace local (`fe80::`) y usan IPv4. No toques los equipos: deshabilitar IPv6 en Windows está desaconsejado por Microsoft (algunos componentes lo asumen).

**Si lo activas, lo mínimo correcto:**

1. **Prefijo del proveedor** vía DHCPv6-PD (delegación de prefijo), normalmente un /56 del que repartes /64 por VLAN. Cada VLAN necesita su /64 completo: SLAAC no funciona con prefijos más largos.
2. **Direccionamiento de los clientes**: SLAAC (los equipos se generan la dirección a partir del prefijo anunciado por RA) es lo más simple y lo que soportan todos, incluido Android, que no habla DHCPv6. Para pasar los servidores DNS, el RA con la opción RDNSS (RFC 8106) o DHCPv6 *stateless* como complemento (`M=0, O=1` en el RA).
3. **Cortafuegos IPv6 con las mismas reglas que IPv4**: por defecto denegar entrada, permitir ICMPv6 (es imprescindible: descubrimiento de vecinos, PMTUD; bloquearlo rompe IPv6 entero), permitir salida. Las reglas se escriben dos veces o con un cortafuegos que las trate juntas (nftables `inet`, pfSense con «IPv4+IPv6»).
4. **DNS interno** con registros AAAA solo para servicios que de verdad escuchan en IPv6 y que has probado; un AAAA que apunta a algo que no responde produce exactamente la lentitud de arriba.

**Verificar desde un cliente:**

```bash
ip -6 addr show scope global               # una dirección 2xxx:... además de la fe80::
ip -6 route show default                   # via fe80::... dev eth0 (el router por su enlace local, es normal)
ping -6 -c3 2606:4700:4700::1111
curl -6 -sS https://ifconfig.co            # tu IPv6 pública
```

Y lo que delata el «medio activado»: `ip -6 addr` muestra una global pero `ping -6` falla. En ese estado, desactiva los RA en el router hoy y vuelve al tema cuando puedas hacer los cuatro puntos.

Dos cosas que cambian respecto a IPv4 y confunden al principio: no hay NAT (cada equipo tiene dirección pública y la privacidad la dan las *privacy extensions*, direcciones temporales que rotan, activadas por defecto en Windows, macOS y la mayoría de Linux de escritorio), y la puerta de enlace es una dirección de enlace local `fe80::...`, no una del prefijo global: es correcto y es lo esperado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Necesito un cortafuegos en un servidor Debian 12 que solo permita SSH desde mi red de gestión, HTTP/HTTPS desde cualquier sitio y nada más. nftables, no iptables."},
            {
                "role": "assistant",
                "content": """Con nftables en Debian 12 el archivo es `/etc/nftables.conf` y el servicio `nftables.service`. Esta configuración es *stateful* (acepta lo que pertenece a conexiones ya establecidas), deja ICMP razonable (sin él rompes PMTUD e IPv6) y lo registra lo que descarta.

```nft
#!/usr/sbin/nft -f
flush ruleset

define RED_GESTION = { 10.20.0.0/24, 192.168.100.0/24 }

table inet filtro {
    chain entrada {
        type filter hook input priority filter; policy drop;

        # Conexiones ya establecidas y tráfico local
        ct state established,related accept
        ct state invalid drop
        iif "lo" accept

        # ICMP imprescindible: errores, PMTUD, ping; en IPv6 también descubrimiento de vecinos y RA
        ip protocol icmp icmp type { echo-request, destination-unreachable, time-exceeded, parameter-problem } accept
        ip6 nexthdr icmpv6 icmpv6 type { echo-request, destination-unreachable, packet-too-big, time-exceeded, parameter-problem, nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert } accept

        # SSH solo desde gestión, con freno a fuerza bruta: más de 5 intentos nuevos por minuto desde una IP, se descartan
        tcp dport 22 ip saddr $RED_GESTION ct state new limit rate over 5/minute burst 5 packets drop
        tcp dport 22 ip saddr $RED_GESTION accept

        # Web desde cualquier sitio
        tcp dport { 80, 443 } accept

        # Lo demás: registrar (limitado para no inundar el log) y descartar por la política
        limit rate 10/minute log prefix "nft-drop entrada: " level info
    }

    chain reenvio {
        type filter hook forward hook priority filter; policy drop;
    }

    chain salida {
        type filter hook output priority filter; policy accept;
    }
}
```

**Aplicar sin quedarte fuera** (estás conectado por SSH desde la red de gestión, asumo):

```bash
sudo nft -c -f /etc/nftables.conf            # -c: solo comprobar sintaxis, no cargar
sudo nft -f /etc/nftables.conf               # cargar; la sesión SSH actual sobrevive por "established"
sudo nft list ruleset                        # verlo como lo entiende el kernel
sudo systemctl enable --now nftables         # que cargue al arrancar
```

Si tienes dudas de si la regla de gestión te incluye, lanza antes una red de seguridad que revierta en 3 minutos si no la cancelas: `sudo systemd-run --on-active=180 nft flush ruleset` y, si todo va bien, `systemctl stop` de la unidad transitoria que te indicó.

**Verificar desde fuera de la red de gestión** (un VPS, el móvil con datos):

```bash
nmap -Pn -p 22,80,443,3306 servidor
# 22 filtered · 80 open · 443 open · 3306 filtered
```

`filtered` (no `closed`) confirma que el paquete se descarta sin respuesta. Desde la red de gestión, 22 debe ser `open`. Y los descartes aparecen en `journalctl -k -g nft-drop`.

Dos notas: la tabla es `inet`, así que cubre IPv4 e IPv6 a la vez con una sola política; y si el servidor corre Docker, este sabe que Docker añade sus propias cadenas con iptables-nft y expone puertos publicados saltándose tu cadena `entrada` (porque entran por `forward` hacia el contenedor). Para contenedores, publica puertos en `127.0.0.1:puerto` y pon un proxy delante, o gestiona la cadena `DOCKER-USER`; el cortafuegos del host, por sí solo, no los protege.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo compruebo desde la terminal qué certificado está sirviendo un servidor, cuándo caduca y si la cadena está bien? El navegador dice 'no seguro' solo en algunos equipos."},
            {
                "role": "assistant",
                "content": """`openssl s_client` te enseña exactamente lo que el servidor envía; con eso distingues entre un certificado caducado, una cadena incompleta y un problema del cliente (que es a lo que apunta «solo en algunos equipos»).

**1. Qué certificado sirve y hasta cuándo:**

```bash
echo | openssl s_client -connect ejemplo.com:443 -servername ejemplo.com 2>/dev/null | openssl x509 -noout -subject -issuer -dates -ext subjectAltName
```

`-servername` envía el SNI; sin él, un servidor con varios sitios te devuelve el certificado por defecto y crees que está mal cuando no lo está. En la salida, `notAfter` es la caducidad y `subjectAltName` debe contener el nombre exacto que escribe la gente (`ejemplo.com` **y** `www.ejemplo.com`, si usan ambos).

**2. La cadena completa que envía el servidor:**

```bash
echo | openssl s_client -connect ejemplo.com:443 -servername ejemplo.com -showcerts 2>/dev/null | grep -E "^ [0-9] s:|i:"
```

Deben salir al menos dos certificados: el del sitio (`0 s:`) y el intermedio (`1 s:`), con el `i:` (emisor) de cada uno igual al `s:` del siguiente. Si solo hay uno, **el servidor no envía el intermedio**: es la causa número uno de «funciona en unos equipos y no en otros». Los navegadores que ya tenían ese intermedio en caché (por haber visitado otro sitio del mismo emisor) o que lo descargan por AIA (Chrome, Edge en Windows) funcionan; Firefox, Android antiguo, Java, `curl` y herramientas de línea de comandos fallan.

Y el veredicto del verificador, al principio de la salida de `s_client`:

```
Verify return code: 0 (ok)                       # bien
Verify return code: 21 (unable to verify the first certificate)   # falta el intermedio
Verify return code: 10 (certificate has expired)                  # caducado
Verify return code: 62 (hostname mismatch)                        # el nombre no está en el SAN
```

**3. Arreglar la cadena incompleta.** En nginx, `ssl_certificate` debe apuntar al archivo con el certificado del sitio **seguido** del intermedio (`fullchain.pem` en Let's Encrypt/certbot, no `cert.pem`). En Apache, `SSLCertificateFile` con el fullchain (desde 2.4.8 ya no hace falta `SSLCertificateChainFile`). En IIS, el intermedio tiene que estar en el almacén «Entidades de certificación intermedias» del equipo. Recarga y repite el paso 2.

**4. Si la cadena es correcta y aún falla en algunos equipos**, el problema está en ellos:

- **Reloj desviado**: `Verify return code: 9 (certificate is not yet valid)` o 10 en un equipo con la hora mal. Comprueba la hora antes de nada.
- **Almacén de raíces desactualizado**: equipos sin actualizaciones desde hace años no tienen la raíz nueva del emisor (pasó con *ISRG Root X1* de Let's Encrypt en Android < 7.1 y Windows 7 sin parches). La solución es actualizar el equipo, o servir una cadena alternativa si el emisor la ofrece.
- **Un antivirus o proxy que inspecciona TLS** sustituye el certificado por el suyo; en esos equipos el `issuer` que ve el navegador es el del antivirus, no el real. Compara el emisor en el navegador afectado con el que te dio `s_client`.

**Para no volver a caducar por sorpresa:** un chequeo diario en cron o en tu monitorización que avise con 20 días:

```bash
echo | openssl s_client -connect ejemplo.com:443 -servername ejemplo.com 2>/dev/null | openssl x509 -noout -checkend $((20*86400)) || echo "AVISO: caduca en menos de 20 días"
```

`-checkend` devuelve código distinto de cero si el certificado habrá caducado dentro de esos segundos; es lo único que necesita una alerta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "La Wi-Fi de la oficina va fatal en la sala grande: hay 3 puntos de acceso y 60 personas. ¿Qué miro?"},
            {
                "role": "assistant",
                "content": """Tres puntos de acceso para 60 personas en una sala es una densidad razonable **si están bien configurados**; lo habitual es que no lo estén. Los cuatro culpables, en orden de frecuencia, y cómo comprobar cada uno.

**1. Canales que se pisan.** Tres AP en la misma sala en 2,4 GHz solo caben sin solaparse en los canales 1, 6 y 11 con anchura de 20 MHz; cualquier otra combinación (o 40 MHz) hace que se interfieran entre sí. En 5 GHz hay mucho más sitio, pero si los tres usan 80 MHz también acaban pisándose.

Mide con el móvil (WiFiman, WiFi Analyzer) o desde un portátil Linux: `sudo iw dev wlan0 scan | grep -E "SSID|freq|signal|width"` te lista cada AP con su frecuencia, señal y anchura. Lo correcto para esa sala: 2,4 GHz en 1/6/11 a 20 MHz, 5 GHz en tres canales distintos no adyacentes a 40 MHz (80 solo si no hay más AP cerca). Y desactiva la selección automática de canal si cada noche los reparte distinto; en una oficina fija, canales fijos.

**2. Potencia al máximo.** Parece buena idea y es lo contrario: con tres AP a potencia máxima, un portátil oye a los tres igual de fuerte, se queda pegado al que eligió al entrar (los clientes deciden a qué AP conectarse, no el AP) y desde la otra punta de la sala habla a la velocidad mínima, ocupando el aire mucho más tiempo por cada byte. Baja la potencia (en 5 GHz, media; en 2,4 GHz, baja o mínima) para que cada AP cubra su tercio de sala y los clientes se repartan.

**3. Clientes pegados al AP equivocado y velocidades mínimas activas.** En el AP, desactiva las tasas de 1, 2, 5,5 y 11 Mb/s en 2,4 GHz (fija la básica mínima en 12 o 24 Mb/s): un cliente lejano con mala señal se desconecta y se reconecta a un AP mejor, en vez de arrastrar a todos. Si el fabricante lo ofrece, activa *band steering* (empujar a 5 GHz a quien lo soporte) y *minimum RSSI* (-70 dBm es un valor razonable en oficina).

**4. Un solo SSID en las dos bandas y el mismo nombre en los tres AP**, con la misma configuración de seguridad (WPA2-AES o WPA3; nada de modo mixto TKIP). Si los tres AP tienen SSID distintos «para repartir», la gente se conecta al que sea y nunca se mueve. El movimiento entre AP es cosa del cliente, y con 802.11k/v activados en el AP el cliente lo hace mejor.

**Verificación tras los cambios**, en la hora de más ocupación:

- En la controladora o en cada AP: número de clientes por AP (deben estar repartidos, no 50-5-5) y tasa de retransmisiones o utilización del canal (por debajo del 50-60 %).
- Desde un portátil en el peor punto: `iw dev wlan0 link` muestra el AP al que está asociado, la señal (debe estar mejor que -67 dBm) y la tasa de transmisión; un `iperf3` hacia un servidor cableado debe dar decenas de Mb/s estables, no picos y ceros.

Si después de todo esto sigue mal y la utilización del canal está alta con poco tráfico, mira a los vecinos: un AP ajeno en el mismo canal o un microondas en la cocina (2,4 GHz) también cuentan, y la respuesta ahí es mover todo lo posible a 5 GHz.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero medir el ancho de banda real entre dos sedes conectadas por una línea de 200 Mb/s que el proveedor dice que cumple, pero las copias de archivos van a 30 Mb/s."},
            {
                "role": "assistant",
                "content": """Separa tres medidas: lo que da el enlace (iperf3), lo que da el protocolo de copia sobre ese enlace (SMB o lo que uses) y la latencia entre sedes. Las tres juntas te dicen si el culpable es el proveedor, el protocolo o la configuración de los equipos.

**1. El enlace crudo, con iperf3** (un servidor en cada sede, puerto TCP 5201 abierto entre ellas):

```bash
# en la sede B
iperf3 -s
# en la sede A
iperf3 -c servidor-b -t 30                 # una conexión TCP, 30 s
iperf3 -c servidor-b -t 30 -P 8            # 8 conexiones en paralelo
iperf3 -c servidor-b -t 30 -R              # sentido inverso (B → A)
iperf3 -c servidor-b -u -b 200M -t 20      # UDP a 200 Mb/s: mide pérdida y jitter sin que TCP se adapte
```

Interpretación:

- Una conexión da 30 y ocho conexiones dan 190: el enlace cumple; una sola conexión TCP no llena la tubería por la latencia (siguiente punto).
- Ocho conexiones tampoco pasan de 30-40: el enlace no da lo contratado (o hay una limitación en un cortafuegos o router intermedio: CPU, *shaping*). El UDP lo confirma: si a 200 Mb/s pierde el 80 %, el camino no transporta 200.
- Un sentido va bien y el otro no: línea asimétrica (habitual en FTTH «200/20») o un *shaper* mal aplicado en una dirección.

**2. La latencia explica la diferencia entre una conexión y ocho.** TCP no puede tener en vuelo más datos que su ventana; el caudal máximo de una conexión es ventana ÷ RTT:

```bash
ping -c 20 servidor-b          # RTT medio, por ejemplo 40 ms
```

Con una ventana de 64 KB (lo que negocian algunos equipos antiguos o con el escalado de ventana desactivado): 65 536 bytes × 8 / 0,040 s = **13 Mb/s**. Con 256 KB, 52 Mb/s. Para llenar 200 Mb/s a 40 ms hace falta una ventana de al menos 200e6 × 0,040 / 8 = **1 MB**. Verifícalo por el otro camino: 30 Mb/s medidos × 0,040 s / 8 = 150 KB de ventana efectiva, un valor plausible para una conexión sin ajustar.

Linux moderno escala la ventana automáticamente hasta `net.ipv4.tcp_rmem`/`tcp_wmem` (máximo 6 MB por defecto en kernels recientes, 4 MB en algunos); Windows también desde Vista con el autoajuste. Si el autoajuste está desactivado en Windows (`netsh interface tcp show global` → «Nivel de ajuste automático de ventana de recepción» en *disabled*), ahí tienes 30 Mb/s garantizados; vuélvelo a `normal`.

**3. El protocolo de copia.** SMB en una sola sesión con latencia de 40 ms sufre además por sus idas y vueltas por bloque; SMB3 con *multichannel* y tamaños de lectura grandes ayuda, pero una copia de archivos pequeños nunca se acercará al máximo del enlace. Mide con un archivo grande único (un ISO de varios GB) para separar el efecto del protocolo del de los metadatos: `robocopy` con `/MT:8` o `rsync` con varios procesos en paralelo son la forma de aprovechar un enlace con latencia.

**Qué reclamar al proveedor y con qué:** solo si iperf3 con `-P 8` en ambos sentidos y el UDP a la tasa contratada no llegan a lo pactado (acepta un 5-10 % de sobrecarga de cabeceras), con las capturas de salida, hora y los equipos usados directamente conectados a su router (sin tu cortafuegos en medio, para que no te lo devuelvan por eso). Si iperf3 cumple, el problema es tuyo, y lo normal es que sea la ventana TCP o el protocolo, no la línea.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Un equipo de una VLAN no llega a Internet, el resto sí. Tiene IP, máscara y gateway correctos y hace ping al gateway. ¿Qué más puede ser?"},
            {
                "role": "assistant",
                "content": """Si hace ping al gateway, la capa 2 y la configuración local están bien. Lo que queda está entre el gateway e Internet y se aísla en cuatro pruebas de treinta segundos, en este orden.

**1. ¿Es DNS o es conectividad?**

```bash
ping -c3 1.1.1.1          # por IP
ping -c3 www.google.com   # por nombre
```

Si la IP responde y el nombre no, es DNS: `nslookup www.google.com` (Windows) o `resolvectl query www.google.com` (Linux) dirá qué servidor usa y si contesta. Un servidor DNS configurado a mano que ya no existe es el clásico en «solo este equipo».

**2. Si tampoco llega por IP, ¿dónde se corta?**

```bash
traceroute -n 1.1.1.1      # Linux/macOS
tracert -d 1.1.1.1         # Windows
```

- Pasa el gateway y se corta en el siguiente salto (el cortafuegos o router de salida): ese dispositivo tiene una regla que bloquea a este equipo o a su dirección. Mira allí: listas de acceso, filtro por MAC, un bloqueo por «uso excesivo» o una cuarentena del NAC.
- No pasa del gateway (el primer salto responde y luego nada): el gateway no sabe enrutar su subred o no hace NAT para ella. Pasa al punto 3.

**3. Dirección duplicada o reserva equivocada.** Dos equipos con la misma IP hacen ping al gateway los dos, pero el tráfico de vuelta llega al que el gateway tenga en su tabla ARP en ese momento:

```bash
arp -a | grep <ip del equipo>      # desde otro equipo de la misma VLAN; o en el gateway: show ip arp
ip neigh show                      # Linux
```

Si la MAC que aparece no es la del equipo con problemas, hay un duplicado. En Windows, el evento 4199 del registro del sistema («conflicto de dirección IP») lo confirma. También: si la dirección es fija y está dentro del rango dinámico del DHCP, tarde o temprano el DHCP se la dará a otro.

**4. El propio equipo bloquea o desvía.** Antes de culpar a la red, descarta software local:

- Proxy configurado (`netsh winhttp show proxy`, ajustes del navegador, variable `http_proxy`): si apunta a un proxy que no existe, el navegador falla y el ping funciona.
- Un cliente VPN que dejó una ruta por defecto hacia un túnel caído: `route print` / `ip route` deben mostrar **una** ruta `0.0.0.0/0` por el gateway correcto.
- El cortafuegos de un antivirus con el perfil de red cambiado a «público» o con una regla que bloquea salidas.
- MTU en una interfaz tocada a mano (`netsh interface ipv4 show subinterfaces` / `ip link`): un MTU de 500 hace que el ping (pequeño) funcione y las webs no.

Cuando lo encuentres, la comprobación final es la misma que al principio: `ping 1.1.1.1`, `ping www.google.com` y abrir una web; las tres en verde o no está arreglado. Y anota la causa: si es la segunda vez que pasa en esa VLAN, el problema es de proceso (reservas DHCP sin documentar, equipos con IP fija en el rango dinámico), no de ese equipo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "We have two uplinks to two ISPs on our edge firewall but when one goes down, half the office loses internet for a few minutes until someone intervenes. Shouldn't failover be automatic?"},
            {
                "role": "assistant",
                "content": """It should, and the fact that it takes minutes and a human tells you one of three things is misconfigured: the failover trigger watches the wrong thing, state isn't handled when the path changes, or DNS keeps pointing at the dead link. Check them in that order.

**1. What the gateway monitor actually watches.** Most firewalls (pfSense/OPNsense gateway groups, Fortinet link monitor, MikroTik netwatch/recursive routes) only mark a WAN down if its monitor target stops answering. If the monitor target is the ISP's own gateway IP, a failure further upstream (the ISP loses its transit while its router still answers your pings) is never detected. Monitor something **beyond** the ISP, through that specific interface:

- Use a public anycast address per WAN (e.g. 1.1.1.1 via WAN1, 8.8.8.8 via WAN2), with a static route pinning each monitor IP to its own interface so the probes can't leak through the other link.
- Tune the thresholds: probe every 1 s, declare down after ~5 lost probes (not the default 10–20 % packet loss over a long window, which can take minutes). Declare "up" again only after a longer stable period (30–60 s) to avoid flapping.

On pfSense this is System → Routing → Gateways → edit → Monitor IP, plus the Advanced probe interval/loss thresholds. On MikroTik the idiomatic way is recursive routes with `check-gateway=ping` on a route to the monitor host, scope/target-scope set so the default route follows it.

**2. Existing connections when the path switches.** Established TCP sessions are NATed with WAN1's public address; when WAN1 dies those sessions are dead regardless of how fast you fail over. What you want is that they are **reset promptly** so applications reconnect instead of hanging until their own timeout. Enable the option that kills states on a gateway failure (pfSense: "State Killing on Gateway Failure", on by default in recent versions; Fortinet: `set link-down-flush enable` on the interface; OPNsense: Gateway monitoring → "Kill states"). Without it, Outlook, RDP and VPNs stay stuck for several minutes even though new connections work. That "few minutes until someone intervenes" is very likely people rebooting or reconnecting to force new sessions.

**3. DNS tied to the dead link.** If the firewall's DNS forwarder uses ISP1's resolvers only, name resolution fails after failover even though routing works, and the office "has no internet". Either configure resolvers reachable through both links (public resolvers, each pinned to its WAN, or your own recursive resolver), or make the resolver use the gateway group. Test it explicitly: pull the WAN1 cable and run `nslookup example.com` from a client within 10 seconds.

**4. Verify like a user would**, not with a ping from the firewall:

```bash
# from a client, before pulling WAN1
while true; do date +%T; curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' --max-time 5 https://example.com; sleep 1; done
```

Pull WAN1. You should see a handful of failures (ideally under 10 s) and then 200s again, with no intervention. Plug WAN1 back in: the group should hold on WAN2 until the stabilisation period passes, then return to WAN1 (if tiered) with at most one lost request.

**One more thing that bites later:** inbound services (a VPN endpoint, a published web server) are reachable only by the address of the link they live on. Automatic failover covers outbound traffic; for inbound you need either a second DNS record users can fall back to, dynamic DNS updated by the firewall on failover, or an address space that is yours and announced via BGP over both ISPs, which is a different conversation and the real answer for anything that must stay reachable.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cuándo tiene sentido usar OSPF en vez de rutas estáticas? Tengo 4 sedes conectadas con túneles y ahora mismo todo es estático."},
            {
                "role": "assistant",
                "content": """Cuatro sedes conectadas entre sí son hasta 6 túneles y, con rutas estáticas, cada router necesita saber por qué túnel llegar a cada sede **y qué hacer si ese túnel cae**. Con 4 sedes todavía se puede mantener a mano; a partir de ahí, o si quieres que el tráfico se desvíe solo cuando un túnel falla, es cuando un protocolo dinámico compensa. OSPF hace tres cosas por ti:

1. **Detecta** la caída de un túnel en segundos (temporizadores *hello/dead*, 10/40 s por defecto; se pueden bajar a 1/4) y **recalcula** el camino por las sedes que sí funcionan, sin que nadie toque nada.
2. **Anuncia** las redes de cada sede: añadir una VLAN nueva en una sede es declararla allí, no tocar los otros tres routers.
3. Elige el camino **más barato** cuando hay varios (coste por interfaz), y reparte si empatan.

Lo que no te da: no sustituye a la seguridad del túnel ni filtra nada; los túneles siguen siendo lo que eran.

**Diseño mínimo para 4 sedes**, todas en el área 0 (con este tamaño no hay motivo para más áreas):

- Cada router: una interfaz de túnel por sede vecina (o un túnel por sede hacia una central si la topología es en estrella), con una dirección /30 o /31 en cada túnel.
- OSPF en los túneles y en las LAN; las LAN como **pasivas** (anuncian la red pero no envían *hello*, porque en una LAN no hay otro router OSPF y evitas que alguien conecte un router y participe).
- Tipo de red `point-to-point` en los túneles: evita la elección de DR/BDR, que no aporta nada en un enlace de dos.
- Autenticación en las adyacencias (MD5 en OSPFv2 o, mejor, IPsec/SHA en implementaciones que lo soportan), aunque vaya dentro del túnel: cuesta una línea.

Ejemplo en Cisco IOS para la sede A (10.1.0.0/16 de LAN, túneles Tunnel12, Tunnel13, Tunnel14):

```
router ospf 1
 router-id 10.1.0.1
 passive-interface default
 no passive-interface Tunnel12
 no passive-interface Tunnel13
 no passive-interface Tunnel14
 network 10.1.0.0 0.0.255.255 area 0
 network 172.16.0.0 0.0.255.255 area 0      ! el rango de los /30 de los túneles
interface Tunnel12
 ip ospf network point-to-point
 ip ospf hello-interval 2
 ip ospf dead-interval 8
 ip ospf authentication message-digest
 ip ospf message-digest-key 1 md5 <clave>
 ip ospf cost 100                            ! sube el coste en el túnel de menor ancho de banda para que no se prefiera
```

En FRRouting (Linux, VyOS) la sintaxis es casi idéntica.

**Verificar que funciona antes de confiar:**

```
show ip ospf neighbor               ! un vecino por túnel en estado FULL
show ip route ospf                  ! las LAN de las otras tres sedes aprendidas con "O"
```

Un vecino que se queda en `EXSTART`/`EXCHANGE` casi siempre es MTU distinta a cada lado del túnel (`ip ospf mtu-ignore` lo esconde; arreglar la MTU lo resuelve). Luego la prueba real: apaga el túnel directo entre A y B (`shutdown` en Tunnel12) con un `ping` continuo de la LAN de A a la de B. Debe recuperarse en menos de 10 s con los temporizadores de arriba, pasando por C o D (`traceroute` lo muestra). Vuelve a levantarlo: el tráfico regresa al camino directo sin intervención.

Y la razón honesta para quedarse en estático: si los cuatro túneles van a un solo concentrador (estrella) y la caída de un túnel significa que esa sede se queda aislada sin alternativa, OSPF no te da redundancia que no tengas; solo te ahorra escribir rutas. Ahí, estático con rutas resumidas está bien hasta que añadas la quinta sede o un segundo camino.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué diferencia práctica hay entre un proxy, un proxy inverso y un NAT? Me los mezclan en las reuniones."},
            {
                "role": "assistant",
                "content": """Los tres se ponen «en medio», pero protegen a lados distintos y actúan en capas distintas. La forma de no mezclarlos es preguntar **a quién representa** cada uno.

| | Representa a | Dónde actúa | El otro extremo ve | Ejemplos |
|---|---|---|---|---|
| **Proxy** (directo) | a los **clientes** de tu red cuando salen | capa 7 (HTTP/HTTPS, a veces SOCKS) | la IP del proxy; el servidor remoto no conoce al cliente | Squid, proxy corporativo con filtrado web, el «proxy» del navegador |
| **Proxy inverso** | a tus **servidores** cuando reciben | capa 7 (HTTP/HTTPS, también TCP/UDP genérico) | la IP del proxy; el servidor real está oculto | nginx, HAProxy, Traefik, Cloudflare, el *ingress* de Kubernetes |
| **NAT** | a nadie: **reescribe direcciones** en los paquetes | capa 3/4 (IP y puertos) | la IP pública del router | tu router de casa, el cortafuegos de salida de la oficina, los *port forwards* |

Lo que implica en la práctica:

- **Un proxy directo termina la conexión del cliente y abre otra**: puede inspeccionar, cachear, autenticar al usuario, bloquear sitios, registrar URL. El cliente tiene que saber que existe (configuración explícita o WPAD), salvo en modo transparente, donde el router desvía el tráfico hacia él. Para HTTPS, o solo ve el nombre del sitio (SNI) o hace inspección instalando su propia CA en los equipos.
- **Un proxy inverso también termina la conexión**, pero del lado del servidor: ahí se hace TLS (un solo certificado para muchos servidores detrás), balanceo entre varias instancias, compresión, caché, límites de peticiones, enrutado por ruta o por nombre de host (`api.ejemplo.com` → un servicio, `www` → otro). Tu aplicación ve la IP del proxy en el socket; la del cliente real llega en la cabecera `X-Forwarded-For`, y si tu aplicación la usa sin validar de qué proxy viene, cualquiera la falsifica.
- **El NAT no termina nada**: cambia la IP de origen (y el puerto) al salir y deshace el cambio a la vuelta usando una tabla de conexiones. No sabe lo que lleva el paquete, no cachea, no autentica; permite que muchas IP privadas compartan una pública (SNAT/masquerade) o que una pública con un puerto llegue a un servidor interno (DNAT/*port forward*). El servidor interno sí ve la IP real del cliente, porque el NAT de destino no toca el origen.

Para situar la conversación de la reunión:

- «Hay que ocultar nuestros servidores y poner TLS en un solo sitio» → proxy inverso.
- «Hay que controlar a qué webs salen los empleados» → proxy directo (o un cortafuegos de capa 7, que en esto es casi lo mismo).
- «Solo tenemos una IP pública y 200 equipos» → NAT (de salida). «Hay que exponer el puerto 443 del servidor interno» → NAT de destino, o mejor un proxy inverso delante.

Y la combinación habitual en una oficina: NAT de salida en el cortafuegos (siempre), proxy directo opcional para filtrado, y un proxy inverso delante de lo que publiques, con el NAT de destino apuntando al proxy inverso y no a los servidores. La prueba de que cada uno hace lo que debe: desde fuera, `curl -I https://www.ejemplo.com` devuelve cabeceras del proxy inverso (`server: nginx`), no del servidor de aplicación; desde dentro, `curl -I https://ifconfig.co` sin proxy devuelve la IP pública del NAT, y con el proxy configurado, la del proxy.""",
            },
        ]
    },
]
