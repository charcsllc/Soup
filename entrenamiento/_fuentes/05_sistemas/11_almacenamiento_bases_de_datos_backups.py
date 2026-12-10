"""05_sistemas/11: almacenamiento (RAID, ZFS, LVM, rendimiento de disco), bases de datos (PostgreSQL, MySQL, Redis, SQLite), replicación, migraciones y copias de seguridad."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Voy a montar un servidor de archivos con 8 discos de 16 TB. ¿RAID 5, RAID 6 o RAID 10? Me han dicho que RAID 5 «está muerto»."},
            {
                "role": "assistant",
                "content": """Con discos de 16 TB, **RAID 6** (o su equivalente ZFS, RAIDZ2) para capacidad, **RAID 10** si lo que mandan son las IOPS de escritura aleatoria (bases de datos, máquinas virtuales). RAID 5 no está «muerto» por ideología sino por aritmética: la reconstrucción de un disco de 16 TB tarda entre 1 y 3 días, y durante ese tiempo un segundo fallo (o un sector ilegible en cualquiera de los 7 discos restantes) pierde el array entero.

**El cálculo que decide**:

- Los discos de consumo especifican una tasa de error de lectura irrecuperable (URE) de 1 cada 10¹⁴ bits (≈ 12,5 TB); los de clase empresarial/NAS, 1 cada 10¹⁵ (≈ 125 TB). Reconstruir un RAID 5 de 8×16 TB obliga a leer 7 × 16 = 112 TB sin un solo error. Con discos de 10¹⁴, la probabilidad de **no** encontrar ninguno es `(1 - 1e-14)^(112e12 × 8) ≈ e^(-9)`, prácticamente cero; con discos de 10¹⁵, ≈ e^(-0,9) ≈ 40 % de éxito. Es decir: con RAID 5 y discos grandes, una reconstrucción tiene más probabilidades de fallar que de acabar. Los controladores reales a veces solo abortan el sector afectado, pero no puedes contar con ello.
- Con **RAID 6** hay doble paridad: durante la reconstrucción, un URE o un segundo disco muerto se tolera. Es lo que convierte «probablemente pierdo todo» en «probablemente no pasa nada».
- Además, los discos de un mismo lote fallan correlacionados: el estrés de la reconstrucción es el momento en que muere el segundo.

**Comparativa para 8 × 16 TB**:

| Nivel | Capacidad útil | Tolerancia | Lectura | Escritura aleatoria | Reconstrucción |
|---|---|---|---|---|---|
| RAID 5 | 112 TB | 1 disco | buena | penalización ×4 (leer dato + paridad, escribir ambos) | larga y arriesgada |
| **RAID 6** | 96 TB | 2 discos | buena | penalización ×6 | larga pero segura |
| **RAID 10** | 64 TB | 1 por pareja (hasta 4 si caen de parejas distintas) | muy buena | ×2, sin cálculo de paridad: la mejor | rápida (copia de un disco, no de todos) y de bajo riesgo |
| RAIDZ2 (ZFS) | ≈ 96 TB | 2 discos | buena | como RAID 6 pero sin *write hole* y con reconstrucción solo de los datos usados (más corta) | media |

**Para un servidor de archivos** (lecturas y escrituras secuenciales, muchos TB, pocas IOPS): RAID 6 / RAIDZ2 de 8 discos es la elección estándar. Si puedes, **ZFS con RAIDZ2**: suma sumas de verificación de cada bloque (detecta y repara corrupción silenciosa, que un RAID por hardware no ve), instantáneas baratas, `scrub` programado, compresión transparente (`lz4`, gratis en CPU y a menudo acelera), y una reconstrucción (*resilver*) que solo copia los bloques en uso. Con un *hot spare* configurado, la sustitución empieza sin esperarte.

**Para bases de datos o máquinas virtuales**: RAID 10 (o ZFS con *mirrors* en *stripe*), porque la escritura aleatoria en RAID 6 cuesta seis operaciones de disco por cada una lógica; perder un tercio de la capacidad se paga a gusto a cambio de IOPS. Mejor aún: esos datos en SSD NVMe en espejo, y los archivos grandes en los discos rotativos.

**Lo que ningún RAID sustituye**: un RAID protege de que un disco muera, **no** de borrar un archivo, de un ransomware, de un fallo de la controladora que escriba basura en todos, de un incendio ni de un error tuyo. Las copias de seguridad (fuera de la máquina, con historial) siguen siendo obligatorias; el RAID solo evita que un disco roto te obligue a usarlas.

**Detalles de montaje**:

- Discos de **clase NAS/empresa** (CMR, no SMR: un disco SMR en RAID puede tardar semanas en reconstruir y ser expulsado del array por *timeouts*), con TLER/ERC (reporta el error en segundos en vez de reintentar minutos y hacer que la controladora lo expulse).
- Controladora en modo **HBA/IT** para ZFS o mdadm (sin RAID por hardware por medio); si usas RAID por hardware, con batería/condensador para la caché de escritura, y alertas de la controladora al correo.
- Alineación de sectores (`ashift=12` en ZFS para discos 4K; mdadm lo hace solo en versiones modernas) y **monitorización**: `smartd` con alertas, `zpool status` o `/proc/mdstat` vigilados, y una prueba de aviso: tira de un disco en pruebas y comprueba que recibes el correo.

```bash
# ZFS, 8 discos en RAIDZ2 con compresión y scrub mensual
zpool create -o ashift=12 -O compression=lz4 -O atime=off -O xattr=sa datos raidz2 /dev/disk/by-id/ata-WDC_...{1..8}
zpool add datos spare /dev/disk/by-id/ata-WDC_...9      # si tienes un noveno
systemctl enable --now zfs-scrub-monthly@datos.timer    # o un cron con "zpool scrub datos"
zpool status -v datos                                   # errores de lectura/escritura/suma de verificación por disco: todo 0
```

