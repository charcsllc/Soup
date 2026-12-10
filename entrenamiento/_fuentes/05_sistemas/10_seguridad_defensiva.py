"""05_sistemas/10: seguridad defensiva (endurecimiento, autenticación, TLS, secretos, detección, respuesta a incidentes, desarrollo seguro). Solo defensa."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Acabo de desplegar un servidor Ubuntu en una nube pública para una API. ¿Qué debo hacer en la primera hora para no dejarlo expuesto?"},
            {
                "role": "assistant",
                "content": """En la primera hora el objetivo es cerrar lo que los escáneres automáticos van a probar en los primeros minutos (SSH con contraseña, puertos abiertos, paquetes sin parchear) y dejar los registros que necesitarás si algo pasa. En este orden:

**1. SSH: solo claves, sin root, y comprobado antes de cerrar la sesión.**

```bash
# En tu máquina: generar una clave si no tienes (ed25519, con passphrase)
ssh-keygen -t ed25519 -a 64 -f ~/.ssh/servidor_api
ssh-copy-id -i ~/.ssh/servidor_api.pub usuario@servidor
```

En el servidor, un usuario normal con `sudo`, y en `/etc/ssh/sshd_config.d/10-endurecer.conf`:

```
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 20
AllowUsers usuario
```

`sudo sshd -t && sudo systemctl reload ssh`, y **desde otra terminal** comprueba que entras con la clave y que `ssh -o PubkeyAuthentication=no` te rechaza, antes de cerrar la sesión original. Si el proveedor permite 2FA en SSH (o un bastión / *identity-aware proxy*), mejor todavía; como mínimo, limita el origen de SSH en el cortafuegos a tu IP o tu VPN.

**2. Actualizaciones, ahora y automáticas.**

```bash
sudo apt update && sudo apt full-upgrade -y && sudo reboot   # un kernel nuevo necesita reinicio
sudo apt install unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades                # activa las de seguridad diarias
```

Y en `/etc/apt/apt.conf.d/50unattended-upgrades`, `Automatic-Reboot "true"` con una hora de madrugada si el servicio tolera un reinicio, o un aviso para hacerlo a mano si no. `needrestart` te dice qué servicios usan bibliotecas ya actualizadas.

**3. Cortafuegos: todo cerrado salvo lo que sirves.** Dos capas: el **grupo de seguridad** del proveedor (desde su consola: solo 22 desde tu IP, 80/443 desde cualquiera, nada más) y el del propio sistema por si el primero cambia:

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from TU.IP.PUB.LICA to any port 22 proto tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ss -tulpn        # lo que escucha: cada línea con 0.0.0.0 o [::] es un puerto expuesto; justifica cada uno
```

La base de datos, Redis, el panel de métricas y el puerto de depuración escuchan en `127.0.0.1` o en la red privada, nunca en la pública. `ss -tulpn` es la comprobación; repítela tras instalar cada cosa.

**4. La API detrás de TLS y de un proxy.** Un proxy inverso (nginx, Caddy) con certificado de Let's Encrypt (Caddy lo hace solo; con nginx, `certbot --nginx`), redirección de 80 a 443, HSTS, y la aplicación escuchando solo en `localhost`. El proxy añade además límites de tamaño de petición, *timeouts* y *rate limiting* (`limit_req` en nginx) que la aplicación suele no tener.

**5. Registros y alertas mínimas.**

```bash
sudo apt install fail2ban          # bloquea IPs tras intentos fallidos de SSH (y de nginx si lo configuras)
sudo journalctl -u ssh --since -1h # ya verás intentos: es normal; lo que no es normal es un "Accepted" que no eres tú
```

Activa el registro persistente (`Storage=persistent` en `/etc/systemd/journald.conf`) y, si el proveedor tiene servicio de registros centralizados o tienes un servidor de registros, envía ahí `auth.log`, `nginx/access.log` y los de la aplicación: los registros que viven solo en la máquina comprometida no sirven en un incidente. Una alerta por correo o chat para «login SSH aceptado» y «sudo» es trivial con un *hook* en `pam_exec` o con el *agente* del proveedor, y vale oro.

**6. Lo que no debe estar en el servidor**: credenciales en archivos de configuración legibles por todos (`chmod 600` y un usuario de servicio distinto al tuyo para la aplicación), claves de la nube con permisos de administrador (usa el *rol de instancia* con los permisos mínimos), el repositorio `.git` dentro de la raíz web, y `Debug = True` o páginas de error con trazas en producción.

**7. Copia de seguridad y vuelta atrás** antes de que haya algo que perder: una instantánea del disco desde la consola del proveedor ahora que está limpio, y la copia programada de la base de datos a otro sitio (otro *bucket*, otra cuenta), probada restaurando una vez.

**Comprobación final desde fuera** (desde tu portátil, no desde el servidor):

```bash
nmap -Pn -p- --open servidor.example       # solo deben aparecer 22 (si tu IP) , 80 y 443
ssh -o PasswordAuthentication=yes -o PubkeyAuthentication=no usuario@servidor   # debe rechazarte
curl -sI https://servidor.example | grep -iE 'strict-transport|server'           # HSTS presente; sin versión del servidor
```

Y apunta en el repositorio del proyecto lo que has hecho (idealmente como un *playbook* de Ansible o un *script* de `cloud-init`), para que el siguiente servidor nazca así en vez de requerir «la primera hora» otra vez.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo debo almacenar las contraseñas de los usuarios en mi aplicación? He visto bcrypt, scrypt, Argon2, PBKDF2 y no sé cuál ni con qué parámetros."},
            {
                "role": "assistant",
                "content": """**Argon2id** es la recomendación actual (OWASP, y el ganador del concurso de *hashing* de contraseñas); **bcrypt** sigue siendo perfectamente aceptable y está en todas partes; **scrypt** está bien; **PBKDF2** solo cuando una norma (FIPS) lo exige. Cualquiera de los cuatro con parámetros correctos es seguro; lo inseguro es SHA-256/MD5 (con o sin *salt*) porque se calculan a miles de millones por segundo en una GPU.

Lo que hacen todos: añadir un *salt* aleatorio por usuario (para que dos contraseñas iguales den *hashes* distintos y no sirvan tablas precalculadas) y hacer que **cada intento cueste tiempo y memoria** a propósito, para que probar 10⁹ contraseñas sea impracticable aunque se filtre la base de datos.

**Parámetros recomendados (OWASP, 2024-2025)**:

| Algoritmo | Parámetros | Coste por verificación |
|---|---|---|
| **Argon2id** | memoria 19 MiB, 2 iteraciones, 1 hilo (mínimo); mejor 64 MiB, 3 iteraciones | 50-150 ms |
| bcrypt | coste 10-12 (2¹⁰-2¹² rondas) | 50-250 ms |
| scrypt | N = 2¹⁷ (131072), r = 8, p = 1 | ~100 ms, 128 MiB |
| PBKDF2-HMAC-SHA256 | ≥ 600 000 iteraciones | ~100 ms |

La regla para ajustar: que una verificación tarde **50-200 ms en tu servidor**. Más rápido y se lo pones fácil al atacante; más lento y tu *login* y tu CPU sufren. Mide en producción, no en tu portátil, y revisa el valor cada par de años (el hardware mejora).

**Usa la biblioteca de tu plataforma, nunca una implementación propia**:

```python
# Python: argon2-cffi
from argon2 import PasswordHasher, exceptions
ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)   # 64 MiB, 3 iteraciones

hash_guardado = ph.hash("contraseña del usuario")      # incluye salt, parámetros y versión: "$argon2id$v=19$m=65536,t=3,p=1$..."

def verificar(hash_guardado: str, intento: str) -> bool:
    try:
        ph.verify(hash_guardado, intento)
    except exceptions.VerifyMismatchError:
        return False
    if ph.check_needs_rehash(hash_guardado):           # parámetros antiguos: recalcular con los nuevos ahora que tenemos la contraseña en claro
        guardar_nuevo_hash(ph.hash(intento))
    return True
```

Node: `argon2` (npm) o `bcrypt`; Go: `golang.org/x/crypto/argon2` o `bcrypt`; Java: Spring Security `Argon2PasswordEncoder`; PHP: `password_hash($p, PASSWORD_ARGON2ID)` y `password_verify`; .NET: `Konscious.Security.Cryptography.Argon2` o `BCrypt.Net`; Rust: `argon2`. Django, Rails y Laravel ya lo hacen bien por defecto: no lo reemplaces.

**Detalles que importan tanto como el algoritmo**:

- **El *hash* incluye sus parámetros** (el formato `$argon2id$...` o `$2b$12$...`): guarda esa cadena completa en una columna de texto, no «el *hash*» y «el *salt*» por separado. Así puedes subir el coste con el tiempo y re*hashear* en el siguiente *login*, como en el código.
- **Sin límites absurdos**: longitud máxima de 64-128 caracteres (bcrypt trunca a 72 bytes: pre*hashear* con SHA-512 antes si permites más, o usa Argon2), sin prohibir caracteres, sin exigir composición (mayúscula + símbolo: NIST SP 800-63B lo desaconseja). Sí: **mínimo 8 caracteres** (12 si no hay segundo factor) y comprobar contra listas de contraseñas filtradas (la API de *Have I Been Pwned* con k-anonimato, o una lista local de las 100 000 más comunes).
- **Limitar intentos**: *rate limiting* por cuenta y por IP (5 fallos → espera creciente o CAPTCHA), y un segundo factor (TOTP o WebAuthn/passkeys) para cuentas que importen. El *hash* lento protege la base de datos filtrada; el límite de intentos protege el *login* en línea.
- **Comparación en tiempo constante** la hace la biblioteca; lo que tú debes evitar es responder distinto cuando el usuario no existe que cuando la contraseña es incorrecta (mismo mensaje y mismo tiempo: haz el *hash* igualmente contra un *hash* ficticio si el usuario no existe).
- **Restablecimiento**: *token* aleatorio de ≥ 128 bits (`secrets.token_urlsafe(32)`), guardado *hasheado*, de un solo uso y con caducidad de 15-60 minutos, enviado por un canal que el usuario controle; nunca enviar la contraseña ni una temporal por correo.
- **Pepper** (una clave secreta global fuera de la base de datos, en el gestor de secretos, que se mezcla antes del *hash*): opcional; añade protección si se filtra solo la base de datos y no el servidor. Si lo usas, planifica su rotación.
- **Registro**: nunca registres la contraseña ni el intento (ni en *debug*). Comprueba los *logs* del servidor web y del *framework*: los formularios en `POST` a veces acaban en ellos.

**Migrar desde un esquema antiguo** (MD5, SHA-1 con *salt*): no necesitas pedir a todos que cambien la contraseña. Envuelve el *hash* viejo: `argon2(md5_antiguo)` para todas las filas de golpe (ya quedan protegidas frente a fuerza bruta), marca la fila como «envuelta», y en el siguiente *login* correcto, calcula el Argon2 directo de la contraseña y desmarca. En unas semanas, la mayoría de cuentas activas están migradas sin que nadie lo note.

**Verificación**: un test que comprueba que `verificar` acepta la correcta y rechaza una incorrecta; otro que mide que `ph.hash` tarda entre 50 y 200 ms en el servidor; y una revisión de que en la base de datos **todas** las filas empiezan por `$argon2id$` (o `$2b$`) y ninguna tiene longitud de 32 o 40 hexadecimales (la firma de MD5/SHA-1).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi aplicación web construye consultas SQL concatenando strings y me han dicho que es vulnerable a inyección. ¿Cómo lo arreglo bien, no solo con escapado?"},
                {
                "role": "assistant",
                "content": """El arreglo correcto es que **los datos nunca formen parte del texto de la consulta**: la consulta se envía al motor con marcadores (`?`, `%s`, `$1`, `:nombre`) y los valores viajan aparte, de modo que el motor los trata como datos aunque contengan comillas, `;` o `--`. Se llama **consultas parametrizadas** (o *prepared statements*), y hace innecesario el escapado, que es frágil (depende de la codificación, del motor y de que nadie se olvide una vez).

**Antes y después**, en varios lenguajes:

```python
# Python (psycopg / sqlite3 / mysql-connector): nunca f-strings ni % con datos del usuario
cur.execute(f"SELECT * FROM usuarios WHERE email = '{email}'")          # vulnerable
cur.execute("SELECT * FROM usuarios WHERE email = %s", (email,))          # correcto (psycopg, mysql)
cur.execute("SELECT * FROM usuarios WHERE email = ?", (email,))           # correcto (sqlite3)
```

```javascript
// Node (pg / mysql2)
await pool.query("SELECT * FROM usuarios WHERE email = '" + email + "'");   // vulnerable
await pool.query("SELECT * FROM usuarios WHERE email = $1", [email]);         // correcto (pg)
await conn.execute("SELECT * FROM usuarios WHERE email = ?", [email]);        // correcto (mysql2, con execute, no query)
```

```java
// Java JDBC
Statement s = c.createStatement(); s.executeQuery("... WHERE email = '" + email + "'");  // vulnerable
PreparedStatement ps = c.prepareStatement("SELECT * FROM usuarios WHERE email = ?");
ps.setString(1, email); ps.executeQuery();                                                 // correcto
```

```php
// PHP PDO
$pdo->query("SELECT * FROM usuarios WHERE email = '$email'");                   // vulnerable
$st = $pdo->prepare("SELECT * FROM usuarios WHERE email = :email");
$st->execute([':email' => $email]);                                             // correcto
```

```go
// Go database/sql
db.Query("SELECT * FROM usuarios WHERE email = '" + email + "'")   // vulnerable
db.Query("SELECT * FROM usuarios WHERE email = $1", email)           // correcto
```

Si usas un ORM o un constructor de consultas (SQLAlchemy, Django ORM, Prisma, Hibernate, Eloquent, GORM), ya parametriza **siempre que no uses sus funciones de SQL crudo con cadenas formateadas**: `Model.objects.raw(f"...{x}")`, `session.execute(text(f"..."))`, `prisma.$queryRawUnsafe`, `whereRaw("... $x")` son los puntos donde vuelve la vulnerabilidad; cada uno tiene su variante parametrizada (`text("... :x").bindparams(x=...)`, `$queryRaw` con *template literal* etiquetado, `whereRaw("... ?", [x])`).

**Lo que no se puede parametrizar** y cómo se trata:

- **Nombres de tablas y columnas, y `ORDER BY`**: el motor no acepta marcadores ahí. Solución: **lista blanca**: el usuario elige entre valores que tú mapeas a identificadores fijos.

```python
COLUMNAS_ORDEN = {"nombre": "nombre", "fecha": "creado_en", "precio": "precio_cents"}
col = COLUMNAS_ORDEN.get(peticion.get("orden"), "creado_en")        # cualquier otra cosa → valor por defecto
direccion = "DESC" if peticion.get("dir") == "desc" else "ASC"
cur.execute(f"SELECT ... ORDER BY {col} {direccion} LIMIT %s", (limite,))   # col y direccion vienen de TUS constantes, no del usuario
```

- **Listas (`IN (...)`)**: generar tantos marcadores como elementos (`IN (%s, %s, %s)` con la tupla), o usar un *array* del motor (`= ANY(%s)` en PostgreSQL con una lista).
- **`LIKE`**: el valor va parametrizado, pero `%` y `_` dentro del valor del usuario siguen siendo comodines: escápalos con `ESCAPE` si no quieres que lo sean (`LIKE %s ESCAPE '\\'` con el valor pre-escapado).
- **`LIMIT`/`OFFSET`**: parametrizables en la mayoría de motores; si no, convierte a `int` antes y formatea ese entero.

**Capas de defensa que se añaden, no sustituyen**:

1. **Mínimo privilegio en la base de datos**: la aplicación se conecta con un usuario que solo puede `SELECT/INSERT/UPDATE/DELETE` en sus tablas, sin `DROP`, sin `FILE`, sin acceso a otras bases, sin ser propietario. Una inyección que quedara no puede borrar tablas ni leer el sistema de archivos.
2. **Validación de entrada por tipo** (un `id` es un entero, un correo cumple un patrón, una fecha es una fecha): reduce lo que llega a las consultas y mejora los errores, pero **no** es la defensa contra inyección (un texto libre legítimo puede contener `'`).
3. **Errores sin detalles al cliente**: las excepciones de SQL van al registro, no a la respuesta.
4. **Análisis estático en CI**: Semgrep (reglas `sql-injection` para cada lenguaje), Bandit (Python), SpotBugs/FindSecBugs (Java), Brakeman (Rails), `gosec`: detectan concatenación en llamadas a `execute`. Y CodeQL si estás en GitHub.
5. **Pruebas**: un test de integración por *endpoint* que envíe `'` , `' OR '1'='1`, `"; DROP TABLE x; --` y cadenas con `%` como valores normales, y compruebe que la respuesta es la de «no encontrado» o «entrada inválida», nunca un error 500 ni más filas de las esperadas.

**Cómo encontrar todas las ocurrencias ahora**:

```bash
# cualquier execute/query con una cadena formateada: f-strings, %, .format, + concatenación
grep -rnE '(execute|query|raw)\\(\\s*(f"|f\\x27|".*%|.*\\.format\\(|.*\\+)' --include='*.py' src/
semgrep --config p/sql-injection src/
```

Arregla cada una, deja el *linter* en CI para que no vuelvan, y revisa el usuario de base de datos: lo segundo tarda cinco minutos y es lo que limita el daño si una se escapa.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Creo que uno de mis servidores Linux ha sido comprometido: la CPU está al 100 % con un proceso raro y hay conexiones a IPs desconocidas. ¿Qué hago exactamente, en qué orden?"},
            {
                "role": "assistant",
                "content": """Orden: **contener sin destruir evidencia, preservar, investigar, erradicar reconstruyendo, y aprender**. Lo que no hay que hacer es lo primero que apetece: matar el proceso y seguir usando el servidor. Un minero de criptomonedas (lo más probable con CPU al 100 % y conexiones raras) suele venir con persistencia y a veces con más cosas.

**1. Contener (minutos).**

- **Aislar de la red sin apagar**: desde la consola del proveedor, cambia el grupo de seguridad a uno que solo permita tu IP por SSH (o pon la máquina en una red aislada). Apagar destruye la memoria (procesos, conexiones, claves en RAM) y algunos *malware* solo viven ahí. Si no puedes aislar por red, desconecta el cable; si tampoco, como último recurso, suspende la máquina virtual (conserva la RAM).
- **No cambies nada todavía**: ni matar procesos, ni borrar archivos, ni reiniciar, ni `apt upgrade`. Cada cambio pisa la cronología que necesitas.
- **Rota las credenciales que ese servidor podía ver**: claves de API, contraseñas de base de datos, *tokens* de la nube asociados a su rol, claves SSH que estaban en él. Asume que todo lo que el servidor tenía está en manos ajenas.
- Avisa a quien corresponda (responsable de seguridad, dirección, y si hay datos personales afectados, el reloj legal de notificación en Europa empieza a correr: 72 h al regulador).

**2. Preservar (antes de investigar).**

```bash
# Desde tu máquina, por SSH, sin instalar nada en el servidor: captura del estado vivo a un archivo LOCAL
H=servidor; D=evidencia_$(date +%Y%m%d_%H%M); mkdir -p $D
ssh $H 'date -u; uptime; hostname'                                   > $D/00_contexto.txt
ssh $H 'ps -eo pid,ppid,user,lstart,etime,pcpu,pmem,cmd --sort=-pcpu' > $D/01_procesos.txt
ssh $H 'sudo ss -tunapo'                                             > $D/02_conexiones.txt
ssh $H 'sudo ls -la /proc/*/exe 2>/dev/null'                         > $D/03_ejecutables_de_procesos.txt   # "(deleted)" delata binarios borrados tras arrancar
ssh $H 'last -F; lastb -F 2>/dev/null | head -100; who'              > $D/04_logins.txt
ssh $H 'sudo crontab -l; sudo ls -la /etc/cron* /var/spool/cron/crontabs; sudo cat /var/spool/cron/crontabs/* 2>/dev/null' > $D/05_cron.txt
ssh $H 'systemctl list-units --type=service --state=running; systemctl list-timers --all; sudo ls -la /etc/systemd/system /usr/lib/systemd/system | head -200' > $D/06_servicios.txt
ssh $H 'cat /etc/passwd; sudo cat /etc/shadow | cut -d: -f1,3; sudo find / -xdev -perm -4000 -type f 2>/dev/null' > $D/07_usuarios_suid.txt
ssh $H 'for u in $(cut -d: -f1 /etc/passwd); do sudo cat /home/$u/.ssh/authorized_keys /root/.ssh/authorized_keys 2>/dev/null | sed "s/^/$u: /"; done' > $D/08_claves_ssh.txt
ssh $H 'sudo find / -xdev -newermt "$(date -d "-7 days" +%F)" -type f ! -path "/proc/*" ! -path "/var/log/*" 2>/dev/null | head -2000' > $D/09_archivos_recientes.txt
ssh $H 'sudo journalctl --since -14d -o short-iso' | gzip             > $D/10_journal.gz
ssh $H 'sudo tar czf - /var/log /etc /tmp /var/tmp /dev/shm /root /home --exclude=/home/*/.cache 2>/dev/null' > $D/11_logs_etc_home.tgz
# Imagen del disco (si el proveedor lo permite, una instantánea desde su consola es más rápida y no toca el sistema):
# en VM propia: sudo dd if=/dev/vda bs=4M status=progress | gzip -1 > imagen.gz   (a otro disco, no al propio)
sha256sum $D/* > $D/HASHES.txt
```

Guarda todo con sus *hashes*; si esto puede acabar en una denuncia o un seguro, la cadena de custodia importa. Si puedes, también un volcado de memoria (LiME o la función del hipervisor), aunque para un minero no suele hacer falta.

**3. Investigar lo suficiente para saber la causa de entrada** (horas, no días). Preguntas en orden:

- **Qué es el proceso**: `03_ejecutables_de_procesos.txt` dice el binario (y si está borrado); su `cmd`, su usuario (`www-data` apunta a la aplicación web; `root`, a algo peor o a una escalada; un usuario nuevo, a `07_usuarios`), su hora de inicio (`lstart`).
- **Cómo persiste**: `cron` (líneas con `curl|wget ... | sh`, rutas en `/tmp`, `/dev/shm`, `/var/tmp`), servicios de systemd nuevos (fechas de los archivos `.service`), `authorized_keys` desconocidas, `.bashrc`/`.profile` modificados, `/etc/ld.so.preload` (si existe y no está vacío, hay un *rootkit* de usuario), binarios del sistema con fecha reciente (`09_archivos_recientes`: `/usr/bin/ssh`, `ps`, `ls`, `netstat` modificados = *rootkit*).
- **Por dónde entró**: correlaciona la **hora de inicio** del proceso o de los archivos con `04_logins` (un `Accepted password/publickey` desde una IP desconocida: SSH), con los registros de la aplicación web (una petición con un *payload* a una ruta vulnerable justo antes), con `journal` (un servicio que arrancó algo), o con una **vulnerabilidad conocida** de lo que corre (versión del *framework*, del panel, de Jenkins/Confluence/GitLab/Redis sin autenticación expuesto...). `ss -tunapo` en `02` muestra si Redis/Docker/una base de datos escuchaba en `0.0.0.0`: es la causa número uno de mineros.
- **Qué más tocó**: datos de clientes leídos o exfiltrados (transferencias de red grandes en los registros del proveedor), otras máquinas (conexiones salientes hacia tu red interna, uso de claves SSH que había en el servidor), credenciales de la nube (registros de auditoría del proveedor: `CloudTrail`, `Activity Log`: llamadas desde el rol de esa instancia).

Para el proceso en sí: `VirusTotal` del *hash* del binario y de las IPs/dominios (desde tu máquina, nunca ejecutes nada del servidor), y las reglas YARA públicas de mineros si quieres confirmar. Pero el nombre del *malware* importa menos que la puerta por la que entró.

**4. Erradicar: reconstruir, no limpiar.** Un servidor donde alguien ha tenido ejecución (y más si fue `root`) **no se limpia**: no puedes demostrar que no queda nada. Se despliega uno nuevo desde una imagen limpia y el código del repositorio (no desde la instantánea del comprometido), con la vulnerabilidad de entrada corregida **antes** de exponerlo, se migran los datos (revisados: un volcado de la base de datos, no el disco), se rotan **otra vez** todas las credenciales, y se apaga el viejo (se conserva la imagen para la investigación). Si no tienes forma de reconstruir desde cero, acabas de descubrir el mayor problema de tu infraestructura.

**5. Aprender**: una página con la cronología, la causa, qué se hizo, qué habría permitido detectarlo antes (una alerta de CPU sostenida, de conexiones salientes a puertos raros, de *login* SSH nuevo, de `cron` modificado) y qué cambia (el servicio expuesto que no debía, parches automáticos, usuario de aplicación sin `sudo`, claves con `from=` restringido). Sin esa página, dentro de seis meses se repite.

**Lo que no hagas**: pagar o contactar con nadie de las IPs; «limpiar» con un antivirus y seguir; reutilizar las credenciales «porque solo era un minero»; y borrar la evidencia por vergüenza. Un minero es el síntoma de una puerta abierta que cualquiera puede usar para algo peor; lo valioso de este incidente es la puerta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de seguridad defensiva. Das configuraciones concretas y verificables, y explicas qué amenaza mitiga cada una."},
            {"role": "user", "content": "¿Cómo configuro TLS correctamente en nginx en 2025? Versiones, cifrados, HSTS, OCSP, todo eso."},
            {
                "role": "assistant",
                "content": """Configuración que da A+ en SSL Labs, compatible con todo lo que importa (navegadores de los últimos 5-6 años, clientes HTTP modernos) y que no tendrás que tocar en un par de años:

```nginx
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ejemplo.com www.ejemplo.com;

    # Certificado (Let's Encrypt con certbot o acme.sh; renovación automática)
    ssl_certificate     /etc/letsencrypt/live/ejemplo.com/fullchain.pem;   # fullchain: hoja + intermedio; sin el intermedio, algunos clientes fallan
    ssl_certificate_key /etc/letsencrypt/live/ejemplo.com/privkey.pem;

    # Protocolos: solo TLS 1.2 y 1.3. (1.0 y 1.1 están deprecados; SSLv3 ni existe en OpenSSL actual)
    ssl_protocols TLSv1.2 TLSv1.3;

    # Cifrados para TLS 1.2: solo AEAD con secreto adelantado (ECDHE). TLS 1.3 usa su propia lista, ya segura por defecto.
    ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;            # en 1.2 el cliente elige entre los permitidos: móviles sin AES-NI prefieren ChaCha20, y es correcto

    # Curvas para el intercambio de claves (X25519 primero; P-256 por compatibilidad)
    ssl_ecdh_curve X25519:prime256v1:secp384r1;

    # Reanudación de sesión: tickets desactivados (romperían el secreto adelantado si la clave de tickets no rota) y caché compartida
    ssl_session_timeout 1d;
    ssl_session_cache shared:SSL:10m;         # ~40 000 sesiones
    ssl_session_tickets off;

    # OCSP stapling: el servidor adjunta la prueba de que el certificado no está revocado; evita que el navegador consulte a la CA
    ssl_stapling on;
    ssl_stapling_verify on;
    ssl_trusted_certificate /etc/letsencrypt/live/ejemplo.com/chain.pem;
    resolver 1.1.1.1 9.9.9.9 valid=300s;
    resolver_timeout 5s;

    # HSTS: el navegador solo hablará HTTPS con este dominio durante un año. Añade preload solo cuando TODOS los subdominios vayan por HTTPS y lo hayas enviado a hstspreload.org
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    # Cabeceras de seguridad del contenido (no son TLS, pero van aquí y cuestan nada)
    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;                   # o CSP frame-ancestors
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;   # ajustar a lo que la aplicación necesita
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
    server_tokens off;                        # sin versión de nginx en cabeceras y páginas de error

    location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Forwarded-For $remote_addr; }
}

# Redirección de HTTP a HTTPS (y el desafío ACME HTTP-01 si certbot lo usa)
server {
    listen 80;
    listen [::]:80;
    server_name ejemplo.com www.ejemplo.com;
    location /.well-known/acme-challenge/ { root /var/www/certbot; }
    location / { return 301 https://$host$request_uri; }
}
```

**Qué mitiga cada decisión**:

- **Solo 1.2 y 1.3**: 1.0/1.1 tienen ataques conocidos (BEAST, POODLE sobre SSL3, cifrados débiles) y los navegadores los rechazan desde 2020. 1.3 además elimina los cifrados sin secreto adelantado y acelera el *handshake*.
- **Solo AEAD + ECDHE**: CBC con HMAC tiene historia de *padding oracles* (Lucky13); RSA como intercambio de claves no da **secreto adelantado** (si roban la clave privada, descifran el tráfico grabado). ECDHE genera claves efímeras por sesión.
- **Tickets off**: con tickets, una sola clave en el servidor descifra todas las sesiones reanudadas; si no la rotas (nginx no lo hace solo), pierdes el secreto adelantado en la práctica. La caché compartida no tiene ese problema.
- **OCSP stapling**: privacidad (el navegador no pregunta a la CA qué sitio visitas) y velocidad; con `ssl_stapling_verify` el servidor comprueba la respuesta antes de adjuntarla.
- **HSTS**: impide la degradación a HTTP (*SSL stripping*) y los avisos de certificado «clic para continuar». Pruébalo primero con `max-age=300` para no bloquear a nadie si algo falla; luego un año.
- **Certificado ECDSA (P-256)** en vez de RSA 2048: *handshake* más rápido y certificados más pequeños; `certbot --key-type ecdsa`. Si tienes clientes muy antiguos (Java 7, Android 4), RSA 2048 o ambos (nginx acepta dos `ssl_certificate`).
- **Clave privada** con permisos `600`, propietario `root`, nunca en el repositorio ni en una copia de seguridad sin cifrar; y rotación con cada renovación (certbot la regenera por defecto).

**Verificación**:

```bash
sudo nginx -t && sudo systemctl reload nginx
curl -sI https://ejemplo.com | grep -iE 'strict-transport|content-security|x-frame'
openssl s_client -connect ejemplo.com:443 -servername ejemplo.com -status </dev/null 2>/dev/null | grep -E 'Protocol|Cipher|OCSP Response Status|Verify return'
# Protocol: TLSv1.3 · Cipher: TLS_AES_128_GCM_SHA256 · OCSP Response Status: successful · Verify return code: 0 (ok)
openssl s_client -connect ejemplo.com:443 -tls1_1 </dev/null 2>&1 | grep -iE 'alert|error'    # debe fallar
testssl.sh ejemplo.com          # herramienta libre: comprueba protocolos, cifrados, vulnerabilidades conocidas, cabeceras
```

Y la de SSL Labs (ssllabs.com/ssltest) para el informe completo y la nota. Después, **monitoriza la caducidad**: un `cron` que avise si quedan < 14 días (`openssl x509 -enddate -noout -in fullchain.pem` o un chequeo externo), porque el fallo de TLS más frecuente en producción no es un cifrado débil, es un certificado caducado un domingo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo gestiono los secretos (claves de API, contraseñas de BD) en mi aplicación y en CI/CD? Ahora mismo están en un .env que está en el repositorio."},
            {
                "role": "assistant",
                "content": """Un `.env` en el repositorio es un secreto **publicado**: a todos los que tienen el repositorio, a todos los que lo tuvieron, a cualquier *fork*, a cualquier copia de seguridad y al historial para siempre. El plan tiene tres pasos: sacar los secretos del repositorio y **rotarlos** (los que ya están en el historial están comprometidos aunque borres el archivo), decidir dónde viven, y entregarlos a la aplicación y a CI sin que vuelvan a tocar el disco en claro.

**1. Hoy mismo: rotar y dejar de versionarlos.**

```bash
git rm --cached .env                       # deja de seguirlo (el archivo sigue en tu disco)
echo ".env" >> .gitignore
cp .env .env.example && sed -i 's/=.*/=/' .env.example   # plantilla con las CLAVES sin valores, esa sí se versiona
git commit -m "Sacar .env del repositorio"
```

**Rota cada secreto** que estaba ahí (nueva contraseña de BD, nueva clave de API, nuevo *token*): el valor viejo sigue en `git log -p`. Si el repositorio es privado y pequeño, reescribir el historial (`git filter-repo --path .env --invert-paths`) y forzar el *push* limpia las copias que controlas, pero **no sustituye a la rotación**; úsalo además, y avisa al equipo (todos deben volver a clonar). Y pon un detector para que no vuelva a entrar: `gitleaks` o `detect-secrets` como *pre-commit hook* y en CI.

**2. Dónde viven: un gestor de secretos, no archivos.**

| Entorno | Opción |
|---|---|
| Nube (AWS / GCP / Azure) | Secrets Manager / Parameter Store, Secret Manager, Key Vault: cifrados en reposo, con control de acceso por identidad (IAM), auditoría de cada lectura y rotación automática para BD |
| Kubernetes | `Secret` nativo con cifrado en etcd activado, o mejor External Secrets Operator que los trae del gestor de la nube; Sealed Secrets si quieres GitOps |
| Propio / varios proveedores | HashiCorp Vault / OpenBao (secretos dinámicos: credenciales de BD de corta vida generadas bajo demanda) |
| Proyecto pequeño, un servidor | variables de entorno inyectadas por systemd desde un archivo `600` propiedad de `root` (`EnvironmentFile=`), o `sops` + age para cifrar el `.env` en el repositorio con las claves fuera |
| Desarrollo local | `.env` **no versionado** por desarrollador, con valores de desarrollo (una BD local, claves de *sandbox*); `direnv` para cargarlo |

**3. Cómo llegan a la aplicación.** La aplicación lee de **variables de entorno** o de un *mount* de archivo en memoria, con la misma interfaz en todos los entornos (así no hay código distinto para desarrollo y producción):

```python
import os
DB_PASSWORD = os.environ["DB_PASSWORD"]      # falla al arrancar si falta: mejor que un None que falla a las 3 de la mañana
```

En producción, quien pone esa variable es el *runtime*: `systemd` desde su `EnvironmentFile`, Kubernetes desde el `Secret` (`envFrom.secretRef` o como archivo en `/run/secrets`), el servicio de contenedores de la nube desde el gestor (ECS `secrets`, Cloud Run `--set-secrets`), o la aplicación la pide directamente al gestor al arrancar usando la **identidad de la máquina** (rol de instancia, *workload identity*, cuenta de servicio): la aplicación no tiene ninguna credencial estática para obtener las credenciales; esa es la idea.

**4. CI/CD.** Nunca en el YAML ni en el repositorio: en el almacén de secretos del sistema de CI (GitHub Actions `secrets`, GitLab CI variables «masked + protected», Jenkins Credentials), referenciados como `${{ secrets.X }}`. Mejor todavía, **sin secretos estáticos**: OIDC entre el CI y la nube (GitHub Actions y GitLab emiten un *token* firmado que AWS/GCP/Azure aceptan para asumir un rol): el *pipeline* obtiene credenciales de 15 minutos sin que exista una clave que robar. Reglas: secretos de **despliegue** separados de los de **pruebas**; *entornos protegidos* para los de producción (solo ramas protegidas, con aprobación); y revisar que los registros del *pipeline* no los impriman (los sistemas de CI enmascaran los que conocen, pero no un secreto construido o codificado en base64).

**5. Reglas transversales**:

- **Un secreto, un uso, un propietario**: la aplicación A no comparte clave de BD con la B; así una fuga se acota y se rota sin tocar al resto.
- **Mínimo privilegio** en cada credencial: la clave de API con los permisos justos (lectura si solo lee), el usuario de BD sin `SUPERUSER`, el *token* de nube acotado por rol y por recurso.
- **Caducidad y rotación**: los secretos que puedan ser de corta vida (credenciales dinámicas de Vault, *tokens* OIDC, certificados de 90 días) lo son; el resto se rota con un calendario (90 días) y **siempre** tras una salida del equipo o un incidente.
- **Auditoría**: cada lectura de secreto queda registrada con quién, cuándo y desde dónde (los gestores lo hacen; un archivo `.env` no).
- **No en el código, ni en imágenes de contenedor** (`docker history` las muestra; usa `--secret` de BuildKit para los secretos de construcción), ni en argumentos de línea de comandos (`ps` los enseña), ni en URLs (quedan en registros), ni en mensajes de error ni en registros (filtra los campos `password`, `token`, `authorization` en el *logger*).

**Verificación**: `gitleaks detect --source . --log-opts="--all"` en el repositorio completo (historial incluido) debe dar cero hallazgos tras la limpieza; `docker history --no-trunc imagen | grep -iE 'secret|password|token'` vacío; en la máquina de producción, `cat /proc/PID/environ | tr '\\0' '\\n'` para el proceso de la aplicación muestra las variables (eso es lo esperado) pero ningún archivo del repositorio las contiene; y una prueba de rotación completa (cambiar la contraseña de BD en el gestor, redesplegar) sin tocar código ni editar archivos a mano en el servidor: si requiere un `ssh` y un `vim`, el sistema aún no está donde debe.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué es un CSP (Content Security Policy) y cómo lo implanto en una aplicación ya existente sin romperla? Tengo scripts inline y varios CDN."},
            {"role": "assistant", "content": """CSP es una cabecera HTTP que le dice al navegador **de dónde puede cargar cada tipo de recurso** (scripts, estilos, imágenes, conexiones, marcos) y si permite código en línea. Su valor principal es que convierte un XSS (un atacante que consigue inyectar `<script>` en tu página) en algo que el navegador **bloquea**, porque ese script no viene de un origen permitido ni lleva el *nonce* correcto. Es la segunda línea de defensa tras el escapado de salida, y la que salva cuando el escapado falla en un sitio.

Implantarlo en una aplicación existente sin romperla se hace en **modo informe** primero, y luego se ajusta hasta que no hay violaciones legítimas:

**1. Empezar en solo-informe.** `Content-Security-Policy-Report-Only` no bloquea nada: el navegador reporta las violaciones a una URL tuya. Empieza con la política **objetivo**, no con una laxa:

```nginx
add_header Content-Security-Policy-Report-Only "default-src 'self'; script-src 'self' 'nonce-$csp_nonce' 'strict-dynamic'; style-src 'self' 'nonce-$csp_nonce'; img-src 'self' data: https:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'; report-uri /csp-informe; report-to csp" always;
```

Y un *endpoint* `/csp-informe` que reciba el JSON (`POST` con `application/csp-report`) y lo registre. En una semana tienes la lista exacta de lo que la aplicación carga y de dónde: cada entrada con `blocked-uri`, `violated-directive`, `document-uri`, `source-file` y `line-number`.

**2. Los scripts en línea: *nonces*, no `'unsafe-inline'`.** `'unsafe-inline'` anula la protección (un XSS en línea pasa). La solución moderna es un **nonce** por respuesta: el servidor genera un valor aleatorio, lo pone en la cabecera y en cada `<script nonce="...">` legítimo; el navegador ejecuta solo los que lo llevan. Un script inyectado no conoce el *nonce* de esa respuesta.

```nginx
# nginx: nonce por petición (necesita el módulo set_misc de OpenResty, o genéralo en la aplicación y pásalo en la cabecera desde ahí)
set_secure_random_alphanum $csp_nonce 32;
sub_filter_once off;
sub_filter 'nonce="CSP_NONCE"' 'nonce="$csp_nonce"';      # sustituye un marcador en el HTML; más limpio hacerlo en la plantilla
```

Más limpio desde la aplicación: en cada petición, `nonce = base64(os.urandom(16))`, pasarlo a la plantilla (`<script nonce="{{ csp_nonce }}">`) y ponerlo en la cabecera de la respuesta. Django (`django-csp`), Rails (`content_security_policy` con `request.content_security_policy_nonce`), Express (`helmet` con `nonce`), Spring, Laravel, todos tienen soporte.

**`'strict-dynamic'`**: los scripts con *nonce* pueden cargar otros scripts (lo que hacen los *loaders* de analítica, los *bundles* que cargan *chunks*) sin tener que listar cada CDN; con `'strict-dynamic'` el navegador **ignora** las listas de orígenes en `script-src` y confía en la cadena desde el script con *nonce*. Es lo que permite quitar la lista de CDN de la política y, sobre todo, evita el problema de que un CDN permitido aloje algún script explotable (la política «lista de orígenes» se eludía así, y es la razón de que las listas de CDN se consideren insuficientes).

**3. Los manejadores en línea (`onclick="..."`) y `javascript:`**: no admiten *nonce*. Hay que moverlos a `addEventListener` en un script con *nonce*. El informe te dice dónde están (`line-number`). Suele ser el grueso del trabajo en aplicaciones antiguas; se hace por páginas, y mientras tanto la política en solo-informe no rompe nada.

**4. Estilos en línea**: `style-src` con *nonce* igual; los atributos `style="..."` requieren `'unsafe-inline'` en `style-src` o moverlos a clases. Un `'unsafe-inline'` **solo en `style-src`** es un riesgo menor (CSS no ejecuta código; permite exfiltración limitada) y a menudo se acepta como paso intermedio, documentado.

**5. El resto de directivas**, lo que significan y los valores razonables:

- `default-src 'self'`: lo que no esté especificado, solo desde el propio origen.
- `img-src 'self' data: https:`: imágenes de cualquier HTTPS suele ser necesario (avatares, contenido de usuario); `data:` para imágenes en línea.
- `connect-src 'self' https://api.ejemplo.com wss://...`: a dónde pueden conectar `fetch`/XHR/WebSocket; lista cerrada.
- `frame-ancestors 'none'` (o `'self'`): quién puede meter tu página en un `<iframe>`: sustituye a `X-Frame-Options` y evita *clickjacking*.
- `base-uri 'self'`: impide que una etiqueta `<base>` inyectada redirija las rutas relativas de los scripts.
- `form-action 'self'`: los formularios solo envían a tu origen.
- `object-src 'none'`: nada de plugins.
- `upgrade-insecure-requests`: convierte `http://` en `https://` en los recursos; útil en migraciones.

**6. Pasar a bloqueo**: cuando el informe lleve unos días sin violaciones legítimas (quedarán las de extensiones del navegador, que generan ruido con `chrome-extension://` y `moz-extension://`: fíltralas), cambia la cabecera a `Content-Security-Policy` **manteniendo** el `report-uri` para seguir viendo lo que bloquea. Hazlo primero en una página o en un porcentaje de usuarios si puedes.

**Verificación**: en las herramientas del navegador, la consola muestra cada bloqueo con la directiva; el evaluador de Google (csp-evaluator.withgoogle.com) señala debilidades de la política (`'unsafe-inline'` en `script-src`, listas de orígenes amplias, falta de `base-uri`); y la prueba definitiva: un campo de la aplicación donde escribas `<script>alert(1)</script>` o `<img src=x onerror=alert(1)>` (en tu entorno de pruebas) debe quedar escapado por la aplicación **y**, si forzaras que no lo estuviera, bloqueado por el navegador con una violación en el informe. Las dos capas, comprobadas por separado."""},
            {"role": "user", "content": "¿Y qué hago con Google Analytics / Tag Manager y con un widget de chat de terceros que inyectan sus propios scripts? Con strict-dynamic me da violaciones."},
            {
                "role": "assistant",
                "content": """Los dos casos son el mismo problema: un script que **tú** cargas (con *nonce*) carga a su vez otros, y esos cargan más, y además algunos **inyectan scripts en línea** o manejadores `on*` que no pueden llevar tu *nonce*. `'strict-dynamic'` cubre lo primero (la cadena de carga) pero no lo segundo. Lo que hay que mirar en el informe para cada violación es `blocked-uri`:

- Si es una **URL** (`https://www.googletagmanager.com/gtag/js?...`, `https://widget.chat.example/loader.js`): el script que la cargó no llevaba *nonce* o no estaba en la cadena de confianza. Con `'strict-dynamic'` funciona si **tu** etiqueta `<script>` de GTM/chat lleva el *nonce* y carga los demás mediante `document.createElement('script')` (que es lo que GTM hace y lo que `'strict-dynamic'` propaga). Si la violación persiste, es porque el cargador usa `document.write` o inyecta HTML con `innerHTML` (los *parser-inserted scripts* **no** heredan la confianza); entonces esa biblioteca necesita un origen explícito y, en ese caso, `'strict-dynamic'` lo ignora... Solución: listar el origen **y** quitar `'strict-dynamic'`, o mejor, el camino de abajo.
- Si es `inline`: inyectaron un `<script>` en línea o un `onclick`. Los *nonces* no llegan ahí.

**Para Google Tag Manager / gtag**: Google documenta el modo compatible con CSP estricta. Tu etiqueta de carga lleva `nonce`; GTM propaga el *nonce* a las etiquetas que crea **si** las configuras en GTM como «etiquetas HTML personalizadas» con la opción de soporte de nonce (`Support document.write` desactivado) y usas la plantilla recomendada. Las etiquetas de terceros que metas dentro de GTM que usen `document.write` o scripts en línea seguirán fallando: ahí la decisión es tuya, y GTM es precisamente un vector para inyectar cualquier cosa en tu página desde fuera del repositorio, así que limitar lo que puede cargar es una ventaja, no un problema. Con `gtag.js` directo (sin GTM) y la cabecera `script-src 'nonce-...' 'strict-dynamic' https://www.googletagmanager.com` (el origen como respaldo para navegadores sin `'strict-dynamic'`, que lo ignoran si lo soportan), y `connect-src https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com` para las peticiones de medición, suele bastar. `img-src` también para los píxeles.

**Para el widget de chat (Intercom, Crisp, Zendesk, HubSpot...)**: cada uno publica sus requisitos de CSP (busca «[nombre] content security policy» en su documentación): orígenes para `script-src`, `connect-src` (incluido `wss://` para su WebSocket), `frame-src` (muchos renderizan el chat en un `<iframe>`, lo que es bueno: aísla su código del tuyo), `img-src`, `style-src` y `font-src`. Lo típico que falla: (1) `frame-src` ausente (añade su origen), (2) `connect-src` sin el `wss://`, (3) `style-src` porque inyectan estilos en línea: aquí, o aceptas `'unsafe-inline'` solo en `style-src` (riesgo bajo), o eliges un widget que cargue su CSS por archivo, (4) scripts en línea que ellos inyectan: si el proveedor no lo arregla ni ofrece un modo con *nonce*, la alternativa segura es **aislar el widget en un `<iframe>` propio** (una página tuya con una CSP laxa que solo contiene el widget, embebida con `sandbox="allow-scripts allow-same-origin allow-forms allow-popups"` y comunicación por `postMessage`): tu página principal conserva la CSP estricta y el widget vive en su burbuja.

**Lo que no debes hacer**: añadir `'unsafe-inline'` a `script-src` «para que funcione el chat». Con eso, la CSP deja de proteger contra XSS y solo queda como lista de orígenes, que es la parte débil. Mejor una CSP estricta con el widget en un `iframe`, o sin ese widget, que una CSP decorativa.

**Cómo iterar sin adivinar**:

1. En solo-informe, filtra el informe por `blocked-uri` y agrupa: te saldrán 5-10 orígenes y unas pocas violaciones `inline` con `source-file` y `line-number` (si el navegador los da) que te dicen qué biblioteca las provoca.
2. Para cada origen: añádelo a la directiva que corresponda (`script-src`, `connect-src`, `frame-src`, `img-src`), con el *host* completo, no comodines amplios (`https://*.cloudfront.net` permite a cualquiera con una cuenta de CloudFront; `https://d1abc.cloudfront.net` no).
3. Para cada `inline`: localiza la biblioteca; busca su modo compatible con *nonce*; si no existe, `iframe` aislado o sustitución.
4. Vuelve a medir una semana en solo-informe; cuando las únicas violaciones sean de extensiones del navegador y de bots, pasa a bloqueo.

Política final de ejemplo con GA4 y un chat en `iframe`:

```
Content-Security-Policy:
  default-src 'self';
  script-src 'self' 'nonce-{nonce}' 'strict-dynamic' https://www.googletagmanager.com;
  connect-src 'self' https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com;
  img-src 'self' data: https://*.google-analytics.com https://*.googletagmanager.com;
  style-src 'self' 'nonce-{nonce}';
  font-src 'self';
  frame-src https://chat.ejemplo.com;          # tu página aislada con el widget
  frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none';
  report-uri /csp-informe; report-to csp
```

Y en `https://chat.ejemplo.com` (misma aplicación, otra ruta y otro subdominio para que sea otro origen), una CSP propia que permita lo que el widget pida, con `frame-ancestors https://www.ejemplo.com` para que solo tu sitio pueda embeberla.

**Verificación**: con la política en bloqueo, GA4 debe registrar visitas (el panel en tiempo real lo muestra), el chat debe abrirse y mantener la conexión (pestaña Red → WS), y la consola del navegador no debe mostrar violaciones en una navegación completa por la aplicación. Y la prueba negativa se mantiene: un script inyectado en tu página sigue bloqueado, porque no lleva el *nonce* de esa respuesta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo configuro sudo y los permisos de usuarios en un servidor compartido por varios administradores para que haya trazabilidad y mínimo privilegio?"},
            {
                "role": "assistant",
                "content": """Tres principios: **cada persona con su cuenta** (nunca una cuenta compartida ni *login* directo como `root`), **cada permiso acotado a lo que esa persona necesita** (y por el tiempo que lo necesita), y **todo registrado donde el propio administrador no pueda borrarlo**. En concreto:

**1. Cuentas personales y grupos por función.**

```bash
sudo adduser ana                            # una cuenta por persona, con su clave SSH (nada de contraseñas por SSH)
sudo groupadd operadores-web                # grupos por lo que hacen, no por quiénes son
sudo groupadd operadores-bd
sudo usermod -aG operadores-web ana
```

`root` sin contraseña utilizable (`sudo passwd -l root`) y `PermitRootLogin no`. Si la empresa tiene un directorio (LDAP/FreeIPA/AD con SSSD), las cuentas vienen de ahí: altas y, sobre todo, **bajas** centralizadas en un sitio; una cuenta local olvidada de alguien que se fue es el fallo clásico.

**2. `sudo` por grupos y por comandos, no `ALL`.** Archivos en `/etc/sudoers.d/` (editados con `visudo -f`, que valida la sintaxis antes de guardar; un error en `sudoers` te deja sin `sudo`):

```
# /etc/sudoers.d/10-operadores-web
Cmnd_Alias WEB_SERVICIOS = /usr/bin/systemctl restart nginx, /usr/bin/systemctl reload nginx, /usr/bin/systemctl status nginx, /usr/bin/systemctl restart app-api
Cmnd_Alias WEB_LOGS      = /usr/bin/journalctl -u nginx *, /usr/bin/journalctl -u app-api *, /usr/bin/tail -f /var/log/nginx/*
Cmnd_Alias WEB_DESPLIEGUE = /usr/local/bin/desplegar-api            # un script tuyo, revisado, con las operaciones permitidas dentro
%operadores-web ALL=(root) WEB_SERVICIOS, WEB_LOGS, WEB_DESPLIEGUE

# /etc/sudoers.d/20-operadores-bd
%operadores-bd ALL=(postgres) NOPASSWD: /usr/bin/psql, /usr/bin/pg_dump *    # ejecutar COMO postgres, no como root

# /etc/sudoers.d/90-administradores
%administradores ALL=(ALL:ALL) ALL                                           # pocas personas, con contraseña, y revisado trimestralmente
Defaults timestamp_timeout=5, passwd_tries=3, use_pty, log_input, log_output
Defaults iolog_dir=/var/log/sudo-io/%{user}
Defaults logfile=/var/log/sudo.log
Defaults env_reset, secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults lecture=always
```

Cuidado con los comandos que **dan una shell** aunque no lo parezcan: `vim`, `less`, `more`, `find -exec`, `awk`, `python`, `tar`, `tee`, `systemctl` sin argumentos fijos (abre un *pager* con `!sh`), cualquier editor. Permitir `sudo vim /etc/nginx/nginx.conf` es permitir `root` completo. Para editar archivos: `sudoedit` (`Cmnd_Alias EDITAR = sudoedit /etc/nginx/*`), que copia el archivo, lo abre con el editor **como el usuario** y lo devuelve. Para `systemctl`, argumentos fijos como arriba. Y `use_pty` + `log_input/log_output` graban la sesión (reproducible con `sudoreplay`): si alguien escapa a una shell, queda grabado.

**3. Registro fuera del alcance.** `sudo.log`, `auth.log`/`journal` y las grabaciones de `sudo-io` se envían a un servidor de registros central (rsyslog/journald-remote a un *collector*, o el agente del proveedor) **en el momento**: quien tiene `root` puede borrar los locales, no los remotos. Alertas sobre: `sudo` a comandos fuera de lo habitual, `useradd`/`usermod`, cambios en `/etc/sudoers.d`, `authorized_keys` modificados, *logins* fuera de horario. `auditd` con reglas para esos archivos (`-w /etc/sudoers.d -p wa -k sudoers`) y para la ejecución de comandos privilegiados (`-a always,exit -F arch=b64 -S execve -F euid=0 -k root_cmds`) da el detalle que `sudo.log` no tiene.

**4. Acceso de emergencia y elevación temporal.** Lo normal es que nadie tenga `root` completo de forma permanente. Para lo excepcional: una cuenta de emergencia (*break-glass*) con contraseña en una caja fuerte física o en el gestor de secretos con doble aprobación, cuyo uso dispara una alerta; o, mejor, elevación **temporal** con una herramienta que conceda un grupo durante N horas con registro y aprobación (Teleport, Boundary, los *just-in-time access* de los proveedores de nube, o algo tan simple como un `cron` que quite al usuario del grupo `administradores` a medianoche).

**5. Permisos de archivos y servicios.** Cada servicio corre con **su** usuario sin shell (`useradd --system --shell /usr/sbin/nologin app-api`), sus archivos de configuración `640 root:app-api`, sus secretos `600`, su directorio de datos `750 app-api:app-api`; nada con `777`; nada SUID propio (`find / -xdev -perm -4000` revisado y justificado). systemd con `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, `CapabilityBoundingSet=` mínimo (`CAP_NET_BIND_SERVICE` si escucha en < 1024, y nada más), `ReadWritePaths=` solo lo que escribe. `systemd-analyze security app-api` puntúa la unidad y dice qué falta.

**6. Revisión periódica** (trimestral, 20 minutos): `getent group administradores operadores-web operadores-bd` contra la lista real de personas; `lastlog` para cuentas sin uso en 90 días (deshabilitar); `sudo -l -U usuario` para cada uno; diff de `/etc/sudoers.d` contra el repositorio (los archivos de `sudoers` viven en el repositorio de configuración y se despliegan con Ansible/Puppet; una edición a mano es una desviación que la revisión detecta).

**Verificación**: como cada usuario de prueba, `sudo -l` debe mostrar exactamente lo esperado; `sudo systemctl restart nginx` funciona; `sudo systemctl` (sin argumentos) y `sudo vim /etc/shadow` son denegados; un intento denegado aparece en `/var/log/sudo.log` y en el servidor remoto de registros en segundos; `sudoreplay -l` lista la sesión grabada. Y la prueba que más gente olvida: dar de baja a un usuario de prueba (`userdel`, quitar la clave, cerrar sesiones con `pkill -u`) y comprobar que de verdad no puede entrar ni le quedan procesos, `cron` ni claves en otros usuarios.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño las copias de seguridad para que sobrevivan a un ransomware? Ya hago backups diarios a un NAS en la misma red."},
            {
                "role": "assistant",
                "content": """Un *backup* en un NAS de la misma red, montado o accesible con las credenciales del servidor que lo hace, es **lo primero que un ransomware cifra o borra**: busca recursos compartidos, unidades mapeadas y servicios de copia con credenciales guardadas, y los ataca antes de cifrar producción para que no haya vuelta atrás. El diseño que sobrevive tiene cuatro propiedades: **inmutable, aislado, verificado y con historial**.

**1. Inmutabilidad: que nadie, ni con las credenciales de la copia, pueda borrar o modificar las copias existentes durante N días.**

- Almacenamiento de objetos con **bloqueo de objetos** (*Object Lock* en S3 y compatibles como MinIO, Backblaze B2, Wasabi; *immutable storage* en Azure Blob; *retention policies* en GCS) en modo **compliance** (ni el administrador de la cuenta puede quitar la retención antes de tiempo) durante 30-90 días. La credencial que escribe las copias solo tiene permiso de **escritura** (`PutObject`), no de borrado ni de listado si se puede evitar; los borrados por antigüedad los hace una política de ciclo de vida del propio almacenamiento, no la herramienta de copia.
- En un NAS propio: instantáneas del sistema de archivos (ZFS/Btrfs) que el servidor de copia **no puede ver ni tocar**: la copia escribe en un *dataset*; el NAS hace instantáneas por su cuenta (cron en el NAS, no en el servidor) y las conserva; el usuario de la copia no tiene acceso de administrador al NAS. Un atacante en el servidor cifra el *dataset* en vivo; la instantánea de ayer sigue intacta. Mejor aún: el NAS **tira** (*pull*) de los datos (se conecta él al servidor con una cuenta de solo lectura) en vez de que el servidor empuje: así el servidor comprometido no tiene ninguna credencial del NAS.
- Cinta o disco **desconectado** (*air gap*): rotación de discos USB o cintas que están físicamente fuera de línea salvo durante la copia. Anticuado y efectivo; obligatorio para la copia «última» de datos críticos.

**2. Aislamiento: la copia no comparte credenciales, red ni identidad con producción.**

- Cuenta de nube **separada** (otra cuenta/suscripción/proyecto, con su propio administrador y MFA por hardware), en otra región. Un atacante con las credenciales de producción no debe poder ni listar las copias.
- El servidor de copias (si es *pull*) en una VLAN propia que **inicia** conexiones hacia producción y no acepta ninguna desde ella. Sin montajes SMB/NFS de las copias en producción.
- Credenciales de la copia con el mínimo (escritura a un prefijo), rotadas, y nunca en el servidor de producción si el modelo es *pull*.

**3. Regla 3-2-1-1-0**: tres copias, dos medios distintos, una fuera del sitio, **una inmutable o desconectada**, y **cero errores** en la verificación. Un esquema concreto para un servidor con base de datos y archivos:

| Copia | Dónde | Cómo | Retención |
|---|---|---|---|
| 1 (rápida) | instantáneas del disco/volumen (proveedor o ZFS) | cada hora | 48 h |
| 2 (local) | NAS con instantáneas propias, modelo *pull* | diaria | 30 días |
| 3 (remota, inmutable) | *bucket* con Object Lock en otra cuenta/región | diaria | 90 días (semanal durante 1 año, mensual 7 años si hay obligación legal) |
| (extra) | disco desconectado, mensual | mensual | 12 meses |

**4. Herramientas que lo hacen bien**: **restic** y **Borg** (desduplicación, cifrado en el cliente, instantáneas; restic habla con S3/B2/Azure/GCS directamente y soporta *append-only*... con la salvedad de que la inmutabilidad real la da el almacenamiento, no la herramienta), **Kopia**, **Veeam** (con repositorios *hardened* inmutables), **pgBackRest**/**barman** para PostgreSQL y **mysqldump/xtrabackup** para MySQL (las copias de bases de datos se hacen con sus herramientas, no copiando archivos en caliente), y `zfs send | ssh nas zfs receive` para réplicas de instantáneas. Cifra las copias **en el cliente** (la clave en el gestor de secretos y en papel en una caja fuerte: una copia cifrada cuya clave se perdió con el servidor es un ladrillo).

**5. Verificación, que es lo que convierte «tengo copias» en «puedo recuperar»:**

- `restic check --read-data-subset=10%` (o el equivalente) semanal; integridad de los repositorios.
- **Restauración de prueba automática**: cada semana, un *job* restaura la última copia en una máquina aislada, arranca la base de datos, ejecuta unas consultas de verificación (número de filas de tablas clave, última fecha de un registro) y avisa con el resultado. Sin esto, el 30-40 % de las copias fallan cuando se necesitan (clave perdida, base de datos corrupta en caliente, archivo que faltaba, permisos).
- **Ejercicio de recuperación completo** dos veces al año: desde cero, cronometrado, con el documento de recuperación que escribiste (quién, en qué orden, de dónde): mide el **RTO** real (tiempo hasta estar en servicio) y el **RPO** (datos perdidos desde la última copia) y compáralos con lo que el negocio cree que tiene.
- **Alertas** de copia fallida y, más importante, de **copia que no se ha ejecutado** (un *dead man's switch*: si no llega el «OK» diario, alerta; Healthchecks.io o similar). Un ransomware a menudo desactiva primero las copias; el silencio es la señal.

**6. Lo que además te salva si pasa**: registros de la actividad de las copias en el servidor remoto de registros; un plan escrito de a quién llamar y en qué orden; las claves de cifrado y las credenciales de la cuenta de copias **fuera** de producción y del gestor de contraseñas que vive en producción; y la decisión tomada de antemano de que **no se paga** y de que se restaura desde la copia inmutable, con la comprobación de que esa copia está limpia (restaurar en aislado y escanear antes de volver a conectar; el cifrado suele dispararse días después de la entrada inicial, así que la copia de ayer puede contener ya la puerta trasera: conserva el historial de 90 días para poder ir más atrás).

**Comprobación inmediata de tu situación actual**: desde el servidor de producción, con sus credenciales habituales, intenta **borrar** la copia de ayer en el NAS. Si puedes, el ransomware también. Esa es la prueba de que el diseño actual no sirve, y la primera que debe fallar en el nuevo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Nos han pedido implantar autenticación multifactor para todos los empleados. ¿Qué métodos son realmente seguros y cómo lo despliego sin que la gente se quede fuera?"},
            {
                "role": "assistant",
                "content": """Los métodos no son equivalentes: la diferencia entre ellos es si resisten el **phishing**, que es como se roba hoy la mayoría de las credenciales con segundo factor. De más a menos seguro:

| Método | Resiste phishing | Resiste SIM swap / interceptación | Usabilidad | Recomendación |
|---|---|---|---|---|
| **Passkeys / FIDO2 / WebAuthn** (llave física YubiKey, o la *passkey* del móvil/portátil con biometría) | **sí** (la firma incluye el origen; un sitio falso no obtiene nada útil) | sí | muy buena una vez configurado | **primera opción** para todos; obligatorio para administradores y finanzas |
| App de autenticación con **notificación y emparejamiento de número** (Microsoft Authenticator, Okta Verify, Duo con *verified push*) | parcial (el usuario debe teclear el número que ve en la pantalla real: frena el *MFA fatigue* y la mayoría del phishing en tiempo real, no todo) | sí | buena | aceptable como segunda opción |
| **TOTP** (Google Authenticator, Aegis, 1Password, códigos de 6 dígitos) | **no** (un proxy de phishing pide el código y lo usa en 30 s) | sí | media | mejor que nada; para cuentas de bajo riesgo o como respaldo |
| Notificación *push* simple «¿Eres tú? Aprobar» | no (los usuarios aprueban por cansancio: *MFA fatigue*) | sí | muy buena | evitar; si lo tienes, activa el emparejamiento de número |
| **SMS / llamada** | no | **no** (SIM swap, SS7, desvío) | buena | solo como último recurso de recuperación, nunca como método principal |
| Correo electrónico | no | depende de la seguridad del correo | — | no es un segundo factor si el correo se protege con la misma contraseña |

**Despliegue sin dejar a nadie fuera**, en fases:

**1. Preparación (2-4 semanas).**

- **Un proveedor de identidad central** (Entra ID, Okta, Google Workspace, Keycloak, Authentik) con *single sign-on* para las aplicaciones; la MFA se configura **una vez** ahí, no en cada aplicación. Las aplicaciones que no soporten SAML/OIDC se ponen detrás de un proxy de identidad o se planifica su sustitución.
- **Dos métodos por persona** desde el principio: por ejemplo *passkey* en el móvil + llave física, o *passkey* + TOTP en un gestor de contraseñas. Un solo método es un bloqueo esperando a que se pierda un teléfono.
- **Códigos de recuperación** generados al inscribirse, con instrucciones de guardarlos (gestor de contraseñas, o impresos en un sitio seguro), y un **proceso de recuperación con verificación de identidad** definido por escrito: quién puede restablecer la MFA de alguien, cómo verifica que es esa persona (videollamada con el responsable, documento, pregunta en persona), y que ese restablecimiento genera una alerta. El *helpdesk* es el objetivo favorito de la ingeniería social; el proceso debe resistir una llamada convincente.
- **Llaves físicas** (dos por persona, una de respaldo) al menos para administradores de sistemas, finanzas, dirección y RR. HH.; 25-60 € cada una es barato comparado con una cuenta de administrador comprometida.
- **Comunicación**: qué, por qué (un ejemplo de phishing real recibido por la empresa convence más que cualquier política), cuándo, y una guía de inscripción con capturas de 1 página por método.

**2. Piloto (2 semanas)**: el equipo de TI y 10-20 voluntarios de distintos departamentos. Recoge dónde se atascan (el móvil corporativo sin cámara, el usuario sin smartphone, el portátil sin lector biométrico, la aplicación antigua que no sale del SSO). Ajusta la guía y el proceso de recuperación con lo aprendido.

**3. Inscripción voluntaria con fecha límite (4-6 semanas)**: cada usuario se inscribe cuando quiera dentro del plazo; recordatorios semanales; sesiones de 15 minutos de ayuda presencial o por videollamada; panel con el porcentaje de inscritos por departamento (los responsables lo ven). Lo normal es llegar al 80-90 % sin forzar.

**4. Obligatorio por grupos**: primero administradores (que ya lo tienen), luego departamentos con datos sensibles, luego todos. El proveedor de identidad permite **política por grupo**: «el grupo X requiere MFA en cada inicio de sesión desde fuera de la red; en la oficina con dispositivo gestionado, cada 7 días». Las excepciones (una cuenta de servicio, un usuario sin móvil) se documentan con fecha de revisión, no se dejan en silencio.

**5. Después**: acceso condicional (bloquear *logins* desde países donde no hay nadie, exigir dispositivo gestionado para datos sensibles), alertas de inscripción de nuevo método MFA (es lo que hace un atacante que ya entró: añade su propio método), revisión mensual de cuentas sin MFA, y **desactivar los métodos débiles** (SMS) cuando todos tengan uno fuerte.

**Lo que suele salir mal y su prevención**: usuarios que cambian de móvil sin migrar la app (educar: las *passkeys* sincronizadas y los gestores de contraseñas lo resuelven; TOTP en Google Authenticator antiguo no); directivos que piden excepción (no: son los objetivos principales; la llave física es lo más cómodo para ellos precisamente); cuentas compartidas (se eliminan: cada una a una persona, con delegación si hace falta); aplicaciones *legacy* con contraseña propia (inventario y plan; mientras tanto, contraseñas únicas largas en el gestor de contraseñas corporativo); y el *helpdesk* restableciendo MFA por teléfono sin verificar (el proceso escrito y una auditoría de los restablecimientos del último mes).

**Verificación**: informe del proveedor de identidad con el porcentaje de usuarios con MFA fuerte (no «con MFA»: con *passkey*/FIDO2 o app con emparejamiento de número); una simulación de phishing interna (hay herramientas, o el propio proveedor) que mida cuántos introducen credenciales **y** cuántas cuentas habrían caído de verdad (con *passkeys*, cero aunque teclearan la contraseña, y ese es el argumento para la dirección); y una prueba del proceso de recuperación con un usuario que «ha perdido el móvil»: debe recuperar el acceso en menos de un día **y** el proceso debe negarse cuando lo intenta alguien que no supera la verificación.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo 15 servidores y los registros de cada uno viven en su propio disco. ¿Qué debería centralizar, cuánto conservar y qué alertas poner para detectar a un intruso?"},
            {
                "role": "assistant",
                "content": """Centralizar registros tiene dos objetivos: que el atacante no pueda borrar las pruebas (los registros salen de la máquina **en el momento**, no en un `cron` nocturno) y poder **correlacionar** entre máquinas (el mismo origen probando SSH en cinco servidores es invisible mirando uno a uno). Con 15 servidores no hace falta un SIEM comercial; hace falta un pipeline sencillo, reglas de detección concretas y relojes sincronizados.

**Qué enviar (por orden de valor para detectar intrusos)**:

1. **Autenticación y privilegios**: `sshd` (`Accepted`/`Failed`, desde dónde, con qué clave: `LogLevel VERBOSE` para ver la huella de la clave), `sudo` (`/var/log/sudo.log` y `auth.log`), PAM, `useradd`/`usermod`/`passwd`, cambios en `/etc/sudoers.d` y en `authorized_keys` (`auditd` con reglas `-w`).
2. **Ejecución de procesos** con `auditd` (`execve`, al menos para `euid=0`) o un agente que lo haga más legible (laurel, Wazuh, osquery): es lo que diferencia «entró» de «qué hizo».
3. **Persistencia**: cambios en `/etc/cron*`, `/var/spool/cron`, unidades de systemd, `/etc/ld.so.preload`, `.bashrc` (reglas de `auditd` sobre esos archivos).
4. **Red**: descartes del cortafuegos (`nftables`/`ufw` con registro limitado por tasa), conexiones salientes nuevas (conntrack, o `ss` muestreado por el agente), consultas DNS si tienes un resolutor propio (Unbound/CoreDNS con registro): los dominios de mando y control salen ahí.
5. **Aplicación**: acceso y error del servidor web (con el `X-Forwarded-For` real si hay proxy), autenticación de la aplicación (inicios de sesión, restablecimientos de contraseña, cambios de correo/MFA, acciones de administración), errores de base de datos de autenticación.
6. **Nube/proveedor**: el registro de auditoría de la API del proveedor (CloudTrail, Activity Log, Cloud Audit Logs) a la misma plataforma: la mayoría de incidentes en nube son uso de credenciales robadas, y eso solo se ve ahí.

**Pipeline**: `journald` en cada máquina (con `Storage=persistent` y `ForwardToSyslog` si usas rsyslog) → un agente ligero (**Vector**, **Fluent Bit** o **Promtail**) que envía por **TLS** con autenticación (certificado de cliente o *token* por máquina) → un almacén central: **Loki** (barato, consultas por etiquetas, se integra con Grafana para alertas), **OpenSearch/Elastic** (búsqueda completa, más recursos), o **Wazuh** (SIEM/HIDS libre con reglas de detección incluidas, agentes, y comprobación de integridad de archivos: para 15 servidores es la opción con más valor por hora de trabajo). El servidor de registros es la máquina **más** protegida: su propia VLAN, solo acepta entrada de los agentes, acceso de administración por VPN, nadie de los 15 tiene credenciales en ella, y **solo añade**: los agentes pueden escribir, no borrar.

Ejemplo mínimo con Vector en cada servidor:

```toml
# /etc/vector/vector.toml
[sources.journal]
type = "journald"
[sources.auditd]
type = "file"
include = ["/var/log/audit/audit.log"]
[sources.nginx]
type = "file"
include = ["/var/log/nginx/access.log", "/var/log/nginx/error.log"]

[transforms.etiquetas]
type = "remap"
inputs = ["journal", "auditd", "nginx"]
source = '''
.host = get_hostname!()
.entorno = "produccion"
'''

[sinks.central]
type = "loki"                               # o "elasticsearch", "http", "vector" (hacia un Vector agregador)
inputs = ["etiquetas"]
endpoint = "https://registros.interno:3100"
labels = { host = "{{ host }}", unidad = "{{ _SYSTEMD_UNIT }}" }
tls.ca_file = "/etc/vector/ca.crt"
tls.crt_file = "/etc/vector/cliente.crt"
tls.key_file = "/etc/vector/cliente.key"
buffer.type = "disk"                        # si el central cae, se guarda en disco y se reenvía: no se pierde nada
buffer.max_size = 1073741824
```

**Reloj**: `chrony` en todos contra la misma fuente; sin tiempo sincronizado no hay correlación. Compruébalo con `chronyc tracking` (desfase < 100 ms).

**Retención**: 90 días en caliente (consultable) es el mínimo útil; el tiempo medio hasta detectar una intrusión se mide en semanas. Después, comprimido a almacenamiento de objetos barato 1 año (o lo que exija la normativa: PCI pide 1 año, 3 meses en línea). Los registros de autenticación y auditoría, más tiempo que los de acceso web.

**Alertas iniciales** (pocas, de alta señal; cada una con un dueño que la mira):

| Señal | Regla |
|---|---|
| Inicio de sesión SSH aceptado desde una IP o país nuevos para ese usuario, o fuera de horario | `Accepted` ∧ IP ∉ {últimas 30 días} |
| Nuevo usuario, cambio de grupo `sudo`/`wheel`, cambio en `sudoers.d` o en `authorized_keys` | `auditd` claves `identity`, `sudoers`, `sshkeys` |
| `sudo` ejecutado por alguien fuera del grupo de administradores, o denegado | `sudo.log` |
| Nuevo `cron`, nueva unidad de systemd, escritura en `/etc/ld.so.preload` | `auditd` |
| Proceso ejecutado desde `/tmp`, `/dev/shm`, `/var/tmp` o un directorio de subida de la web | `execve` con `cwd`/`exe` en esas rutas |
| Ráfaga de fallos de autenticación (SSH o aplicación): > 20 en 5 min desde una IP, o > 5 cuentas distintas desde una IP (*password spraying*) | contador |
| Transferencia saliente inusual (> 1 GB a un destino nuevo) o conexión saliente a puertos no habituales (4444, 1337, minería 3333/14444) | cortafuegos / conntrack |
| **Fuente silenciosa**: un servidor lleva 10 minutos sin enviar nada | *dead man's switch* por `host` |
| Web: peticiones a rutas de administración desde fuera, patrones de `../`, `/etc/passwd`, `UNION SELECT`, `${jndi:` | registro de acceso |
| Nube: creación de claves de acceso, cambio de políticas IAM, desactivación de registros, instancias en regiones no usadas | registro de auditoría del proveedor |

Las **reglas Sigma** (repositorio público SigmaHQ) tienen cientos de estas ya escritas y convertibles a Loki/Elastic/Wazuh; empieza por las de Linux `auth` y `process_creation`.

**Verificación**: provoca cada alerta a propósito y mide cuánto tarda en llegar: un `ssh` desde una IP nueva, un `useradd prueba`, un `echo > /tmp/x.sh && /tmp/x.sh`, 30 fallos de contraseña con `ssh -o PreferredAuthentications=password`; apaga el agente de un servidor y espera la alerta de silencio; e intenta borrar registros **en el central** con las credenciales de un agente (debe fallar). Si una de esas pruebas no dispara nada, la regla no existe aunque esté escrita.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo monto un proceso de gestión de vulnerabilidades que no sea solo «parchear cuando se pueda»? Tenemos servidores, contenedores y una aplicación con cientos de dependencias."},
            {
                "role": "assistant",
                "content": """Un proceso de gestión de vulnerabilidades tiene cuatro piezas que giran continuamente: **inventario** (no puedes parchear lo que no sabes que tienes), **detección** (escáneres por capa), **priorización** (la mayoría de los CVE no importan; unos pocos importan hoy) y **corrección con plazos** (acuerdos de nivel de servicio por severidad, medidos). Sin plazos y métricas es una lista infinita; con ellos es un proceso.

**1. Inventario.** Una tabla (hoja de cálculo, un repositorio de Ansible, una CMDB ligera como NetBox) con: cada activo (servidor, contenedor/servicio, aplicación), sistema operativo y versión, qué expone y a quién (Internet / red interna / solo localhost), **propietario** (una persona), y criticidad (datos que maneja, impacto si cae). Para las dependencias de la aplicación, el inventario es el **SBOM** (lista de materiales de software): `syft dir:. -o cyclonedx-json` o `cyclonedx-npm`/`cyclonedx-python`, regenerado en cada *build* y guardado junto al artefacto. Sin propietario y sin exposición no se puede priorizar.

**2. Detección por capa**, automática y periódica:

| Capa | Herramienta | Frecuencia |
|---|---|---|
| Sistema operativo de servidores | **OpenVAS/Greenbone** (libre) o Nessus/Qualys; o más simple: el agente de Wazuh con su módulo de detección de vulnerabilidades, o `debsecan`/`yum updateinfo` | semanal, autenticado (con credenciales: sin ellas el escáner solo ve lo que la red muestra) |
| Imágenes de contenedor | **Trivy** o **Grype** en CI (falla el *build* por severidad) y sobre el registro (lo que corre, no solo lo que se construye: Trivy Operator o Harbor con escaneo) | cada *build* + diario sobre lo desplegado |
| Dependencias de la aplicación | **OSV-Scanner** / `pip-audit` / `npm audit` / `cargo audit` / `govulncheck` (este último solo avisa si tu código **llama** a la función vulnerable) + **Dependabot** o **Renovate** para las actualizaciones automáticas en PR | cada PR + diario |
| Infraestructura como código | Checkov / tfsec / KICS; `kube-bench` y Polaris para el clúster | cada PR |
| Aplicación en ejecución (web) | OWASP ZAP en modo *baseline* contra *staging* | semanal |
| Exposición externa | `nmap` desde fuera + un servicio de superficie de ataque (Shodan Monitor, o el del proveedor) | semanal |

**3. Priorización: no por CVSS solo.** CVSS mide gravedad teórica; en la práctica el 95 % de los CVE nunca se explotan. Combina:

- **EPSS** (probabilidad de explotación en 30 días, de FIRST; Trivy y Grype la muestran): > 0,1 (10 %) ya es alto.
- **CISA KEV** (catálogo de vulnerabilidades explotadas de verdad): si está, es urgente sin discusión.
- **Exposición**: ¿accesible desde Internet? ¿sin autenticación? ¿el componente vulnerable se usa de verdad en tu despliegue (una biblioteca presente pero no llamada; un servicio instalado pero no activo)?
- **Criticidad del activo** y si hay **mitigación** ya (WAF, no expuesto, funcionalidad desactivada).

Una regla de puntuación que funciona: `urgente` = KEV ∨ (EPSS > 0,1 ∧ expuesto) ∨ (CVSS ≥ 9 ∧ expuesto ∧ sin autenticación); `alta` = CVSS ≥ 7 ∧ (expuesto ∨ dato crítico); `media` = el resto con CVSS ≥ 4; `baja` = resto. Los escáneres permiten filtrar por EPSS y KEV; úsalo para que el informe semanal tenga 5 filas, no 500.

**4. Plazos (SLA) y cómo cumplirlos**:

| Prioridad | Plazo | Cómo |
|---|---|---|
| Urgente | 72 h (24 h si hay explotación activa contra tu sector) | parche fuera de ciclo; si no hay parche, mitigación (desconectar, WAF, desactivar función) y seguimiento |
| Alta | 14 días | ventana de mantenimiento semanal |
| Media | 60 días | ciclo mensual |
| Baja | 180 días o siguiente actualización mayor | con el resto |

Para que los plazos sean posibles, el parcheo tiene que ser **aburrido**: actualizaciones de seguridad del SO automáticas (`unattended-upgrades`, `dnf-automatic`) con reinicio programado o **imágenes inmutables** reconstruidas semanalmente y redesplegadas; imágenes base de contenedor reconstruidas cada semana aunque tu código no cambie (la mayoría de CVE de contenedores están en la base); dependencias actualizadas por PR automática con la suite de tests como red (Renovate con agrupación y `minimumReleaseAge` de 3-7 días para no tragarte un paquete malicioso recién publicado); despliegue por fases (staging → un servidor canario → el resto) con vuelta atrás probada, para que parchear no dé miedo. Lo que no se puede parchear (un sistema heredado, un dispositivo) se **aísla** (segmento de red, sin Internet, acceso solo por un proxy) y se documenta como excepción con fecha de revisión y firma del responsable.

**5. Métricas (el panel que ve dirección cada mes)**: porcentaje de activos escaneados en los últimos 7 días (objetivo 100 %), vulnerabilidades abiertas por prioridad, **fuera de plazo** por prioridad y propietario, tiempo medio de corrección por prioridad, y excepciones vigentes. Con eso la conversación deja de ser «hay 3000 CVE» y pasa a «hay 2 urgentes fuera de plazo y son de Juan».

**6. Avisos y novedades**: suscríbete a los avisos de seguridad de tu distribución (`debian-security-announce`, los RSS de Ubuntu/RHEL), de tus *frameworks* principales y a los de CISA (KEV tiene RSS); para un «log4shell» del futuro quieres saberlo por la lista, no por el escáner del martes. Y un canal interno donde cualquiera pueda decir «he visto esto, ¿nos afecta?» con el inventario a mano para contestar en diez minutos.

**Verificación del proceso**: elige un CVE reciente de KEV que afecte a algo que uses y cronometra: ¿cuánto tarda el escáner en marcarlo? ¿aparece en el panel con la prioridad correcta y un propietario? ¿cuánto tarda el parche en llegar a producción y cómo confirmas que llegó (el escáner lo deja de ver; `dpkg -l paquete` muestra la versión)? Si alguno de esos pasos es «preguntar a alguien», ese es el siguiente que automatizar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo endurezco los contenedores Docker en producción? Ahora corren como root, con la imagen `latest`, y uno monta el socket de Docker para «poder reiniciar otros contenedores»."},
            {
                "role": "assistant",
                "content": """Empezando por lo más grave: **montar `/var/run/docker.sock` en un contenedor es darle `root` en el anfitrión**. Quien controle ese contenedor puede arrancar otro con `-v /:/host --privileged` y hacer lo que quiera con la máquina. Lo demás (root en el contenedor, `latest`) amplía el daño si hay un fallo en la aplicación; el socket lo convierte en control total. Orden de arreglo:

**1. Quitar el socket.** Para «reiniciar otros contenedores» hay alternativas sin dar `root`: que el contenedor que falla tenga `restart: unless-stopped` y un `HEALTHCHECK` (Docker lo reinicia solo; o `autoheal`, que necesita el socket pero es un contenedor mínimo y auditado, no tu aplicación), un *proxy* del socket con lista blanca de llamadas (`docker-socket-proxy` de Tecnativa con solo `CONTAINERS=1` y `POST=1` para `restart`, nada de `exec`, `create` ni `volumes`), o mover la orquestación a algo con permisos finos (systemd en el anfitrión con un `sudoers` que permita exactamente `docker restart X` a un usuario, o Kubernetes con RBAC).

**2. Imagen: mínima, fijada y sin root.**

```dockerfile
# Multi-etapa: lo que compila no viaja a producción
FROM python:3.12-slim@sha256:ab12...  AS build            # fijada por digest, no por etiqueta: "latest" cambia bajo tus pies
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt --target /deps

FROM gcr.io/distroless/python3-debian12:nonroot@sha256:cd34...   # sin shell, sin gestor de paquetes, sin root: menos superficie
WORKDIR /app
COPY --from=build /deps /deps
COPY --chown=nonroot:nonroot . .
ENV PYTHONPATH=/deps
USER nonroot:nonroot                                      # uid 65532: la aplicación nunca es root dentro del contenedor
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/salud')"]
ENTRYPOINT ["python3", "-m", "app"]
```

Si necesitas depurar, usa `docker debug` o un contenedor *sidecar* con herramientas, no metas `bash` y `curl` en la imagen de producción. Y nada de secretos en la imagen (`docker history` los enseña): `--mount=type=secret` durante el *build* y variables/archivos en tiempo de ejecución.

**3. Tiempo de ejecución: lo mínimo que la aplicación necesita.** En `docker-compose.yml`:

```yaml
services:
  api:
    image: registro.interno/api@sha256:ef56...
    read_only: true                              # sistema de archivos raíz de solo lectura
    tmpfs: ["/tmp:size=64m,noexec"]              # lo que necesite escribir, en memoria y sin ejecución
    user: "65532:65532"                          # por si la imagen no lo fija
    cap_drop: [ALL]                              # sin capacidades de Linux...
    cap_add: [NET_BIND_SERVICE]                  # ...salvo la que haga falta (y solo si escucha en < 1024; mejor escuchar en 8000 y no añadir ninguna)
    security_opt:
      - no-new-privileges:true                   # ni SUID ni setcap pueden elevar
      - seccomp=default.json                     # perfil por defecto de Docker (bloquea ~44 syscalls peligrosas); o uno propio más estricto
      - apparmor=docker-default
    pids_limit: 256                              # contra fork bombs
    mem_limit: 512m
    cpus: "1.0"
    ulimits: { nofile: { soft: 4096, hard: 4096 } }
    networks: [interna]                          # red propia; sin acceso a otras cosas
    ports: ["127.0.0.1:8000:8000"]               # publicado solo en localhost (el proxy inverso lo expone); nunca 0.0.0.0 sin querer
    environment:
      DB_PASSWORD_FILE: /run/secrets/db_password
    secrets: [db_password]
    restart: unless-stopped
    logging: { driver: json-file, options: { max-size: "50m", max-file: "5" } }
networks:
  interna: { internal: false }                   # internal: true si el servicio no necesita salir a Internet (una BD, un worker)
secrets:
  db_password: { file: /etc/app/secrets/db_password }   # 600 root en el anfitrión
```

Nunca `privileged: true`, nunca `network_mode: host` salvo justificación escrita, nunca `-v /:/host`, nunca el socket, nunca `cap_add: SYS_ADMIN`.

**4. El demonio y el anfitrión**: Docker **rootless** (`dockerd-rootless-setuptool.sh install`) o al menos **user namespaces** (`"userns-remap": "default"` en `/etc/docker/daemon.json`): así `root` dentro del contenedor es un usuario sin privilegios fuera, aunque alguien escape. `"no-new-privileges": true`, `"live-restore": true`, `"icc": false` (sin comunicación entre contenedores salvo por redes explícitas) y `"log-driver"` con rotación, en `daemon.json`. El anfitrión, con lo mínimo instalado, parches automáticos y el puerto 2375/2376 **cerrado** (un demonio de Docker expuesto a Internet se encuentra y se usa en minutos). Y nadie en el grupo `docker` que no deba ser `root`: pertenecer a ese grupo **es** ser `root`.

**5. CI**: `trivy image --severity HIGH,CRITICAL --exit-code 1 imagen` antes de publicar; `hadolint Dockerfile` para los errores de construcción; reconstrucción semanal de todas las imágenes aunque el código no cambie (los parches están en la base); firma con `cosign sign` y verificación antes de desplegar; y el registro con escaneo continuo de lo que ya está publicado.

**Verificación**:

```bash
docker inspect api --format '{{.HostConfig.Privileged}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}} {{.Config.User}}'
# false true [ALL] [no-new-privileges:true seccomp=...] 65532:65532
docker exec api id                        # uid=65532; en distroless no hay "id": usa docker inspect
docker exec api touch /x                  # Read-only file system
docker exec api sh                        # en distroless no existe sh: eso es lo correcto
grep docker.sock docker-compose.yml       # vacío
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v /etc:/etc:ro docker/docker-bench-security   # auditoría CIS del anfitrión y los contenedores
```

Y una prueba de intrusión mental: «si un atacante ejecuta código dentro de `api`, ¿qué ve?». La respuesta correcta es: un sistema de archivos de solo lectura sin shell, como un usuario sin privilegios, con una red que solo llega a la base de datos, sin socket, sin credenciales de la nube con permisos de administrador, y con límites de CPU y memoria. Cada «sí puede» de esa lista es el siguiente arreglo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Después de lo de xz y de los paquetes maliciosos en npm y PyPI, ¿cómo protejo mi proyecto frente a la cadena de suministro de dependencias?"},
            {
                "role": "assistant",
                "content": """El riesgo tiene tres formas: un paquete **malicioso** (nombre parecido, mantenedor comprometido, versión envenenada), un paquete **vulnerable** (fallo honesto) y una **herramienta de construcción o CI** comprometida (una acción de GitHub, un *plugin*). Las defensas que más rinden por hora de trabajo, de más a menos:

**1. Fijar y verificar lo que instalas: archivos de bloqueo con *hashes*, e instalación reproducible.**

```bash
# Node: package-lock.json versionado; en CI, nunca "npm install"
npm ci --ignore-scripts                    # instala exactamente el lock; sin ejecutar scripts de postinstall (el vector número uno)
npm config set ignore-scripts true         # por defecto; activa a mano para los pocos paquetes que de verdad lo necesitan (node-gyp, etc.)

# Python: requirements con hashes, o uv/poetry con lock
pip-compile --generate-hashes requirements.in      # pip-tools
pip install --require-hashes -r requirements.txt   # falla si un artefacto cambia
uv sync --locked                                    # uv: el lock manda; error si no coincide

# Go: go.sum es el lock de hashes; GOFLAGS=-mod=mod prohibido en CI
go mod verify
# Rust: Cargo.lock versionado también en bibliotecas; cargo build --locked
```

Con *hashes*, un paquete reemplazado en el registro (misma versión, distinto contenido) falla la instalación en vez de entrar.

**2. Cuarentena de versiones nuevas.** Casi todos los paquetes maliciosos se detectan y retiran **en días**. No instales nada publicado hace menos de 7-14 días:

```json5
// renovate.json
{ "extends": ["config:recommended"], "minimumReleaseAge": "14 days", "lockFileMaintenance": { "enabled": true, "schedule": ["before 6am on monday"] } }
```

Dependabot tiene `cooldown` equivalente. Para `pnpm`: `minimumReleaseAge` en `.npmrc`. Las actualizaciones de seguridad urgentes se hacen a mano cuando toca, con la cuarentena como norma, no como excepción.

**3. Menos dependencias, elegidas con criterio.** Antes de añadir una: ¿cuántas transitivas trae (`npm ls --all | wc -l`, `pipdeptree`)? ¿edad, mantenedores, actividad, descargas, firma? ¿Existe en la biblioteca estándar (`fetch`, `structuredClone`, `pathlib`, `dataclasses`)? Un `left-pad` propio de 5 líneas es más seguro que un paquete. Comprueba el nombre **letra por letra** contra *typosquatting* (`requests` vs `request`, `colors` vs `colour`) y, en PyPI/npm, mira que el repositorio enlazado sea el real y la versión coincida (`pip download` + comparar con el *tag* de GitHub para lo crítico). Herramientas: `deps.dev` (Google), Socket.dev y OpenSSF Scorecard puntúan paquetes y avisan de comportamientos sospechosos (scripts de instalación, acceso a red, código ofuscado).

**4. Escáner de vulnerabilidades + SBOM en CI**:

```bash
syft dir:. -o cyclonedx-json > sbom.json          # inventario de lo que hay (lo guardas con cada versión)
osv-scanner --lockfile=package-lock.json           # o grype sbom:sbom.json; pip-audit; npm audit; cargo audit; govulncheck ./...
```

Falla el *pipeline* en «alta/crítica con corrección disponible»; el resto, a la gestión de vulnerabilidades con plazo.

**5. CI y acciones de terceros**: fija cada acción de GitHub por **SHA completo**, no por etiqueta (`uses: actions/checkout@b4ffde65f46336ab88eb53be808477a3936bae11 # v4.1.1`; `pinact` o Renovate lo mantienen); `permissions: {contents: read}` por defecto en los *workflows*; nunca `pull_request_target` con *checkout* del código de la PR; los secretos de publicación solo en el *workflow* de *release* desde la rama protegida; **publicación confiable por OIDC** (PyPI *trusted publishers*, npm *provenance* con `npm publish --provenance`, crates.io *trusted publishing*) en vez de *tokens* de larga vida; y **2FA obligatoria** en npm/PyPI/GitHub para toda cuenta que publique (es como cayeron varios mantenedores). Para el entorno de construcción: sin acceso a red durante la compilación si la herramienta lo permite (`--offline`, caché de dependencias previa), y *builds* reproducibles para poder comparar.

**6. Verificación de firmas y procedencia**: `npm audit signatures` (comprueba las firmas del registro y las atestaciones de procedencia), `pip` con atestaciones de PyPI (`pip download` + `pypi-attestations verify`), `cosign verify` para imágenes de contenedor y binarios firmados con Sigstore, y las claves GPG de los repositorios de la distribución. Para lo que **tú** publicas: firma con `cosign sign` (sin clave: identidad OIDC) y genera procedencia SLSA (`slsa-github-generator`) para que tus usuarios puedan hacer lo mismo.

**7. Lo que xz enseñó** (un mantenedor infiltrado durante dos años, *backdoor* en el archivo de distribución que no estaba en el repositorio): compilar desde la fuente del repositorio etiquetado, no desde *tarballs* generados a mano; preferir distribuciones que reconstruyen desde fuente con *builds* reproducibles; limitar qué puede hacer cada proceso (el *backdoor* actuaba vía `sshd` enlazado con `liblzma` por systemd: `systemd-analyze security` y menos bibliotecas cargadas en procesos privilegiados reducen ese radio); y aceptar que **la detección a tiempo** (lo encontró alguien midiendo medio segundo de latencia en `ssh`) viene de observabilidad y curiosidad, no de un escáner.

**Verificación**: `npm ci --ignore-scripts` y `pip install --require-hashes` deben pasar en CI limpia; `grep -rn 'uses:.*@v' .github/workflows` debe devolver cero líneas (todo por SHA); `osv-scanner` y `npm audit signatures` sin hallazgos; `renovate` abriendo PR solo para versiones con ≥ 14 días; y una prueba: cambia a mano un *hash* en el lock y comprueba que la instalación **falla**. Si pasa, la verificación no está activa.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Gestionar authorized_keys en 40 servidores para 12 personas se está volviendo inmanejable, y cuando alguien se va nunca estamos seguros de haber quitado todo. ¿Hay una forma mejor?"},
            {
                "role": "assistant",
                "content": """Sí: **certificados SSH** emitidos por una autoridad propia. En vez de copiar la clave pública de cada persona a cada servidor, cada servidor confía en **una** clave de la autoridad (CA), y cada persona recibe un certificado **de corta duración** (horas) firmado por esa CA que dice quién es y a qué puede acceder. Cuando alguien se va, no hay que quitar nada: su certificado caduca esa tarde y no se le emite otro. OpenSSH lo soporta de serie desde hace más de diez años; no necesitas software extra para empezar.

**1. Crear la CA** (en una máquina aislada o un gestor de secretos; la clave privada de la CA es la joya):

```bash
ssh-keygen -t ed25519 -f ca_usuarios -C "CA de usuarios SSH"          # con passphrase, guardada en el gestor de secretos / HSM
ssh-keygen -t ed25519 -f ca_hosts    -C "CA de hosts SSH"             # otra CA distinta para certificar servidores
```

**2. Los 40 servidores confían en la CA** (una vez, con Ansible), y asignan accesos por **principal** (rol), no por persona:

```
# /etc/ssh/sshd_config.d/20-certificados.conf
TrustedUserCAKeys /etc/ssh/ca_usuarios.pub
AuthorizedPrincipalsFile /etc/ssh/principals/%u        # quién puede entrar como el usuario %u
# (opcional, para revocar antes de caducidad)
RevokedKeys /etc/ssh/revocadas.krl
```

```
# /etc/ssh/principals/deploy     → quién puede entrar como "deploy" en este servidor
operadores-web
administradores
# /etc/ssh/principals/root       → (vacío o inexistente: nadie como root; mejor sudo)
# /etc/ssh/principals/ana        → la propia persona en su cuenta
ana
```

El servidor web tiene `principals/deploy` con `operadores-web`; el de base de datos no lo tiene, y el certificado de un operador web no abre la base de datos aunque la CA sea la misma. Cambiar accesos es editar un archivo de texto desplegado por Ansible, sin tocar claves.

**3. Emitir certificados** (un servicio pequeño o un script que corra alguien con acceso a la CA):

```bash
# Firma la clave pública de Ana: identidad "ana" (va a los registros), principales según su rol, 12 h de validez
ssh-keygen -s ca_usuarios -I "ana@empresa" -n ana,operadores-web -V +12h -z 1042 \\
  -O no-port-forwarding -O no-x11-forwarding \\
  ana_id_ed25519.pub
# → ana_id_ed25519-cert.pub : Ana lo deja junto a su clave; ssh lo usa automáticamente
ssh-keygen -L -f ana_id_ed25519-cert.pub      # ver contenido: Key ID, Serial, Valid, Principals, Extensions
```

Para que la emisión sea diaria y sin intervención humana, un emisor que autentique a la persona con el **proveedor de identidad** (SSO + MFA) y devuelva el certificado: **step-ca** (`step ssh login`), **HashiCorp Vault** (motor de secretos SSH, con roles que fijan principales y TTL), **Teleport** (incluye bastión, grabación de sesiones y acceso web; el más completo), o un servicio propio de 100 líneas si solo quieres firmar con OIDC. El flujo de la persona es: `step ssh login ana@empresa` por la mañana (abre el navegador, SSO, MFA) → certificado de 12 h en el agente → `ssh deploy@web-03` funciona sin más durante el día. Nadie copia claves a ningún sitio.

**4. Certificados de host también** (resuelve el «The authenticity of host ... can't be established» y el *TOFU*): firma la clave pública de cada servidor con `ca_hosts` (`-h`), `HostCertificate` en `sshd_config`, y en los clientes una línea `@cert-authority *.empresa.interno ssh-ed25519 AAAA...` en `known_hosts`. Un servidor nuevo o reinstalado se verifica contra la CA; un servidor suplantado no tiene certificado válido.

**5. Bastión** (opcional pero recomendable): todos los servidores aceptan SSH **solo** desde el bastión (cortafuegos), el bastión acepta desde Internet con certificados y MFA, los clientes usan `ProxyJump bastion` (sin que las claves pasen por él: no uses *agent forwarding*; `ProxyJump` no lo necesita), y el bastión graba las sesiones. Con Teleport o con un `sshd` + `script`/`tlog` + envío de registros al central.

**6. Migración sin cortar a nadie**: desplegar `TrustedUserCAKeys` y los `principals` en los 40 servidores (los `authorized_keys` siguen funcionando); emitir certificados y que todo el mundo los use durante una semana; vaciar los `authorized_keys` de usuarios (dejar solo los de automatizaciones que aún no migraste, con `from=` restringido); al final, `AuthorizedKeysFile none` para que ya no exista el camino antiguo. Las automatizaciones (despliegues, copias) también migran: certificados de larga duración (30 días, renovados por el propio *pipeline*) con `-O force-command` y `-O source-address`, que es más seguro que su clave estática actual.

**Revocación antes de caducar** (alguien despedido a las 10 de la mañana con un certificado hasta las 20:00): `ssh-keygen -k -f revocadas.krl -s ca_usuarios.pub -z 1042` (por serial) o con la clave pública, desplegar el KRL con Ansible en un minuto, y, de paso, cortar su VPN y su SSO (sin SSO no obtendrá otro certificado). Con TTL de 8-12 h el KRL casi nunca hace falta, pero debes tener el procedimiento ensayado.

**Verificación**: desde un cliente, `ssh -v deploy@web-03 2>&1 | grep -i 'cert'` muestra que ofrece el certificado y que es aceptado; en el servidor, `journalctl -u ssh` registra `Accepted publickey for deploy from ... : ED25519-CERT ID ana@empresa (serial 1042) CA ED25519 SHA256:...` (identidad real aunque entre como `deploy`: trazabilidad resuelta); el mismo certificado contra `bd-01` debe ser rechazado (`no principals matched`); un certificado caducado (`-V -1d:+1h` para probar) rechazado; y la prueba de baja: revocar el serial de una cuenta de prueba y comprobar que no entra en los 40 servidores (un `ansible all -m shell -a 'ssh-keygen -Q -f /etc/ssh/revocadas.krl prueba-cert.pub'` lo lista de golpe).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de seguridad defensiva. Das configuraciones concretas y verificables, y explicas qué amenaza mitiga cada una."},
            {"role": "user", "content": "Están suplantando el dominio de correo de nuestra empresa para enviar phishing a nuestros clientes. ¿Cómo lo paramos y cómo protejo a mis propios empleados de correos suplantados?"},
            {
                "role": "assistant",
                "content": """Hay dos problemas distintos: que **otros** envíen correo haciéndose pasar por tu dominio (lo resuelven SPF, DKIM y, sobre todo, DMARC con política de rechazo), y que **tus empleados** reciban correos que imitan a la empresa o a sus jefes (lo resuelven el filtro de entrada aplicando DMARC, los avisos de remitente externo, la vigilancia de dominios parecidos y la formación). Lo primero se arregla en DNS en unas semanas; lo segundo es un proceso.

**1. SPF: qué servidores pueden enviar con tu dominio.** Un registro TXT en `empresa.com`:

```
v=spf1 include:_spf.google.com include:sendgrid.net ip4:203.0.113.10 -all
```

Reglas: enumerar **todo** lo que envía con tu dominio (correo corporativo, la plataforma de marketing, el CRM, el sistema de facturación, el servidor de alertas), máximo **10 búsquedas DNS** en total (los `include` anidados cuentan; si te pasas, SPF falla para todos: compruébalo con una herramienta de *lookups*), y terminar en `-all` (fallo duro) cuando estés seguro; `~all` mientras recopilas. SPF solo comprueba el **sobre** (`MAIL FROM`), no el `From:` que ve el usuario, y se rompe con reenvíos; por eso solo, no basta.

**2. DKIM: firma criptográfica del mensaje.** Cada servicio que envía firma con su clave; la pública va en DNS (`selector._domainkey.empresa.com`). En Google Workspace / Microsoft 365 se activa en la consola (clave de **2048 bits**); en SendGrid/Mailchimp/etc., cada uno te da sus registros CNAME. La firma sobrevive a los reenvíos y cubre el `From:` visible. Rota las claves al menos una vez al año (nuevo selector, periodo de solapamiento, retirar el antiguo).

**3. DMARC: la política que une las dos y te da informes.** TXT en `_dmarc.empresa.com`, desplegado en fases:

```
# Fase 1 (2-4 semanas): solo observar. Los informes agregados (rua) te dicen quién envía con tu dominio y si pasa SPF/DKIM
v=DMARC1; p=none; rua=mailto:dmarc@empresa.com; ruf=mailto:dmarc@empresa.com; fo=1; adkim=r; aspf=r
# Fase 2: cuarentena de un porcentaje, subiendo cada semana
v=DMARC1; p=quarantine; pct=25; rua=mailto:dmarc@empresa.com
# Fase 3 (objetivo): rechazo total, incluidos subdominios
v=DMARC1; p=reject; sp=reject; pct=100; rua=mailto:dmarc@empresa.com; adkim=s; aspf=s
```

Los informes `rua` son XML diarios de cada receptor (Google, Microsoft, Yahoo...): usa un analizador (Postmark ofrece uno gratuito, dmarcian, `parsedmarc` si lo quieres propio) y verás en una tabla: tus fuentes legítimas (deben pasar DKIM **alineado**: el dominio de la firma coincide con el `From:`), y las ilegítimas (el phishing contra tus clientes, con sus IPs y volúmenes). Cada fuente legítima que falle se arregla (activar DKIM en ese servicio, añadirlo a SPF) **antes** de subir la política; cuando en los informes solo fallan las fuentes que no son tuyas, pasas a `reject`. En ese momento Gmail, Outlook, Yahoo y la mayoría de los receptores **descartan** los correos suplantados: ese es el arreglo para tus clientes.

**4. Dominios que no envían correo** (el `.es`, el `.net`, el de la marca antigua): cierra cada uno explícitamente, porque también se suplantan:

```
empresa.es.           TXT  "v=spf1 -all"
_dmarc.empresa.es.    TXT  "v=DMARC1; p=reject; sp=reject"
*._domainkey.empresa.es. TXT "v=DKIM1; p="
empresa.es.           MX   0 .                     # MX nulo: "este dominio no recibe correo"
```

**5. Extras que elevan el listón**: **MTA-STS** + **TLS-RPT** (obliga a que el correo entrante hacia ti llegue por TLS verificado y te informa de fallos: dos registros DNS y un archivo de política en `https://mta-sts.empresa.com/.well-known/mta-sts.txt`), y **BIMI** (tu logotipo junto a los correos legítimos en Gmail/Apple Mail; requiere DMARC en `reject` y un certificado VMC): visible para los clientes y un incentivo para completar lo anterior.

**6. Proteger a los empleados (correo entrante)**:

- El filtro de entrada (Google, Microsoft Defender, Proofpoint, Mimecast) debe **aplicar** DMARC de los remitentes y poner en cuarentena los fallos; en Microsoft 365, además, activar la protección de suplantación de usuarios y dominios (*impersonation protection*) con la lista de directivos y proveedores clave, y las políticas de *Safe Links*/*Safe Attachments* o equivalentes.
- **Aviso de remitente externo**: una etiqueta `[EXTERNO]` en el asunto o un banner en los correos que vienen de fuera; el «correo del director general» con banner externo se detecta solo.
- **Dominios parecidos**: `dnstwist empresa.com` genera las variantes (`ernpresa.com`, `empresa-com.net`, con guiones, homoglifos) y dice cuáles están registradas y con MX; bloquéalas en el filtro, vigílalas mensualmente, y registra las más obvias tú antes.
- **Regla contra la suplantación del nombre mostrado**: bloquear o marcar correos externos cuyo nombre mostrado coincida con el de un empleado (los filtros lo tienen como opción).
- **Botón de «informar de phishing»** en el cliente de correo, que llegue a alguien que lo revise y pueda purgar el correo de todos los buzones (los tres grandes lo ofrecen).
- **Proceso para pagos y cambios de cuenta bancaria**: cualquier cambio de cuenta de un proveedor o pago urgente se confirma por **teléfono a un número ya conocido**, nunca al del correo. Es la defensa contra el fraude del CEO, y no es técnica.
- Formación corta y periódica con ejemplos reales recibidos por la empresa, y simulaciones que midan la tasa de **informes**, no solo la de clics.

**Verificación**:

```bash
dig +short TXT empresa.com | grep spf1
dig +short TXT _dmarc.empresa.com
dig +short TXT google._domainkey.empresa.com      # el selector que use tu plataforma
```

Envía un correo desde cada fuente legítima a una cuenta de Gmail y mira «Mostrar original»: `SPF: PASS`, `DKIM: PASS` con tu dominio, `DMARC: PASS`. Envía uno desde un servidor que no esté en SPF (o con una herramienta de prueba de suplantación contra **tu propio** dominio y buzón): con `p=reject` no debe llegar. Revisa los informes DMARC semanalmente los dos primeros meses y luego mensualmente; cuando la columna «fuentes no alineadas» sea solo spam externo rechazado, el lado de salida está cerrado, y lo que queda es el proceso humano del lado de entrada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo una oficina pequeña con servidores, puestos de trabajo, impresoras, cámaras IP y wifi para invitados, todo en la misma red plana. ¿Cómo lo segmento y qué cortafuegos pongo entre segmentos?"},
            {
                "role": "assistant",
                "content": """Una red plana significa que una cámara IP china con firmware de 2017 está a un salto de tu servidor de archivos, y que un portátil de un invitado puede escanear tus puestos. Segmentar es poner cada tipo de dispositivo en su **VLAN** y dejar pasar entre ellas **solo** lo que tiene razón de ser, por defecto denegando. Para una oficina pequeña basta con un switch gestionable (VLAN 802.1Q), un punto de acceso con varias SSID mapeadas a VLAN, y un router/cortafuegos que haga el enrutamiento entre VLAN con reglas: OPNsense/pfSense en un mini-PC con dos interfaces, o un Linux con `nftables`.

**1. Segmentos** (VLAN y subred):

| VLAN | Nombre | Qué hay | Puede iniciar conexiones hacia |
|---|---|---|---|
| 10 | Gestión | interfaces de switches/AP, IPMI/iDRAC, hipervisor, el propio cortafuegos | nada (solo recibe desde el puesto de administración / VPN) |
| 20 | Servidores | archivos, aplicaciones, base de datos, controlador de dominio | Internet (actualizaciones, limitado), nada hacia puestos |
| 30 | Puestos | ordenadores de empleados | Servidores (puertos concretos), impresoras, Internet |
| 40 | IoT/Impresoras | impresoras, cámaras, TV de la sala, sensores | **nada** (las cámaras hablan solo con el NVR, que está en esta misma VLAN o en Servidores con una regla explícita); sin Internet salvo actualizaciones aprobadas |
| 50 | Invitados | wifi de visitas | Internet únicamente, con aislamiento de cliente en el AP y ancho de banda limitado |
| 60 | VPN | empleados remotos | lo mismo que Puestos, o menos |

El switch pone los puertos de impresoras y cámaras **en acceso** a la VLAN 40 (sin etiquetar, para que el dispositivo no pueda cambiar de VLAN), los de puestos a la 30, los de servidores a la 20, y el *trunk* hacia el router y los AP lleva todas etiquetadas. VLAN 1 por defecto, sin uso. Si el switch soporta 802.1X o MAC-based VLAN, los puestos pueden autenticarse; para empezar, por puerto es suficiente.

**2. Reglas, por defecto denegar.** Con `nftables` en un router Linux (en OPNsense son las mismas reglas en su interfaz, por interfaz y con *aliases*):

```
#!/usr/sbin/nft -f
flush ruleset
define GESTION = 10.0.10.0/24
define SERVIDORES = 10.0.20.0/24
define PUESTOS = 10.0.30.0/24
define IOT = 10.0.40.0/24
define INVITADOS = 10.0.50.0/24
define ADMIN = { 10.0.30.5, 10.0.60.0/24 }        # puesto de administración y VPN
define SRV_ARCHIVOS = 10.0.20.10
define SRV_APP = 10.0.20.20
define NVR = 10.0.20.30
define IMPRESORAS = { 10.0.40.11, 10.0.40.12 }
define DNS_INTERNO = 10.0.20.5
define REDES_PRIVADAS = { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 }

table inet filtro {
  chain entrada { type filter hook input priority 0; policy drop;
    ct state established,related accept
    iif lo accept
    icmp type { echo-request, destination-unreachable, time-exceeded } limit rate 10/second accept
    icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-solicit, echo-request } accept
    ip saddr $ADMIN tcp dport 22 accept                            # administrar el router solo desde admin/VPN
    ip saddr { $PUESTOS, $IOT, $INVITADOS } udp dport { 53, 67 } accept   # DNS y DHCP del propio router
    iifname "wan" udp dport 51820 accept                           # WireGuard
    log prefix "entrada-denegada " limit rate 5/minute
  }
  chain reenvio { type filter hook forward priority 0; policy drop;
    ct state established,related accept
    ct state invalid drop

    # Invitados: solo Internet, nunca redes privadas
    ip saddr $INVITADOS ip daddr $REDES_PRIVADAS drop
    ip saddr $INVITADOS oifname "wan" accept

    # Puestos → servidores (solo los servicios), impresoras (9100 raw, 631 IPP), Internet
    ip saddr $PUESTOS ip daddr $SRV_ARCHIVOS tcp dport { 445 } accept
    ip saddr $PUESTOS ip daddr $SRV_APP tcp dport { 443 } accept
    ip saddr $PUESTOS ip daddr $DNS_INTERNO udp dport 53 accept
    ip saddr $PUESTOS ip daddr $IMPRESORAS tcp dport { 9100, 631 } accept
    ip saddr $PUESTOS oifname "wan" accept

    # Admin/VPN → gestión y servidores (SSH, web de gestión, RDP)
    ip saddr $ADMIN ip daddr { $GESTION, $SERVIDORES } tcp dport { 22, 443, 3389, 5900 } accept

    # Servidores → Internet (actualizaciones) y DNS; nada hacia puestos ni IoT
    ip saddr $SERVIDORES oifname "wan" tcp dport { 80, 443 } accept
    ip saddr $SERVIDORES ip daddr $DNS_INTERNO udp dport 53 accept

    # IoT: cámaras solo hacia el NVR; impresoras reciben (ya cubierto por established); nada más, sin Internet
    ip saddr $IOT ip daddr $NVR tcp dport { 554, 8000 } accept      # RTSP y el puerto del fabricante
    ip saddr $IOT ip daddr $DNS_INTERNO udp dport 53 accept          # (o quitar: las cámaras no necesitan DNS)

    log prefix "reenvio-denegado " limit rate 10/minute
  }
}
table ip nat {
  chain postrouting { type nat hook postrouting priority 100; oifname "wan" masquerade; }
}
```

La política es **drop** en `forward`: cualquier flujo que no esté listado no pasa, y queda registrado (limitado) para que descubras lo que falta sin abrir todo. Las líneas de `log` van al servidor central de registros: «la cámara 40.12 intenta salir a Internet a las 3:00» es una alerta.

**3. Detalles que marcan la diferencia**:

- **DNS**: un resolutor interno (Unbound/Pi-hole en Servidores) para todos, y bloquear `53` hacia fuera salvo desde él: ves qué resuelve cada dispositivo y cortas los dominios de telemetría/mando y control de los IoT.
- **Cámaras e impresoras sin Internet**: las actualizaciones se hacen a mano o abriendo temporalmente; un dispositivo IoT con salida libre es una puerta trasera con firmware sin parches. **mDNS/Bonjour** para imprimir desde los puestos: un reflector (Avahi reflector en el router) en vez de unir las VLAN.
- **Gestión** solo por cable desde un puerto concreto o por VPN; nunca por wifi; las interfaces IPMI/iDRAC jamás con la contraseña de fábrica y jamás accesibles desde Puestos.
- **Wifi de empleados** = VLAN 30 con WPA3-Enterprise (802.1X con RADIUS, cada uno con su credencial) o, como mínimo, WPA2/3-Personal con contraseña larga que se cambia cuando alguien se va; **invitados** = VLAN 50 con aislamiento de cliente y portal o contraseña rotatoria.
- Cortafuegos **también en cada servidor y puesto** (`ufw`, Windows Defender Firewall con perfil de dominio): la segmentación limita el movimiento lateral entre VLAN; el cortafuegos de host lo limita dentro de la misma.
- Documenta el mapa (qué VLAN, qué subred, qué puede hablar con qué y por qué) en una página; es lo que te permitirá quitar una regla dentro de un año sin miedo.

**Verificación**, desde un portátil que vas conectando a cada VLAN:

```bash
# Desde Invitados: nada interno accesible
nmap -Pn -p 22,80,443,445,3389,9100 10.0.20.10 10.0.30.5 10.0.40.11     # todo filtered
# Desde Puestos: solo lo permitido
nmap -Pn -p 445 10.0.20.10         # open ; nmap -p 22 10.0.20.10 → filtered
nmap -Pn -p 9100 10.0.40.11        # open (imprimir) ; nmap -p 80 10.0.40.11 → filtered (sin web de la impresora salvo desde admin)
# Desde IoT (conectando el portátil a un puerto de cámara): nada hacia puestos ni Internet
nmap -Pn -p 22,445 10.0.30.5 ; curl -m 5 https://example.com    # filtered ; timeout
# En el router
nft list ruleset | head -50 ; journalctl -k | grep reenvio-denegado | tail -20   # los descartes registrados dicen qué intenta hablar con qué
```

Haz las pruebas también **desde la propia cámara** si da shell o desde un dispositivo en su VLAN, y repite tras cada cambio de reglas: los cortafuegos se verifican probando que lo prohibido **falla**, no solo que lo permitido funciona.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Can you give me a practical security checklist for reviewing pull requests in a web backend? We don't have a security team, just developers reviewing each other's code."},
            {
                "role": "assistant",
                "content": """A checklist works when it is short enough to actually use on every PR, and when the tedious parts are automated so the human reviewer spends attention where tools can't. Here is one that fits on a page, grouped by the questions that matter most, followed by what to automate.

**Every PR: five questions**

1. **Who can call this, and is that checked on the server?** Every new or changed endpoint has an authentication requirement and an authorization check that uses the **server's** idea of the current user, not an id from the request. Look for object-level access: `GET /invoices/{id}` must verify the invoice belongs to the caller's account, not just that the caller is logged in (this is the most common bug in web backends, and the easiest to miss in review). Admin-only functionality is enforced by role on the server, never only hidden in the UI.
2. **Does any user-controlled value reach an interpreter as text?** SQL (must be parameterized; no string formatting into queries, including `ORDER BY` and table names: those need an allowlist), shell commands (prefer library calls; if a subprocess is unavoidable, pass an argument list, never a shell string), templates (no user input evaluated as template source), file paths (normalize and check the result stays under the intended directory), regular expressions built from input (ReDoS), LDAP/XPath/NoSQL filters, HTML output (escaped by the template engine; any `|safe`, `dangerouslySetInnerHTML`, `v-html` or `raw` needs a justification comment), and log lines (newline injection; don't log secrets or full request bodies).
3. **What happens when the input is hostile or absent?** Types and ranges validated at the boundary (a schema: Pydantic, zod, Joi, Bean Validation); size limits on bodies, uploads, list lengths and pagination; file uploads with type checked by content, stored outside the web root under a server-generated name, never executed; integers that could overflow or go negative (quantities, prices, offsets); timeouts on every outbound call; and errors that return a generic message to the client while the details go to the log.
4. **Are secrets, keys and sensitive data handled correctly?** No credentials, tokens or private keys in the diff (even in tests or sample configs); secrets read from the environment or a secrets manager; passwords hashed with Argon2id or bcrypt; tokens and ids that must be unguessable generated with the CSPRNG (`secrets`, `crypto.randomBytes`, `SecureRandom`), never `random`/`Math.random`; crypto from a maintained library with sane defaults (no home-made encryption, no ECB, no MD5/SHA-1 for anything security-related); personal data not written to logs, analytics or error trackers; responses that return only the fields the client needs (no serializing whole ORM objects: password hashes, internal ids and other users' data leak this way).
5. **Can this be abused at scale or from the outside?** Rate limiting and lockout on login, password reset, OTP verification, signup, and anything that sends email/SMS or is expensive; CSRF protection on state-changing requests from browsers (framework token, or `SameSite` cookies plus a custom header check); server-side requests to URLs the user supplies (webhooks, "fetch this image") resolved and checked against an allowlist and private ranges (SSRF); deserialization of untrusted data only in safe formats (JSON, not pickle/`ObjectInputStream`/YAML `load`); redirects only to allowlisted targets.

**Triggers for a deeper review** (ask a second reviewer, slow down, write a threat note in the PR):

- Anything in authentication, session, password reset, MFA, OAuth, or permission code.
- New dependencies (check maintainers, age, size of the transitive tree, install scripts) or dependency major upgrades.
- File handling, uploads, archive extraction (zip slip), image processing (ImageMagick/ffmpeg-based libraries have a history).
- Raw SQL, raw shell, raw HTML, `eval`/`exec`, reflection, dynamic imports.
- New externally reachable endpoints, webhooks, or anything that accepts requests from third parties.
- Changes to CI/CD workflows, Dockerfiles, IaC, or CORS/CSP/security headers.
- Multi-tenant data access paths, exports, reports, search (where tenant filters get forgotten).

**Automate so reviewers can focus** (fail the PR, not just warn):

| Check | Tool |
|---|---|
| Secrets in the diff | gitleaks / detect-secrets (also as a pre-commit hook) |
| Static analysis for injection, crypto misuse, dangerous functions | Semgrep with the `p/owasp-top-ten` and language rulesets; CodeQL if on GitHub; Bandit (Python), gosec (Go), SpotBugs + FindSecBugs (Java), Brakeman (Rails), ESLint security plugins |
| Vulnerable dependencies | OSV-Scanner / `npm audit` / `pip-audit` / Dependabot or Renovate alerts |
| Container and IaC misconfiguration | Trivy, Checkov |
| Security headers and basic DAST on staging | OWASP ZAP baseline scan (nightly) |

Put the checklist into the **PR template** as a "Security considerations" section where the author answers it first (what new input, who can call it, what data it touches, what they tested). A reviewer who reads an honest "none: internal refactor, no new input" can move on; a reviewer who reads "new endpoint, takes a URL" knows where to look. Keep a short `SECURITY.md` with the project's rules (how to parameterize queries here, which hashing function, which validation library) so reviews point at a rule instead of re-arguing it.

**How to tell the checklist is working**: pick three closed PRs from the last month and re-review them against it; if you find an authorization or injection issue that passed, the review needs the automation above before the human part. Run `semgrep --config p/owasp-top-ten` on the whole repo once: the number of findings is your backlog, and the goal is for CI to keep it at zero for new code.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Hemos pasado a Kubernetes y todo corre con la configuración por defecto. ¿Qué debo asegurar primero en el clúster?"},
            {
                "role": "assistant",
                "content": """Kubernetes por defecto es **permisivo**: cualquier pod puede hablar con cualquier otro, montar el disco del nodo, correr como root y escalar a privilegios del nodo, y la cuenta de servicio por defecto de cada namespace tiene un *token* montado en cada pod. Lo primero son los controles que convierten «un contenedor comprometido» en «un contenedor comprometido y nada más». Por orden de impacto:

**1. Pod Security Standards en cada namespace.** Es un control de admisión integrado: en modo `restricted`, el API server rechaza pods privilegiados, con `hostPath`/`hostNetwork`/`hostPID`, que corran como root, sin `seccomp`, o con capacidades añadidas.

```bash
kubectl label namespace produccion pod-security.kubernetes.io/enforce=restricted pod-security.kubernetes.io/enforce-version=latest \\
  pod-security.kubernetes.io/warn=restricted pod-security.kubernetes.io/audit=restricted
# Primero en modo warn/audit en todos los namespaces para ver qué rompe (kubectl get events, logs de auditoría); luego enforce
```

Y los manifiestos de cada *workload* con el `securityContext` que `restricted` exige:

```yaml
spec:
  automountServiceAccountToken: false          # casi ningún pod necesita hablar con la API
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    seccompProfile: { type: RuntimeDefault }
  containers:
  - name: api
    image: registro.interno/api@sha256:ab12...   # por digest
    securityContext:
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true
      capabilities: { drop: ["ALL"] }
    resources:
      requests: { cpu: 100m, memory: 128Mi }
      limits: { memory: 512Mi }                  # sin límite de memoria, un pod puede tumbar el nodo
    volumeMounts: [{ name: tmp, mountPath: /tmp }]
  volumes: [{ name: tmp, emptyDir: { sizeLimit: 64Mi } }]
```

**2. NetworkPolicy: denegar por defecto, permitir lo explícito.** Sin esto, un pod comprometido alcanza la base de datos, el servicio de metadatos de la nube y todos los demás namespaces. Requiere un CNI que las aplique (Calico, Cilium; el de muchos proveedores gestionados también). Por namespace:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: denegar-todo, namespace: produccion }
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  egress:
  - to: [{ namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: kube-system } }, podSelector: { matchLabels: { k8s-app: kube-dns } } }]
    ports: [{ protocol: UDP, port: 53 }, { protocol: TCP, port: 53 }]     # solo DNS; todo lo demás, por política explícita
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: api-a-bd, namespace: produccion }
spec:
  podSelector: { matchLabels: { app: api } }
  policyTypes: [Ingress, Egress]
  ingress:
  - from: [{ namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: ingress } } }]
    ports: [{ port: 8000 }]
  egress:
  - to: [{ podSelector: { matchLabels: { app: postgres } } }]
    ports: [{ port: 5432 }]
```

Bloquea el **servicio de metadatos** de la nube (`169.254.169.254`) desde los pods (una política de egreso con `ipBlock` que lo excluya, o Cilium con una regla explícita): es la vía clásica de robar credenciales del nodo. Y usa *workload identity* (IRSA, GKE Workload Identity, Azure Workload Identity) para que cada pod tenga **su** identidad en la nube con permisos mínimos, en vez de heredar la del nodo.

**3. RBAC mínimo.** `kubectl get clusterrolebindings -o wide | grep cluster-admin`: solo debe aparecer el grupo de administradores (humanos, con SSO + MFA a través del proveedor), nunca una cuenta de servicio de una aplicación ni del CI. Cada aplicación con su `ServiceAccount` (y `automountServiceAccountToken: false` salvo que use la API); los operadores y herramientas de CI con `Role`/`RoleBinding` acotados a su namespace; nadie con `*` en verbos o recursos; cuidado con permisos que equivalen a administrador aunque no lo parezcan: `create pods` en un namespace con `hostPath` permitido, `create pods/exec`, `get secrets` a nivel de clúster, `escalate`/`bind`/`impersonate`. `kubectl auth can-i --list --as=system:serviceaccount:produccion:api` para ver lo que cada cuenta puede hacer realmente.

**4. Secretos**: cifrado en reposo de `Secret` en etcd (`EncryptionConfiguration` con KMS del proveedor; en gestionados, activarlo en la consola); los secretos reales en el gestor de la nube o Vault, traídos con External Secrets Operator; montados como archivos, no como variables de entorno (las variables acaban en `kubectl describe`, en volcados y en registros); y RBAC que impida `get secrets` a quien no lo necesita. Nunca secretos en los manifiestos del repositorio (Sealed Secrets o SOPS si haces GitOps).

**5. Imágenes**: solo de **tu** registro (una política de admisión: Kyverno o Gatekeeper con una regla `registro.interno/*`), por digest, escaneadas (Trivy Operator en el clúster, además del escaneo en CI) y **firmadas** (`cosign sign` en CI y Kyverno `verifyImages` rechazando lo no firmado). Sin `:latest`, sin `imagePullPolicy` confuso.

**6. Plano de control y nodos**: API server **no expuesto** a Internet (lista de IPs o privado + VPN/bastión); **registros de auditoría** activados y enviados fuera; versión de Kubernetes dentro de soporte (actualizaciones mensuales de parches; un clúster con dos versiones de retraso tiene CVE públicos); nodos con imagen mínima (Bottlerocket, COS, Flatcar), actualizaciones automáticas y sin SSH abierto; `kube-bench` contra la referencia CIS para la lista de ajustes del nodo y del kubelet (autenticación anónima del kubelet desactivada, `--read-only-port=0`).

**7. Después**: `ResourceQuota` y `LimitRange` por namespace (contra agotamiento), detección en tiempo de ejecución (**Falco**: alerta de shell en un contenedor, de lectura de `/etc/shadow`, de conexión saliente inesperada), `Ingress` solo con TLS y con `cert-manager`, nada en `NodePort`, y revisión trimestral de RBAC y políticas.

**Verificación**:

```bash
kubectl run prueba --image=busybox --restart=Never -n produccion --overrides='{"spec":{"containers":[{"name":"p","image":"busybox","securityContext":{"privileged":true}}]}}'  # debe ser rechazado por PSS
kubectl exec -n produccion deploy/api -- wget -qO- --timeout=3 http://169.254.169.254/   # debe fallar (metadatos bloqueados)
kubectl exec -n produccion deploy/api -- nc -zv postgres 5432 ; kubectl exec -n produccion deploy/api -- nc -zv -w3 otro-servicio.otro-ns 80   # abierto ; bloqueado
kubectl auth can-i --list --as=system:serviceaccount:produccion:api | head        # casi vacío
kubectl get clusterrolebindings -o json | jq '.items[] | select(.roleRef.name=="cluster-admin") | .subjects'
kube-bench run --targets node,policies ; kubescape scan framework nsa                # puntuación y lista de fallos concretos
```

Lo de arriba son **tres semanas** de trabajo para un clúster pequeño si lo haces en orden (PSS en `warn` el día 1, enforce la semana 2; políticas de red namespace a namespace; RBAC y secretos la semana 3). Lo que no debes hacer es dejarlo para «cuando tengamos tiempo»: la configuración por defecto es segura contra nada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo aseguro una base de datos PostgreSQL en producción? Ahora mismo la aplicación se conecta como el superusuario `postgres` con contraseña, sin TLS, y el puerto está abierto a toda la red interna."},
            {
                "role": "assistant",
                "content": """Tres cosas que arreglar y en este orden: **quién** se conecta (roles con mínimo privilegio en vez del superusuario), **desde dónde y cómo** (`pg_hba.conf` restringido, SCRAM y TLS), y **qué se registra** (para saber cuándo alguien lo intenta). Cada paso se puede hacer sin parar el servicio.

**1. Roles: la aplicación nunca es superusuario.**

```sql
-- Como postgres, una vez
CREATE ROLE app_owner NOLOGIN;                                   -- propietario del esquema (migraciones)
CREATE ROLE app_migrador LOGIN PASSWORD 'generada-32-chars' IN ROLE app_owner;   -- lo usa el pipeline de migraciones
CREATE ROLE app_api LOGIN PASSWORD 'otra-generada' CONNECTION LIMIT 50;          -- lo usa la aplicación
CREATE ROLE app_lectura LOGIN PASSWORD 'otra' ;                                  -- informes, BI, personas: solo lectura

ALTER DATABASE tienda OWNER TO app_owner;
\\c tienda
REVOKE ALL ON SCHEMA public FROM PUBLIC;              -- en PG < 15 cualquiera podía crear tablas en public
REVOKE ALL ON DATABASE tienda FROM PUBLIC;
GRANT CONNECT ON DATABASE tienda TO app_api, app_lectura;
GRANT USAGE ON SCHEMA public TO app_api, app_lectura;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_api;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_api;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_lectura;
-- Para que las tablas que creen futuras migraciones hereden los permisos:
ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_api;
ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO app_api;
ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA public GRANT SELECT ON TABLES TO app_lectura;

ALTER ROLE app_api SET statement_timeout = '30s';     -- una consulta descontrolada no bloquea la base
ALTER ROLE app_api SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE app_lectura SET default_transaction_read_only = on;
```

`app_api` no puede `DROP`, ni crear extensiones, ni leer `pg_authid`, ni usar `COPY ... TO PROGRAM` (eso requiere superusuario o `pg_execute_server_program`: no se lo des a nadie). Si una inyección SQL se cuela en la aplicación, su alcance es el de `app_api`. El superusuario `postgres` queda para administración desde `localhost` con `peer`, sin contraseña por red. Y si varios clientes comparten tablas (multi-tenant), **Row Level Security** con `SET app.tenant_id` por conexión y `CREATE POLICY ... USING (tenant_id = current_setting('app.tenant_id')::int)`: la base impone el aislamiento aunque la aplicación olvide un `WHERE`.

**2. Red, autenticación y TLS.** En `postgresql.conf`:

```
listen_addresses = '10.0.20.10'                 # la IP de la red de servidores, no '*'
port = 5432
password_encryption = scram-sha-256             # nunca md5
ssl = on
ssl_cert_file = '/etc/postgresql/tls/servidor.crt'   # emitido por tu CA interna o por el proveedor; con el nombre DNS del servidor
ssl_key_file  = '/etc/postgresql/tls/servidor.key'   # 600 postgres:postgres
ssl_ca_file   = '/etc/postgresql/tls/ca.crt'         # si vas a autenticar clientes por certificado
ssl_min_protocol_version = 'TLSv1.2'
```

Tras cambiar `password_encryption`, **re-establece** las contraseñas (`ALTER ROLE app_api PASSWORD '...'`) para que se almacenen en SCRAM (`SELECT rolname, rolpassword ~ '^SCRAM' FROM pg_authid` lo confirma). En `pg_hba.conf`, de más específico a menos, y **solo `hostssl`** para la red:

```
# TYPE   DATABASE   USER          ADDRESS            METHOD
local    all        postgres                         peer                  # admin local sin contraseña por red
local    all        all                              scram-sha-256
hostssl  tienda     app_api       10.0.20.20/32      scram-sha-256         # solo desde el servidor de la aplicación
hostssl  tienda     app_migrador  10.0.20.40/32      scram-sha-256         # el runner de CI/despliegue
hostssl  tienda     app_lectura   10.0.30.0/24       scram-sha-256 clientcert=verify-full   # personas: contraseña + certificado de cliente
hostssl  replication replicador   10.0.20.11/32      scram-sha-256
host     all        all           0.0.0.0/0          reject                # explícito: todo lo demás, no (y queda en el registro)
```

`SELECT pg_reload_conf();` lo aplica sin reinicio (`ssl` sí requiere reinicio la primera vez). En el **cliente**, `sslmode=verify-full` con la CA (`PGSSLROOTCERT` o `sslrootcert=` en la cadena de conexión): `require` cifra pero no verifica la identidad del servidor. Y el **cortafuegos** del servidor de base de datos (`ufw allow from 10.0.20.20 to any port 5432 proto tcp`) como segunda capa, porque `pg_hba` rechaza pero el puerto sigue respondiendo.

**3. Registro y auditoría.** En `postgresql.conf`:

```
log_connections = on
log_disconnections = on
log_line_prefix = '%m [%p] %u@%d %r %a '        # hora, pid, usuario@bd, origen, aplicación
log_statement = 'ddl'                          # todo CREATE/ALTER/DROP queda registrado; 'mod' si quieres también INSERT/UPDATE/DELETE (volumen)
log_min_duration_statement = 1000              # consultas lentas (también sirven para detectar extracciones masivas)
log_checkpoints = on
log_lock_waits = on
shared_preload_libraries = 'pgaudit'           # extensión pgaudit para auditoría por objeto/rol
pgaudit.log = 'ddl, role'                      # y 'read' sobre tablas concretas con pgaudit.role si hay datos sensibles
```

Registros enviados al servidor central, con alertas para: `FATAL: password authentication failed` repetidos (fuerza bruta), conexiones desde una IP no listada (`no pg_hba.conf entry`), `CREATE ROLE`/`ALTER ROLE ... SUPERUSER`, `COPY` grandes de `app_lectura` fuera de horario, y conexiones de `postgres` por red (no debería haber ninguna).

**4. Lo demás que importa**: **parches** (versiones menores de PostgreSQL trimestrales: son correcciones de seguridad y de corrupción, sin cambio de formato; `apt upgrade postgresql-16` y reinicio en ventana), extensiones solo las necesarias (`SELECT * FROM pg_extension`; `trusted` o no, cada una es superficie), **cifrado en reposo** del volumen (LUKS o el del proveedor) para que un disco o una instantánea robados no sean la base entera, **copias** con `pgBackRest` o `barman` cifradas y probadas restaurando (y WAL archivado para recuperación a un punto en el tiempo), secretos de conexión de la aplicación en el gestor de secretos con rotación (o mejor, credenciales dinámicas de Vault que caducan en horas), y `pgbouncer` delante si la aplicación abre muchas conexiones (con `auth_type = scram-sha-256` y TLS a ambos lados).

**Verificación**:

```bash
psql "host=10.0.20.10 dbname=tienda user=app_api sslmode=disable"          # debe fallar: no pg_hba.conf entry (solo hostssl)
psql "host=10.0.20.10 dbname=tienda user=app_api sslmode=verify-full sslrootcert=ca.crt" -c "DROP TABLE pedidos"   # permission denied
psql ... -U app_api -c "COPY (SELECT 1) TO PROGRAM 'id'"                   # permission denied
psql ... -U postgres                                                      # desde la red: rechazado; desde localhost con peer: ok
psql ... -c "SELECT rolname FROM pg_roles WHERE rolsuper"                 # solo postgres
psql ... -c "SELECT rolname FROM pg_authid WHERE rolpassword !~ '^SCRAM'"   # vacío (ninguna contraseña en md5)
psql ... -c "SELECT ssl, version, cipher FROM pg_stat_ssl JOIN pg_stat_activity USING (pid) WHERE usename='app_api'"  # t | TLSv1.3 | ...
nmap -p 5432 10.0.20.10 --script ssl-enum-ciphers                          # solo TLS 1.2/1.3
```

Y desde un puesto de la VLAN 30 con `app_api`: `no pg_hba.conf entry for host` en el intento y una línea en el registro central un segundo después. El cambio de la aplicación es una sola línea en su cadena de conexión (usuario, contraseña, `sslmode`, `sslrootcert`); hazlo en *staging* primero y mira los registros de `permission denied` un día: te dirán si la aplicación hacía algo que de verdad requiere más permisos (normalmente, una migración lanzada con el usuario equivocado).""",
            },
        ]
    },
]