**Verificación antes de poner datos**: `zpool offline datos <disco>` (o `mdadm --fail`), comprobar que el pool sigue sirviendo, `zpool replace` con el *spare* y cronometrar el *resilver* con el array medio lleno de datos de prueba; con eso sabes cuánto durará la ventana de riesgo real y si tu alerta llega.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Una consulta de PostgreSQL que antes tardaba milisegundos ahora tarda 8 segundos. ¿Cómo la diagnostico y la arreglo?"},
            {
                "role": "assistant",
                "content": """El método es siempre el mismo: **mira el plan que el optimizador está ejecutando de verdad** (`EXPLAIN (ANALYZE, BUFFERS)`), encuentra el nodo donde se va el tiempo, y compara lo que el planificador **estimaba** con lo que **ocurrió**. Una consulta que «antes iba bien» casi siempre ha cambiado de plan: creció la tabla, las estadísticas quedaron viejas, un índice ya no cubre, o hay hinchazón.

**1. Captura el plan real** (en una réplica o fuera de hora si es pesada; `ANALYZE` ejecuta la consulta):

```sql
EXPLAIN (ANALYZE, BUFFERS, SETTINGS, FORMAT TEXT)
SELECT p.id, p.total, c.email
FROM pedidos p JOIN clientes c ON c.id = p.cliente_id
WHERE p.estado = 'pendiente' AND p.creado_en > now() - interval '7 days'
ORDER BY p.creado_en DESC LIMIT 50;
```

Lee de **dentro hacia fuera** y busca:

- **`Seq Scan` sobre una tabla grande** con un filtro que descarta casi todo (`Rows Removed by Filter: 4 800 000`): falta un índice, o existe pero no se usa.
- **Estimación vs realidad** (`rows=120` estimadas, `actual rows=2 300 000`): estadísticas obsoletas o una correlación entre columnas que el planificador no conoce. Un error de estimación de 100× cambia el tipo de *join* (de `Hash Join` a `Nested Loop` sobre millones de filas: ese es el patrón típico de «pasó de 10 ms a 8 s»).
- **`Buffers: shared hit=... read=...`**: `read` alto = sale a disco; si antes cabía en caché y ahora no, es un cambio de volumen.
- **`Sort Method: external merge Disk: 400MB`**: ordenación que no cabe en `work_mem`.
- **`Nested Loop` con `loops=1500000`**: el nodo interno se ejecuta por cada fila externa; multiplica su tiempo por `loops`.
- **`Index Scan` con `Heap Fetches` altos** en un `Index Only Scan`: el mapa de visibilidad está desactualizado (falta `VACUUM`).

Lo visual ayuda: pega el plan en explain.dalibo.com o explain.depesz.com y resalta el nodo más caro.

**2. Las causas frecuentes y su arreglo**:

| Síntoma en el plan | Causa | Arreglo |
|---|---|---|
| `Seq Scan` + `Rows Removed by Filter` enorme | sin índice para ese predicado | `CREATE INDEX CONCURRENTLY ON pedidos (estado, creado_en DESC)`; para un valor raro de `estado`, índice **parcial**: `... WHERE estado = 'pendiente'` (pequeño y rapidísimo) |
| estimación 100× errónea | `ANALYZE` atrasado, o `default_statistics_target` bajo para una columna sesgada | `ANALYZE pedidos;` ahora; `ALTER TABLE pedidos ALTER COLUMN estado SET STATISTICS 1000`; para columnas correlacionadas, `CREATE STATISTICS st_pedidos (dependencies) ON estado, cliente_id FROM pedidos` |
| índice existe pero no se usa | tipo distinto (`WHERE id = '42'` con `id bigint` suele ir bien, pero `WHERE texto_col = 42` no), función sobre la columna (`WHERE date(creado_en) = ...` → índice sobre `date(creado_en)` o reescribir como rango), `LIKE '%x'`, o el planificador cree que el `Seq Scan` es más barato (`random_page_cost = 4` en un SSD: ponlo a `1.1`) | reescribe el predicado o ajusta el coste |
| `external merge Disk` | `work_mem` bajo para esa consulta | `SET work_mem = '64MB'` solo en esa sesión/rol, o un índice que entregue ya el orden (`ORDER BY creado_en DESC` cubierto por el índice: desaparece el `Sort`) |
| `Index Scan` lento con `Buffers read` alto y tabla «pequeña» | **hinchazón** (*bloat*): la tabla o el índice ocupan 10× su tamaño lógico por filas muertas | `SELECT n_dead_tup, n_live_tup, last_autovacuum FROM pg_stat_user_tables WHERE relname='pedidos'`; `VACUUM (VERBOSE) pedidos`; `REINDEX INDEX CONCURRENTLY ...`; y revisa por qué `autovacuum` no llega (tabla grande con `autovacuum_vacuum_scale_factor = 0.2` por defecto: bájalo a `0.01` para esa tabla) |
| `Nested Loop` donde antes `Hash Join` | la estimación de una de las ramas se fue a cero | las de arriba; como último recurso `SET enable_nestloop = off` **solo para probar** la hipótesis, nunca en producción |
| nada raro en el plan pero `actual time` alto en `Index Scan` | bloqueos (`pg_stat_activity.wait_event`), o disco saturado (`iostat -x`) | mira `pg_locks`/`pg_stat_activity` mientras corre; `pg_stat_statements` para ver si **otra** consulta es la que satura |

**3. Comprueba que el cambio ayuda antes de aplicarlo en producción**: `CREATE INDEX CONCURRENTLY` no bloquea escrituras; prueba la consulta con el índice nuevo en una réplica o *staging* con datos reales (en *staging* con 1000 filas el plan será distinto y no te dirá nada); mide con `EXPLAIN ANALYZE` **dos veces** (la primera carga caché). Y revisa el coste del índice: cada índice encarece cada `INSERT`/`UPDATE` de esa tabla y ocupa disco; `pg_stat_user_indexes.idx_scan = 0` tras semanas identifica los que sobran.

**4. Para que no vuelva a pasar**: `pg_stat_statements` activado (te dice las 10 consultas que más tiempo total consumen, que casi nunca son las que crees), `log_min_duration_statement = 500` para ver las lentas con su texto, `auto_explain` con `auto_explain.log_min_duration = '2s'` para capturar el plan **en el momento** en que fue lento (las consultas que son lentas a veces y rápidas al repetirlas son la razón de existir de esta extensión), y alertas sobre `n_dead_tup` y sobre `last_autovacuum` antiguo en las tablas calientes.

**Verificación**: el `EXPLAIN (ANALYZE, BUFFERS)` posterior muestra `Index Scan` (o `Index Only Scan` sin `Heap Fetches`), estimaciones y filas reales del mismo orden de magnitud, `shared read` cerca de cero en la segunda ejecución, y `Execution Time` en milisegundos; `pg_stat_statements` confirma al día siguiente que `mean_exec_time` de esa consulta ha bajado para **todas** sus ejecuciones, no solo para la que probaste.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi tabla de PostgreSQL de 50 GB ocupa 180 GB en disco y las consultas van cada vez más lentas. ¿Qué es la hinchazón y cómo la arreglo sin parar el servicio?"},
            {
                "role": "assistant",
                "content": """PostgreSQL implementa el control de concurrencia (MVCC) sin sobrescribir filas: un `UPDATE` escribe una **versión nueva** de la fila y marca la antigua como muerta; un `DELETE` solo marca. Las versiones muertas las recicla `VACUUM`. Si `VACUUM` no sigue el ritmo de las escrituras (o una transacción larga le impide limpiar), el espacio muerto se acumula: eso es la **hinchazón** (*bloat*). La tabla sigue ocupando el disco y, peor, las lecturas secuenciales y los índices recorren páginas casi vacías: por eso todo se ralentiza.

**1. Mide cuánto y en qué**:

```sql
-- Filas vivas y muertas y cuándo pasó el último vacuum por tabla
SELECT relname, n_live_tup, n_dead_tup,
       round(100.0 * n_dead_tup / greatest(n_live_tup + n_dead_tup, 1), 1) AS pct_muertas,
       last_autovacuum, last_vacuum, autovacuum_count
FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 10;

-- Tamaño real: tabla, índices, TOAST
SELECT pg_size_pretty(pg_relation_size('pedidos')) AS tabla,
       pg_size_pretty(pg_indexes_size('pedidos')) AS indices,
       pg_size_pretty(pg_total_relation_size('pedidos')) AS total;

-- Estimación de hinchazón precisa (necesita la extensión pgstattuple; lee la tabla entera)
CREATE EXTENSION IF NOT EXISTS pgstattuple;
SELECT * FROM pgstattuple('pedidos');            -- dead_tuple_percent, free_percent
SELECT * FROM pgstatindex('pedidos_pkey');       -- avg_leaf_density < 50 % = índice hinchado
```

Sin extensión, las consultas de estimación de hinchazón de `pgsql-bloat-estimation` (ioguix) dan una aproximación rápida para todas las tablas e índices.

**2. Encuentra por qué `VACUUM` no limpia.** Tres causas cubren el 95 % de los casos:

- **Transacciones largas o `idle in transaction`**: `VACUUM` no puede eliminar versiones que una transacción abierta aún podría ver. `SELECT pid, now() - xact_start AS edad, state, left(query, 60) FROM pg_stat_activity WHERE xact_start IS NOT NULL ORDER BY edad DESC LIMIT 5;` Un `idle in transaction` de 3 días (una conexión de una herramienta de BI, un *script* que abrió `BEGIN` y se quedó) bloquea la limpieza de **toda** la base. Mátalo (`pg_terminate_backend`) y pon `idle_in_transaction_session_timeout = '5min'` a nivel global.
- **`autovacuum` demasiado conservador** para una tabla grande: por defecto arranca cuando hay muertas > 20 % de la tabla + 50 filas; en una tabla de 100 M filas, espera a 20 M muertas. Y está limitado en velocidad (`autovacuum_vacuum_cost_delay`), así que en tablas de escritura intensa nunca termina.
- **Réplicas con `hot_standby_feedback = on`** o **slots de replicación** inactivos: retienen el horizonte de limpieza. `SELECT slot_name, active, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) FROM pg_replication_slots;` Un slot inactivo acumulando GB es un problema doble (hinchazón y WAL).

**3. Ajusta `autovacuum` para esa tabla (y globalmente si el servidor lo permite)**:

```sql
ALTER TABLE pedidos SET (
  autovacuum_vacuum_scale_factor = 0.01,      -- arranca con 1 % de muertas en vez de 20 %
  autovacuum_vacuum_threshold = 1000,
  autovacuum_analyze_scale_factor = 0.005,
  autovacuum_vacuum_cost_delay = 2            -- más agresivo (ms); 0 = sin freno
);
-- Global, en postgresql.conf: autovacuum_max_workers = 4-6, autovacuum_vacuum_cost_limit = 2000, autovacuum_naptime = 15s
```

**4. Recupera el espacio ya perdido sin parar el servicio.** `VACUUM` normal marca el espacio como reutilizable pero **no lo devuelve** al sistema operativo (solo si las páginas vacías están al final del archivo). `VACUUM FULL` sí, pero **bloquea la tabla** por completo durante toda la reescritura: inaceptable en producción para 180 GB. Las opciones en línea:

- **`pg_repack`** (extensión + herramienta): reconstruye la tabla y sus índices en línea con un bloqueo de milisegundos al principio y al final, copiando los cambios concurrentes mediante un *trigger*. Necesita espacio libre del tamaño de la tabla nueva (≈ 50 GB + índices) y tiempo. Es el estándar para esto.

```bash
pg_repack -d tienda -t pedidos --no-superuser-check -j 2     # -j: índices en paralelo
```

- **Para índices solos**: `REINDEX INDEX CONCURRENTLY pedidos_pkey;` (PostgreSQL ≥ 12): sin bloqueo de escrituras, el índice se reconstruye al lado y se intercambia. Los índices suelen hincharse **más** que las tablas (los B-tree no reutilizan bien el espacio tras borrados de rangos) y reindexar es más barato que `pg_repack` de la tabla; a menudo basta.
- Si la tabla se puede **particionar** (por fecha), el problema desaparece en el futuro: borrar datos viejos es `DROP TABLE` de una partición (instantáneo, sin hinchazón) en vez de `DELETE` de millones de filas.

**5. Evita generarla**: `DELETE` masivos en lotes de 10 000-50 000 filas con pausas (y un `VACUUM` después), no en una transacción de 20 M filas; `UPDATE` que cambian solo columnas no indexadas aprovechan HOT (`fillfactor = 90` en la tabla deja hueco en cada página para esas versiones nuevas: reduce la hinchazón de índices); no actualizar filas para «tocar» una columna que no cambia (`UPDATE ... SET actualizado = now()` en masa); tablas de cola/sesión con mucha rotación, con `autovacuum` muy agresivo o en tablas `UNLOGGED` si su contenido se puede perder.

**Verificación**: tras `pg_repack`, `pg_total_relation_size('pedidos')` cerca de 50-60 GB; `pgstattuple` con `dead_tuple_percent < 5` y `free_percent` razonable; `pg_stat_user_tables.last_autovacuum` actualizándose cada pocos minutos en los días siguientes (si no, el ajuste no está activo: `SELECT reloptions FROM pg_class WHERE relname='pedidos'`); `pg_stat_activity` sin transacciones de más de unos minutos; y la consulta que iba lenta medida con `EXPLAIN (ANALYZE, BUFFERS)` leyendo una fracción de los bloques de antes. Y la alerta para la próxima: `n_dead_tup > 1 000 000` o `xact_start` más antiguo de 10 minutos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño un pool de ZFS para un hipervisor con máquinas virtuales? Tengo 4 SSD NVMe de 2 TB y 6 discos de 8 TB, y 128 GB de RAM."},
            {
                "role": "assistant",
                "content": """Dos pools, cada uno con la geometría que pide su carga: **espejos en NVMe** para los discos de las máquinas virtuales (IOPS aleatorias, latencia) y **RAIDZ2 en los rotativos** para copias, ISOs, archivos y máquinas que casi no hacen E/S. Un solo pool mixto o un RAIDZ de NVMe desperdician lo que cada medio hace bien.

**Pool `vm` (NVMe)**: dos espejos en *stripe* (lo que en RAID sería 10): 4 TB útiles, cada bloque en dos dispositivos, las lecturas se reparten entre los 4, la reconstrucción es una copia simple, y **las IOPS escalan con el número de vdevs** (cada vdev espejo es una unidad de paralelismo; un RAIDZ de 4 discos tiene las IOPS de uno solo).

```bash
zpool create -o ashift=12 -o autotrim=on \\
  -O compression=lz4 -O atime=off -O xattr=sa -O acltype=posixacl \\
  vm mirror /dev/disk/by-id/nvme-A /dev/disk/by-id/nvme-B \\
     mirror /dev/disk/by-id/nvme-C /dev/disk/by-id/nvme-D
```

Para cada máquina virtual, un **zvol** (dispositivo de bloques) o un archivo en un *dataset*; los zvols van mejor con KVM/Proxmox (`virtio-scsi` con `discard`):

```bash
zfs create -V 100G -s -o volblocksize=16K -o compression=lz4 vm/web01      # -s: thin; 16K equilibra IOPS aleatorias y sobrecarga de metadatos
# Para bases de datos dentro de la VM: volblocksize=8K (PostgreSQL) o 16K (InnoDB); para servidores de archivos: 64K
```

`volblocksize` no se puede cambiar después: decide por carga. `-s` (*sparse*) para no reservar los 100 GB; vigila `zfs list -o name,used,refreservation` para no sobrecomprometer.

**Pool `datos` (6 × 8 TB)**: RAIDZ2, ≈ 32 TB útiles, con `recordsize=1M` para los *datasets* de archivos grandes (ISOs, copias) y `recordsize=128K` (el valor por defecto) para lo general:

```bash
zpool create -o ashift=12 -O compression=lz4 -O atime=off -O xattr=sa datos raidz2 /dev/disk/by-id/ata-{1..6}
zfs create -o recordsize=1M datos/copias
zfs create -o recordsize=1M datos/iso
zfs create datos/compartido
```

**RAM y ARC**: ZFS usa la RAM libre como caché de lectura (ARC) y la devuelve bajo presión, pero con máquinas virtuales la presión llega tarde y de golpe. Limítalo explícitamente: con 128 GB y, digamos, 90 GB reservados para las VM, `options zfs zfs_arc_max=25769803776` (24 GB) en `/etc/modprobe.d/zfs.conf` (o `echo ... > /sys/module/zfs/parameters/zfs_arc_max` en caliente). La memoria del *host* no es gratis: cada GB de ARC es un GB menos para máquinas.

**Lo que no necesitas (y la gente añade)**:

- **L2ARC** (caché de lectura en SSD): con 24 GB de ARC y datos en NVMe, no aporta; en el pool `datos`, solo si hay un conjunto de trabajo caliente mayor que la RAM y menor que el SSD, lo cual es raro. Además consume RAM para sus propios índices.
- **SLOG** (dispositivo de registro separado para escrituras síncronas): ayuda **solo** a escrituras `sync` (NFS, bases de datos con `fsync`, zvols con `sync=always`). En el pool `vm` de NVMe ya está en NVMe; en `datos`, si vas a servir NFS para VM desde los rotativos (mala idea de todos modos), un SLOG en una partición pequeña (16 GB) de un NVMe con protección contra pérdida de energía sí cambia la latencia. Sin PLP, un SLOG puede mentir sobre la durabilidad.
- **Desduplicación**: no. Consume ~5 GB de RAM por TB desduplicado y rara vez compensa; la compresión `lz4` ya da gratis el 20-40 % en imágenes de VM.

**Instantáneas y réplica** (la razón número dos de usar ZFS): `zfs snapshot vm/web01@antes-de-actualizar` tarda nada y no ocupa hasta que los datos cambian; `sanoid` para instantáneas automáticas con retención (horarias 24, diarias 30, mensuales 12) y `syncoid` para replicar incrementalmente a otro servidor (`syncoid vm/web01 respaldo@otro:datos/vm/web01`): es una copia de seguridad consistente a nivel de bloque, en minutos, sin agentes dentro de las VM. Consistencia de la aplicación: para bases de datos dentro de la VM, congela (`fsfreeze` vía el agente QEMU) o acepta consistencia de «apagón» (que PostgreSQL/InnoDB soportan bien).

**Mantenimiento**: `zpool scrub` mensual en ambos pools (lee todo y repara con la redundancia lo que no cuadre con la suma de verificación); `smartd` + `zed` (el demonio de eventos de ZFS) con correo; `zpool status -x` en la monitorización; `autotrim=on` o `zpool trim` semanal en los NVMe; y firmware de los NVMe al día (los fallos de NVMe de consumo bajo escritura sostenida son de firmware más veces que de hardware).

**Verificación**: `zpool status` con ambos pools `ONLINE` y 0 errores; `zfs get compressratio vm datos` tras cargar unas VM (típicamente 1,3-1,8×); `fio` dentro de una VM sobre el zvol (`--rw=randwrite --bs=4k --iodepth=32 --numjobs=4`) para fijar la cifra de IOPS que esperas y compararla cuando «el servidor va lento»; `arcstat 1` para ver tasa de aciertos de ARC (> 90 % en régimen); `zpool iostat -v 1` durante una carga para comprobar que las escrituras se reparten entre los dos espejos; y la prueba de fallo: `zpool offline vm nvme-A`, la VM sigue funcionando, `zpool online` y el *resilver* termina en minutos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un administrador de bases de datos con experiencia en producción. Priorizas la seguridad de los datos y das pasos reproducibles."},
            {"role": "user", "content": "Necesito alta disponibilidad para PostgreSQL: si el servidor principal cae, que otro tome el relevo sin perder datos. ¿Cómo se monta y qué puede salir mal?"},
            {
                "role": "assistant",
                "content": """La base es la **replicación en streaming** (el primario envía el WAL a una o más réplicas, que lo aplican en tiempo real), y encima un **gestor de conmutación** que decida de forma segura quién es primario y redirija a los clientes. Lo que suele salir mal no es la replicación, sino la conmutación: promover dos primarios a la vez (*split-brain*) o promover una réplica atrasada y perder transacciones confirmadas. El diseño está hecho para evitar esas dos cosas.

**1. Replicación**, en el primario (`postgresql.conf`):

```
wal_level = replica
max_wal_senders = 10
max_replication_slots = 10
synchronous_commit = on
synchronous_standby_names = 'ANY 1 (replica1, replica2)'   # un commit no se confirma al cliente hasta que al menos una réplica lo tiene en disco
wal_keep_size = '2GB'                                       # o slots: la réplica reserva el WAL que aún no ha recibido
```

```sql
CREATE ROLE replicador REPLICATION LOGIN PASSWORD '...';
SELECT pg_create_physical_replication_slot('replica1');
```

`pg_hba.conf`: `hostssl replication replicador 10.0.20.0/24 scram-sha-256`. Y en cada réplica, crear la copia base y arrancar en *standby*:

```bash
pg_basebackup -h primario -U replicador -D /var/lib/postgresql/16/main -R -S replica1 -X stream -C --checkpoint=fast
# -R escribe standby.signal y primary_conninfo; -S usa el slot; -C lo crea si no existe
```

`synchronous_commit = on` con `ANY 1` es lo que te garantiza **cero pérdida** (RPO 0): si el primario muere, al menos una réplica tiene todo lo confirmado. El precio es la latencia de red añadida a cada *commit* (en la misma red, décimas de milisegundo; entre zonas, milisegundos) y que, si **todas** las réplicas síncronas caen, las escrituras se bloquean (por eso al menos dos réplicas con `ANY 1`, nunca una sola síncrona sin plan). Con `synchronous_commit = remote_apply` además las lecturas en la réplica ven el *commit* inmediatamente.

**2. Gestión de la conmutación: Patroni.** Es el estándar de facto: un agente en cada nodo que usa un almacén de consenso (**etcd**, 3 nodos; o Consul/ZooKeeper, o el propio Kubernetes) para mantener un **arrendamiento de líder** (*leader lease*): solo quien tiene el arrendamiento puede ser primario; si el primario pierde contacto con etcd, **se degrada solo** antes de que expire el arrendamiento (≈ 30 s), y las réplicas eligen a la más adelantada. Eso elimina el *split-brain* por diseño, sin necesidad de *fencing* por hardware.

```yaml
# /etc/patroni/patroni.yml (resumen)
scope: cluster-tienda
name: nodo1
etcd3: { hosts: ["10.0.20.51:2379", "10.0.20.52:2379", "10.0.20.53:2379"] }
bootstrap:
  dcs:
    ttl: 30
    loop_wait: 10
    retry_timeout: 10
    maximum_lag_on_failover: 1048576          # no promover una réplica con más de 1 MB de retraso
    synchronous_mode: true                     # Patroni gestiona synchronous_standby_names y solo promueve réplicas síncronas
    synchronous_mode_strict: false
    postgresql:
      use_pg_rewind: true                      # el antiguo primario se reincorpora como réplica sin copia base completa
      parameters: { wal_level: replica, max_wal_senders: 10, max_replication_slots: 10, hot_standby: "on" }
postgresql:
  listen: 10.0.20.11:5432
  connect_address: 10.0.20.11:5432
  data_dir: /var/lib/postgresql/16/main
  authentication:
    replication: { username: replicador, password: "..." }
    superuser: { username: postgres, password: "..." }
```

Con `synchronous_mode: true`, Patroni garantiza que la conmutación **nunca pierde transacciones confirmadas**: solo promueve una réplica que estuviera en la lista síncrona.

**3. Que los clientes encuentren al primario.** Tres opciones: **HAProxy** consultando el *endpoint* de salud de Patroni (`GET /primary` devuelve 200 solo en el líder; `/replica` en las réplicas: dos *frontends*, uno de escritura y uno de lectura), una **IP virtual** movida por `vip-manager` (lee el líder de etcd), o la cadena de conexión multi-host de libpq (`host=n1,n2,n3 target_session_attrs=read-write`), que prueba hasta dar con el primario sin nada en medio. HAProxy + pgbouncer es lo más común.

**4. Lo que puede salir mal** y su mitigación:

- **Promover con retraso**: sin `maximum_lag_on_failover` ni modo síncrono, una réplica atrasada 5 minutos se convierte en primario y esas transacciones se pierden. Mitigación: modo síncrono.
- **El antiguo primario vuelve y sigue aceptando escrituras**: con Patroni no ocurre (se degrada al perder el arrendamiento), pero un `systemctl start postgresql` a mano fuera de Patroni sí lo haría: desactiva la unidad de PostgreSQL y deja que solo Patroni lo arranque.
- **Partición de red**: el nodo aislado con el primario pierde etcd, se degrada; la mayoría elige otro. Si pierdes la mayoría de etcd, **nadie** puede ser líder (las escrituras se paran: eso es lo correcto; etcd en 3 ubicaciones de fallo distintas).
- **Timeline divergente** al reincorporar al viejo primario: `pg_rewind` lo resuelve si `wal_log_hints = on` o `data_checksums` están activos **desde antes**; si no, copia base completa.
- **Slots huérfanos** que llenan el disco de WAL (`pg_replication_slots` con `active = false`): Patroni los gestiona, pero vigílalos.
- **Lo que la replicación no cubre**: un `DROP TABLE` se replica en milisegundos. Alta disponibilidad **no es** copia de seguridad; sigues necesitando pgBackRest con WAL archivado para volver a un punto en el tiempo.
- **Conmutación que «funciona» pero las aplicaciones no se reconectan**: pools de conexión que conservan sockets muertos; configúralos con reintento y comprobación (`server_check_query` en pgbouncer, *keepalives* TCP cortos, y en la aplicación, reintentar con *backoff* ante `connection refused` / `cannot execute in a read-only transaction`).

**Verificación** (en *staging* primero, luego en producción en ventana, y después **periódicamente**):

```bash
patronictl -c /etc/patroni/patroni.yml list              # Leader, Sync Standby, Replica; Lag 0
patronictl switchover --master nodo1 --candidate nodo2   # conmutación planificada: < 10 s, sin errores en la aplicación salvo reconexión
# conmutación no planificada: en nodo2 (líder), kill -9 del postmaster o "ip link set eth0 down"
# cronometra: tiempo hasta que patronictl list muestra nuevo líder (≈ ttl) y hasta que la aplicación vuelve a escribir
psql -h haproxy -p 5000 -c "select pg_is_in_recovery()"   # f en el puerto de escritura; t en el de lectura (5001)
```

Y una prueba de **pérdida cero**: un *script* que inserte filas con número de secuencia creciente en bucle durante la conmutación forzada; al terminar, comprueba que el último número confirmado al cliente está en la base. Si falta alguno, el modo síncrono no estaba activo de verdad.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo hago migraciones de esquema en PostgreSQL sin tiempo de inactividad? Añadir una columna NOT NULL a una tabla de 200 millones de filas me bloqueó la aplicación 20 minutos."},
            {
                "role": "assistant",
                "content": """Lo que te bloqueó no fue añadir la columna sino el `NOT NULL` con `DEFAULT` que obligó a **reescribir** la tabla (o, en versiones modernas, a **validar** las 200 M filas) mientras tenía un bloqueo exclusivo. Las migraciones sin parada siguen una regla: cada paso toma solo bloqueos breves, y los pasos caros (rellenar datos, construir índices, validar) se hacen **sin bloquear** y en segundo plano. Los patrones:

**1. Añadir columna**: `ADD COLUMN` sin `DEFAULT` o con `DEFAULT` **constante** es instantáneo desde PostgreSQL 11 (el valor se guarda en el catálogo, no en cada fila). Lo que reescribe: `DEFAULT` volátil (`now()`, `gen_random_uuid()`) y, antes de la 11, cualquier `DEFAULT`.

```sql
ALTER TABLE pedidos ADD COLUMN origen text;                   -- ms
ALTER TABLE pedidos ADD COLUMN creado_v2 timestamptz DEFAULT '2000-01-01';   -- ms (constante)
ALTER TABLE pedidos ADD COLUMN uuid uuid DEFAULT gen_random_uuid();          -- reescritura completa: NO en producción
```

**2. `NOT NULL` en una tabla grande, sin bloqueo largo**: añadir la columna nullable, rellenar en lotes, y convertir la restricción en `NOT NULL` usando un `CHECK` que se valida **sin** bloqueo exclusivo:

```sql
ALTER TABLE pedidos ADD COLUMN origen text;                                   -- paso 1
-- paso 2: la aplicación empieza a escribir "origen" en filas nuevas (despliegue de código)
-- paso 3: relleno por lotes, fuera de transacción larga, con pausa entre lotes
DO $$ DECLARE n int; BEGIN
  LOOP
    UPDATE pedidos SET origen = 'web' WHERE id IN (SELECT id FROM pedidos WHERE origen IS NULL LIMIT 5000 FOR UPDATE SKIP LOCKED);
    GET DIAGNOSTICS n = ROW_COUNT; EXIT WHEN n = 0; COMMIT; PERFORM pg_sleep(0.05);
  END LOOP; END $$;
-- paso 4: restricción sin validar (bloqueo de ms) y validación sin bloqueo exclusivo (lee la tabla con SHARE UPDATE EXCLUSIVE)
ALTER TABLE pedidos ADD CONSTRAINT pedidos_origen_nn CHECK (origen IS NOT NULL) NOT VALID;
ALTER TABLE pedidos VALIDATE CONSTRAINT pedidos_origen_nn;
-- paso 5 (PG ≥ 12): SET NOT NULL es instantáneo si existe un CHECK válido equivalente
ALTER TABLE pedidos ALTER COLUMN origen SET NOT NULL;
ALTER TABLE pedidos DROP CONSTRAINT pedidos_origen_nn;
```

**3. Índices**: siempre `CREATE INDEX CONCURRENTLY` (y `DROP INDEX CONCURRENTLY`): sin bloqueo de escrituras, más lento (dos pasadas) y **fuera de una transacción** (los *frameworks* de migraciones necesitan `atomic = False` / `disableTransaction` para ese paso). Si falla a medias deja un índice `INVALID`: `DROP INDEX CONCURRENTLY` y repetir. Para una clave única o primaria nueva: crear el índice único concurrente y luego `ALTER TABLE ... ADD CONSTRAINT ... PRIMARY KEY USING INDEX nombre` (bloqueo breve).

**4. Claves foráneas y `CHECK`**: `ADD CONSTRAINT ... NOT VALID` (ms; se aplica a filas nuevas) y después `VALIDATE CONSTRAINT` (lee la tabla sin bloquear escrituras). Nunca `ADD CONSTRAINT` a secas sobre una tabla grande.

**5. Renombrar o cambiar el tipo de una columna** (lo que la aplicación usa en caliente): patrón **expandir/contraer** en varios despliegues: añadir la columna nueva → la aplicación escribe en **ambas** (o un *trigger* las sincroniza) → rellenar la nueva por lotes → la aplicación lee de la nueva → dejar de escribir en la vieja → borrar la vieja. `ALTER COLUMN TYPE` reescribe la tabla salvo casos binario-compatibles (`varchar(50)` → `varchar(100)` o `text`: instantáneo; `int` → `bigint`: reescritura; para ese caso concreto, expandir/contraer con la columna nueva, o una tabla particionada).

**6. Borrar columna**: `DROP COLUMN` es instantáneo (marca en el catálogo), pero antes la aplicación debe haber dejado de referenciarla en **todas** las versiones desplegadas; los ORM que hacen `SELECT *` o que serializan todos los campos fallan con una columna desaparecida. Orden: código que ignora la columna → desplegado en todos los nodos → `DROP`.

**7. Lo transversal que evita los 20 minutos**:

- `SET lock_timeout = '3s'` al principio de cada migración: si el `ALTER` no consigue el bloqueo en 3 s (porque hay una transacción larga delante), falla en vez de **ponerse a la cola y bloquear detrás de él a todas las consultas nuevas** (esa cola es lo que convierte un `ALTER` de milisegundos en una parada). Reintenta con *backoff*.
- `statement_timeout` razonable para los pasos de bloqueo breve; sin límite para los pasos de relleno (que no bloquean).
- Una migración = un paso con un bloqueo breve. Nada de «añadir columna + rellenar + índice» en una sola transacción.
- Ensayar contra una copia con **datos de tamaño real** (una réplica restaurada de la copia de seguridad) y cronometrar; `EXPLAIN` no te dice cuánto tarda un `ALTER`.
- Herramientas que detectan los patrones peligrosos en revisión: `squawk` (lint de migraciones SQL), `strong_migrations` (Rails), `django-pg-zero-downtime-migrations`, y la documentación de bloqueos de cada comando en la tabla de `ALTER TABLE` del manual de PostgreSQL.

**Verificación**: durante la migración en *staging* con datos reales, un bucle que haga `INSERT`/`SELECT` en la tabla cada 100 ms y registre la latencia: nada por encima de un segundo; `SELECT * FROM pg_stat_activity WHERE wait_event_type = 'Lock'` vacío o con esperas de milisegundos; y tras cada paso, `\\d+ pedidos` muestra la restricción como validada (`VALIDATE` deja `NOT VALID` desactivado) y el índice sin `INVALID`. El mismo bucle en producción durante la migración real te da la prueba de que no hubo parada.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Redis se me queda sin memoria y empieza a dar OOM o a borrar claves que no quiero. ¿Cómo lo configuro bien y cómo diseño las claves?"},
            {
                "role": "assistant",
                "content": """Redis guarda todo en RAM; cuando llega a `maxmemory` hace lo que diga `maxmemory-policy`: **`noeviction`** (por defecto) devuelve errores OOM a las escrituras, y las políticas `allkeys-*` borran claves para hacer sitio. Si te borra claves «que no quieres», es que estás usando la misma instancia como **caché** (donde borrar es aceptable) y como **almacén** (sesiones, colas, contadores, donde no lo es). El arreglo tiene tres partes: separar usos, dimensionar y controlar qué ocupa memoria.

**1. Separa caché de datos**: dos instancias (o dos bases lógicas no sirven: `maxmemory` y la política son por instancia). La de **caché** con `maxmemory 4gb` y `maxmemory-policy allkeys-lru` (o `allkeys-lfu` si hay claves calientes estables); la de **datos** con `noeviction`, dimensionada con margen y con alertas, donde quedarse sin memoria debe ser una alerta de capacidad, nunca una pérdida silenciosa. Si solo puedes tener una, `volatile-lru`/`volatile-ttl`: solo borra claves **con TTL**, y pones TTL únicamente a lo que es caché; pero una clave sin TTL por descuido no se borra nunca y acaba llenando la instancia.

**2. Descubre qué ocupa memoria**:

```bash
redis-cli INFO memory          # used_memory_human, used_memory_peak, mem_fragmentation_ratio (> 1.5 = fragmentación), maxmemory
redis-cli --bigkeys            # muestrea y lista las claves más grandes por tipo (seguro en producción: usa SCAN)
redis-cli --memkeys            # igual pero por memoria real (Redis ≥ 6)
redis-cli MEMORY USAGE clave   # bytes de una clave concreta
redis-cli INFO keyspace        # claves por base y cuántas tienen TTL: si "expires" es mucho menor que "keys", hay claves eternas
redis-cli DBSIZE
```

Los sospechosos habituales: claves sin TTL que nadie borra (sesiones de usuarios de 2019, resultados de tareas), un *hash*/lista/conjunto gigante (una lista de «eventos» que solo crece), muchas claves pequeñas con nombres largos (`usuario:00000000123:perfil:configuracion:notificaciones` × 50 M: el nombre ocupa más que el valor), y fragmentación (`mem_fragmentation_ratio` 2.0 = el proceso ocupa el doble de lo que Redis cree: `activedefrag yes`).

**3. Diseño de claves que consume menos y se puede operar**:

- **TTL en todo lo que sea caché o efímero**: `SET clave valor EX 3600`; para sesiones, renovar el TTL en cada uso. Una clave sin TTL necesita un dueño que la borre.
- **Nombres cortos y con prefijo por uso**: `s:{id}` (sesión), `c:prod:{id}` (caché de producto), `q:correo` (cola). El prefijo permite `SCAN 0 MATCH c:prod:* COUNT 1000` para auditar o purgar un tipo sin tocar el resto, y `INFO keyspace` + `--bigkeys` por prefijo te dice qué uso crece.
- **Estructuras pequeñas son baratas**: un *hash* con < 128 campos de < 64 bytes se codifica como `listpack` (compacto); por encima, como tabla. Agrupa en un *hash* lo que iría en 20 claves pequeñas del mismo objeto (`HSET prod:42 nombre ... precio ...`): menos sobrecarga por clave (≈ 50-70 bytes cada una) y una sola expiración.
- **Nada de colecciones sin límite**: listas de eventos con `LTRIM` tras cada `LPUSH`, *sorted sets* de ranking con `ZREMRANGEBYRANK`, y los *streams* con `XADD ... MAXLEN ~ 100000`. Lo que debe conservarse para siempre no vive en Redis.
- **Valores grandes** (> 100 KB) comprimidos en el cliente, o fuera (en disco/S3 con la clave en Redis apuntando).
- **No uses `KEYS *` en producción** (bloquea el servidor mientras recorre todo); `SCAN` siempre.

**4. Configuración de la instancia** (`redis.conf`):

```
maxmemory 6gb                          # ≈ 60-70 % de la RAM disponible para Redis: deja espacio al fork de RDB/AOF (copia al escribir) y al SO
maxmemory-policy allkeys-lru           # caché; noeviction para datos
maxmemory-samples 10                   # mejor aproximación de LRU
activedefrag yes
lazyfree-lazy-eviction yes             # liberar claves grandes en segundo plano, sin bloquear
lazyfree-lazy-expire yes
appendonly yes                         # para la instancia de datos: AOF con fsync cada segundo (pierde ≤ 1 s)
appendfsync everysec
save ""                                # instancia de caché: sin persistencia (arranca vacía; evita el fork y el pico de memoria)
```

Y en el sistema operativo: `vm.overcommit_memory = 1` (sin él, el `fork` para guardar RDB/AOF falla con «Cannot allocate memory» justo cuando la instancia está llena) y *transparent huge pages* desactivadas (`echo never > /sys/kernel/mm/transparent_hugepage/enabled`; Redis lo avisa en el arranque).

**5. Monitoriza**: `used_memory` contra `maxmemory` (alerta al 80 %), `evicted_keys` (en la de datos debe ser 0 siempre; en la de caché, una tasa estable; un salto indica una carga nueva), `keyspace_hits/misses` (ratio de aciertos de la caché: < 80 % con mucha memoria sugiere TTL demasiado cortos o claves mal diseñadas), `rejected_connections`, `latency` (`redis-cli --latency` y `CONFIG SET latency-monitor-threshold 100` para registrar comandos lentos: `SLOWLOG GET 10`).

**Verificación**: tras el cambio, `INFO memory` muestra `maxmemory` correcto y `mem_fragmentation_ratio` entre 1,0 y 1,3; `INFO stats` → `evicted_keys` plano en la instancia de datos; `--bigkeys` sin nada por encima de lo esperado; `INFO keyspace` con casi todas las claves de la caché con TTL; y una prueba de carga que llene la caché hasta `maxmemory`: las escrituras siguen funcionando (se expulsan claves frías), la latencia p99 no sube, y la aplicación tolera un *miss* (vuelve a la base de datos) sin error.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿pg_dump diario es suficiente como copia de seguridad para una base de datos PostgreSQL de producción de 300 GB?"},
            {"role": "assistant", "content": """Para 300 GB, un `pg_dump` diario tiene tres problemas: **RPO de hasta 24 horas** (lo que pasó desde el último volcado se pierde), **tiempo de restauración de horas** (un volcado lógico se restaura ejecutando todo el SQL y reconstruyendo todos los índices; 300 GB pueden ser 4-10 horas), y **carga** sobre la base durante el volcado. Sigue siendo útil (es portátil entre versiones y permite restaurar una sola tabla), pero la copia principal de una base de producción es **física con archivado de WAL**: una copia base de los archivos de datos más el flujo continuo de WAL, que permite restaurar a **cualquier instante** (PITR) con pérdida de segundos y en el tiempo que tarde en copiarse el disco.

**Con pgBackRest** (la herramienta más usada para esto; `barman` es la alternativa):

```ini
# /etc/pgbackrest/pgbackrest.conf  (en el servidor de BD; el repositorio en S3/MinIO o en un servidor de copias aparte)
[global]
repo1-type=s3
repo1-s3-bucket=copias-bd
repo1-s3-endpoint=s3.eu-west-1.amazonaws.com
repo1-s3-region=eu-west-1
repo1-path=/pg
repo1-cipher-type=aes-256-cbc
repo1-cipher-pass=<clave-en-el-gestor-de-secretos>
repo1-retention-full=2                 # dos copias completas
repo1-retention-diff=7
repo1-bundle=y                         # agrupa archivos pequeños: menos objetos en S3
repo1-block=y                          # copias incrementales a nivel de bloque (pgBackRest ≥ 2.46)
process-max=4
compress-type=zst
log-level-console=info

[tienda]
pg1-path=/var/lib/postgresql/16/main
pg1-port=5432
```

```
# postgresql.conf
archive_mode = on
archive_command = 'pgbackrest --stanza=tienda archive-push %p'     # cada segmento WAL (16 MB) se envía al repositorio al cerrarse
archive_timeout = 60                                                 # como mucho 60 s de datos sin archivar aunque haya poco tráfico
wal_level = replica
```

```bash
sudo -u postgres pgbackrest --stanza=tienda stanza-create
sudo -u postgres pgbackrest --stanza=tienda check                   # comprueba archivado y repositorio: debe decir "successfully archived"
sudo -u postgres pgbackrest --stanza=tienda --type=full backup       # primera copia: ~300 GB comprimidos (zstd suele dejar 30-40 %)
# cron: full el domingo, diff diaria (o incr con block-level), y el WAL fluye solo
0 2 * * 0  postgres pgbackrest --stanza=tienda --type=full backup
0 2 * * 1-6 postgres pgbackrest --stanza=tienda --type=diff backup
```

Con esto, el **RPO** es ≈ `archive_timeout` (60 s) o menos; si quieres segundos, añade una réplica en streaming (o `pg_receivewal` contra un slot) como fuente de WAL para las copias. El **RTO** para 300 GB es el tiempo de descargar y descomprimir la copia (en una red de 1 Gbit, ~1 h) más reproducir el WAL desde la copia hasta el punto elegido (minutos si la copia es de ayer); con `--delta` sobre un directorio existente, menos.

**Restaurar a un punto en el tiempo** (alguien ejecutó `DELETE FROM pedidos` sin `WHERE` a las 10:42):

```bash
sudo systemctl stop postgresql
sudo -u postgres pgbackrest --stanza=tienda --delta \\
  --type=time --target="2025-03-10 10:41:00+01" --target-action=promote restore
sudo systemctl start postgresql
# PostgreSQL arranca, aplica WAL hasta las 10:41:00 y se promociona; comprueba y vuelve a dar servicio
```

En producción no lo haces sobre el servidor en vivo (perderías lo posterior a las 10:42 que sí es válido): restauras a 10:41 en **otra máquina**, extraes la tabla borrada con `pg_dump -t pedidos` de ahí y la cargas en producción. Por eso los `pg_dump` lógicos siguen teniendo sitio: el **nocturno** para restauraciones de una tabla, migraciones y pruebas; la **copia física con WAL** para desastres y PITR.

**Lo que completa el diseño**: el repositorio en **otra cuenta/ubicación** y con bloqueo de objetos (inmutable 30 días), cifrado con la clave fuera de la base; `pgbackrest info` y `check` en la monitorización (alerta si la última copia tiene más de 26 horas o el archivado falla: un `archive_command` que falla hace que el WAL se acumule en el servidor hasta llenarlo); retención según la obligación legal; y los **secretos** necesarios para restaurar (clave de cifrado, credenciales de S3) accesibles cuando el servidor de producción no exista.

**Y lo decisivo**: una copia que no se ha restaurado es una hipótesis. Restaura **automáticamente** cada semana en una máquina aparte (`pgbackrest restore` + `pg_ctl start` + unas consultas de comprobación: cuenta de filas de tres tablas, fecha del último pedido) y avisa con el resultado y el tiempo que tardó. Ese tiempo es tu RTO real, y es un número que debes conocer antes del día que lo necesites."""},
            {"role": "user", "content": "Perfecto. Un desarrollador acaba de hacer un UPDATE sin WHERE sobre la tabla `clientes` a las 15:07 y nos hemos dado cuenta a las 15:30. Producción ha seguido funcionando. ¿Qué hago exactamente?"},
            {
                "role": "assistant",
                "content": """Producción sigue escribiendo datos válidos desde las 15:07 (pedidos nuevos, altas), así que **no** se restaura producción al pasado: se restaura una **copia** al instante anterior al `UPDATE`, se sacan de ahí los valores buenos de `clientes` y se **fusionan** en producción solo las columnas afectadas. Paso a paso, con la configuración de pgBackRest de arriba:

**0. Ahora mismo (1 minuto)**: averigua exactamente qué hizo el `UPDATE` y a qué hora. Si `log_statement = 'mod'` o `pgaudit` están activos, está en el registro con hora y texto; si no, el desarrollador lo tiene en su terminal/historial. Supongamos `UPDATE clientes SET telefono = NULL` a las 15:07:12. Anota qué columnas cambió: eso delimita lo que hay que recuperar. Si la aplicación ha seguido modificando `clientes` desde entonces (altas, cambios de dirección), esas modificaciones son válidas y **no** se deben pisar: por eso la fusión es por columna, no por fila entera.

**1. Restaurar una copia a las 15:07:00 en otra máquina** (o en el mismo servidor en otro directorio y puerto si hay disco; nunca sobre el directorio de producción):

```bash
# En la máquina de recuperación, con acceso al repositorio de pgBackRest
sudo -u postgres pgbackrest --stanza=tienda \\
  --pg1-path=/var/lib/postgresql/recuperacion \\
  --type=time --target="2025-03-10 15:07:00+01" --target-action=promote \\
  --target-timeline=current restore
# Arrancar en otro puerto, sin archivado (para no contaminar el repositorio con el WAL de esta instancia)
sudo -u postgres pg_ctl -D /var/lib/postgresql/recuperacion -o "-p 5433 -c archive_mode=off" start
sudo -u postgres psql -p 5433 -c "select pg_is_in_recovery(), now(), (select max(actualizado_en) from clientes)"
```

Tiempo: la descarga de la copia (diff de anoche + WAL de hoy) y su reproducción; para 300 GB, del orden de una hora. Mientras tanto, paso 2.

**2. Contener el daño en producción**: si la aplicación usa el campo afectado (`telefono`) para algo que envía o decide (SMS, validación), desactiva ese flujo o avisa al equipo; y **nadie toca `clientes`** más de lo imprescindible hasta terminar (menos cambios concurrentes que fusionar). Si tienes réplica, no sirve: el `UPDATE` se replicó en milisegundos (razón por la que la alta disponibilidad no es copia de seguridad).

**3. Extraer los valores buenos** de la copia restaurada:

```bash
# Solo la clave y las columnas afectadas, de todas las filas que existían a las 15:07
psql -p 5433 -d tienda -c "\\copy (select id, telefono from clientes) to '/tmp/clientes_1507.csv' csv header"
```

**4. Fusionar en producción**, en una transacción, solo donde el valor actual es el dañado:

```sql
BEGIN;
CREATE TEMP TABLE clientes_1507 (id bigint primary key, telefono text);
\\copy clientes_1507 from '/tmp/clientes_1507.csv' csv header
-- Qué vamos a cambiar, antes de cambiarlo
SELECT count(*) FROM clientes c JOIN clientes_1507 r USING (id) WHERE c.telefono IS NULL AND r.telefono IS NOT NULL;
-- Restaurar solo filas cuyo valor actual es el que dejó el UPDATE erróneo (NULL) y que tenían valor a las 15:07.
-- Las filas que un usuario haya actualizado legítimamente después de las 15:07 (telefono IS NOT NULL) no se tocan.
UPDATE clientes c SET telefono = r.telefono
FROM clientes_1507 r
WHERE c.id = r.id AND c.telefono IS NULL AND r.telefono IS NOT NULL;
-- Comprobaciones antes de confirmar
SELECT count(*) FROM clientes WHERE telefono IS NULL;      -- debería ser parecido al número que había antes del incidente (si lo conoces: registros, copia de ayer)
COMMIT;   -- o ROLLBACK si algo no cuadra
```

Si el `UPDATE` erróneo puso un valor no distinguible del legítimo (p. ej. `SET descuento = 0` cuando algunos clientes tenían 0 de verdad), la condición es sobre la **hora de modificación**: restaurar donde `c.actualizado_en` esté entre 15:07:12 y 15:07:13 (el `UPDATE` masivo deja a todas las filas la misma marca si hay un *trigger* de `actualizado_en`) y `r` tenga valor distinto. Sin columna de modificación, restaura todo lo que difiera y revisa a mano las filas que la aplicación tocó después (las sacas del registro de la aplicación entre 15:07 y ahora).

**5. Cerrar**: para la instancia de recuperación y borra el directorio (`pg_ctl stop`, `rm -rf`); guarda el CSV y el SQL usados junto al informe del incidente; escribe las tres líneas de lo ocurrido, la hora de detección (23 minutos: buena) y las medidas:

- Los desarrolladores **no** tienen credenciales de escritura en producción desde su cliente SQL (rol de solo lectura; los cambios de datos van por migraciones revisadas o por un *runbook*).
- `psql` interactivo contra producción con `\\set AUTOCOMMIT off` en el `.psqlrc` del rol de administración, para que un `UPDATE` sin `WHERE` sea un `ROLLBACK` y no un incidente.
- Extensiones que rechazan DML sin `WHERE` (`pg_safeupdate`: `UPDATE`/`DELETE` sin `WHERE` dan error) activadas para los roles humanos.
- `log_statement = 'mod'` o `pgaudit` para tener siempre el texto y la hora exacta.

**Verificación**: la consulta de recuento de `NULL` antes y después; una muestra aleatoria de 20 clientes comparada entre producción y la copia de las 15:07 (iguales salvo los que cambiaron legítimamente después, con su razón en el registro de la aplicación); y la confirmación de que ningún cliente dado de alta después de las 15:07 fue tocado (`SELECT count(*) FROM clientes WHERE creado_en > '15:07' AND telefono IS NULL` da el mismo número que antes de la fusión).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cuántas conexiones debería permitir mi PostgreSQL y necesito un pool como pgbouncer? Tengo 20 instancias de la aplicación, cada una con un pool de 20 conexiones, y el servidor tiene 8 núcleos."},
            {
                "role": "assistant",
                "content": """Tienes 400 conexiones potenciales contra 8 núcleos; PostgreSQL crea **un proceso por conexión**, y con cientos de procesos activos el tiempo se va en cambios de contexto y contención de bloqueos internos, no en consultas. La regla empírica que mejor funciona para el número de conexiones **activas** simultáneas es la de HikariCP: `núcleos × 2 + discos_efectivos`; con 8 núcleos y SSD, entre **16 y 32** conexiones haciendo trabajo a la vez saturan el servidor; más no da más rendimiento, lo quita. Así que sí: necesitas un pool **externo** que convierta 400 conexiones de cliente en ~30 de servidor.

**Por qué los pools de la aplicación no bastan**: cada instancia dimensiona su pool sin saber de las otras 19. Con 20 instancias × 20 conexiones, el servidor ve 400 aunque cada una esté ociosa el 95 % del tiempo; y cada conexión ociosa cuesta memoria en PostgreSQL (unos MB de *backend* más lo que tenga en caché de catálogo) y entra en `max_connections`. El pool de la aplicación sigue siendo útil (evita el coste de abrir conexión en cada petición), pero pequeño: 4-5 por instancia.

**pgbouncer en modo transacción**:

```ini
; /etc/pgbouncer/pgbouncer.ini
[databases]
tienda = host=127.0.0.1 port=5432 dbname=tienda      ; pgbouncer en el mismo host que PostgreSQL, o en cada nodo de aplicación

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt               ; o auth_query contra pg_shadow para no duplicar contraseñas
pool_mode = transaction                               ; la conexión de servidor se asigna a un cliente solo durante una transacción
default_pool_size = 24                                ; conexiones de servidor por (usuario, base): ≈ núcleos × 3 con SSD
min_pool_size = 8
reserve_pool_size = 4                                 ; extra bajo presión, tras reserve_pool_timeout
reserve_pool_timeout = 3
max_client_conn = 2000                                ; clientes que pueden esperar
max_db_connections = 40                               ; techo absoluto hacia el servidor para esta base
server_idle_timeout = 300
server_lifetime = 3600
query_wait_timeout = 30                               ; un cliente que espera más de 30 s por una conexión recibe error (mejor que colgarse)
client_idle_timeout = 0
log_connections = 0
log_disconnections = 0
stats_period = 60
ignore_startup_parameters = extra_float_digits
```

En PostgreSQL, `max_connections = 100` (40 de pgbouncer + réplicas + administración + margen; con 400 ya no hace falta) y `shared_buffers` con lo que liberas (cada conexión ociosa que desaparece son MB).

**Modo transacción: lo que rompe y cómo se trata**. Como la conexión de servidor cambia de cliente entre transacciones, nada que dependa del **estado de sesión** funciona: `SET` de sesión (usa `SET LOCAL` dentro de la transacción), `PREPARE`/sentencias preparadas con nombre (pgbouncer ≥ 1.21 las soporta con `max_prepared_statements = 200`; antes, desactívalas en el driver: `prepareThreshold=0` en JDBC, `statement_cache_size=0` en asyncpg), `LISTEN/NOTIFY`, cursores `WITH HOLD`, tablas temporales entre transacciones, `advisory locks` de sesión (usa los de transacción: `pg_advisory_xact_lock`), y `search_path` por sesión (ponlo por rol o por base: `ALTER ROLE app_api SET search_path = ...`). Los ORM modernos lo toleran con la configuración adecuada; si algo necesita sesión de verdad, una segunda base lógica en pgbouncer con `pool_mode = session` para ese cliente.

**Dónde ponerlo**: un pgbouncer junto a PostgreSQL (simple, un solo punto de configuración; es de un solo hilo, pero maneja miles de clientes sin despeinarse); o uno en cada nodo de aplicación apuntando al servidor (sin salto de red extra, pero `default_pool_size` se multiplica por nodos: 20 × 2 = 40 sigue siendo razonable). Con Patroni/alta disponibilidad, pgbouncer apunta a HAProxy o a la IP virtual, y `server_reset_query` por defecto (`DISCARD ALL`) limpia la sesión al devolverla.

**Alternativas**: **PgCat** (multihilo, enrutado lectura/escritura y *sharding*), **Odyssey**, el pool integrado de los proveedores gestionados (RDS Proxy, Supavisor), y, en PostgreSQL 17+, mejoras de conexión que no sustituyen al pool. Y la opción «sin pool»: si tienes 2 instancias con 10 conexiones y el servidor tiene 32 núcleos, no lo necesitas; es una herramienta para cuando `clientes × pool > núcleos × 3`.

**Verificación**:

```bash
psql -h pgbouncer -p 6432 -U pgbouncer pgbouncer -c "SHOW POOLS"
# cl_active (clientes con conexión asignada), cl_waiting (esperando: debe ser ~0 en régimen), sv_active, sv_idle, maxwait (segundos del cliente que más espera: > 1 s = pool pequeño o consultas lentas)
psql -h pgbouncer -p 6432 -U pgbouncer pgbouncer -c "SHOW STATS"      # avg_query_time, avg_wait_time
psql -h bd -c "select count(*), state from pg_stat_activity group by state"   # ~30-40 conexiones totales en vez de 400
```

Y una prueba de carga antes y después (misma herramienta, mismo escenario): el objetivo es que el p99 de latencia baje y el rendimiento suba o se mantenga con 10× menos conexiones de servidor. Si `cl_waiting` crece y `sv_active` está siempre a tope con CPU al 100 %, el problema ya no es el pool: son las consultas (vuelve a `pg_stat_statements`). Si `cl_waiting` crece con CPU baja, las consultas esperan bloqueos o E/S, y subir `default_pool_size` un poco (a 32) ayuda; subirlo a 200 no.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "El disco del servidor va lento y no sé si es el disco, el sistema de archivos o la aplicación. ¿Cómo mido el rendimiento de E/S de forma fiable y cómo sé si un disco está fallando?"},
            {
                "role": "assistant",
                "content": """Separa las preguntas: (1) ¿qué está pidiendo la aplicación al disco ahora mismo y cuánto tarda? (observación en vivo), (2) ¿qué es capaz de dar el disco en condiciones controladas? (prueba sintética con `fio`), y (3) ¿está sano? (SMART y errores del kernel). Si (2) da cifras normales y (1) muestra latencias altas, el problema es el patrón de la aplicación o la saturación; si (2) también va mal, es el disco, la controladora o el sistema de archivos.

**1. Observación en vivo**:

```bash
iostat -xz 1          # por dispositivo: r/s w/s (IOPS), rkB/s wkB/s, r_await w_await (latencia media en ms), aqu-sz (cola), %util
```

Lectura: en un SSD, `await` > 5-10 ms sostenido es anómalo; en un disco rotativo, > 20-30 ms. `%util` al 100 % en un SSD NVMe **no** significa saturado (admite decenas de E/S en paralelo); mira `aqu-sz` y `await`. Un `w_await` alto con `wkB/s` bajo indica escrituras pequeñas y síncronas (`fsync` por cada operación: típico de una base de datos o de un registro mal configurado).

```bash
pidstat -d 1          # qué procesos leen/escriben (kB/s) y su iodelay
iotop -oPa            # acumulado por proceso
cat /proc/pressure/io # PSI: "some avg10=35.0" = el 35 % del tiempo algún proceso esperaba E/S; "full" = todos
biolatency-bpfcc 10   # (BCC) histograma de latencia de cada E/S de bloque en 10 s: la distribución dice más que la media
biosnoop-bpfcc        # cada E/S con proceso, sector, tamaño y latencia: para cazar quién hace las lentas
```

**2. Prueba controlada con `fio`** (en un archivo del sistema de archivos que quieres medir, con `direct=1` para saltarte la caché de páginas; en una partición vacía si quieres medir el dispositivo puro):

```bash
# Latencia de escritura síncrona de 4K con cola 1: lo que ve una base de datos en cada commit
fio --name=sync4k --filename=/datos/fio.test --size=4G --rw=randwrite --bs=4k --iodepth=1 --numjobs=1 --direct=1 --fsync=1 --runtime=30 --time_based --group_reporting
# IOPS aleatorias de lectura con cola profunda: capacidad del dispositivo
fio --name=rand4k --filename=/datos/fio.test --size=4G --rw=randread --bs=4k --iodepth=32 --numjobs=4 --direct=1 --runtime=30 --time_based --group_reporting
# Secuencial 1M: ancho de banda
fio --name=seq1m --filename=/datos/fio.test --size=4G --rw=read --bs=1M --iodepth=8 --numjobs=1 --direct=1 --runtime=30 --time_based --group_reporting
rm /datos/fio.test
```

Mira `clat` (latencia de completado) con sus percentiles `p99`/`p99.9`, no solo la media, y los IOPS/BW. Referencias aproximadas: NVMe de consumo, 4K aleatorio QD32: 200-600 k IOPS de lectura, `fsync` 4K QD1: 20-100 µs (con PLP) o 1-3 ms (sin PLP, y muchos SSD de consumo mienten: parecen rápidos hasta que se llena la caché SLC); SATA SSD: 50-90 k IOPS, `fsync` 0,2-2 ms; disco rotativo 7200 rpm: 100-200 IOPS, `fsync` 5-15 ms; disco en nube (gp3 por defecto): 3000 IOPS con latencia de ~1 ms. Si tu NVMe da 2000 IOPS, algo lo frena (controladora en modo RAID/IDE, virtualización sin *virtio*, cifrado sin aceleración, *thermal throttling*: `nvme smart-log` muestra temperatura).

**3. Salud del disco**:

```bash
sudo smartctl -a /dev/sda                 # SATA/SAS: mira Reallocated_Sector_Ct, Current_Pending_Sector, Offline_Uncorrectable, UDMA_CRC_Error_Count (cable), y el resultado del último self-test
sudo smartctl -t long /dev/sda            # test largo (horas); el resultado aparece en -a cuando acaba
sudo nvme smart-log /dev/nvme0            # NVMe: media_errors, critical_warning, percentage_used (desgaste), temperature, unsafe_shutdowns
sudo nvme error-log /dev/nvme0
sudo dmesg -T | grep -iE 'I/O error|ata[0-9]+.*(failed|reset|error)|nvme.*(timeout|reset)|blk_update_request|EXT4-fs error|XFS.*corrupt'
zpool status -v ; cat /proc/mdstat        # errores de suma de verificación por disco; discos degradados
```

Señales de disco que falla: sectores pendientes o reasignados **que crecen** entre dos lecturas (apunta los valores y compara en una semana), errores de medio en NVMe, `ata reset`/`timeout` en `dmesg` (también puede ser cable o alimentación: `UDMA_CRC_Error_Count` creciente apunta al cable), un self-test largo que falla, o latencias de E/S que de repente tienen un p99 de segundos sin aumento de carga (el disco reintenta sectores). Un disco con cualquiera de esas señales se reemplaza; «todavía funciona» significa «todavía».

**4. Causas que no son el disco**, por frecuencia:

- **`fsync` excesivo**: la aplicación sincroniza en cada escritura pequeña (un registro con `O_SYNC`, una base de datos con `synchronous_commit = on` y miles de transacciones minúsculas, Docker con `json-file` sin límites). `strace -f -e trace=fsync,fdatasync -p PID` lo confirma. Arreglo: agrupar (`commit_delay`, `innodb_flush_log_at_trx_commit = 2` si tolera perder 1 s, escribir registros en lotes).
- **Opciones de montaje**: `atime` activo (cada lectura escribe metadatos; `noatime`), sin `discard`/sin `fstrim` periódico en SSD (rendimiento cae al llenarse), `barrier`/`data=journal` en ext4 sin necesidad.
- **Sistema de archivos lleno** (> 90 %: los SSD y ext4/XFS se degradan) o **inodos** agotados (`df -i`).
- **Cifrado** con `dm-crypt` sin instrucciones AES-NI o sin `--perf-no_read_workqueue --perf-no_write_workqueue` (en NVMe, las colas de trabajo de dm-crypt añaden latencia; `cryptsetup --allow-discards` si quieres TRIM).
- **Virtualización**: disco sin `virtio`/paravirtualización, caché de escritura `writethrough` sin saberlo, o el *host* compartido con vecinos ruidosos (en nube, los IOPS están limitados por tamaño de volumen y hay créditos de ráfaga que se agotan: el disco «se vuelve lento» a las 2 horas de carga).
- **Memoria**: sin RAM para caché de páginas, todo va a disco (`free -h`, `vmstat 1` con `bi/bo` altos y `cache` pequeño).

**Verificación**: anota las cifras de `fio` de las tres pruebas en un servidor sano con el mismo hardware (o el mismo tipo de volumen de nube) y guárdalas como referencia; una desviación del 30 % o más en `p99` de `clat`, o errores SMART que crecen, dispara el reemplazo. Y cuando creas que lo has arreglado, repite `iostat -xz 1` bajo la carga real: `await` dentro de lo esperado para ese medio y `cat /proc/pressure/io` con `some avg10` cerca de 0 es la prueba de que la aplicación ya no espera por el disco.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "El volumen lógico raíz se me ha quedado pequeño. ¿Cómo lo amplío con LVM en caliente y qué debo saber de las instantáneas y el aprovisionamiento fino?"},
            {
                "role": "assistant",
                "content": """LVM separa el disco físico (PV) del grupo (VG) y del volumen lógico (LV), así que ampliar es: conseguir espacio libre en el VG (ampliando un disco o añadiendo otro), ampliar el LV y, por último, el sistema de archivos, todo en caliente para ext4 y XFS.

**1. Mira dónde estás**:

```bash
lsblk                       # discos, particiones y LV montados
sudo pvs; sudo vgs; sudo lvs -a -o +devices    # PV: PFree; VG: VFree (lo que puedes repartir); LV: tamaño y en qué PV viven
df -hT /                    # tipo de sistema de archivos del raíz: ext4 o xfs
```

**2. Consigue espacio libre en el VG.** Dos caminos:

- **El disco ha crecido** (típico en VM: ampliaste el disco virtual en el hipervisor). Haz que el kernel lo vea y amplía la partición y el PV:

```bash
echo 1 | sudo tee /sys/class/block/sda/device/rescan          # relee la geometría sin reiniciar
sudo growpart /dev/sda 3                                      # amplía la partición 3 hasta el final del disco (cloud-guest-utils); o parted "resizepart 3 100%"
sudo pvresize /dev/sda3                                       # el PV ocupa la partición nueva; vgs muestra VFree
```

- **Añades otro disco**: `sudo pvcreate /dev/sdb && sudo vgextend vg0 /dev/sdb`. El LV podrá extenderse sobre él (un LV puede repartirse entre PV).

**3. Amplía el LV y el sistema de archivos a la vez**:

```bash
sudo lvextend -r -L +50G /dev/vg0/raiz        # -r (--resizefs) llama a resize2fs (ext4) o xfs_growfs (XFS) según corresponda
sudo lvextend -r -l +100%FREE /dev/vg0/raiz   # o todo el espacio libre
df -h /
```

Sin `-r`, hazlo a mano: `resize2fs /dev/vg0/raiz` (ext4, montado) o `xfs_growfs /` (XFS, se le pasa el punto de montaje). **Reducir** es otra historia: ext4 solo desmontado (`e2fsck -f` + `resize2fs` a menor + `lvreduce`, en ese orden y con copia previa); XFS **no se puede reducir**: hay que recrear. Por eso conviene dejar espacio libre en el VG en vez de asignarlo todo de entrada.

**4. Instantáneas**: un `lvcreate -s` crea un LV que ve el contenido original congelado y guarda **copia al escribir** (los bloques que cambian en el original se copian antes a la instantánea). Sirven para copias consistentes (`lvcreate -s -L 10G -n raiz_snap /dev/vg0/raiz`; montar, hacer la copia con `tar`/`rsync`/`borg`, `lvremove`) y para probar actualizaciones con vuelta atrás (`lvconvert --merge` revierte el original al estado de la instantánea en el siguiente arranque). Dos cuidados: la instantánea tiene **tamaño fijo** y si se llena (porque el original cambió más que su tamaño) queda **inválida** (`lvs` muestra `Snap%` al 100 % y el estado `I`), con lo que hay que dimensionarla al ritmo de cambio y borrarla pronto; y cada instantánea activa penaliza las escrituras del original (cada bloque modificado por primera vez se copia), así que no son para tener decenas durante semanas, para eso están ZFS o Btrfs. Para una base de datos, la instantánea es consistente «como un apagón»: PostgreSQL recupera con WAL; mejor congelar un instante (`fsfreeze -f`/`-u`) o usar la herramienta de copia de la base.

**5. Aprovisionamiento fino (*thin*)**: un *thin pool* reparte bloques bajo demanda entre muchos LV «finos» que pueden sumar más que el pool (sobreasignación), y sus instantáneas son baratas y no tienen el problema del tamaño fijo. Es lo que hay debajo de Docker `devicemapper`, Proxmox `lvm-thin` y muchos despliegues de VM:

```bash
sudo lvcreate -L 500G -T vg0/pool                  # el pool
sudo lvcreate -V 200G -T vg0/pool -n vm1           # LV fino de 200 G virtuales
sudo lvcreate -s -n vm1_snap vg0/vm1               # instantánea fina: instantánea, sin reservar tamaño
sudo lvs -a -o +data_percent,metadata_percent      # cuánto del pool está de verdad usado
```

El riesgo del *thin*: si el **pool** se llena (`Data%` 100 %), todos los LV que dependan de él reciben errores de E/S a la vez y los sistemas de archivos se montan en solo lectura o se corrompen. Vigila `Data%` y `Metadata%` con alertas al 80 %, activa la autoextensión (`thin_pool_autoextend_threshold = 80` y `thin_pool_autoextend_percent = 20` en `/etc/lvm/lvm.conf`, con espacio libre en el VG para que tenga de dónde crecer), y **no** sobreasignes sin esa alarma. Los metadatos también se llenan: dimensiónalos (`--poolmetadatasize 2G` para pools grandes con muchas instantáneas).

**6. Otras cosas que ahorran disgustos**: `lvm.conf` con `use_devicesfile` o un filtro para que LVM no escanee discos de VM anidadas; copias del metadato de LVM en `/etc/lvm/backup` (`vgcfgbackup`, `vgcfgrestore` para recuperar de un `lvremove` por error, siempre que no se haya escrito encima); nombres que digan qué son (`vg0/raiz`, `vg0/datos_pg`), y, en servidores nuevos, raíz de tamaño moderado y los datos en su LV: ampliar `/var/lib/postgresql` es trivial, mover un raíz lleno de datos no.

**Verificación**: `df -h /` muestra el tamaño nuevo; `sudo lvs -o +devices` muestra el LV con los segmentos esperados; `sudo vgs` con el `VFree` que planeabas conservar; `sudo e2fsck -n /dev/vg0/raiz` no aplica en caliente (ext4 montado), pero `dmesg -T | tail` no debe tener errores de EXT4/XFS tras el `resize`; y para la instantánea o el *thin*, `lvs -a` cada minuto durante una copia para ver cómo crece `Snap%`/`Data%` y comprobar que tus alertas se disparan al 80 % antes de que ocurra de verdad.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "We're starting a new product and need to pick a database. Candidates on the table: PostgreSQL, MySQL, MongoDB, SQLite, and someone suggested ClickHouse for analytics. How do I decide?"},
            {
                "role": "assistant",
                "content": """Decide by **workload shape** and **what you can operate**, not by popularity. Most products have two distinct workloads: transactional (users, orders, permissions: many small reads and writes, strong consistency) and analytical (dashboards, reports: few huge scans over millions of rows). The mistake is to pick one engine for both or to pick a specialised engine before you have the problem it solves.

**Default: PostgreSQL for the transactional core.** It handles relational data with real constraints and transactions, semi-structured data with `jsonb` (indexed with GIN), full-text search, geospatial (PostGIS), time ranges, row-level security, logical replication, and extensions for most of the things people buy a second database for (queues with `SKIP LOCKED`, vectors with pgvector, time series with TimescaleDB). It is the engine with the best tooling, documentation, hosting options and hiring pool. Unless something below applies, this is the answer.

**When one of the others is the better fit**:

| Pick | When | Watch out |
|---|---|---|
| **MySQL / MariaDB** | your team already runs it well; you need a specific ecosystem (WordPress, Magento, Vitess for horizontal sharding at huge scale); heavy simple-primary-key lookups where InnoDB's clustered index shines | weaker constraint checking and type strictness by default (`sql_mode` matters), fewer advanced features; replication is mature but schema changes on big tables need external tools (`gh-ost`, `pt-online-schema-change`) |
| **MongoDB** | documents of genuinely variable shape, written and read whole, with no cross-document transactions as the common path (content catalogues, event payloads, device state); or a team deeply fluent in it | you will reinvent joins and constraints in application code; multi-document transactions exist but cost; schema evolution still happens, just unenforced. If your data has relations (and most business data does), PostgreSQL with `jsonb` columns gives you the flexible parts without losing the rest |
| **SQLite** | one writer at a time: embedded, desktop, mobile, CLI tools, edge/per-tenant databases, tests, and increasingly small-to-medium web apps on a single server (WAL mode handles many concurrent readers and one writer; with Litestream/LiteFS for replication to object storage). Zero operations | one machine; a single writer (fine up to thousands of writes/s, but no horizontal path); no network access by design; type affinity is loose unless you use `STRICT` tables |
| **ClickHouse** | columnar analytics: billions of rows, aggregations over wide time ranges in sub-second, append-mostly data (events, logs, metrics, clickstream). 10-100× faster than PostgreSQL for this and compresses 5-10× | not a transactional store: no fast point updates/deletes, eventual consistency in replication, joins are limited and memory-hungry, and it is another system to run. Add it when PostgreSQL analytics queries take minutes despite indexes and materialised views, not before |

**Questions that settle it in an afternoon**:

1. **Does the data have relations and invariants?** (an order belongs to a customer; stock cannot go negative; an email is unique) → relational, with constraints in the database. That rules out MongoDB as the primary store for most products.
2. **Concurrency and deployment**: one server, moderate writes → SQLite is a legitimate choice and the cheapest to operate; multiple app servers or high write concurrency → PostgreSQL/MySQL.
3. **Analytics volume**: fewer than ~100 M rows and dashboards that tolerate seconds → PostgreSQL with proper indexes, partitioning and materialised views (or a read replica for reporting); billions of events or sub-second interactive analytics → ClickHouse fed from PostgreSQL via CDC (Debezium) or batch exports.
4. **Who runs it?** A managed PostgreSQL (RDS, Cloud SQL, Neon, Supabase) removes most operational cost; MongoDB Atlas and ClickHouse Cloud do the same for theirs, at a price. Two engines means two backup strategies, two upgrade cycles, two sets of expertise.
5. **Portability and lock-in**: all five are open source; PostgreSQL and SQLite have the least vendor-specific surface.

**A typical architecture for a new product**: PostgreSQL as the system of record; `jsonb` for the flexible bits; a read replica when reporting starts hurting; SQLite for CLI tools, tests and any per-device/edge data; and ClickHouse (or a warehouse like BigQuery/Snowflake if you are already in that cloud) **only when** the analytics workload has outgrown the replica, fed by change data capture so the transactional database stays clean.

**Verify the choice before committing**: load a realistic data volume (generate 10× what you expect in year one), run the 20 queries the product will actually make (including the three worst reports), and measure p99 latency and the operational steps (backup, restore, schema change, upgrade) on the candidate. A benchmark on your queries and your data beats any article; if PostgreSQL passes, stop there.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi aplicación usa MySQL con InnoDB y de vez en cuando sale «Deadlock found when trying to get lock». ¿Por qué pasa y cómo lo evito?"},
            {
                "role": "assistant",
                "content": """Un *deadlock* en InnoDB es dos transacciones que han bloqueado filas en orden cruzado y cada una espera a la otra: A tiene la fila 1 y pide la 2; B tiene la 2 y pide la 1. InnoDB lo detecta en milisegundos, aborta la transacción más barata de deshacer y devuelve el error 1213 a la víctima. No es una corrupción ni un fallo del motor: es una consecuencia natural de las transacciones concurrentes, y la estrategia es **reducirlos** con un orden de acceso consistente y transacciones cortas, y **tolerarlos** reintentando.

**1. Mira el último que ha ocurrido** (dice exactamente qué filas y qué sentencias):

```sql
SHOW ENGINE INNODB STATUS\\G
-- Sección LATEST DETECTED DEADLOCK: las dos transacciones, las sentencias que esperaban, los bloqueos que tenían ("HOLDS THE LOCK(S)") y los que pedían ("WAITING FOR THIS LOCK"), con índice y tabla
SET GLOBAL innodb_print_all_deadlocks = ON;   -- todos al registro de errores, no solo el último
```

Lee qué **índice** aparece en los bloqueos: si es `PRIMARY` sobre pocas filas, es un cruce de orden; si es un índice secundario con rangos (`gap lock`, `insert intention`), es contención de huecos por `REPEATABLE READ`; si no hay índice y aparece la tabla entera, falta un índice y la sentencia bloquea mucho más de lo que crees.

**2. Las causas típicas y el arreglo de cada una**:

- **Orden distinto de acceso a las mismas filas**: la transacción A actualiza cuentas (1, 2) y la B (2, 1). Arreglo: acceder siempre en el **mismo orden** (por clave primaria ascendente): `UPDATE ... WHERE id IN (...) ORDER BY id` no existe en un `UPDATE` multi-fila, pero sí puedes hacer `SELECT ... WHERE id IN (1,2) ORDER BY id FOR UPDATE` primero y luego los `UPDATE`. Lo mismo entre tablas: siempre `pedidos` antes que `stock`, en todo el código.
- **Transacciones largas** que mantienen bloqueos mientras hacen llamadas HTTP, esperan al usuario o procesan en el cliente. Arreglo: abrir la transacción lo más tarde posible, hacer solo las escrituras dentro y confirmar inmediatamente; nada de E/S externa dentro de `BEGIN ... COMMIT`.
- **`UPDATE`/`DELETE` sin índice adecuado** en el `WHERE`: InnoDB bloquea **todas** las filas que recorre, no solo las que cumplen la condición. Arreglo: índice en las columnas del `WHERE`; comprobar con `EXPLAIN` que lo usa.
- **Bloqueos de hueco (*gap locks*)** por `REPEATABLE READ` (el nivel por defecto): un `SELECT ... FOR UPDATE` o `UPDATE` por rango bloquea los huecos del índice, y dos `INSERT` en el mismo hueco se bloquean entre sí (patrón «comprobar si existe y luego insertar»). Arreglo: `INSERT ... ON DUPLICATE KEY UPDATE` o `INSERT IGNORE` en vez de comprobar e insertar; o cambiar la transacción (o la sesión) a `READ COMMITTED` (`SET TRANSACTION ISOLATION LEVEL READ COMMITTED`), que no usa *gap locks* salvo para claves únicas y reduce mucho los *deadlocks* en cargas de inserción alta; la mayoría de aplicaciones web funcionan correctamente con `READ COMMITTED` (es el defecto de PostgreSQL y Oracle).
- **Claves foráneas**: una inserción en `pedidos` toma un bloqueo compartido sobre la fila padre en `clientes`; un `UPDATE` concurrente del padre puede cruzarse. Normalmente inofensivo, pero explica *deadlocks* «misteriosos» entre tablas que el código no toca juntas.
- **Contadores calientes** (`UPDATE estadisticas SET visitas = visitas + 1 WHERE id = 1` desde cientos de peticiones): no es *deadlock* sino cola de bloqueos, pero suele venir junto. Arreglo: acumular en Redis o en una tabla de eventos y agregar en lote.

**3. Tolerar: reintentar la transacción completa.** Aunque los reduzcas, con suficiente concurrencia alguno ocurrirá, y el error 1213 (y el 1205, *lock wait timeout*) debe tratarse como «vuelve a intentarlo», no como fallo:

```python
import random, time
import pymysql

DEADLOCK, LOCK_TIMEOUT = 1213, 1205

def ejecutar_con_reintentos(conexion, operacion, intentos=5):
    for intento in range(intentos):
        try:
            with conexion.cursor() as cur:
                conexion.begin()
                operacion(cur)          # toda la transacción: la víctima ya fue deshecha por InnoDB; hay que repetirla entera
                conexion.commit()
                return
        except pymysql.err.OperationalError as e:
            conexion.rollback()
            if e.args[0] in (DEADLOCK, LOCK_TIMEOUT) and intento < intentos - 1:
                time.sleep(random.uniform(0.01, 0.05) * 2 ** intento)   # espera exponencial con aleatoriedad para que no se vuelvan a cruzar
                continue
            raise
```

El reintento debe envolver la **transacción entera** (InnoDB deshace toda la transacción víctima, no solo la sentencia), y la operación tiene que ser idempotente dentro de la transacción (lo es, porque se deshizo). En *frameworks*: Django no reintenta solo (hay `django-db-retry`/decoradores), Rails `ActiveRecord::Deadlocked` se captura, Spring `@Retryable` sobre `DeadlockLoserDataAccessException`.

**4. Ajustes de servidor** que acompañan (no sustituyen) a lo anterior: `innodb_lock_wait_timeout = 10` (por defecto 50 s: una transacción esperando casi un minuto encadena esperas), `transaction_isolation = READ-COMMITTED` si el análisis anterior lo permite, `innodb_deadlock_detect = ON` (desactivarlo solo en cargas extremas donde la detección misma cuesta; entonces el *timeout* hace el trabajo), y métricas: `SHOW GLOBAL STATUS LIKE 'Innodb_deadlocks'` (MariaDB) o el contador de `performance_schema` (`SELECT * FROM sys.innodb_lock_waits` en vivo para ver quién espera a quién).

**Verificación**: reproduce el *deadlock* en pruebas con dos sesiones (`mysql` en dos terminales, `BEGIN`, actualizar la fila 1 en una y la 2 en otra, y luego cruzarlas): confirma que el error aparece, que tu código lo reintenta y termina bien, y que con el orden corregido (ambas sesiones actualizando primero la 1) la segunda simplemente **espera** en vez de abortar. En producción, `Innodb_deadlocks` por hora antes y después del cambio, y ninguna entrada 1213 en el registro de la aplicación sin su correspondiente reintento exitoso.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño el esquema de una base de datos relacional nueva? Claves primarias (UUID o enteros), normalización, índices, restricciones... quiero evitar los errores típicos."},
            {
                "role": "assistant",
                "content": """Un esquema bueno hace que los datos **inválidos sean imposibles de almacenar**, que las consultas habituales sean directas, y que los cambios futuros sean añadidos, no reescrituras. Decisiones en orden de importancia:

**1. Modela las entidades y sus relaciones antes que las tablas.** Una tabla por entidad (`clientes`, `pedidos`, `productos`), una por relación muchos-a-muchos (`pedidos_productos` con la cantidad y el precio **en el momento de la compra**: los datos históricos no apuntan al precio actual). Normaliza hasta tercera forma normal por defecto: cada hecho vive en un solo sitio, así no hay dos copias que puedan discrepar. Desnormaliza **después** y por una medida (una columna `total` en `pedidos` recalculada por *trigger* o por la aplicación, una tabla de agregados), no por anticipación.

**2. Claves primarias.** Tres opciones razonables:

| Clave | Ventajas | Inconvenientes |
|---|---|---|
| `bigint GENERATED ALWAYS AS IDENTITY` | pequeña (8 bytes), ordenada (inserciones al final del índice: rápidas y compactas), legible | revela el volumen y permite enumerar (`/pedidos/1001`, `/pedidos/1002`): no la expongas en URL públicas sin autorización por objeto |
| **UUID v7** (ordenado por tiempo) | generable en el cliente sin ir a la base, único entre sistemas y *shards*, no enumerable, y a diferencia de v4 **ordenado**: índices compactos | 16 bytes; no legible; necesita soporte de generación (`gen_random_uuid()` es v4; v7 llega en PostgreSQL 18, antes con una función o desde la aplicación) |
| UUID v4 (aleatorio) | lo mismo que v7 menos el orden | las inserciones aleatorias fragmentan el índice B-tree (cada inserción en una página distinta): en tablas grandes, 2-5× más E/S de escritura y peor caché. Evítalo como clave primaria en tablas con millones de filas |

Elección pragmática: `bigint` interno como clave primaria + un identificador público (UUID v7, o un `public_id` corto) con índice único para las URL y las API; o UUID v7 directamente si generas ids en el cliente o en varios servicios. Nunca claves naturales mutables (correo, NIF) como primaria: cambian; que sean `UNIQUE`.

**3. Restricciones: la base las comprueba siempre, el código a veces.**

```sql
CREATE TABLE pedidos (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  public_id     uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  cliente_id    bigint NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,   -- no borrar un cliente con pedidos
  estado        text NOT NULL CHECK (estado IN ('borrador','pagado','enviado','cancelado')),
  total_cents   bigint NOT NULL CHECK (total_cents >= 0),                     -- dinero en enteros (céntimos) o numeric, nunca float
  moneda        char(3) NOT NULL DEFAULT 'EUR',
  creado_en     timestamptz NOT NULL DEFAULT now(),                           -- siempre con zona horaria (timestamptz), guardado en UTC
  actualizado_en timestamptz NOT NULL DEFAULT now(),
  enviado_en    timestamptz,
  CHECK (enviado_en IS NULL OR enviado_en >= creado_en),
  CHECK (estado <> 'enviado' OR enviado_en IS NOT NULL)                       -- estados y fechas coherentes
);
CREATE INDEX ON pedidos (cliente_id, creado_en DESC);                          -- "pedidos de un cliente, los más recientes": el 90 % de las consultas
CREATE INDEX ON pedidos (creado_en) WHERE estado = 'pagado';                   -- índice parcial para la cola de envío
```

Reglas: `NOT NULL` por defecto (un `NULL` es «no se sabe» y debe ser una decisión), claves foráneas **siempre** con la acción `ON DELETE` pensada (`RESTRICT` por defecto; `CASCADE` solo para hijos que no tienen sentido sin el padre, como líneas de pedido; `SET NULL` para referencias opcionales), `UNIQUE` en lo que es único en el negocio (correo normalizado en minúsculas: `UNIQUE (lower(email))`), `CHECK` para dominios y coherencia, y tipos correctos: `text` (no `varchar(255)` por costumbre), `numeric`/enteros para dinero, `timestamptz`, `boolean` (no `char(1)`), `date` para fechas sin hora, `jsonb` para lo verdaderamente variable (atributos de producto por categoría) y no como escape para no diseñar.

**4. Índices**: la clave primaria y los `UNIQUE` ya los tienen; añade uno por **cada clave foránea** (las consultas por padre y los borrados en cascada los necesitan; PostgreSQL no los crea solo) y uno por cada patrón de consulta frecuente, compuesto en el orden `igualdad, rango, orden` (`(cliente_id, creado_en DESC)` sirve a `WHERE cliente_id = ? ORDER BY creado_en DESC` y también a `WHERE cliente_id = ?`). No indexes columnas de baja cardinalidad solas (`estado` con 4 valores), usa índices parciales. Cada índice encarece las escrituras: pocos y justificados, y revisa `pg_stat_user_indexes` a los tres meses.

**5. Convenciones** que ahorran discusiones: nombres en minúsculas con guion bajo, tablas en plural (o singular, pero una sola regla), `id` como clave primaria y `<tabla_singular>_id` como foránea, `_en` para marcas de tiempo (`creado_en`), `_cents` o `numeric(12,2)` para dinero, y un *trigger* o la aplicación manteniendo `actualizado_en`. Esquemas (`namespaces`) por módulo si la base crece. Y **migraciones versionadas** desde el primer día (Flyway, Alembic, Prisma Migrate, `golang-migrate`): el esquema vive en el repositorio y se aplica igual en todos los entornos.

**6. Los errores que más cuestan después**: EAV («entidad-atributo-valor»: una tabla `atributos(entidad_id, clave, valor_texto)` para todo: imposible de validar ni indexar; usa columnas o `jsonb`), borrado lógico sin pensar (`eliminado boolean` en todo: cada consulta lo olvida alguna vez; mejor archivar a otra tabla o aceptar el borrado con auditoría), dinero en `float`, fechas sin zona, estados como enteros mágicos sin `CHECK`, polimorfismo por `tipo + id_generico` sin clave foránea posible (una tabla por tipo o una tabla padre), y guardar listas en texto separado por comas (tabla de relación).

**Verificación**: antes de dar por bueno el esquema, intenta **insertar datos inválidos** a mano (pedido sin cliente, total negativo, estado inventado, enviado sin fecha, dos clientes con el mismo correo en distinta capitalización): todos deben fallar con un error de restricción, no entrar. Después, escribe las diez consultas del producto y pásalas por `EXPLAIN`: cada una debe usar un índice que exista; y una revisión de 30 minutos con otra persona sobre el diagrama (`dbdiagram.io`, `pg_dump --schema-only` o un ERD generado) encuentra lo que el autor ya no ve.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo una tabla de eventos en PostgreSQL que crece 50 millones de filas al mes y borrar los datos de más de un año es una pesadilla. ¿Cómo la particiono?"},
            {
                "role": "assistant",
                "content": """Particionar por **rango de fecha** convierte «borrar un año de filas» en `DROP TABLE` de 12 particiones (instantáneo, sin hinchazón, sin WAL de borrado), y de paso hace que las consultas sobre un periodo lean solo las particiones de ese periodo. Con PostgreSQL ≥ 11 el particionado declarativo es sólido; el trabajo real está en la **migración** de la tabla existente sin parar el servicio y en automatizar la creación de particiones futuras.

**1. Diseño**: una partición por **mes** (600 M filas/año en 12 trozos de 50 M; con 50 M/mes está bien; por semana si las consultas típicas son de días y las particiones mensuales siguen siendo grandes). La clave de partición **debe formar parte de toda clave primaria o única** (es una limitación: la unicidad se garantiza por partición), así que la primaria pasa a ser `(id, creado_en)` o se renuncia a la unicidad global de `id` (habitualmente aceptable en eventos, que no se referencian desde otras tablas).

```sql
CREATE TABLE eventos_nueva (
  id          bigint GENERATED ALWAYS AS IDENTITY,
  creado_en   timestamptz NOT NULL,
  tipo        text NOT NULL,
  usuario_id  bigint,
  datos       jsonb,
  PRIMARY KEY (id, creado_en)
) PARTITION BY RANGE (creado_en);

CREATE TABLE eventos_2025_01 PARTITION OF eventos_nueva FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');
CREATE TABLE eventos_2025_02 PARTITION OF eventos_nueva FOR VALUES FROM ('2025-02-01') TO ('2025-03-01');
-- ... y una partición "default" para que nada falle si llega una fecha inesperada (vigílala: debe estar vacía)
CREATE TABLE eventos_default PARTITION OF eventos_nueva DEFAULT;

-- Los índices se declaran en la tabla padre y se crean en cada partición (presente y futura)
CREATE INDEX ON eventos_nueva (usuario_id, creado_en DESC);
CREATE INDEX ON eventos_nueva (tipo, creado_en DESC);
```

**2. Automatizar las particiones futuras** con **pg_partman** (extensión): crea las particiones por adelantado y, si lo configuras, elimina o separa las antiguas:

```sql
CREATE EXTENSION pg_partman;
SELECT partman.create_parent(p_parent_table => 'public.eventos_nueva', p_control => 'creado_en',
                             p_interval => '1 month', p_premake => 3);          -- 3 meses por delante
UPDATE partman.part_config SET retention = '12 months', retention_keep_table = false   -- borrar (o true para solo separar) lo de más de 12 meses
  WHERE parent_table = 'public.eventos_nueva';
-- Mantenimiento periódico: pg_cron o el background worker de partman
SELECT cron.schedule('partman', '0 3 * * *', $$CALL partman.run_maintenance_proc()$$);
```

Sin pg_partman, un *script* en `cron` que cree la partición del mes siguiente y haga `DROP TABLE eventos_2024_01` (o `ALTER TABLE eventos_nueva DETACH PARTITION eventos_2024_01 CONCURRENTLY` y luego exportarla a almacenamiento frío antes de borrar) cumple lo mismo.

**3. Migrar la tabla actual sin parar.** La tabla vieja (`eventos`, cientos de millones de filas) no se puede «convertir»: se copia por lotes a la nueva mientras la aplicación sigue escribiendo, y se intercambian al final:

```sql
-- a) Capturar escrituras nuevas en ambas: un trigger en la vieja que replique INSERT a la nueva (los eventos no suelen tener UPDATE/DELETE)
CREATE OR REPLACE FUNCTION eventos_espejo() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN INSERT INTO eventos_nueva OVERRIDING SYSTEM VALUE SELECT (NEW).*; RETURN NEW; END $$;
CREATE TRIGGER eventos_espejo AFTER INSERT ON eventos FOR EACH ROW EXECUTE FUNCTION eventos_espejo();

-- b) Copiar el histórico por lotes (por rango de id o de fecha), fuera de hora, con pausas
INSERT INTO eventos_nueva OVERRIDING SYSTEM VALUE
SELECT * FROM eventos WHERE creado_en >= '2024-06-01' AND creado_en < '2024-06-02'
ON CONFLICT DO NOTHING;        -- idempotente: puedes repetir un lote
-- (bucle por días desde la fecha más antigua que quieres conservar hasta el momento en que creaste el trigger)

-- c) Comparar: recuentos por día en ambas; cuando coincidan...
-- d) Intercambiar nombres en una transacción corta (bloqueo de milisegundos; con lock_timeout)
BEGIN;
SET LOCAL lock_timeout = '3s';
DROP TRIGGER eventos_espejo ON eventos;
ALTER TABLE eventos RENAME TO eventos_vieja;
ALTER TABLE eventos_nueva RENAME TO eventos;
ALTER SEQUENCE ... -- ajustar la secuencia de id de la nueva por encima del máximo de la vieja (setval) si no usaste OVERRIDING con los mismos ids
COMMIT;
-- e) Días después, cuando nadie mire eventos_vieja: DROP TABLE eventos_vieja;
```

Alternativa sin *trigger*: `pgcopydb` o `pg_dump -t eventos | psql` hacia la nueva en una ventana con escrituras pausadas, si tu aplicación tolera unos minutos sin registrar eventos (una cola delante ayuda). Y si la tabla vieja ya tiene la estructura exacta y solo hay que «añadirle» particionado hacia adelante: la tabla vieja puede convertirse en **una partición** de la nueva (`ATTACH PARTITION eventos_vieja FOR VALUES FROM (MINVALUE) TO ('2025-03-01')`), con las filas nuevas yendo a particiones mensuales a partir de ahora, y así no copias nada (`ATTACH` valida la restricción de rango; añade antes un `CHECK` equivalente para que la validación sea instantánea).

**4. Consultas**: la **poda de particiones** (`EXPLAIN` muestra solo las particiones relevantes) requiere que la consulta filtre por `creado_en` con valores que el planificador conozca (constantes o parámetros; funciones `STABLE` sí; `now()` sí en ejecución): una consulta sin filtro de fecha lee todas las particiones (lento, como antes). Las aplicaciones que consultan «por usuario» sin fecha deben añadir un rango (`creado_en > now() - interval '90 days'`) o aceptar el coste. `enable_partition_pruning = on` por defecto. Las particiones son tablas: `VACUUM`/`ANALYZE` las tratan por separado, las viejas quedan estáticas (sin hinchazón, estadísticas estables).

**5. Lo que no mejora**: el rendimiento de un `INSERT` individual (ligeramente peor: elegir partición), las consultas puntuales por `id` sin fecha (recorren el índice de cada partición: por eso la primaria incluye la fecha y por eso la aplicación debería tener la fecha a mano al buscar por id). Y el límite práctico: cientos de particiones van bien; miles empiezan a notarse en planificación.

**Verificación**: `\\d+ eventos` lista las particiones con sus rangos; `EXPLAIN SELECT ... WHERE creado_en >= '2025-02-01' AND creado_en < '2025-03-01'` muestra **una** partición (`Partitions pruned`); `SELECT count(*) FROM eventos_default` es 0; el recuento por día de la vieja y la nueva coincide antes del intercambio; `DROP TABLE eventos_2024_01` tarda milisegundos y libera el espacio en disco de inmediato (`df -h`); y el *job* de mantenimiento ha creado la partición de dentro de tres meses (`SELECT partman.show_partitions('public.eventos')`).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Uso SQLite en una aplicación web pequeña en producción y a veces recibo «database is locked». ¿Cómo lo configuro bien y cómo hago copias de seguridad sin corromperlas?"},
                {
                "role": "assistant",
                "content": """SQLite en producción funciona muy bien para una aplicación en un solo servidor si se configura para concurrencia (**modo WAL**, un *timeout* de espera, y una sola conexión que escriba a la vez) y si las copias se hacen con su API en vez de copiando el archivo. «database is locked» viene de dos cosas: el modo de diario por defecto (`DELETE`, donde cualquier escritura bloquea a los lectores y viceversa) y un `busy_timeout` de cero (el segundo escritor falla al instante en vez de esperar unos milisegundos).

**1. Configuración al abrir cada conexión**:

```sql
PRAGMA journal_mode = WAL;        -- persistente en el archivo: lectores y un escritor concurren sin bloquearse
PRAGMA synchronous = NORMAL;      -- con WAL: durable ante fallo de la aplicación; ante corte de luz puede perder las últimas transacciones confirmadas pero NO corrompe. FULL si no puedes perder ni una
PRAGMA busy_timeout = 5000;       -- esperar hasta 5 s por el bloqueo de escritura en vez de fallar
PRAGMA foreign_keys = ON;         -- SQLite no las aplica por defecto
PRAGMA cache_size = -64000;       -- 64 MB de caché de páginas por conexión
PRAGMA temp_store = MEMORY;
PRAGMA mmap_size = 268435456;     -- 256 MB mapeados: lecturas más rápidas
PRAGMA wal_autocheckpoint = 1000; -- (por defecto) páginas de WAL antes de volcar al archivo principal
```

En Python: `sqlite3.connect("app.db", timeout=5, isolation_level=None, check_same_thread=False)` y ejecutar los `PRAGMA` tras conectar (`timeout` equivale a `busy_timeout`). En Go (`mattn/go-sqlite3` o `modernc`): `?_journal_mode=WAL&_busy_timeout=5000&_synchronous=NORMAL&_foreign_keys=on` en la cadena de conexión. En Rails/Django ya hay opciones para esto; actívalas.

**2. Un escritor a la vez, por diseño.** SQLite permite **muchos lectores y un escritor** simultáneos en WAL. El error persiste cuando dos transacciones de escritura compiten más de `busy_timeout`, o cuando una transacción empieza como lectura y luego escribe (`BEGIN` + `SELECT` + `UPDATE`): si otra escribió en medio, SQLite devuelve `SQLITE_BUSY` **sin esperar** (no puede actualizar la instantánea). Soluciones: `BEGIN IMMEDIATE` para toda transacción que vaya a escribir (toma el bloqueo de escritura al empezar y espera el `busy_timeout` si hace falta), transacciones cortas (nada de E/S externa dentro), y en la aplicación, un pool con **una conexión de escritura** (serializada con un *mutex* o una cola) y N de lectura. Con eso, miles de escrituras por segundo son alcanzables en un SSD.

**3. El archivo WAL y los *checkpoints***: con WAL hay tres archivos (`app.db`, `app.db-wal`, `app.db-shm`). El WAL se vuelca al principal en los *checkpoints* automáticos, pero **solo si no hay lectores** usando esas páginas; una conexión de lectura abierta permanentemente (un *worker* que nunca cierra su transacción) hace que el WAL crezca sin límite. Vigila el tamaño de `app.db-wal`; si crece, busca la transacción de lectura eterna, y añade un `PRAGMA wal_checkpoint(TRUNCATE)` periódico desde la conexión de escritura en un momento tranquilo.

**4. Copias de seguridad.** **Nunca** `cp app.db` con la aplicación en marcha: puedes copiar una mezcla de páginas antiguas y nuevas, y además omitir el WAL (la copia se abre, pero le faltan las últimas transacciones o está corrupta). Opciones correctas:

```bash
# a) La API de copia en línea (consistente, no bloquea a los lectores, bloquea escrituras solo brevemente por páginas)
sqlite3 app.db ".backup '/copias/app-$(date +%F_%H%M).db'"
# b) VACUUM INTO: una copia compactada y consistente
sqlite3 app.db "VACUUM INTO '/copias/app-$(date +%F).db'"
# c) Volcado SQL (portátil entre versiones; más lento de restaurar)
sqlite3 app.db .dump | zstd > /copias/app-$(date +%F).sql.zst
# Verificar la copia antes de darla por buena
sqlite3 /copias/app-2025-03-10.db "PRAGMA integrity_check;"      # debe devolver "ok"
```

Y para **replicación continua** con pérdida de segundos (el equivalente al archivado de WAL de PostgreSQL): **Litestream** vigila el WAL y lo envía a S3/compatible de forma incremental (`litestream replicate app.db s3://copias/app`; restauración a un instante con `litestream restore -timestamp ...`), sin cambiar la aplicación. **LiteFS** (Fly.io) va más allá y replica a otros nodos para lecturas. Para una aplicación pequeña, `.backup` diario a otro sitio + Litestream es una estrategia de copias completa por el precio de un *bucket*.

**5. Mantenimiento**: `PRAGMA optimize;` al cerrar conexiones de larga vida (o periódicamente) para que el planificador tenga estadísticas; `VACUUM` ocasional si se borró mucho (reescribe el archivo; usa `VACUUM INTO` + intercambio si no quieres bloquear); `PRAGMA integrity_check` en la copia (no en producción cada día: lee todo); `PRAGMA journal_size_limit = 67108864` para que el WAL se trunque a 64 MB tras un *checkpoint*; y tablas `STRICT` (SQLite ≥ 3.37) en el esquema para que un `INSERT` de texto en una columna `INTEGER` falle en vez de guardarse.

**Lo que SQLite no te dará**: escrituras desde varias máquinas (nunca en NFS/SMB: el bloqueo de archivos de red es poco fiable y corrompe), ni paralelismo de escritura. Si llegas ahí, la migración a PostgreSQL es directa (`pgloader`); hasta entonces, la simplicidad operativa es una ventaja real.

**Verificación**: `sqlite3 app.db "PRAGMA journal_mode;"` devuelve `wal`; una prueba de carga con 20 lectores y 1 escritor concurrentes sin ningún «database is locked» (y con 2 escritores, esperas pero sin errores si usan `BEGIN IMMEDIATE`); `ls -la app.db-wal` estable en tamaño durante horas de uso; la copia de hoy restaurada en otro directorio, abierta y con `integrity_check` = `ok` y el número de filas esperado; y, si usas Litestream, `litestream restore -o /tmp/prueba.db s3://copias/app` seguido de la misma comprobación.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Quiero usar almacenamiento de objetos (S3 o compatible) para los archivos de mi aplicación: subidas de usuarios, exportaciones, copias. ¿Cómo lo diseño bien?"},
            {
                "role": "assistant",
                "content": """El almacenamiento de objetos es un diccionario gigante de `clave → bytes + metadatos` accesible por HTTP: barato, durable (11 nueves), sin límite práctico de tamaño, pero **sin** sistema de archivos (no hay directorios reales, ni renombrado barato, ni escritura parcial: un objeto se reemplaza entero). Un buen diseño asume eso desde el principio.

**1. Buckets y nombres de clave.** Un bucket por **entorno y uso con políticas distintas** (`app-prod-subidas`, `app-prod-exportaciones`, `app-prod-copias`), no por usuario ni por fecha (hay límites y las políticas se gestionan por bucket). Dentro, claves con prefijos que agrupen por lo que vas a **listar o borrar** junto:

```
subidas/{tenant_id}/{uuid7}.{ext}               # listar o borrar todo lo de un tenant es un prefijo
exportaciones/{tenant_id}/{yyyy}/{mm}/{id}.csv.zst   # caducan por fecha: la regla de ciclo de vida actúa sobre el prefijo
copias/postgres/{yyyy-mm-dd}/...
```

Reglas: nunca el nombre original del archivo del usuario como clave (colisiones, caracteres raros, revela información): guárdalo en metadatos o en la base de datos, y la clave es un identificador tuyo; sin claves secuenciales si vas a listar millones (S3 ya no penaliza prefijos «calientes» como antes, pero un UUID v7 por tenant ordena por tiempo y evita adivinación); y el **índice vive en tu base de datos** (tabla `archivos` con clave, tamaño, tipo, hash, propietario): listar un bucket es lento y caro, no es una consulta.

**2. Subidas directas desde el cliente con URL prefirmadas.** El navegador o la app móvil sube **directamente** al bucket con una URL que tu servidor firma (válida minutos, para una clave concreta, con tipo y tamaño máximos): tu servidor no transporta los bytes.

```python
import boto3
s3 = boto3.client("s3")
# El servidor decide la clave y los límites; el cliente solo puede hacer ese PUT
datos = s3.generate_presigned_post(
    Bucket="app-prod-subidas",
    Key=f"subidas/{tenant_id}/{uuid7()}.pdf",
    Fields={"Content-Type": "application/pdf"},
    Conditions=[{"Content-Type": "application/pdf"}, ["content-length-range", 1, 25 * 1024 * 1024]],
    ExpiresIn=300,
)
# El cliente hace un POST multipart a datos["url"] con datos["fields"] + el archivo.
# Después avisa al servidor ("he subido X"), y el servidor comprueba con head_object que existe, el tamaño y el tipo, y registra la fila.
```

Para archivos grandes (> 100 MB), **subida multiparte** (el SDK la hace solo con `upload_file`; desde el navegador, prefirmar cada parte) y una regla de ciclo de vida que **aborte las multipartes incompletas** a los 7 días (si no, pagas por trozos huérfanos para siempre). Para descargas privadas, URL prefirmadas de `GET` con caducidad corta (o CloudFront/CDN con URL firmadas si hay mucho tráfico).

**3. Seguridad**: bucket **privado** (bloqueo de acceso público activado a nivel de cuenta), cifrado en reposo activado (SSE-S3 por defecto; SSE-KMS si necesitas claves propias y auditoría de uso), TLS obligatorio (política que deniega `aws:SecureTransport = false`), **versionado** activado en los buckets de subidas y copias (un `DELETE` o una sobreescritura por error son recuperables), y **bloqueo de objetos** en el de copias. La aplicación accede con un **rol** (de instancia, de pod, de Lambda) con permisos mínimos por bucket y prefijo (`s3:PutObject` en `subidas/*`, `s3:GetObject`, nada de `s3:DeleteBucket` ni `*`), nunca con claves estáticas en el código. Y CORS en el bucket solo para tu origen si subes desde el navegador.

**4. Ciclo de vida y costes**: reglas por prefijo: exportaciones expiran a los 30 días; versiones antiguas de subidas pasan a una clase más barata a los 30 días y se borran a los 365; copias a *Glacier Instant/Flexible* a los 30 días y expiran según retención; marcadores de borrado caducados limpiados. Las clases de almacenamiento (Standard, Infrequent Access, Glacier) tienen **costes de recuperación y tamaño mínimo facturable** (128 KB en IA; 40 KB de sobrecarga en Glacier): muchos objetos pequeños en clases frías salen caros; agrúpalos (`tar`) antes de archivar. El coste que sorprende es el de **peticiones** y **transferencia de salida**: miles de `LIST` por minuto o servir imágenes directamente sin CDN duplican la factura.

**5. Semántica que debes tener en cuenta**: la escritura es atómica por objeto (nunca verás medio archivo), y en S3 la consistencia es fuerte desde 2020 (lo que escribes se lee de inmediato); en otros compatibles (MinIO, Ceph RGW, Backblaze, Cloudflare R2) compruébalo. No hay renombrado: «mover» es copiar y borrar (`CopyObject` es del lado del servidor y rápido hasta 5 GB). La **integridad**: envía el `Content-MD5`/`ChecksumSHA256` al subir (los SDK lo hacen) y guarda el hash en tu base de datos; verifica al descargar si importa. Y los metadatos de usuario (`x-amz-meta-*`) son inmutables sin copiar el objeto: guarda lo que cambia en la base de datos.

**6. Compatibles y local**: **MinIO** en desarrollo y pruebas (misma API; un contenedor), y en producción propia si no quieres nube; usa siempre la API de S3 con la configuración del *endpoint* inyectada, para poder cambiar de proveedor sin tocar código.

**Verificación**: `aws s3api get-public-access-block --bucket app-prod-subidas` con todo en `true`; `get-bucket-encryption`, `get-bucket-versioning` (Enabled) y `get-bucket-lifecycle-configuration` con las reglas esperadas; una subida prefirmada desde un cliente con tipo o tamaño distintos al firmado debe fallar con 403; `aws s3api list-multipart-uploads` vacío tras una semana; una descarga anónima de la URL del objeto devuelve 403; y una prueba de recuperación: borra un objeto en el bucket versionado y recupéralo (`list-object-versions` + `delete-object` del marcador de borrado) para asegurarte de que sabes hacerlo antes de necesitarlo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi aplicación tiene un bug de «actualización perdida»: dos usuarios editan el mismo registro y uno sobrescribe los cambios del otro. ¿Cómo lo evito a nivel de base de datos? ¿Debería usar SERIALIZABLE?"},
            {
                "role": "assistant",
                "content": """La actualización perdida es el patrón «leer, modificar en la aplicación, escribir» ejecutado por dos transacciones a la vez: ambas leen el mismo valor, cada una calcula su versión y la última en escribir gana sin saber que pisa a la otra. Con el nivel de aislamiento por defecto (`READ COMMITTED` en PostgreSQL) **la base no lo impide**: cada `UPDATE` es válido por separado. Hay cuatro remedios, del más simple al más general, y `SERIALIZABLE` es el último, no el primero.

**1. Hacer el cambio en una sola sentencia atómica.** Si la modificación es calculable en SQL, no la hagas en la aplicación:

```sql
-- MAL: SELECT saldo → saldo - 50 en Python → UPDATE cuentas SET saldo = 950
-- BIEN: la base aplica el cambio sobre el valor actual, con bloqueo de fila implícito
UPDATE cuentas SET saldo = saldo - 50 WHERE id = 7 AND saldo >= 50 RETURNING saldo;
-- 0 filas afectadas = saldo insuficiente (la condición vive en la misma sentencia: no hay carrera)
UPDATE articulos SET stock = stock - 1 WHERE id = 42 AND stock > 0;
```

Cubre contadores, saldos, estados con transición (`SET estado = 'enviado' WHERE id = ? AND estado = 'pagado'`), y es lo más rápido y lo más robusto.

**2. Bloqueo optimista con versión.** Para ediciones de formulario (el usuario lee, piensa minutos, guarda): una columna `version` (o `actualizado_en`) que se envía al cliente y se comprueba al guardar:

```sql
ALTER TABLE documentos ADD COLUMN version integer NOT NULL DEFAULT 1;
-- El formulario llevaba version = 5
UPDATE documentos SET titulo = $1, cuerpo = $2, version = version + 1
WHERE id = $3 AND version = 5;
-- 1 fila: guardado. 0 filas: alguien guardó antes → mostrar conflicto al usuario (sus cambios, los del otro, y dejar que decida)
```

No bloquea nada mientras el usuario piensa, funciona con pools en modo transacción y entre servidores, y da al usuario información útil en vez de perder su trabajo en silencio. Los ORM lo traen (`@Version` en JPA, `lock_version` en Rails, `select_for_update` no: eso es el siguiente). Para fusiones automáticas de campos distintos (uno cambió el título, otro el cuerpo) se compara campo a campo contra la versión leída.

**3. Bloqueo pesimista: `SELECT ... FOR UPDATE`.** Cuando la lógica necesita leer varias filas y decidir en la aplicación dentro de una transacción corta (sin esperar al usuario):

```sql
BEGIN;
SELECT saldo FROM cuentas WHERE id = 7 FOR UPDATE;      -- bloquea la fila: otra transacción que haga lo mismo espera aquí hasta nuestro COMMIT
-- lógica en la aplicación (milisegundos)
UPDATE cuentas SET saldo = saldo - 50 WHERE id = 7;
INSERT INTO movimientos ...;
COMMIT;
```

La segunda transacción, al despertar, **relee** la fila actualizada (en `READ COMMITTED`) y decide con el valor nuevo. Reglas: bloquear siempre en el **mismo orden** (por id) para evitar *deadlocks*; `FOR UPDATE SKIP LOCKED` para colas de trabajo (cada *worker* toma filas distintas sin esperar); `FOR NO KEY UPDATE` si no vas a cambiar la clave (menos conflicto con claves foráneas); y `NOWAIT` si prefieres fallar que esperar. Nunca mantengas el bloqueo mientras esperas a un humano o a una red externa.

**4. `SERIALIZABLE`.** PostgreSQL lo implementa con *Serializable Snapshot Isolation*: no bloquea, detecta dependencias peligrosas entre transacciones concurrentes y **aborta** una con el error `40001 could not serialize access`. Garantiza que el resultado equivale a alguna ejecución en serie, lo cual cubre la actualización perdida y también anomalías que los métodos anteriores no (*write skew*: dos médicos que se dan de baja de guardia a la vez porque cada uno vio que el otro seguía; restricciones que abarcan varias filas). El precio: **toda** la aplicación debe estar preparada para reintentar transacciones abortadas (con *backoff*), el rendimiento baja con mucha contención, y requiere que **todas** las transacciones implicadas sean `SERIALIZABLE` (una en `READ COMMITTED` rompe la garantía). Úsalo cuando la invariante es entre filas y no puedes expresarla con una restricción ni con un bloqueo claro; úsalo por transacción (`BEGIN ISOLATION LEVEL SERIALIZABLE`) en esas operaciones, no globalmente sin pensarlo. En MySQL/InnoDB, `SERIALIZABLE` significa bloqueos compartidos en cada lectura (otro modelo, más propenso a *deadlocks*); allí el bloqueo pesimista explícito suele ser preferible.

**Y lo que no funciona**: `REPEATABLE READ` en PostgreSQL sí detecta la actualización perdida clásica (el segundo `UPDATE` sobre una fila cambiada por otra transacción confirmada falla con `40001`) pero no el *write skew*; en MySQL `REPEATABLE READ` **no** la detecta (devuelve la fila actual y actualiza encima). Y comprobar en la aplicación «si no ha cambiado, guardo» con dos sentencias separadas sin `FOR UPDATE` ni versión es exactamente la carrera original.

**Elección rápida**: cambio calculable en SQL → sentencia atómica (1). Edición humana con tiempo de por medio → versión optimista (2). Lógica de varias filas en una transacción corta → `FOR UPDATE` en orden fijo (3). Invariantes entre filas que no caben en lo anterior → `SERIALIZABLE` con reintentos (4). Cualquiera de ellas, con un **test de concurrencia** que lance las dos operaciones a la vez (dos hilos con una barrera) y compruebe el estado final: es el test que casi nadie escribe y el único que demuestra que la actualización perdida se ha ido.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un administrador de bases de datos con experiencia en producción. Priorizas la seguridad de los datos y das pasos reproducibles."},
            {"role": "user", "content": "¿Cómo me protejo de la corrupción silenciosa de datos (bit rot) en discos y bases de datos, y cómo sé que mis copias de seguridad no están ya corruptas?"},
            {
                "role": "assistant",
                "content": """La corrupción silenciosa es la que **no produce error**: un sector que devuelve bits distintos de los escritos, una controladora o un cable que alteran datos en tránsito, RAM sin ECC que voltea un bit antes de escribir, un *firmware* con un fallo bajo cierta carga. El disco dice «todo bien» y la aplicación lee basura semanas después, cuando el dato ya se ha copiado a todas las copias de seguridad. La defensa es poner **sumas de verificación en cada capa que pueda hacerlo**, **leer todo periódicamente** para que la corrupción aflore mientras aún hay una copia buena, y **verificar las copias restaurándolas**.

**1. Capa de almacenamiento**: ZFS o Btrfs calculan y comprueban una suma de verificación por bloque en cada lectura; con redundancia (espejo o RAIDZ), **reparan** el bloque desde la copia buena y lo registran. Un `scrub` mensual lee todo el pool y hace lo mismo con los datos fríos (los que nadie lee, que es donde el *bit rot* vive años sin que se note):

```bash
zpool scrub datos
zpool status -v datos        # "scan: scrub repaired 0B ... with 0 errors"; si hay CKSUM > 0 en un disco, ese disco está mintiendo: reemplázalo
```

Con ext4/XFS sobre RAID por hardware o mdadm **no hay** suma de verificación de datos (solo de metadatos en versiones recientes); un `echo check > /sys/block/md0/md/sync_action` detecta discrepancias entre espejos/paridad pero no sabe cuál copia es la buena. Si no puedes usar ZFS/Btrfs, la verificación la tiene que hacer la capa de arriba. Y **RAM ECC** en cualquier servidor que almacene datos: un bit volteado en memoria se escribe a disco con una suma de verificación correcta calculada sobre el dato ya corrupto, y ninguna capa inferior lo detectará.

**2. Capa de base de datos**: PostgreSQL con `data_checksums` (en el `initdb --data-checksums`, o activable con `pg_checksums --enable` con el servidor parado; en PostgreSQL 18 es el valor por defecto): cada página lleva su suma y una lectura de una página corrupta falla con un error claro en vez de devolver datos erróneos; `pg_checksums --check` verifica todo el directorio en frío; con `pg_amcheck` compruebas en caliente la estructura de tablas e índices (`pg_amcheck --heapallindexed -d tienda`). MySQL/InnoDB tiene sumas de verificación de página activadas por defecto (`innodb_checksum_algorithm = crc32`) y aborta al leer una página corrupta; `CHECK TABLE` recorre tablas. SQLite: `PRAGMA integrity_check` (lee toda la base). Y los **WAL/redo** llevan sus propias sumas: una copia de WAL corrupta se detecta al reproducirla.

**3. Capa de aplicación para los archivos** (subidas, documentos, exportaciones): guarda el **hash** (SHA-256 o BLAKE3) de cada archivo en la base de datos al recibirlo, y comprueba al servir o en un recorrido periódico; en almacenamiento de objetos, envía el *checksum* en la subida (`ChecksumSHA256`) y pídelo en la lectura. Un archivo cuyo hash no coincide se restaura desde la copia **antes** de que la copia caduque.

**4. Las copias de seguridad**: la corrupción silenciosa se copia fielmente, así que la copia de hoy puede ser una copia perfecta de datos corruptos desde hace un mes. Por eso: **retención larga** (90 días o más de versiones) para poder ir atrás hasta antes de la corrupción; **sumas de verificación propias** de la herramienta (restic, Borg, pgBackRest, Kopia las tienen: `restic check --read-data` o `--read-data-subset=20%` cada semana recorre los datos del repositorio y detecta bloques dañados en el destino); **verificación en origen** antes de copiar donde se pueda (pgBackRest verifica las sumas de página de PostgreSQL al hacer la copia y avisa; `pg_dump` falla si una página tiene suma incorrecta cuando `data_checksums` está activo: ese fallo es una buena noticia porque es temprano); y **restauración de prueba** periódica (en una máquina aparte: restaurar, arrancar, `pg_amcheck` o `integrity_check`, unas consultas de negocio y comparar recuentos con producción), automatizada, con el resultado en la monitorización.

**5. Detectar lo que lo provoca**: `smartctl` (sectores pendientes/reasignados, `UDMA_CRC_Error_Count` = cable), `nvme smart-log` (`media_errors`), `dmesg` (errores de ATA/NVMe, `EDAC` para errores de memoria corregidos: si crecen, un módulo falla), `zpool status` por disco. Un disco con errores de suma de verificación en ZFS se reemplaza aunque SMART diga que está sano; SMART no mide eso.

**6. Lo que fallará de todos modos y cómo acotarlo**: *firmware* de SSD con fallos conocidos (actualizar), discos SMR en RAID (evitar), controladoras RAID con caché sin batería (desactivar la caché de escritura o poner batería), sistemas de archivos montados con `nobarrier`/escritura sin `fsync` honrado en una VM (comprobar que el hipervisor no ignora `flush`: `cache=none` o `writethrough` para discos de bases de datos), y copias con `rsync` de archivos de base de datos en caliente (nunca: usa la herramienta de la base).

**Verificación, como rutina mensual de 15 minutos**: `zpool status` de todos los pools con `0 errors` tras el último `scrub` (y fecha reciente); `pg_checksums`/`pg_amcheck` sin hallazgos (o `CHECK TABLE`/`integrity_check` según el motor); el informe de `restic check --read-data-subset` de la semana sin errores; la última restauración de prueba automática en verde con su tiempo; `smartctl` y `dmesg` sin sectores pendientes ni errores corregidos de ECC crecientes; y una muestra aleatoria de 100 archivos de usuario cuyo hash recalculado coincide con el guardado. El día que una de esas comprobaciones falle es un buen día: la has encontrado tú con tiempo, no un usuario sin él.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Necesito una estrategia para que el disco de la base de datos y el almacenamiento no me pillen por sorpresa: planificación de capacidad y qué monitorizar."},
            {
                "role": "assistant",
                "content": """La planificación de capacidad es responder con datos a tres preguntas: **cuánto crece** cada cosa, **cuándo** se acaba al ritmo actual, y **cuánto tardas** en ampliar. Si la respuesta a la tercera es «dos semanas» (pedir discos, migrar), la alerta debe saltar con un mes de margen, no al 90 %.

**1. Mide el crecimiento, no solo el uso.** Un porcentaje de uso no dice nada sin tendencia: un disco al 70 % que crece 0,1 %/mes está bien; uno al 40 % que crece 5 %/semana se llena en tres meses. Guarda series temporales (Prometheus + `node_exporter` y `postgres_exporter`, o lo que tengas) de:

- Sistema de archivos: `node_filesystem_avail_bytes` por punto de montaje, inodos (`node_filesystem_files_free`), y el WAL/directorio de registros aparte si están en su propio volumen.
- Base de datos: tamaño por base (`pg_database_size`), por tabla e índice (las 20 mayores: `pg_total_relation_size`), tamaño del directorio `pg_wal` (crece sin límite si un slot de replicación o el archivado fallan), hinchazón estimada, número de filas de las tablas que más crecen.
- Almacenamiento de objetos y copias: tamaño total por bucket/prefijo, y el tamaño del repositorio de copias (si crece más rápido que la base, la retención o la desduplicación fallan).
- Rendimiento, porque la capacidad no es solo espacio: IOPS y latencia (`await`) del disco, `pg_stat_bgwriter` (checkpoints forzados por `max_wal_size` pequeño), aciertos de caché (`blks_hit / (blks_hit + blks_read)` por debajo del 99 % en una base transaccional significa que el conjunto de trabajo ya no cabe en RAM: esa es otra forma de quedarse sin capacidad).

**2. Proyecta.** Con dos meses de datos, una regresión lineal basta; Prometheus lo hace en la propia alerta:

```yaml
# Alerta si, al ritmo de los últimos 7 días, el sistema de archivos se llena en menos de 30 días
- alert: DiscoSeLlenaEn30Dias
  expr: predict_linear(node_filesystem_avail_bytes{fstype!~"tmpfs|overlay"}[7d], 30*24*3600) < 0
        and node_filesystem_avail_bytes / node_filesystem_size_bytes < 0.5
  for: 6h
  labels: { severidad: aviso }
  annotations: { resumen: "{{ $labels.instance }} {{ $labels.mountpoint }} se llena en < 30 días al ritmo actual" }
- alert: DiscoCasiLleno
  expr: node_filesystem_avail_bytes / node_filesystem_size_bytes < 0.10
  for: 10m
  labels: { severidad: critica }
- alert: WalCreciendo
  expr: pg_wal_directory_size_bytes > 20 * 1024^3        # el WAL no debería pasar de max_wal_size + margen
  for: 15m
- alert: SlotReplicacionInactivo
  expr: pg_replication_slots_active == 0
  for: 30m
```

Y una hoja (sí, una hoja de cálculo) trimestral con: recurso, uso actual, crecimiento mensual, fecha estimada de agotamiento, plazo de ampliación, acción prevista y coste. Es el documento que convierte «necesitamos discos» en una compra planificada en vez de una emergencia.

**3. Decide la política por recurso.** Hay tres respuestas a «se llena»: **ampliar** (más disco: en nube es un clic y un `resize2fs`, así que puedes ir más ajustado; en hardware propio, planifica con meses), **retener menos** (particiones de eventos que caducan, registros con rotación y envío fuera, exportaciones que expiran, copias con retención definida: la mayoría del crecimiento «imparable» es ausencia de política de borrado), y **mover** (datos fríos a almacenamiento de objetos o a una clase barata, archivos fuera de la base de datos). Para cada cosa que crece, una de las tres por escrito.

**4. Márgenes que no son negociables**: los sistemas de archivos de bases de datos por debajo del **80 %** (el rendimiento de SSD y ext4/XFS se degrada y `VACUUM FULL`/`pg_repack`/`REINDEX` necesitan espacio del tamaño de la tabla); ZFS por debajo del 80 % (la fragmentación dispara la latencia al llenarse; `zfs set quota` o `reservation` para que un *dataset* no ahogue a otro); el **WAL y los registros en su propio volumen**, para que un pico de escritura o un archivado roto no tumbe la base al llenar el raíz; y `max_wal_size`/`min_wal_size` dimensionados con `checkpoint_completion_target` para que los *checkpoints* no sean por volumen. Reserva de emergencia: 5 % del disco (`tune2fs -m 5` en ext4) o un LV de «aire» sin montar que puedas ceder en un minuto.

**5. Cuando se llena a pesar de todo** (el *runbook* de 2 minutos): `df -h` y `df -i`; `du -xsh /var/* | sort -h` para encontrar el culpable (registros sin rotar, `core dumps`, caché de paquetes, `pg_wal` por un slot huérfano: `SELECT * FROM pg_replication_slots`, temporales de una consulta: `pgsql_tmp`); borrar lo seguro (`journalctl --vacuum-size=500M`, `apt clean`, exportaciones viejas), **nunca** archivos de `pg_wal` a mano (es la forma clásica de destruir una base; se arregla el slot o el archivado y PostgreSQL los recicla solo); ampliar el LV si hay VG libre; y después, por qué no saltó la alerta a tiempo.

**Verificación**: el panel con las series de arriba para los últimos 90 días y la línea de proyección; las alertas probadas (llena un volumen de pruebas con `fallocate -l 50G relleno` y confirma que `DiscoCasiLleno` llega; detén el consumidor de un slot de prueba y espera `SlotReplicacionInactivo`); la hoja trimestral con fecha de la última revisión en el último trimestre; y una ampliación ensayada de principio a fin (añadir disco o ampliar volumen, `pvresize`/`lvextend -r`, o cambiar el tamaño del volumen en nube) cronometrada en *staging*: ese tiempo es el que debes tener de margen cuando la proyección diga que queda poco.""",
            },
        ]
    },
]
