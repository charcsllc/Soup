"""05_sistemas/12: macroinformática: centros de datos (energía, refrigeración, red spine-leaf), virtualización, nube (coste, IaC, redes, recuperación ante desastres), HPC/Slurm, clústeres de GPU, Ceph, mainframe, sistemas distribuidos, SLO y operación."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "user", "content": "Vamos a montar una sala de servidores propia con unos 6 racks. ¿Qué tengo que dimensionar en energía y refrigeración, y qué errores se cometen?"},
            {
                "role": "assistant",
                "content": """Todo empieza por una cifra: **kilovatios por rack**. De ella salen la acometida, los SAI, la refrigeración (cada vatio eléctrico se convierte en un vatio de calor que hay que sacar) y hasta el suelo. Los errores típicos son dimensionar por la potencia de las fuentes de alimentación (nominal, que nunca se alcanza), olvidar que la refrigeración consume casi tanto como los servidores, y no dejar redundancia en lo que no se puede parar.

**1. Carga eléctrica real.** Mide o estima el consumo **real** por servidor (la herramienta del fabricante, el iDRAC/iLO, o un medidor en la PDU) a carga típica y a carga máxima; un servidor 2U con dos CPU y 8 discos consume 300-600 W reales aunque lleve fuentes de 1100 W. Un rack de servidores de propósito general: 4-8 kW; con GPU, 15-40 kW (y eso cambia por completo la refrigeración). Para 6 racks a 6 kW: **36 kW de TI**. Añade 20-25 % de margen de crecimiento → ~45 kW de capacidad de TI.

**2. Alimentación en cadena, con redundancia donde toca**:

- **Acometida** trifásica (400 V) con capacidad para TI + refrigeración + iluminación: con un PUE realista de 1,5 (ver abajo), 45 kW de TI son ~70 kW totales → ~100 A por fase con margen. Pídela ya con el crecimiento previsto; ampliar una acometida tarda meses.
- **SAI (UPS)**: en línea (doble conversión), dimensionado a la carga de TI con **N+1** (dos SAI de 30 kW en paralelo para 45 kW no basta: tres de 30, o dos de 60) y **autonomía de 10-15 minutos**: lo justo para que arranque el grupo electrógeno o para apagar ordenadamente; más baterías no sustituyen al grupo. Baterías con vida de 3-5 años (VRLA) o 10+ (litio, más caras, menos espacio y menos refrigeración).
- **Grupo electrógeno** si el servicio no puede parar horas: diésel con depósito para 24-48 h, contrato de reposición, conmutación automática (ATS), y **prueba mensual con carga**. Un grupo que no se arranca en un año no arranca cuando hace falta.
- **Dos caminos (A y B)** desde el SAI hasta cada rack: dos PDU por rack en circuitos distintos, cada servidor con sus dos fuentes una en cada PDU. Cada camino debe soportar la carga **completa** del rack (si el camino A se cae, el B lleva el 100 %): por eso las PDU de 32 A trifásicas o de 2×32 A monofásicas se cargan como máximo al 40-50 % en operación normal.
- **PDU inteligentes** con medida por toma: sabrás qué consume cada servidor y te avisarán antes de que un circuito salte.

**3. Refrigeración: cada vatio de TI sale como calor.** 45 kW de TI = 45 kW térmicos (≈ 12,8 toneladas de refrigeración / 153 000 BTU/h) más el calor de SAI, iluminación y personas.

- **Diseño del flujo de aire**: pasillo frío / pasillo caliente con los racks enfrentados frente con frente; paneles ciegos en cada U vacía (sin ellos el aire caliente recircula al frente y los servidores del alto del rack se sobrecalientan); **confinamiento** del pasillo frío o del caliente (cortinas o puertas) multiplica la eficiencia; cables que no bloqueen el paso de aire detrás.
- **Equipos**: para 45 kW, unidades de precisión *in-row* o perimetrales con **N+1** (tres de 25 kW para 45; nunca una sola), con *free cooling* si el clima lo permite (aire exterior o agua glicolada con *dry cooler*: en gran parte de Europa, ahorra el 30-50 % del año). Por encima de 15-20 kW/rack (GPU), refrigeración líquida a la puerta del rack o directa al chip; el aire no llega.
- **Consignas**: ASHRAE recomienda aire de entrada a los servidores entre **18 y 27 °C**; mantener la sala a 18 °C «por seguridad» desperdicia energía: 24-25 °C en el pasillo frío es correcto y seguro. Humedad relativa 20-80 % (evitar condensación y electricidad estática).
- **Sensores** de temperatura en la entrada de aire de cada rack (arriba, en medio y abajo) y de humedad, con alertas; la temperatura que importa es la de **entrada** al servidor, no la de la sala.

**4. PUE**: `energía total / energía de TI`. Un CPD grande moderno: 1,1-1,3; una sala pequeña bien hecha: 1,4-1,6; una mal hecha: 2,0 o más (pagas lo mismo en refrigerar que en computar). Mide la energía total en la acometida y la de TI en las PDU; es el indicador que te dice si el confinamiento y las consignas funcionan.

**5. Lo demás que no se puede olvidar**: **detección y extinción de incendios** (detección temprana por aspiración, extinción por gas limpio tipo Novec/FM-200 o agua nebulizada; nunca rociadores convencionales sin preacción); **detección de agua** bajo el suelo técnico y cerca de la climatización; **control de acceso** con registro y cámaras; **suelo** que soporte 1000-1500 kg por rack lleno; **tomas de tierra** y protección contra sobretensiones; **cableado** estructurado con etiquetas en ambos extremos y un diagrama; **monitorización ambiental y de energía** integrada con la del resto (una temperatura de entrada de 35 °C es un incidente, no un dato); y el **mantenimiento**: SAI y baterías anuales, climatización semestral, grupo mensual, extinción anual.

**6. Errores habituales**: dimensionar el SAI por los vatios nominales de las fuentes (se compra el triple de lo necesario, o peor, se descubre tarde que falta refrigeración); un solo equipo de clima (su avería = parada en 20 minutos); un SAI con 1 h de autonomía y sin grupo (a los 59 minutos sigue sin luz); racks de GPU en una sala diseñada a 5 kW/rack; consigna de 18 °C; sin paneles ciegos; cables de alimentación de los dos caminos a la misma PDU; y no hacer la prueba de corte real (bajar el interruptor de la acometida con todo encendido) antes de poner en producción.

**Verificación antes de la puesta en marcha**: prueba de corte de red eléctrica con carga real (bancos de carga resistiva si aún no hay servidores): el SAI aguanta, el grupo arranca y toma la carga en < 1 minuto, la climatización rearranca tras el corte (muchas no lo hacen solas: hay que configurarlo); prueba de fallo de cada camino (A y B) y de cada equipo de clima con la sala cargada midiendo cuánto tarda la temperatura de entrada en subir; termografía de las PDU y cuadros a plena carga; y el cálculo del PUE con los medidores reales durante la primera semana.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "La factura de la nube se nos ha disparado y nadie sabe exactamente en qué. ¿Cómo la analizo y la reduzco sin romper nada?"},
            {
                "role": "assistant",
                "content": """Primero **visibilidad** (saber qué cuesta cada cosa y de quién es), luego los **ahorros sin riesgo** (recursos abandonados, sobredimensionados y tarifas que no estás usando), y por último los **cambios de arquitectura**. En la mayoría de cuentas sin control, los dos primeros pasos recortan un 30-40 % en un mes sin tocar ninguna aplicación.

**1. Visibilidad (semana 1)**:

- Activa la **exportación detallada de costes** (AWS Cost and Usage Report a S3 + Athena; GCP Billing export a BigQuery; Azure Cost Management exports) y mira el desglose por **servicio**, **cuenta/proyecto** y **región**. El explorador de costes del proveedor sirve para empezar, pero el informe detallado es el que permite preguntas concretas.
- **Etiquetas obligatorias** en todo recurso: `equipo`, `servicio`, `entorno`, `propietario`. Aplícalas con una política (AWS Tag Policies / SCP que deniega crear sin etiqueta, Azure Policy, GCP labels obligatorias por Terraform), y haz un informe semanal de «gasto sin etiquetar». Lo que no tiene dueño no se optimiza nunca.
- Las partidas que casi siempre sorprenden: **transferencia de datos de salida** (egress, incluida la entre zonas de disponibilidad y entre regiones, que se cobra), **NAT Gateway** (por GB procesado: un clúster que descarga imágenes y habla con S3 sin *endpoint* privado paga NAT por todo), **almacenamiento** de instantáneas y volúmenes huérfanos, **registros** (CloudWatch Logs ingiere a 0,50 $/GB), bases de datos gestionadas sobredimensionadas, y entornos de desarrollo encendidos 24×7.

**2. Ahorros sin riesgo (semanas 2-3)**, en orden de facilidad:

| Qué | Cómo encontrarlo | Ahorro típico |
|---|---|---|
| Recursos huérfanos: volúmenes sin instancia, IPs elásticas sin asociar, balanceadores sin destinos, instantáneas de hace años, clústeres de pruebas olvidados | informes del proveedor (Trusted Advisor, Recommender, Advisor), o `aws ec2 describe-volumes --filters Name=status,Values=available` y similares; herramientas como Infracost, Komiser, Cloud Custodian para automatizar la limpieza | 5-15 % |
| Entornos no productivos encendidos siempre | etiqueta `entorno=dev/staging` + programación de apagado (Instance Scheduler, Lambda con cron, o escalar a 0 nodos de noche y fines de semana) | 60-70 % de ese entorno |
| Sobredimensionado | métricas de CPU/RAM al p95 de 30 días (CloudWatch, Compute Optimizer): instancias al 5-10 % de CPU → la mitad de tamaño; bases de datos con IOPS provisionadas sin usar; discos `io2` donde `gp3` basta | 20-40 % de cómputo |
| Tarifas: pagas bajo demanda lo que es estable | **Savings Plans / Committed Use** para la base de carga que lleva meses constante (1 año, sin pago inicial, cubre el 60-70 % de la base, no el 100 %); **Spot/Preemptible** para lo tolerante a interrupciones (CI, lotes, *workers* sin estado: 60-90 % menos) | 30-50 % sobre la parte cubierta |
| Almacenamiento en la clase equivocada | reglas de ciclo de vida a Infrequent Access/Archive; `Intelligent-Tiering` si el patrón es desconocido; borrar versiones antiguas e incompletos multiparte | 30-60 % de S3 |
| Registros y métricas | retención de 7-30 días en el proveedor y archivo a S3 para lo demás; bajar el nivel de los *logs* de `debug`; métricas personalizadas con cardinalidad descontrolada | variable, a veces enorme |
| NAT y egress | *endpoints* privados (VPC endpoints para S3/DynamoDB son gratis; los de interfaz cuestan pero menos que NAT), CDN delante de lo que sirve archivos, mantener los servicios que se hablan mucho en la misma zona | 50-90 % de NAT |

Cada cambio en producción (cambiar tamaño, cambiar tipo de disco) con una ventana y vuelta atrás; la mayoría son operaciones en caliente o con un reinicio.

**3. Cambios de arquitectura (meses)**: ARM (Graviton/Tau T2A/Ampere: 20-40 % más barato por rendimiento para la mayoría de cargas; requiere imágenes multiarquitectura), autoescalado real (en vez de dimensionar para el pico), caché delante de bases de datos caras, bases de datos gestionadas *serverless* para cargas intermitentes, consolidación de clústeres de Kubernetes medio vacíos (y `requests` ajustadas: un clúster al 30 % de uso real con `requests` al 90 % es dinero quemado; Kubecost u OpenCost lo muestran por namespace), y revisar servicios gestionados caros que sustituyen a algo trivial.

**4. Para que no vuelva a pasar**: **presupuestos con alertas** por cuenta y por equipo (al 50, 80 y 100 % de lo previsto, y alerta de anomalía de gasto que detecta saltos diarios), coste estimado en cada PR de infraestructura (Infracost en CI: «este cambio añade 340 $/mes»), una revisión mensual de 30 minutos con los dueños de los mayores centros de coste, cuotas que impidan que un *script* cree 200 instancias por error, y la cultura de que el coste es una métrica de ingeniería como la latencia: visible en el panel del equipo.

**Verificación**: a los 30 días, el informe detallado comparado con el del mes anterior por servicio y etiqueta: debe verse cada acción (el volumen huérfano desaparecido, el entorno de dev con 70 % menos horas, la línea de Savings Plan compensando bajo demanda); el porcentaje sin etiquetar por debajo del 5 %; y ninguna alerta de disponibilidad o latencia asociada a los redimensionamientos (compara el p99 de las aplicaciones antes y después). Y la métrica que importa de verdad: **coste por unidad de negocio** (por pedido, por usuario activo, por GB procesado), porque una factura que crece con el negocio está bien y una que crece sin él no.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Quiero gestionar toda nuestra infraestructura en la nube con Terraform. ¿Cómo estructuro el código, dónde guardo el estado y cómo evito los desastres típicos?"},
            {
                "role": "assistant",
                "content": """Terraform describe el estado deseado y calcula el plan para llegar a él; los desastres vienen de tres sitios: el **estado** (perdido, corrupto o editado por dos personas a la vez), un **plan que nadie leyó** (un cambio de nombre que en realidad destruye y recrea una base de datos), y una **estructura** en la que todo depende de todo (un error en un módulo pequeño bloquea el despliegue de todo lo demás). La estructura y el flujo de trabajo existen para acotar esos tres.

**1. Estado: remoto, bloqueado, versionado, cifrado y separado por ámbito.**

```hcl
# backend.tf
terraform {
  required_version = "~> 1.9"
  backend "s3" {
    bucket         = "empresa-terraform-estado"     # bucket con versionado, cifrado y acceso restringido al rol de CI y a los administradores
    key            = "prod/red/terraform.tfstate"   # una clave por raíz: red, datos, k8s, app-x...
    region         = "eu-west-1"
    dynamodb_table = "terraform-bloqueos"           # bloqueo: dos "apply" a la vez es corrupción garantizada
    encrypt        = true
  }
}
```

(GCS y Azure Blob tienen bloqueo nativo; Terraform Cloud/HCP, Spacelift, Atlantis o env0 añaden el flujo de trabajo encima.) El estado contiene **secretos en claro** (contraseñas generadas, claves): trátalo como un secreto, y nunca en el repositorio ni en un portátil.

**2. Estructura: raíces pequeñas por entorno y por capa, módulos reutilizables.**

```
infra/
├── modulos/                    # código reutilizable, sin estado, con variables y outputs documentados, versionado por tag
│   ├── red-vpc/
│   ├── cluster-eks/
│   ├── base-postgres/
│   └── servicio-web/           # un servicio típico: ALB + ASG/ECS + DNS + alarmas
├── entornos/
│   ├── prod/
│   │   ├── red/                # raíz 1: VPC, subredes, NAT  (cambia poco, impacto enorme)
│   │   ├── datos/              # raíz 2: bases de datos, buckets (estado valioso)
│   │   ├── plataforma/         # raíz 3: clúster, observabilidad
│   │   └── servicios/          # raíz 4 (o una por servicio): lo que cambia a diario
│   ├── staging/                # misma estructura, mismos módulos, variables distintas
│   └── dev/
└── global/                     # IAM, DNS raíz, cuentas: una raíz aparte, con permisos aparte
```

Cada raíz tiene **su** estado; se comunican por `terraform_remote_state` (solo lectura de *outputs*) o, mejor, por *data sources* y nombres/etiquetas convenidos. Así un `apply` en `servicios` no puede destruir la red por accidente, el plan tarda segundos y no minutos, y los permisos de CI para `servicios` no incluyen tocar `datos`. Para que las raíces no sean copias repetidas, **Terragrunt** o los *stacks* de Terraform 1.10+ generan las raíces desde una definición común; sin ellos, un `backend.tf` y `providers.tf` por raíz son soportables si son pocos.

**3. Módulos**: una responsabilidad, interfaz pequeña (variables con `type`, `description`, `validation`, sin `default` para lo que debe decidirse), *outputs* de lo que otros necesitan, sin *providers* dentro (se heredan), `README` generado con `terraform-docs`, y **versionados** (`source = "git::...//modulos/red-vpc?ref=v1.4.0"`): producción fija una versión, dev prueba la siguiente. Los módulos de la comunidad (terraform-aws-modules) ahorran mucho si los fijas por versión y lees lo que crean.

**4. Flujo de trabajo que evita el `destroy` sorpresa**:

- **Nadie ejecuta `apply` desde su portátil en producción.** Un PR → CI ejecuta `terraform fmt -check`, `validate`, `tflint`, `checkov`/`trivy config` (seguridad), `infracost` (coste) y **`plan`**, y publica el plan en el PR → revisión humana del plan (no solo del código: el plan dice `-/+ destroy and then create replacement` cuando algo se recrea) → tras aprobar y fusionar, `apply` **del mismo plan guardado** (`terraform plan -out=plan.bin` y `apply plan.bin`: lo que se aprobó es lo que se aplica). Atlantis automatiza exactamente esto con comentarios en el PR.
- `prevent_destroy = true` en el `lifecycle` de bases de datos, buckets con datos, zonas DNS y cualquier recurso cuya recreación sea un incidente; `deletion_protection = true` donde el proveedor lo ofrezca; y `create_before_destroy` en lo que deba reemplazarse sin corte.
- **Entiende por qué algo se recrea**: cambiar el `name` de muchos recursos, el `availability_zone`, el `engine_version` mayor, o el `identifier` de una base de datos implica destruir. Si el plan muestra una recreación que no esperabas, se investiga antes, no después. `terraform state mv` y los bloques `moved {}` renombran sin destruir; `import {}` adopta lo que ya existe.
- **Deriva**: alguien cambió algo en la consola; el siguiente `plan` lo revertirá en silencio (o fallará). Un `plan` programado cada noche en todas las raíces que avise si hay cambios (`-detailed-exitcode` devuelve 2) convierte la deriva en un aviso en vez de en una sorpresa el día del despliegue. Y la regla: la consola es de solo lectura salvo en incidentes, y lo tocado a mano se lleva a código al día siguiente.
- **Providers fijados** (`required_providers` con `~> 5.40` y el `.terraform.lock.hcl` versionado): una versión mayor nueva del provider de AWS puede cambiar comportamientos y recrear recursos.

**5. Secretos y variables**: nada de secretos en `.tfvars` versionados; vienen del gestor de secretos (`data "aws_secretsmanager_secret_version"`) o se generan (`random_password`) y se guardan allí desde Terraform; las variables por entorno en `entornos/<env>/<raiz>/terraform.tfvars` sin secretos; y `sensitive = true` en variables y *outputs* para que no se impriman en los registros de CI.

**Verificación**: `terraform plan` en cada raíz de producción devuelve «No changes» un día normal (si no, hay deriva o código sin aplicar); el bloqueo funciona (dos `plan` simultáneos: el segundo espera o falla con «state locked»); el bucket de estado tiene versionado y puedes recuperar la versión anterior (`aws s3api list-object-versions`); un PR que renombre una base de datos muestra en el plan un `destroy` que el revisor **ve** y rechaza; `prevent_destroy` probado en *staging* (el `apply` falla con el mensaje esperado); y una **recreación de dev desde cero** (`destroy` + `apply` de todas las raíces en orden) que termina sin intervención manual: es la prueba de que el código describe de verdad la infraestructura y de que podrías reconstruir producción en otra región si hiciera falta.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué estrategia de recuperación ante desastres debo elegir para un servicio en la nube? Me hablan de multi-AZ, multi-región, activo-activo... y los costes son muy distintos."},
            {
                "role": "assistant",
                "content": """Elige a partir de dos números que el negocio tiene que darte: el **RTO** (cuánto tiempo puede estar caído) y el **RPO** (cuántos datos puede perder, medido en tiempo). Cada estrategia compra un RTO/RPO a un coste, y sobredimensionar es tan error como quedarse corto. Y antes de nada: **multi-AZ no es recuperación ante desastres**; es alta disponibilidad frente a fallos de una zona (un centro de datos). Un desastre es la **región** entera, una cuenta comprometida, un borrado masivo o un fallo de software que se replica.

**Estrategias, de barata a cara**:

| Estrategia | RTO | RPO | Coste relativo | Qué hay en la región secundaria |
|---|---|---|---|---|
| **Copia de seguridad y restauración** | horas a un día | horas (según frecuencia de copia) | ≈ 5 % (almacenamiento) | solo las copias (cifradas, replicadas entre regiones) y el código de infraestructura para reconstruir |
| **Piloto (pilot light)** | decenas de minutos a 1-2 h | minutos (réplica de base de datos) | 10-20 % | la base de datos replicada y la infraestructura mínima apagada o a escala cero; se enciende y escala al activar |
| **Reserva caliente (warm standby)** | minutos | segundos a minutos | 30-50 % | todo desplegado a escala reducida, recibiendo réplica continua; se escala y se redirige el tráfico |
| **Activo-activo multi-región** | ≈ 0 (los usuarios se mueven solos) | ≈ 0 para datos replicados de forma síncrona o con conflictos resueltos | 100-200 % (dos regiones completas más la complejidad) | todo, sirviendo tráfico real |

**Cómo elegir**: calcula el **coste de la hora caída** (ingresos perdidos, penalizaciones, reputación) y multiplica por el RTO de cada opción; compara con el coste anual de la opción. Un servicio interno que puede estar un día parado → copias + IaC. Una tienda con ingresos de miles por hora → piloto o reserva caliente. Pagos o salud, con obligación legal de continuidad → reserva caliente o activo-activo. La mayoría de los servicios están bien con **multi-AZ para la disponibilidad diaria + piloto o copias en otra región para el desastre**, y casi nadie necesita activo-activo, que además trae el problema más difícil de los sistemas distribuidos: escrituras en dos sitios a la vez.

**Lo que toda estrategia necesita (y donde fallan de verdad)**:

1. **Datos**: copias **replicadas a otra región y a otra cuenta** (S3 CRR a un bucket con bloqueo de objetos en una cuenta de recuperación; instantáneas de RDS copiadas entre regiones; el repositorio de pgBackRest con dos destinos). Para RPO de minutos, réplica de lectura entre regiones (RDS/Aurora Global Database, réplica de PostgreSQL con WAL asíncrono) y, para RPO ≈ 0, escritura síncrona a dos regiones (latencia +20-80 ms por *commit*: casi nunca aceptable; por eso activo-activo suele implicar particionar los datos por región o aceptar conflictos).
2. **Infraestructura como código** que de verdad reconstruye todo (red, permisos, secretos, DNS, certificados, colas, buckets). Lo que se hizo a mano en la consola no existe en el desastre. El estado de Terraform y los repositorios también deben estar fuera de la región afectada.
3. **DNS y tráfico**: TTL bajos (60 s) en los registros que vas a cambiar; Route 53 / Cloud DNS con comprobaciones de salud y conmutación, o un balanceador global (Global Accelerator, Cloud Load Balancing) con anycast que no depende de los TTL de los clientes. Los clientes que cachean DNS más de lo debido (algunas bibliotecas de JVM) son un problema conocido: prueébalo.
4. **Dependencias ocultas**: la región secundaria debe tener los mismos secretos (replicación de Secrets Manager), las mismas AMI/imágenes (replicar el registro de contenedores), las cuotas de servicio suficientes (las cuotas son por región: pide las de producción también en la secundaria **antes**), los certificados, y acceso a los proveedores externos (listas de IP permitidas en terceros que solo incluyen la región primaria).
5. **Identidad y acceso**: si el desastre es la cuenta comprometida, la cuenta de recuperación debe ser independiente (otra organización o cuenta con sus propios administradores y MFA por hardware), con acceso **break-glass** documentado.
6. **Procedimiento escrito y ensayado**: quién decide activar (criterios: «la región lleva 30 minutos caída y el proveedor no da ETA»), los pasos en orden con comandos, cómo se vuelve a la primaria (el *failback* es más difícil que el *failover*: los datos escritos en la secundaria tienen que volver), y cómo se comunica a los usuarios.

**Ensayo**: la diferencia entre tener un plan y tener recuperación es ensayarlo. Dos veces al año, **en producción** si la estrategia lo permite (piloto y reserva caliente se pueden activar en un *game day* desviando un porcentaje de tráfico o toda la noche de un domingo), y si no, en un entorno idéntico. Cronometra el RTO real, mide el RPO real (último dato en la secundaria vs último en la primaria), anota cada paso que requirió improvisar y arréglalo. El primer ensayo siempre descubre tres o cuatro dependencias ocultas; por eso se hace antes del desastre.

**Verificación continua** (automática): la réplica de base de datos con retraso < RPO (alerta si no); la copia de seguridad de hoy presente en la otra región y restaurable (restauración de prueba semanal allí, no en la primaria); el `terraform plan` de la raíz de la región secundaria sin deriva; las comprobaciones de salud del DNS activas; y una fecha de último ensayo de menos de seis meses en el documento de recuperación.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cuándo debo usar Kubernetes, máquinas virtuales o serverless para desplegar una aplicación? Mi equipo son 5 desarrolladores y no tenemos nadie de operaciones."},
            {
                "role": "assistant",
                "content": """Con cinco desarrolladores y nadie de operaciones, la variable que manda es **cuánta plataforma tenéis que operar vosotros**. Kubernetes es excelente cuando lo gestiona un equipo de plataforma para decenas de servicios y de equipos; para cinco personas suele ser el modo más caro de hacer lo que una plataforma gestionada hace sola. La elección:

**1. Plataformas gestionadas de aplicaciones (PaaS) y contenedores gestionados**: Cloud Run, AWS App Runner / ECS Fargate, Azure Container Apps, Fly.io, Render, Railway, Heroku. Entregas una imagen de contenedor (o el repositorio) y la plataforma hace despliegue, escalado (incluido a cero en algunas), TLS, balanceo, registros y reinicios. **Es la opción por defecto para vuestro caso**: una API web, *workers*, tareas programadas y un *frontend* caben ahí, con una base de datos gestionada al lado (RDS/Cloud SQL) y un bucket. Coste operativo: casi cero; limitaciones: menos control de red y de kernel, y un coste por unidad algo mayor que una VM bien aprovechada, que a vuestra escala es irrelevante frente a un sueldo.

**2. Serverless de funciones (Lambda, Cloud Functions, Azure Functions, Workers)**: ideal para cargas **irregulares y por eventos** (procesar un archivo subido, un *webhook*, una tarea cada hora, un pico de 10 000 peticiones un día al mes y nada el resto): pagas por ejecución y no hay nada encendido. Menos ideal para una API con tráfico constante (el coste supera a un contenedor fijo a partir de cierto volumen) o con latencias estrictas (*cold starts* de 100 ms a segundos según el lenguaje; mitigables con concurrencia aprovisionada, que cuesta). Trae su propia complejidad: límites de tiempo (15 min), empaquetado, conexiones a bases de datos que requieren un *proxy* (RDS Proxy) porque mil funciones abriendo mil conexiones matan a PostgreSQL, y pruebas locales más incómodas. Úsalo para los bordes basados en eventos, no para toda la aplicación.

**3. Máquinas virtuales**: control total (kernel, red, software con licencias, cargas que no se contenerizan bien, bases de datos propias, GPU concretas), coste por unidad bajo si están llenas, y la operación la hacéis vosotros: parches, reinicios, imágenes, despliegue, balanceo, registros, monitorización, copias. Con Ansible/cloud-init, imágenes inmutables (Packer) y un grupo de autoescalado detrás de un balanceador, es perfectamente razonable, pero son días de trabajo iniciales y horas al mes para siempre. Tienen sentido para una base de datos autogestionada (si el gestionado no sirve), para software de terceros «instalable» y para cargas con requisitos especiales.

**4. Kubernetes**: la opción cuando tenéis **muchos** servicios con patrones de despliegue variados, varios equipos que necesitan autonomía sobre una plataforma común, requisitos de portabilidad entre nubes o local, o cargas que necesitan su modelo (*operators*, *jobs* complejos, *service mesh*, GPU compartidas). Incluso gestionado (EKS/GKE/AKS), hay que operar lo que va dentro: actualizaciones del clúster cada pocos meses (con romper cosas si descuidas las API deprecadas), *ingress*, certificados, DNS, almacenamiento, observabilidad, políticas de seguridad, escalado de nodos, y cada herramienta de ese ecosistema con su ciclo de vida. Un equipo de cinco sin nadie dedicado dedicaría de un 20 a un 40 % de una persona a la plataforma solo para mantenerla. Es un coste razonable a partir de 15-20 servicios y 3-4 equipos; antes, es un peaje.

**Reglas rápidas**:

- Una aplicación web + base de datos + unos *workers* → PaaS/contenedores gestionados + base de datos gestionada. Añade funciones para los eventos aislados.
- Picos enormes e intermitentes, procesos por eventos → serverless.
- Necesitas kernel/red/licencias/GPU concretas o software de terceros instalable → VM (con imágenes inmutables y autoescalado si es *stateless*).
- Varios equipos, decenas de servicios, portabilidad → Kubernetes gestionado, con una persona o equipo que lo posea.
- Y en todos los casos: **base de datos gestionada**, salvo una razón fuerte. Operar PostgreSQL bien (copias, réplicas, actualizaciones, ajuste) es un trabajo, y es el componente donde un error cuesta datos.

**Lo que no cambia con la elección**: la aplicación debe ser *stateless* en los nodos de cómputo (sesiones en Redis o firmadas, archivos en almacenamiento de objetos), configurable por variables de entorno, con comprobaciones de salud, con registros a stdout, con apagado limpio ante SIGTERM y con migraciones de base de datos separadas del arranque. Con eso, moverse de Cloud Run a Kubernetes dentro de tres años, si llega el día, es un cambio de manifiestos, no de código. Elige lo más simple que cubra hoy, y haz la aplicación portable para no casarte con ello.

**Verificación de la decisión**: estima en una hoja las horas de operación mensuales de cada opción para vuestro caso (parches, actualizaciones, incidentes de plataforma, despliegues) y el coste de recursos; para cinco personas, las horas valen mucho más que la diferencia de factura. Y un prototipo de un día: desplegar la aplicación real en la opción elegida con TLS, escalado y registros funcionando. Si el día no basta, es señal de que la opción es más compleja de lo que el equipo puede absorber.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Vamos a montar un clúster HPC pequeño (20 nodos) para simulaciones con Slurm. ¿Cómo lo configuro y cómo deben los usuarios enviar trabajos?"},
            {
                "role": "assistant",
                "content": """Un clúster HPC tiene cuatro piezas: nodos de cómputo idénticos (imagen común, sin estado), uno o dos **nodos de acceso** (*login*) donde los usuarios compilan y envían trabajos, un **nodo de gestión** con el planificador (`slurmctld`) y la base de datos de contabilidad (`slurmdbd` + MariaDB), y un **almacenamiento compartido** (NFS para `/home` y software; un sistema paralelo como BeeGFS/Lustre para `/scratch` si la E/S es intensa) visible desde todos. Slurm reparte los nodos entre trabajos según prioridad y recursos, y la contabilidad dice quién usó qué.

**1. Instalación mínima coherente**: mismo SO y versión en todos (una imagen con Warewulf/xCAT, o al menos Ansible), `munge` para autenticación entre demonios (misma clave en todos), relojes sincronizados (`chrony`), **mismos UID/GID** en todos los nodos (LDAP/FreeIPA o `/etc/passwd` sincronizado: un UID distinto entre nodos corrompe permisos en el NFS), SSH entre nodos solo para trabajos (`pam_slurm_adopt`: un usuario solo puede entrar en un nodo donde tenga un trabajo corriendo), y el software científico con **módulos de entorno** (Lmod) construidos con Spack o EasyBuild en el NFS compartido, para que `module load gcc/13 openmpi/5` funcione igual en todos.

**2. `slurm.conf` (en todos los nodos, idéntico)**, lo esencial:

```
ClusterName=hpc
SlurmctldHost=gestion
AuthType=auth/munge
SlurmUser=slurm
StateSaveLocation=/var/spool/slurmctld        # en disco local del gestor (no NFS) y con copia
ProctrackType=proctrack/cgroup
TaskPlugin=task/cgroup,task/affinity           # cgroups: un trabajo no puede usar más CPU/RAM de la pedida; afinidad: cada tarea fija a sus núcleos
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory             # reparto por núcleo y memoria: varios trabajos pueden compartir un nodo
DefMemPerCPU=4000                               # MB por núcleo si el usuario no pide memoria
SchedulerType=sched/backfill                    # rellena huecos con trabajos cortos sin retrasar al grande que espera
PriorityType=priority/multifactor
PriorityWeightAge=1000
PriorityWeightFairshare=10000                   # quien ha consumido mucho recientemente baja de prioridad
PriorityWeightJobSize=1000
PriorityDecayHalfLife=7-0
AccountingStorageType=accounting_storage/slurmdbd
AccountingStorageHost=gestion
JobAcctGatherType=jobacct_gather/cgroup
MaxJobCount=10000
ReturnToService=2

NodeName=n[01-20] CPUs=64 Sockets=2 CoresPerSocket=32 ThreadsPerCore=1 RealMemory=250000 State=UNKNOWN
PartitionName=corta  Nodes=n[01-20] MaxTime=04:00:00 Default=YES State=UP PriorityTier=2
PartitionName=larga  Nodes=n[01-16] MaxTime=3-00:00:00 State=UP PriorityTier=1
PartitionName=debug  Nodes=n[19-20] MaxTime=00:30:00 MaxNodes=2 State=UP PriorityTier=3
```

`cgroup.conf` con `ConstrainCores=yes`, `ConstrainRAMSpace=yes` (y `ConstrainDevices=yes` si hay GPU, con `gres.conf`). Cuentas y límites en `sacctmgr` (`sacctmgr add account fisica`, `add user ana account=fisica`, `modify account fisica set GrpTRES=cpu=512`) para que un grupo no ocupe todo el clúster.

**3. Cómo envía un usuario un trabajo**:

```bash
#!/bin/bash
#SBATCH --job-name=simulacion
#SBATCH --account=fisica
#SBATCH --partition=larga
#SBATCH --nodes=4                 # 4 nodos
#SBATCH --ntasks-per-node=64      # 64 procesos MPI por nodo (uno por núcleo)
#SBATCH --cpus-per-task=1
#SBATCH --mem=0                   # toda la memoria del nodo (o --mem-per-cpu=3500)
#SBATCH --time=2-00:00:00         # límite: 2 días. Pedir de más baja la prioridad y bloquea el backfill; de menos mata el trabajo
#SBATCH --output=salida_%j.log    # %j = id del trabajo
#SBATCH --error=error_%j.log
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=ana@uni.example

module purge
module load gcc/13 openmpi/5 fftw/3.3
export OMP_NUM_THREADS=1
cd $SLURM_SUBMIT_DIR
cp entrada.dat /scratch/$USER/$SLURM_JOB_ID/ && cd /scratch/$USER/$SLURM_JOB_ID    # E/S intensa en el scratch paralelo, no en /home (NFS)
srun ./simulador entrada.dat         # srun lanza las 256 tareas con la topología que Slurm asignó; no uses mpirun a mano salvo que sepas por qué
cp resultados.h5 $SLURM_SUBMIT_DIR/
```

`sbatch trabajo.sh` lo encola; `squeue -u $USER` lo lista (`PD` pendiente con la razón: `Priority`, `Resources`, `QOSMaxCpuPerUserLimit`...); `scontrol show job ID` da el detalle; `scancel ID` lo cancela; `sacct -j ID --format=JobID,Elapsed,MaxRSS,State,ExitCode` dice cuánto usó de verdad (para pedir bien la próxima vez); `seff ID` resume la eficiencia (CPU y memoria usadas frente a pedidas). Para trabajos interactivos: `salloc -N1 -c8 --time=1:00:00` y luego `srun --pty bash`. Para cientos de casos parecidos, **arrays** (`#SBATCH --array=1-200%20`: 200 tareas, 20 a la vez, cada una ve `$SLURM_ARRAY_TASK_ID`) en vez de 200 `sbatch`.

**4. Lo que diferencia un clúster que funciona de uno que frustra**:

- **Límites de tiempo por partición y backfill**: trabajos cortos bien estimados se cuelan en los huecos; enseña a los usuarios a pedir tiempo realista (`sacct` del anterior + 20 %).
- **Fairshare** activado y explicado: la prioridad no es «quien llega primero».
- **`/home` en NFS pequeño con cuotas, `/scratch` paralelo grande sin copia de seguridad y con purga de 30 días**: anunciado y aplicado; los resultados se mueven al almacenamiento de proyecto.
- **Nodos de acceso protegidos**: `ulimit`/cgroups para que nadie ejecute la simulación en el *login* (`systemd` con `MemoryMax` y `CPUQuota` por usuario, o Arbiter2).
- **Comprobación de salud de nodos** (`HealthCheckProgram` con NHC): un nodo con un disco lleno o una DIMM fallando se marca `DRAIN` solo, en vez de matar trabajos.
- **Monitorización**: Prometheus con `slurm-exporter` y `node_exporter` (ocupación, cola, nodos caídos, trabajos fallidos), y un panel que los usuarios puedan ver.
- **Documentación de una página** con las particiones, los módulos, un ejemplo de script y las reglas del *scratch*.

**Verificación**: `sinfo` muestra las tres particiones con todos los nodos `idle`; `srun -N20 -n20 hostname` devuelve los 20 nombres; un trabajo MPI de prueba (`osu_bw`/`osu_latency` de las OSU micro-benchmarks) entre dos nodos da el ancho de banda y la latencia esperados de tu red (InfiniBand ≈ 1-2 µs; Ethernet 25G ≈ 10-20 µs); un trabajo que pide 10 GB y usa 20 es **matado** por el cgroup (`sacct` → `OUT_OF_MEMORY`), no se come el nodo; `sshare -a` muestra el fairshare por cuenta; `sacctmgr show assoc` tiene cada usuario en su cuenta; y un usuario normal **no** puede hacer `ssh n05` sin un trabajo allí.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Entrenamos modelos en varios nodos con 8 GPU cada uno y el escalado es malo: con 4 nodos vamos solo 2,2 veces más rápido que con uno. ¿Dónde mirar?"},
            {
                "role": "assistant",
                "content": """Pasar de 1 a 4 nodos y conseguir 2,2× significa que más de la mitad del tiempo se va en algo que no es cómputo: casi siempre la **comunicación entre nodos** (la red y cómo la usa NCCL), seguido de la **carga de datos** y de desequilibrios. Dentro de un nodo las 8 GPU se hablan por NVLink (cientos de GB/s); entre nodos, por la red (InfiniBand 200-400 Gb/s por puerto o Ethernet con RoCE), que es 10-20 veces más lenta, y el *all-reduce* de gradientes de cada paso tiene que cruzarla.

**1. Mide dónde se va el tiempo antes de tocar nada.** Con el *profiler* de PyTorch (o Nsight Systems) sobre unos pasos: cuánto es kernels de cómputo, cuánto `ncclAllReduce`/`ncclReduceScatter`, cuánto el *dataloader* (huecos de GPU ociosa entre pasos). Y la cuenta simple: `tiempo_paso(4 nodos) - tiempo_paso(1 nodo)` es la sobrecarga de comunicación por paso si el *batch* por GPU es el mismo. Mira también `nvidia-smi dmon -s u` en todos los nodos durante el entrenamiento: una utilización de GPU que oscila entre 100 % y 30 % en cada paso es comunicación o datos; una GPU al 100 % en un nodo y al 60 % en otro es desequilibrio o un nodo lento (*straggler*).

**2. Verifica que NCCL usa la red rápida y no la de gestión.** Es el fallo número uno: NCCL cae a TCP por la interfaz Ethernet de 10/25 Gb/s porque no encuentra o no puede usar InfiniBand/RoCE.

```bash
export NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=INIT,NET      # en el arranque, en los registros debe aparecer:
# "NCCL INFO NET/IB : Using [0]mlx5_0:1/IB ..."        (bien: InfiniBand)   o   "NET/Socket : Using [0]eth0" (mal: TCP)
# y "GPU Direct RDMA Enabled" si está activo
export NCCL_IB_HCA=mlx5_0,mlx5_1,mlx5_2,mlx5_3            # las HCA que debe usar (una por par de GPU en diseños típicos de 8 GPU/4-8 NIC)
export NCCL_SOCKET_IFNAME=ib0                             # o la interfaz Ethernet de alta velocidad, no la de gestión
export NCCL_NET_GDR_LEVEL=PHB                             # GPUDirect RDMA cuando GPU y NIC comparten PCIe switch/raíz
ibstat; ibv_devinfo                                       # puertos Active, velocidad (HDR 200 / NDR 400)
```

Después, el *benchmark* oficial: `nccl-tests` (`all_reduce_perf -b 8 -e 4G -f 2 -g 1` lanzado con `mpirun`/`srun` en los 4 nodos × 8 GPU). El **busbw** para mensajes grandes debería acercarse al ancho de banda de red por GPU (con 8 GPU y 8 NIC de 400 Gb/s ≈ 40-45 GB/s; con 4 NIC de 200 ≈ 10-12 GB/s). Si da una fracción, es la red (NCCL por TCP, un enlace a velocidad reducida, un cable degradado: `ibdiagnet`, contadores de error en `perfquery`), la topología PCIe (`nvidia-smi topo -m`: GPU y NIC deben estar bajo el mismo *PCIe switch* o al menos el mismo *socket*; `NODE`/`SYS` entre GPU y su NIC significa que el tráfico cruza el bus entre CPU), o el `NCCL_ALGO`/`NCCL_PROTO` elegido (déjalo automático salvo prueba controlada).

**3. Reduce la comunicación o escóndela**:

- **Solapar comunicación y cómputo**: DDP de PyTorch lo hace solo por *buckets* durante el *backward*; FSDP/ZeRO también si está bien configurado (`backward_prefetch`, `limit_all_gathers`). Si el *profiler* muestra el *all-reduce* **después** del *backward* y no superpuesto, falta ese ajuste (o `find_unused_parameters=True` lo está rompiendo).
- **Más cómputo por comunicación**: *batch* por GPU mayor (hasta donde la memoria y la convergencia lo permitan), *gradient accumulation* (comunica cada N micro-pasos: con `no_sync()` en DDP), precisión reducida en la comunicación (gradientes en bf16/fp16: en NCCL es el tipo del tensor; o compresión con cuidado).
- **Elegir el paralelismo según el modelo**: para modelos que caben en una GPU, DDP; si no caben, FSDP/ZeRO-3 **dentro del nodo** (NVLink) y réplica entre nodos (*hybrid sharding*: `ShardingStrategy.HYBRID_SHARD`) para que el tráfico pesado de *all-gather* no cruce la red; *tensor parallel* solo dentro del nodo; *pipeline parallel* entre nodos si hace falta. El esquema «todo *sharded* entre 32 GPU» obliga a *all-gather* de cada capa por la red en cada paso: ahí viene el 2,2×.
- **Jerarquía en NCCL**: NCCL ya hace *all-reduce* jerárquico; comprueba que detecta bien la topología (en los registros `NCCL INFO ... Trees`/`Rings`).

**4. Datos**: 32 GPU consumen datos a decenas de GB/s. Si leen de un NFS compartido, es el cuello de botella (`iostat`, uso de red del servidor NFS, y GPU ociosa al **principio** de cada paso). Soluciones: formato preprocesado y secuencial (WebDataset/tar shards, TFRecord, Parquet en trozos) en un sistema paralelo (Lustre/BeeGFS/Weka) o en NVMe local tras una copia inicial; `num_workers` suficientes (empieza por 8 por GPU), `pin_memory=True`, `prefetch_factor`, y decodificación en GPU (DALI) si el *augmentation* en CPU no sigue.

**5. Rezagados y sincronización**: un nodo con una GPU degradada por temperatura (`nvidia-smi -q -d PERFORMANCE,CLOCK`: *throttling*), con ECC *retired pages*, con un enlace NVLink caído (`nvidia-smi nvlink -s`), o con CPU compartida por otro proceso, frena a los 31 restantes en cada *all-reduce*. Compara el tiempo de *forward/backward* por rango (`torch.distributed` con medidas por rango) o `nvidia-smi dmon` en paralelo con `pdsh`. Un nodo lento se saca (`scontrol update nodename=n07 state=drain`) y se investiga.

**Verificación**: tras los cambios, el *all_reduce_perf* da ≥ 80 % del ancho de banda teórico de la red por GPU; los registros de NCCL muestran IB/RoCE y GPUDirect; el *profiler* muestra el *all-reduce* solapado con el *backward* y GPU sin huecos entre pasos; y la curva de escalado se mide de nuevo (1, 2, 4 nodos, mismo *batch* global por GPU): el objetivo realista con DDP y una red bien configurada es ≥ 90 % de eficiencia (3,6× con 4 nodos); con *sharding* intensivo entre nodos, 75-85 %. Y anota las cifras: cuando el clúster «vaya lento» dentro de dos meses, un `all_reduce_perf` de dos minutos dirá si es la red o el código.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de fiabilidad (SRE) con experiencia operando plataformas grandes. Priorizas señales accionables y la reducción del ruido."},
            {"role": "user", "content": "Tenemos 60 microservicios y la observabilidad es un caos: cada uno registra a su manera, Prometheus se cae por cardinalidad y nadie encuentra nada en un incidente. ¿Cómo lo ordeno?"},
            {"role": "assistant", "content": """Con 60 servicios, el problema no es de herramientas sino de **convenciones y de límites**: qué debe emitir cada servicio (igual para todos), qué se guarda y cuánto, y cómo se correlacionan las tres señales (métricas, registros, trazas) cuando hay un incidente. El orden de trabajo: estándar común → métricas con cardinalidad controlada → registros estructurados y correlados → trazas distribuidas → un camino de investigación que vaya de la alerta al servicio culpable en tres clics.

**1. Un estándar de instrumentación** basado en **OpenTelemetry** (OTel), que es neutral respecto al *backend* y tiene SDK para todos los lenguajes. Una biblioteca interna fina por lenguaje (o la configuración de OTel compartida) que todo servicio importa y que fija: nombre de servicio y versión (`service.name`, `service.version`, `deployment.environment`), las métricas RED estándar de cada *endpoint* (peticiones, errores, duración en histogramas), registros JSON con campos fijos, propagación de contexto de traza (W3C `traceparent`) en HTTP, gRPC y colas, y exportación a un **OTel Collector** por nodo o por clúster que enruta a los *backends*. Así, migrar de Prometheus a otra cosa o de Loki a Elastic es cambiar el Collector, no 60 servicios.

**2. Métricas: cardinalidad bajo control.** Prometheus cae porque alguien puso `user_id`, `request_id` o la URL completa con parámetros en una etiqueta: cada valor distinto es una serie temporal nueva, y 60 servicios × 10 000 usuarios × 20 *endpoints* son millones de series.

- Reglas por escrito: etiquetas solo con **cardinalidad acotada y conocida** (`servicio`, `endpoint` normalizado con la plantilla de ruta `/pedidos/{id}`, `metodo`, `codigo` agrupado `2xx/4xx/5xx` o el código exacto, `instancia`); **nunca** identificadores, correos, IPs de cliente, URLs crudas, mensajes de error libres. Lo de alta cardinalidad va a trazas y registros.
- Límites técnicos: `sample_limit` y `label_limit` por *scrape* en Prometheus (el servicio que los supera deja de ser recogido y salta una alerta, en vez de tumbar el servidor), y en el Collector un procesador que descarte etiquetas prohibidas.
- Encuentra a los culpables actuales: `topk(20, count by (__name__)({__name__=~".+"}))` y `topk(20, count by (__name__, job)({__name__=~".+"}))`, y en el panel de estado de Prometheus «Head Cardinality Stats».
- Histogramas para latencias (percentiles agregables entre instancias con `histogram_quantile`) con *buckets* pensados para tus SLO (no los por defecto); métricas de negocio pocas y agregadas.
- Escala: Prometheus por clúster/equipo con retención corta (15 días) y **Thanos, Cortex o Mimir** (o Grafana Cloud / un gestionado) para la vista global y la retención larga. *Recording rules* para las consultas de los paneles principales, que no recalculen millones de series cada 10 s.

**3. Registros: estructurados, con campos fijos, y con el id de traza.** JSON a stdout con `timestamp`, `level`, `service`, `version`, `trace_id`, `span_id`, `message` y los campos del evento; **nada** de secretos ni datos personales (filtro en el Collector además de la disciplina). Recolección por **Loki** (barato, indexa solo etiquetas: `servicio`, `entorno`, `nivel`; el contenido se busca por *grep* sobre el periodo: perfecto si llegas a él desde una traza o una alerta con tiempo acotado) o Elastic/OpenSearch (indexa todo: más caro, búsquedas libres). Nivel `info` en producción con `debug` activable por servicio sin redesplegar; muestreo de los registros repetitivos de éxito (no necesitas una línea por petición correcta si tienes métricas y trazas). Retención 14-30 días en caliente y archivo barato a objetos.

**4. Trazas distribuidas**: la única señal que sigue **una** petición a través de los 60 servicios y dice cuál añadió los 800 ms o devolvió el error. OTel con propagación automática en las bibliotecas HTTP/gRPC/colas, exportación a **Tempo** o **Jaeger** (o un gestionado), **muestreo en cola** (*tail-based sampling*) en el Collector: conserva el 100 % de las trazas con error o lentas y el 1-5 % del resto; así el coste es acotado y las trazas útiles están todas. Atributos con la cardinalidad que las métricas no pueden tener (`user_id`, `pedido_id`, consulta SQL normalizada), que es exactamente para lo que sirven.

**5. El camino de investigación**: alerta (basada en SLO: tasa de error o latencia del servicio de cara al usuario) → panel del servicio con sus RED y sus dependencias (el panel es **igual** para los 60 porque la instrumentación es igual) → de un pico de latencia, a los **ejemplares** (*exemplars*: Prometheus guarda un `trace_id` de muestra por *bucket* de histograma) → la traza → el *span* lento → sus registros filtrados por `trace_id` en Loki. Grafana enlaza las cuatro cosas si los datos llevan los campos comunes; eso es lo que convierte «nadie encuentra nada» en «tres clics».

**6. Propiedad**: cada servicio tiene un equipo dueño en el catálogo (Backstage o una tabla), con su panel, sus alertas y su *runbook* enlazados; una **plataforma de observabilidad** con un dueño (una persona o equipo) que mantiene el Collector, los *backends*, los límites y la biblioteca común, y que revisa cada trimestre cardinalidad, coste y alertas ruidosas.

**Verificación**: un servicio nuevo desplegado con la biblioteca común aparece con panel, métricas RED, registros con `trace_id` y trazas **sin configuración extra**; `count({__name__=~".+"})` en Prometheus baja a un valor sostenible (como referencia, menos de 2-5 millones de series activas por instancia de Prometheus con 32 GB) y se mantiene; una petición de prueba con error inyectado se sigue de principio a fin: alerta → panel → ejemplar → traza → registros, en menos de cinco minutos; y un ejercicio de incidente simulado («el servicio 37 devuelve 500 el 2 % de las veces») en el que una persona que no conoce ese servicio lo localiza con el camino anterior."""},
            {"role": "user", "content": "Vale. El otro problema es que recibimos unas 300 alertas al día y la guardia las ignora. ¿Cómo las arreglo?"},
            {
                "role": "assistant",
                "content": """Trescientas alertas al día significa que casi ninguna requiere acción, y la guardia ha aprendido correctamente a ignorarlas; la que importe pasará desapercibida. El arreglo es redefinir qué es una alerta: **algo que requiere que una persona actúe ahora**. Todo lo demás es un ticket, un panel o nada. En la práctica:

**1. Mide y clasifica lo que hay (una semana)**: exporta las alertas disparadas (Alertmanager tiene la API; o los mensajes del canal) y agrúpalas por regla. Para cada regla: cuántas veces saltó, cuántas acabaron en una acción humana, cuántas se resolvieron solas antes de que nadie mirara. Lo habitual: el 80 % del volumen viene de 10-15 reglas, y menos del 5 % de los disparos llevó a una acción. Esa tabla es tu lista de trabajo.

**2. Las tres categorías y adónde va cada una**:

- **Página (despierta a alguien)**: impacto en usuarios ahora o inminente, y hay algo que una persona puede hacer. Casi siempre son alertas de **SLO**: tasa de errores o latencia de los servicios de cara al usuario quemando el presupuesto de error demasiado deprisa (*burn rate*), o la indisponibilidad de un componente sin redundancia. Pocas: 5-15 reglas para toda la plataforma.
- **Ticket (se mira en horario)**: degradación sin impacto inmediato o con redundancia activa: un nodo caído de tres, el disco al 80 % con semanas de margen, un certificado que caduca en 20 días, un *job* nocturno fallido con reintento mañana. Van a una cola (Jira, un canal específico, correo) y se revisan a diario.
- **Nada**: causas, no síntomas. CPU al 90 %, memoria alta, un pod reiniciado, una cola con 1000 mensajes, un error puntual. Son datos de paneles para investigar **cuando** un síntoma lo justifique. Una alerta por CPU en un sistema con autoescalado no dice nada que el usuario note.

**3. Alertas de SLO con *burn rate* (lo que sustituye a la mayoría de reglas por umbral)**: define por servicio un SLO (p. ej. 99,9 % de peticiones correctas en 30 días → presupuesto de error de 0,1 %). Alerta cuando el ritmo de consumo del presupuesto implica agotarlo pronto, con dos ventanas para evitar falsos positivos:

```yaml
# Página: se consume el 2 % del presupuesto mensual en 1 hora (burn rate 14,4) y sigue ocurriendo en los últimos 5 min
- alert: ApiErroresQuemaRapida
  expr: |
    ( sum(rate(http_requests_total{servicio="api",codigo=~"5.."}[1h])) / sum(rate(http_requests_total{servicio="api"}[1h])) > 14.4 * 0.001 )
    and
    ( sum(rate(http_requests_total{servicio="api",codigo=~"5.."}[5m])) / sum(rate(http_requests_total{servicio="api"}[5m])) > 14.4 * 0.001 )
  for: 2m
  labels: { severidad: pagina, servicio: api }
  annotations:
    resumen: "api quema el presupuesto de error 14x más rápido de lo sostenible"
    runbook: "https://wiki.interna/runbooks/api-errores"
# Ticket: quema lenta (burn rate 1, agota el presupuesto justo en 30 días) sostenida 6 h
- alert: ApiErroresQuemaLenta
  expr: ... > 1 * 0.001  (ventanas 6h y 30m)
  for: 15m
  labels: { severidad: ticket, servicio: api }
```

Las herramientas (Sloth, Pyrra, Grafana SLO) generan estas reglas desde una definición de SLO de cinco líneas. Lo mismo para latencia (fracción de peticiones por encima del objetivo).

**4. Higiene de cada regla que sobreviva**: un **`for`** adecuado (nada que salte y se resuelva en 2 minutos debe paginar), **agrupación** en Alertmanager por servicio/clúster (un fallo de red que afecta a 40 pods es **una** notificación, no 40), **inhibición** (si el clúster entero está caído, se silencian las alertas de sus servicios), **enlace a un *runbook*** en cada alerta (si no hay nada escrito sobre qué hacer, no es paginable), **severidad** en la etiqueta que decide el canal (página → PagerDuty/Opsgenie; ticket → cola), silencios programados para mantenimientos, y **propietario**: cada alerta pertenece a un equipo que la recibe; no existe el canal común de «alertas» donde todo cae.

**5. Proceso para que no se vuelva a llenar**: cada alerta que pagina genera una de dos cosas: una acción (y un *postmortem* breve si fue grave) o un cambio en la regla (umbral, `for`, degradar a ticket, borrar). Revisión semanal de 20 minutos de la guardia saliente con la entrante: qué saltó, qué se hizo, qué se cambia. Una métrica visible: **páginas por semana por persona de guardia** (objetivo: menos de 2-3 fuera de horario) y porcentaje de páginas accionables (objetivo > 80 %). Y añadir una alerta nueva requiere decir qué acción humana provoca y enlazar el *runbook*; si no se puede, es un panel.

**6. Durante la transición**: no borres las 300 de golpe; muévelas a un canal «archivo» que nadie está obligado a mirar durante dos semanas mientras las de SLO entran en producción, y comprueba que cada incidente real de esas dos semanas habría sido detectado por las nuevas. Luego borra el archivo.

**Verificación**: a las cuatro semanas, el recuento de páginas por semana (de ~2100 a menos de 20), el porcentaje accionable, cero incidentes con impacto en usuarios que no hayan generado página (compara con los informes de incidentes y con las quejas de soporte), tiempo de reconocimiento de la guardia por debajo de 5 minutos (ya no ignoran), y una encuesta de dos preguntas a quienes hacen guardia: ¿confías en las alertas? ¿sabes qué hacer cuando llega una? Si ambas son sí, el sistema funciona.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo diseño el balanceo de carga para un servicio web con alta disponibilidad? L4 vs L7, comprobaciones de salud, drenaje de conexiones, y qué pasa con el propio balanceador como punto único de fallo."},
            {
                "role": "assistant",
                "content": """Un balanceador hace tres cosas: reparte tráfico, **deja de enviarlo** a lo que está mal, y permite sacar y meter servidores sin que los usuarios lo noten. El diseño se decide por capa (L4 o L7), por cómo detecta salud, por cómo retira un servidor, y por cómo se evita que el propio balanceador sea el punto que falla.

**1. L4 o L7**:

| | L4 (TCP/UDP: NLB, HAProxy en modo `tcp`, IPVS, MetalLB) | L7 (HTTP: ALB, nginx, HAProxy `http`, Envoy, Traefik) |
|---|---|---|
| Decide por | IP y puerto; reenvía bytes | cabeceras, ruta, *host*, cookies; entiende la petición |
| Puede | millones de conexiones con latencia mínima, cualquier protocolo, preservar IP origen (DSR/proxy protocol) | enrutar por ruta (`/api` → servicio A), terminar TLS, reintentar una petición en otro servidor, *rate limiting*, cabeceras, *sticky sessions*, WAF |
| Cuesta | nada de visibilidad de peticiones | CPU por petición; termina TLS (necesita los certificados) |

Lo habitual en un servicio web: **L4 delante (o anycast/DNS) y L7 detrás**, o directamente el L7 gestionado del proveedor (ALB/Cloud Load Balancing) que ya es redundante. L4 puro cuando el protocolo no es HTTP, cuando necesitas la IP de origen sin `X-Forwarded-For`, o cuando el L7 lo hacen los propios servicios (un *ingress* o *service mesh* detrás).

**2. Comprobaciones de salud que digan la verdad**. Dos tipos y los dos hacen falta:

- **Vivacidad** (*liveness*): «el proceso responde»: `GET /salud` que devuelve 200 sin tocar dependencias, cada 5-10 s, 3 fallos consecutivos para sacar y 2 aciertos para volver (histéresis: evita el aleteo).
- **Preparación** (*readiness*): «puedo atender tráfico»: comprueba lo que hace falta para servir (conexión a base de datos obtenida del pool, caché cargada, configuración leída) **sin hacer una consulta pesada**. Es la que el balanceador debe usar para enrutar: un servidor arrancando o sin conexión a la base no recibe tráfico aunque el proceso viva.

Lo que falla: una comprobación que hace `SELECT 1` a la base de datos en 200 servidores cada 2 segundos la satura; una que depende de un servicio externo saca a **todos** los servidores a la vez cuando ese externo falla (y entonces sirves nada en vez de errores parciales: haz que las dependencias no críticas no afecten a la preparación); y un `/salud` que siempre devuelve 200 (no detecta nada). El balanceador también debe tener **un umbral mínimo de servidores sanos** (*fail-open*: si menos del 30 % están sanos, envía tráfico a todos: es probable que la comprobación esté mal, no los servidores).

**3. Drenaje de conexiones (apagado sin errores)**. Secuencia correcta al sacar un servidor (despliegue, escalado hacia abajo, mantenimiento):

1. El servidor **deja de estar preparado** (`/preparado` devuelve 503) o se le quita del balanceador vía API.
2. El balanceador deja de enviarle **conexiones nuevas** pero mantiene las existentes (*connection draining* / `deregistration_delay` en AWS, `server ... drain` en HAProxy, `/drain` en Envoy).
3. El servidor recibe `SIGTERM`, termina las peticiones en curso (con un límite: 30 s), cierra *keep-alives* (responde con `Connection: close`), y sale.
4. Solo entonces se detiene el proceso (`terminationGracePeriodSeconds` en Kubernetes mayor que el tiempo del paso 3).

El orden importa: si el proceso se para antes de que el balanceador deje de enviarle tráfico (lo típico en Kubernetes sin `preStop`), hay unos segundos de `connection refused`. En Kubernetes, un `preStop` con `sleep 5` da tiempo a que los *endpoints* se propaguen antes del `SIGTERM`, y la aplicación debe tratar `SIGTERM` como «termina lo que tienes y cierra el *listener*», no como «muere».

**4. El balanceador como punto único de fallo**:

- **Gestionado del proveedor**: ya es redundante en varias zonas; tu trabajo es ponerlo multi-AZ y no confiarle lógica que no pueda replicarse.
- **Propio (HAProxy/nginx/Envoy)**: dos o más instancias **activo-pasivo con una IP virtual** (keepalived con VRRP: la IP se mueve al otro en < 2 s; con `unicast` en nubes que no permiten multicast, o la IP flotante del proveedor) o **activo-activo** con ECMP/BGP hacia los routers (cada balanceador anuncia la misma IP; el router reparte; uno cae y deja de anunciar) o con DNS *round-robin* con comprobaciones de salud (TTL bajo; los clientes no siempre lo respetan). La configuración de los balanceadores se despliega desde el repositorio a todos (un balanceador con configuración distinta al otro es el fallo del día de la conmutación).
- **Estado**: *sticky sessions* por cookie generan un problema cuando ese servidor cae; mejor sesiones sin estado (JWT firmado) o en Redis compartido. Si tienes que ser *sticky*, que la caída de un servidor sea solo «el usuario vuelve a iniciar sesión», no «pierde la compra».
- **Global**: para varias regiones, DNS con geolocalización y salud (Route 53, NS1) o anycast (Global Accelerator, Cloudflare), con el balanceador regional detrás.

**5. Algoritmo**: `round-robin` o `least_conn` para servicios homogéneos; **`least_conn` o `least_outstanding_requests`** si las peticiones varían mucho en duración (un servidor atascado con 3 peticiones lentas no debe recibir las mismas que uno vacío); `hash` por cliente solo si hace falta afinidad; pesos para servidores de capacidad distinta o para *canary* (5 % al nuevo).

**6. Lo que el balanceador también debe hacer**: terminar TLS (certificados renovados automáticamente), `X-Forwarded-For`/`X-Forwarded-Proto` (y la aplicación confiando **solo** en los del balanceador), *timeouts* explícitos (cliente lento ≠ servidor lento: `client_body_timeout`, `proxy_read_timeout` algo mayor que el máximo de la aplicación), límites de tamaño de cuerpo, *rate limiting* por IP en los *endpoints* caros, reintento **solo** de peticiones idempotentes (`GET`, no `POST`) y solo ante fallo de conexión, no ante 500 (reintentar un `POST` de pago duplica el pago), y registros de acceso con tiempo de *upstream* (es como se distingue «el balanceador es lento» de «el servidor es lento»).

**Verificación**: con tráfico sintético continuo (un *script* que haga 50 peticiones/s y cuente errores), **mata** un servidor de aplicación: debe haber cero errores tras el periodo de detección (3 × intervalo) y ninguno si antes lo drenas; despliega una versión nueva con drenaje: cero errores; **apaga el balanceador activo**: la IP virtual se mueve y el tráfico vuelve en < 3 s con las conexiones nuevas (las existentes se cortan, salvo con sincronización de estado); introduce un 503 en `/preparado` de un servidor y comprueba en los registros del balanceador que deja de recibir en < 15 s; y simula el fallo del servicio externo del que depende la comprobación de salud: no debe vaciarse el pool de servidores sanos.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Vamos a montar virtualización propia con Proxmox/KVM para unas 80 máquinas virtuales. ¿Cómo dimensiono CPU y RAM, qué es el overcommit razonable, y qué debo saber de NUMA y migración en vivo?"},
                {
                "role": "assistant",
                "content": """KVM permite asignar más vCPU y más RAM de las que hay físicamente (*overcommit*), y la pregunta es cuánto sin que se note. La respuesta depende de lo que hagan las 80 máquinas, pero hay reglas de partida, medidas que dicen si te pasaste, y dos temas (NUMA y la memoria) donde el error cuesta rendimiento de forma silenciosa.

**1. CPU: overcommit sí, con medida.** Las VM rara vez usan toda su CPU a la vez, así que **3:1 o 4:1 de vCPU por núcleo físico** (sin contar *hyperthreading* como núcleo entero: un *thread* SMT aporta 20-30 %, no 100 %) es habitual para cargas de propósito general (web, aplicaciones, pruebas); **1,5:1 a 2:1** para bases de datos y cargas que de verdad consumen; **1:1 y núcleos fijados** para lo sensible a latencia (telefonía, *trading*, tiempo real). Un nodo con 2 × 32 núcleos (64 núcleos, 128 *threads*) soporta 200-250 vCPU de uso general.

Señales de que te has pasado: en las VM, **tiempo de robo** (`%steal` en `top`/`vmstat`; > 5-10 % sostenido es que el hipervisor no les da CPU cuando la piden); en el *host*, la cola de ejecución (`load average` muy por encima del número de núcleos) y `perf kvm stat` con muchas salidas de VM por espera. Y una regla contraria a la intuición: **menos vCPU por VM es mejor**. Una VM de 16 vCPU que usa 2 obliga al planificador a encontrar hueco para 16 *threads* a la vez (en KVM el efecto es menor que en otros hipervisores, pero el guest desperdicia *spinlocks* y planificación); da 2-4 vCPU y amplía cuando la medida lo pida.

**2. RAM: overcommit poco o nada.** La RAM no es elástica: si las VM usan de verdad lo asignado, el *host* pagina a disco y todo se arrastra. Reglas: suma de RAM asignada ≤ RAM física − 10-15 % para el *host* (ZFS ARC, caché, los propios procesos QEMU); **ballooning** (el *driver* `virtio-balloon` permite al *host* reclamar RAM del guest) como colchón para picos, no como forma de asignar más; **KSM** (fusión de páginas idénticas entre VM) ahorra 10-30 % si hay muchas VM con el mismo SO, a cambio de CPU para escanear y de un riesgo lateral teórico entre VM de distintos inquilinos (desactívalo en entornos multi-inquilino); y **huge pages** (`hugepages` de 2 MB o 1 GB) para las VM grandes de bases de datos: menos fallos de TLB, 5-15 % más rendimiento, pero la memoria queda reservada y sin *overcommit*.

**3. NUMA: la causa de «esta VM va lenta sin razón».** Un servidor de dos *sockets* tiene dos nodos NUMA: cada CPU tiene su memoria local (rápida) y la del otro socket (30-50 % más lenta, y pasa por el enlace entre CPU). Una VM con vCPU en un nodo y memoria en el otro, o repartida sin orden, pierde rendimiento de forma invisible (la CPU «está al 60 %» pero cada acceso a memoria es lento).

- Para VM pequeñas (≤ núcleos de un socket, ≤ RAM de un socket), KVM/Proxmox intenta ubicarlas en un solo nodo; ayúdalo con `numa: 1` en Proxmox y sin sobrecargar un nodo frente al otro (`numastat -c qemu` muestra dónde está la memoria de cada VM; `numactl -H` el reparto físico).
- Para VM grandes que cruzan sockets, **expón la topología NUMA al guest** (`numa0:` y `numa1:` en la configuración de Proxmox, con `cpus` y `memory` por nodo que coincidan con el *host*) para que el SO de la VM y su base de datos tomen decisiones correctas de localidad.
- Para las sensibles: fijar vCPU a núcleos (`affinity` en Proxmox 7.3+, `vcpupin` en libvirt) y la memoria al nodo correspondiente, y dejar al *host* sus propios núcleos (`isolcpus` es demasiado; basta con no fijar VM en los núcleos donde corren los procesos del *host*).
- Discos y NIC también tienen afinidad NUMA (`/sys/class/net/eth0/device/numa_node`): un *passthrough* de NIC a una VM en el otro socket cruza el enlace en cada paquete.

**4. Almacenamiento y red para que la virtualización no sea el cuello de botella**: discos virtuales con `virtio-scsi` (o `virtio-blk`) y `iothread`, `cache=none` para bases de datos (la caché de páginas del *host* no aporta y miente sobre `fsync`), `discard=on` y `ssd=1` para que el guest libere espacio; red con `virtio-net` y **multiqueue** (`queues=4` para VM con mucho tráfico), y SR-IOV o *passthrough* solo para lo que necesite latencia de red mínima. Almacenamiento compartido (Ceph integrado en Proxmox, NFS/iSCSI de una cabina, o ZFS con réplica) es lo que habilita el siguiente punto.

**5. Migración en vivo**: mueve una VM entre nodos sin apagarla (la memoria se copia en rondas mientras la VM sigue; al final una pausa de decenas de ms). Requisitos: almacenamiento compartido (o migración con disco, más lenta), **el mismo tipo de CPU expuesto a la VM** en todos los nodos (`cpu: x86-64-v3` o un modelo concreto en vez de `host`, porque con `host` una VM que arrancó en un Xeon con AVX-512 no puede moverse a un EPYC sin él; elige el mínimo común de los nodos y planifica las compras para no romperlo), red dedicada de migración (10/25 GbE; con 1 GbE una VM de 64 GB tarda 10+ minutos y puede no converger si escribe mucho: `migrate_set_capability auto-converge`/compresión ayudan), y la **alta disponibilidad** de Proxmox (grupo HA con *fencing* por *watchdog* y quórum de al menos 3 nodos o 2 + QDevice: con 2 nodos sin tercero, una partición de red deja a los dos sin saber quién manda).

**Dimensionamiento para 80 VM, con un ejemplo**: supón media de 4 vCPU y 8 GB → 320 vCPU y 640 GB. Con 4:1 de CPU: 80 núcleos físicos; con 15 % de reserva de RAM: ~750 GB. Tres nodos de 2 × 16 núcleos y 384 GB (96 núcleos y 1,15 TB totales) lo cubren con **N+1**: si un nodo cae, los otros dos (64 núcleos, 768 GB) absorben las 80 VM al 5:1 de CPU y con la RAM justa; cuatro nodos dan margen de crecimiento. Dimensiona siempre para N−1 nodos, no para N: la alta disponibilidad que no cabe no existe.

**Verificación**: `pvesh get /nodes/*/status` o el panel con RAM asignada vs real por nodo (la real por debajo del 85 %); `%steal` en una muestra de VM bajo carga normal < 5 %; `numastat -c qemu` sin VM con memoria mitad y mitad entre nodos salvo las grandes con NUMA expuesto; migración en vivo de la VM más grande cronometrada con un `ping` continuo desde fuera (una o dos pérdidas, no más) y de la VM de base de datos con `pgbench` corriendo (sin errores); y la **prueba de pérdida de un nodo** (apagarlo de golpe): las VM del grupo HA rearrancan en los otros en 2-3 minutos y el clúster conserva quórum (`pvecm status`).""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Vamos a renovar la red del centro de datos. Me proponen una arquitectura spine-leaf con VXLAN y BGP EVPN en vez de la clásica de tres capas con VLAN y spanning tree. ¿Qué gano y cómo la dimensiono?"},
            {
                "role": "assistant",
                "content": """La red clásica de tres capas (acceso, agregación, núcleo) con VLAN extendidas y *spanning tree* tenía dos problemas que crecen con el centro de datos: el tráfico **este-oeste** (servidor a servidor, que hoy es el 70-80 % del total) sube hasta la agregación y baja, y *spanning tree* bloquea la mitad de los enlaces para evitar bucles y converge en segundos cuando algo falla. **Spine-leaf** es una topología donde cada *leaf* (switch de acceso, en el rack) se conecta a **todos** los *spines*, nunca entre sí: cualquier servidor está a exactamente dos saltos de cualquier otro, todos los enlaces trabajan (ECMP), y añadir capacidad es añadir *spines* o *leaves* sin rediseñar.

**1. Lo que ganas con cada pieza**:

- **Spine-leaf (topología)**: latencia uniforme y predecible, ancho de banda que escala horizontalmente, sin bucles de capa 2 en el núcleo (todo enrutado: *routed fabric*), y un fallo de *spine* reduce capacidad en 1/N en vez de dejar un rack sin conectividad.
- **BGP como protocolo de la *fabric*** (eBGP entre *leaves* y *spines*, un ASN por *leaf* o el diseño con ASN por *pod*): un solo protocolo maduro, con políticas, visible con herramientas estándar (`show bgp`, `vtysh` en FRR), convergencia rápida con BFD (< 300 ms), y compatible entre fabricantes. OSPF/IS-IS funcionan también; BGP se ha impuesto por operabilidad.
- **VXLAN (encapsulación)**: lleva capa 2 (una VLAN de un inquilino o de un clúster que necesita el mismo segmento en varios racks) **sobre** la *fabric* enrutada, con 16 millones de identificadores (VNI) frente a 4094 VLAN. Las máquinas virtuales pueden migrar entre racks manteniendo su IP sin extender VLAN por *spanning tree*.
- **EVPN (plano de control)**: BGP distribuye las direcciones MAC/IP de los extremos de los túneles VXLAN en vez de aprenderlas por inundación; da **anycast gateway** (cada *leaf* es la puerta de enlace de sus servidores: el tráfico entre subredes se enruta en el primer salto), movilidad de hosts, multi-inquilino con VRF, y ARP suprimido (menos *broadcast*).

**2. Dimensionar**: se parte de los puertos de servidor y la **sobresuscripción** aceptable (ancho de banda de servidores hacia un *leaf* dividido por el ancho de banda de ese *leaf* hacia los *spines*).

- Por rack: cuenta servidores × velocidad × 2 (dos NIC, a dos *leaves* distintos en MLAG/ESI-LAG, o activo-pasivo). Ejemplo: 20 servidores × 2 × 25 GbE = 1 Tb/s de acceso.
- *Leaf*: un switch con 48 × 25 GbE + 8 × 100 GbE de *uplink* (800 Gb/s): sobresuscripción 1000/800 = **1,25:1** si todos los puertos están a tope; con 4 × 100 GbE, 2,5:1. Para propósito general, **3:1** es aceptable; para almacenamiento distribuido (Ceph), HPC o entrenamiento de IA, **1:1** (sin sobresuscripción) o cerca.
- *Spines*: cada *leaf* conecta a todos; con 4 *spines* y 8 *uplinks* por *leaf*, 2 enlaces por *spine*. El número de puertos de los *spines* limita cuántos *leaves* caben (un *spine* de 32 × 100 GbE con 2 enlaces por *leaf* → 16 racks; más racks → *spines* de 64 puertos, o un tercer nivel de *super-spines* entre *pods*). Dos *spines* es el mínimo; cuatro dan mejor tolerancia (un fallo quita el 25 %, no el 50 %).
- *Border leaves*: dos switches dedicados a la salida (cortafuegos, balanceadores, Internet, WAN) y a las conexiones hacia fuera de la *fabric*; mantén la *fabric* limpia de servicios.
- Reserva: 20-30 % de puertos libres por *leaf* y la posibilidad de duplicar *spines*.

**3. Direccionamiento y configuración (lo que simplifica la operación)**: enlaces punto a punto *leaf-spine* con **BGP unnumbered** (IPv6 link-local, sin asignar /31 a cada enlace: FRR, Cumulus/NVIDIA, Arista, SONiC lo soportan) y una *loopback* por switch como extremo VXLAN (VTEP); una red de gestión fuera de banda separada (sí, con sus propios switches baratos de 1 GbE y consola serie: cuando la *fabric* falla, es la única forma de entrar); configuración **generada** desde un modelo (Ansible con plantillas Jinja, o una herramienta como Nautobot/NetBox como fuente de verdad y la configuración derivada) y nunca escrita a mano switch a switch; y la misma imagen de software en toda la *fabric*.

**4. Lo que puede salir mal**: **MTU**: VXLAN añade 50 bytes; la *fabric* debe llevar MTU 9216 (jumbo) para que los servidores puedan usar 9000 o al menos 1500 sin fragmentación: un `ping -M do -s 8972` entre servidores de racks distintos lo comprueba. **ECMP y flujos grandes**: el reparto es por *hash* de flujo; un único flujo (una copia de 100 GB) usa un solo enlace; es normal, no un fallo. **Bucles en el borde**: donde conectes algo en capa 2 (un switch antiguo, un hipervisor con *bridge*) sigue habiendo riesgo; *storm control* y *BPDU guard* en los puertos de servidor. **Multicast o ingress replication** para BUM (*broadcast/unknown/multicast*): con EVPN, *ingress replication* es lo habitual y evita configurar multicast en la *fabric*. **Tablas**: los *leaves* tienen límites de MAC/host (decenas a cientos de miles); con muchas VM por rack, compruébalo en la hoja de datos.

**Verificación**: `show bgp summary` en cada *spine* con todos los *leaves* `Established` y los prefijos esperados; `show bgp l2vpn evpn` con las MAC/IP de los servidores aprendidas; `ping -M do -s 8972` y `iperf3 -P 8` entre servidores de racks distintos acercándose a la velocidad de NIC; **desconecta un *spine*** durante una prueba de `iperf3` sostenida: pérdida de capacidad proporcional y recuperación en < 1 s (BFD), sin corte; desconecta un *uplink* de un *leaf*: igual; migra una VM entre racks con un `ping` continuo: una o dos pérdidas; y la **configuración regenerada desde el modelo** aplicada a un switch de laboratorio da exactamente la que está en producción (`diff` vacío): si no, la fuente de verdad ya no lo es.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo calculo cuántos servidores necesito para un servicio con cierto tráfico? Me gustaría algo más riguroso que «añadir el doble por si acaso»."},
            {
                "role": "assistant",
                "content": """Hay una herramienta de 70 años para esto: la **teoría de colas**. Un servidor que atiende peticiones es una cola, y dos resultados sencillos dicen casi todo lo que necesitas: la **ley de Little** (cuántas peticiones hay en vuelo) y la relación entre **utilización y tiempo de espera**, que explica por qué un servidor al 90 % de uso va lento aunque «le quede un 10 %».

**1. Ley de Little**: `L = λ × W`. Las peticiones en el sistema (L) son igual a la tasa de llegada (λ, peticiones/s) por el tiempo que cada una pasa dentro (W, s). Si recibes 2000 peticiones/s y cada una tarda 50 ms, tienes **100 peticiones en vuelo** en todo momento. Eso te dice cuántas conexiones, hilos o *workers* necesitas como mínimo: con 100 en vuelo, un pool de 50 hilos deja 50 esperando siempre. Y al revés: si tus *workers* están ocupados 100 en 100 y la latencia sube, Little dice que la latencia observada **es** `L / λ`: la cola la estás viendo en el tiempo de respuesta.

**2. Utilización y espera**: con llegadas aleatorias (lo normal en tráfico web), el tiempo medio de espera en cola de un servidor crece como `ρ / (1 − ρ)` veces el tiempo de servicio, donde ρ es la utilización (M/M/1). Al 50 %, esperas en media lo mismo que tarda el servicio (latencia total 2×); al **80 %, 4×**; al 90 %, 9×; al 95 %, 19×. La curva es una pared, y los **percentiles altos** empeoran antes que la media. Por eso la regla práctica: dimensionar para una utilización objetivo del **60-75 %** en el pico, no del 90 %. Con varios servidores (M/M/c) la pared se desplaza a la derecha (más servidores toleran más utilización con la misma espera: un pool de 16 al 85 % espera menos que uno de 2 al 85 %), pero la forma es la misma.

**3. El cálculo, paso a paso** con un ejemplo: una API con pico previsto de **3000 peticiones/s**, tiempo de servicio medio de **40 ms de CPU** por petición (medido: CPU-segundos consumidos por el proceso dividido por peticiones atendidas, no la latencia, que incluye esperas), y objetivo de latencia p99 < 200 ms.

- Capacidad de un núcleo: 1 / 0,040 = **25 peticiones/s por núcleo** al 100 %. Al 70 % objetivo: 17,5/s por núcleo.
- Núcleos necesarios en el pico: 3000 / 17,5 ≈ **172 núcleos** de los que de verdad ejecutan la aplicación (descontando lo que usan el SO, los agentes, el *runtime* y el GC: suma un 15-25 %). ≈ 210 núcleos.
- En servidores de 32 vCPU: 7 servidores. Con **N+1** para poder perder uno (o hacer un despliegue sin perder capacidad): 8. Si están en 3 zonas de disponibilidad y quieres sobrevivir a la caída de una zona con la misma latencia, dimensiona para que **dos** zonas lleven todo el pico: 8 × 1,5 = 12 (4 por zona).
- Comprueba el resto de recursos con la misma lógica: memoria por petición en vuelo (Little: 3000 × 0,05 s = 150 en vuelo por... toda la flota; por servidor, 150/12 ≈ 13 en vuelo × memoria por petición), conexiones a la base de datos (en vuelo × fracción del tiempo que tienen conexión), ancho de banda (peticiones × tamaño medio de respuesta × 8), y **el siguiente cuello de botella**: si la base de datos atiende 5000 consultas/s como máximo y cada petición hace 3, tu límite real son 1667 peticiones/s y los servidores de aplicación no importan.

**4. Variabilidad y picos**: el tráfico no es plano. Mide el pico real en ventanas cortas (**1-5 minutos**, no la media horaria: la media esconde picos de 2-3× dentro de la hora), la relación pico/media del día y de la semana, los eventos previstos (campañas, lanzamientos) y un factor de crecimiento a 6-12 meses. El autoescalado cubre crecimiento lento (minutos para añadir un servidor), **no** picos de segundos: para esos, la capacidad tiene que estar ya o el sistema debe degradar con gracia (colas, respuestas en caché, *rate limiting*, *load shedding*: rechazar pronto lo que no vas a poder atender, en vez de aceptarlo y fallar tarde para todos).

**5. Mide, no supongas**: el tiempo de servicio **cambia** con la carga (contención de bloqueos, caché que no cabe, GC más frecuente) y hay que verificarlo con una **prueba de carga** que suba la tasa gradualmente (k6, Locust, Gatling, `wrk2` con tasa fija) y registre latencia p50/p99 y uso de CPU por tasa: la gráfica tiene un codo, y ese codo es tu capacidad real por servidor; el resto del cálculo se recalibra con él. Después, en producción, **utilización por servidor y latencia p99** juntas en el mismo panel: si la p99 empieza a subir al 65 % de CPU, el modelo te dice que ahí está tu pared y que el objetivo de utilización baja.

**6. Lo que la teoría te ahorra**: «el doble por si acaso» a veces es poco (si el tiempo de servicio crece bajo carga o el cuello está en la base de datos) y a veces es un 60 % de dinero tirado. El modelo, con tres números medidos (tasa pico, tiempo de servicio, objetivo de latencia) y la curva `ρ/(1−ρ)`, da un número defendible y, sobre todo, dice **qué** medir cuando cambie.

**Verificación**: la prueba de carga sobre un servidor confirma su capacidad al 70 % con la p99 dentro del objetivo; con la flota desplegada, una prueba al pico previsto × 1,2 en *staging* (o en producción con tráfico sintético fuera de hora si el entorno lo permite) mantiene la p99; un servidor apagado durante la prueba no la rompe (N+1 real); y el panel de producción tras el lanzamiento muestra utilización en el pico cerca del valor diseñado: si está muy por debajo, sobredimensionaste y puedes reducir; si la p99 sube antes de lo previsto, el tiempo de servicio bajo carga era mayor que el medido y toca recalibrar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Me han asignado integrar una aplicación moderna con el mainframe del banco (z/OS, COBOL, CICS, DB2). No sé nada de mainframes. ¿Qué necesito entender y cómo se integra?"},
            {
                "role": "assistant",
                "content": """Un mainframe IBM Z con z/OS es un ordenador diseñado para **transacciones y lotes con fiabilidad extrema**: hardware redundante en todo (CPU, memoria, E/S), décadas de compatibilidad binaria (programas de 1985 corren sin recompilar), y un sistema operativo pensado para ejecutar miles de transacciones por segundo con tiempos de respuesta predecibles y para procesar lotes de millones de registros por la noche. No es un servidor viejo; es otra cultura de computación con sus propios términos, y la integración funciona bien cuando los respetas.

**1. Vocabulario mínimo**:

| Término | Qué es (equivalente aproximado) |
|---|---|
| **z/OS** | el sistema operativo (hay también z/VM, z/Linux: Linux normal en el mismo hardware) |
| **LPAR** | partición lógica: una máquina virtual de hardware; un mainframe corre varias (producción, pruebas, desarrollo) |
| **Dataset** | «archivo», pero con estructura: secuencial, particionado (PDS/PDSE: una «carpeta» de miembros), **VSAM** (archivos indexados: KSDS por clave), con registros de longitud fija o variable y nombres como `PROD.CLIENTES.MAESTRO` |
| **JCL** | *Job Control Language*: el «script» que describe un trabajo por lotes: qué programa ejecutar y qué datasets le corresponden a cada nombre lógico (DD) |
| **Batch / JES2** | los trabajos nocturnos (cierre contable, extractos, liquidaciones) que planifica el *spool* JES2 con herramientas como Control-M/TWS |
| **CICS** | el monitor de transacciones: ejecuta programas COBOL (o PL/I, Java) en respuesta a transacciones en línea con latencias de milisegundos; equivale a un servidor de aplicaciones |
| **IMS** | otro monitor transaccional y base de datos jerárquica, en muchos bancos |
| **DB2 for z/OS** | la base de datos relacional (SQL estándar en su mayor parte) |
| **COBOL** | el lenguaje de la lógica de negocio: registros de estructura fija (`COPYBOOK`: la definición de un registro, equivalente a un *struct*/esquema), aritmética decimal exacta (`COMP-3` empaquetado) |
| **TSO/ISPF, SDSF** | la sesión interactiva y los paneles de pantalla 3270; `SDSF` para ver trabajos y su salida |
| **RACF** | seguridad: usuarios, grupos, permisos sobre datasets y recursos |
| **EBCDIC** | la codificación de caracteres: **no es ASCII**; toda integración convierte |
| **MIPS / MSU** | la medida de consumo; el software del mainframe se licencia por consumo pico, y por eso «cada ciclo cuesta dinero»: una integración que machaque CICS con llamadas innecesarias sube la factura mensual |

**2. Formas de integración, de más moderna a más tradicional**:

- **z/OS Connect (APIs REST)**: expone programas de CICS/IMS y consultas DB2 como APIs REST con OpenAPI, haciendo la conversión JSON ↔ COPYBOOK y EBCDIC ↔ UTF-8 por configuración. Es la vía recomendada hoy si el banco lo tiene: tu aplicación llama a `POST /clientes/{id}/saldo` como a cualquier API. Lo que negocias con el equipo del mainframe es el **contrato** (qué programa, qué COPYBOOK, qué campos).
- **MQ (IBM MQ)**: colas de mensajes; el mainframe y tu aplicación se hablan de forma asíncrona y fiable; muy común para operaciones que no necesitan respuesta inmediata o para desacoplar picos. Tu lado usa el cliente MQ (JMS, o la biblioteca nativa) y, de nuevo, el formato del mensaje es un COPYBOOK que hay que traducir (hay bibliotecas que leen COPYBOOK y generan el *parser*: `cb2xml`, JRecord, las de Java de IBM).
- **CICS Transaction Gateway / conectores JCA**: llamada directa a un programa CICS desde Java; más acoplada.
- **DB2 por JDBC/ODBC (DRDA)**: leer directamente la base de datos. Posible y rápido para consultas, pero **cuidado**: te saltas la lógica de negocio que vive en COBOL, puedes bloquear tablas que las transacciones necesitan, y cada consulta consume MIPS; acuérdalo con el DBA y usa réplicas o ventanas si es para informes.
- **Lotes e intercambio de archivos**: el mainframe genera un dataset secuencial de noche y lo transfiere (**Connect:Direct**, SFTP con conversión, o FTP con `TYPE E`/`TYPE A`); tu sistema lo procesa. Para volúmenes grandes sigue siendo lo más eficiente y barato. El archivo viene con registros de longitud fija, campos **COMP-3** y EBCDIC: necesitas el COPYBOOK y una biblioteca de lectura; pide que te lo entreguen ya convertido a UTF-8 y CSV/JSON si el equipo del mainframe puede (un paso de `SORT`/`ICETOOL` o un programa lo hace en segundos).
- **Emulación de pantalla 3270** (*screen scraping*): automatizar lo que haría una persona en los paneles. Último recurso: frágil ante cualquier cambio de pantalla.

**3. Lo que te va a sorprender y cómo tratarlo**:

- **Tipos de datos**: fechas como `YYYYMMDD` numérico o en formatos juliano; números decimales empaquetados (`PIC S9(13)V99 COMP-3`: 7,5 bytes con el signo en el último nibble) sin punto decimal explícito (la posición la da el COPYBOOK); campos con `LOW-VALUES`/`HIGH-VALUES` como «nulo». Nunca trates un registro como texto; usa el COPYBOOK como esquema.
- **Códigos de retorno**: un trabajo por lotes termina con `RC=0` (bien), `4` (avisos), `8`/`12` (error), o un `ABEND` (`S0C7`: dato no numérico donde se esperaba uno: casi siempre un registro de entrada mal formado... quizá el que le enviaste tú).
- **Ventanas**: el lote nocturno tiene horarios fijos; hay horas en que no se puede tocar producción; los cambios se despliegan con herramientas de gestión de cambios (Endevor, ChangeMan) y ventanas semanales. Tu ritmo de despliegue continuo no es el suyo; la integración debe tolerar que su lado cambie despacio (versiona los contratos).
- **Coste por uso**: diseña con cachés y agrupación: una pantalla web que llama al mainframe 15 veces para pintarse es un problema de factura, no solo de latencia.
- **Seguridad**: cada llamada se autentica con credenciales de RACF (un usuario técnico por aplicación, con permisos solo a las transacciones/tablas acordadas); certificados para TLS (AT-TLS en z/OS); y registro de auditoría de todo lo que tu integración ejecuta.

**4. Cómo empezar**: pide una sesión de dos horas con el equipo del mainframe para que te enseñen el flujo de la transacción que vas a usar (en SDSF y en CICS), el COPYBOOK de entrada y salida, y su entorno de pruebas (siempre hay una LPAR o región de pruebas); escribe un cliente mínimo que llame a una transacción de consulta y traduzca la respuesta; y acuerda el contrato por escrito (campos, tipos, códigos de error, volumen esperado por segundo y por noche). El código COBOL que vas a ver es legible: estructura fija, nombres largos, sin indirección; leer el programa que atiende tu transacción te explicará más que cualquier documentación.

**Verificación**: una llamada de ida y vuelta en el entorno de pruebas con un registro conocido devuelve los campos esperados **con los valores correctos** tras la conversión (comprueba un importe con céntimos, una fecha, un nombre con acentos: son los tres que fallan por EBCDIC y COMP-3); una prueba de carga a la tasa acordada sin que el equipo del mainframe vea un aumento de MSU desproporcionado; y un archivo de lote de prueba de principio a fin con el número de registros y las sumas de control coincidiendo en los dos lados.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un arquitecto de sistemas distribuidos. Comparas opciones con criterios explícitos y adviertes de los fallos comunes de cada una."},
            {"role": "user", "content": "¿Kafka, RabbitMQ o una cola gestionada tipo SQS? Necesito desacoplar servicios y procesar eventos, y quiero entender particiones, grupos de consumidores y cómo evitar perder o duplicar mensajes."},
            {
                "role": "assistant",
                "content": """Son tres herramientas para tres formas de mover mensajes: **Kafka** es un **registro (log) distribuido** que conserva los eventos y permite que muchos consumidores los lean a su ritmo, varias veces; **RabbitMQ** es un **broker de colas** clásico que enruta mensajes a colas y los borra cuando se confirman, con enrutamiento flexible y entrega por mensaje; **SQS** (y equivalentes: Pub/Sub, Service Bus) es una cola **gestionada** sin nada que operar, con semántica simple y escalado automático. La elección depende de si necesitas **historial y relectura**, **enrutamiento complejo**, o **cero operación**.

| Criterio | Kafka | RabbitMQ | SQS / Pub/Sub |
|---|---|---|---|
| Modelo | log particionado, retención por tiempo/tamaño, consumidores con *offset* | colas con confirmación por mensaje, *exchanges* para enrutar | cola (o tema+suscripciones) gestionada |
| Caso ideal | *event streaming*: muchos consumidores de los mismos eventos, reprocesar históricos, cientos de miles de msg/s, CDC, analítica en tiempo real | tareas y comandos: trabajo a *workers*, enrutamiento por clave/tema/cabecera, prioridades, TTL, RPC | desacoplar servicios en la nube sin operar nada; picos; integración con funciones serverless |
| Orden | por partición | por cola (sin consumidores concurrentes) | FIFO opcional (menor rendimiento) |
| Rendimiento | muy alto (MB/s por partición; escala por particiones) | alto (decenas de miles msg/s por nodo) | alto, elástico, con límites por cola |
| Relectura | sí (volver el *offset* atrás) | no (consumido = borrado) | no |
| Operación | la más exigente (brokers, controladores KRaft, particiones, rebalanceos); versiones gestionadas (MSK, Confluent) | media; clúster con quórum queues | ninguna |
| Latencia | ms | sub-ms a ms | decenas de ms |

**Regla rápida**: eventos de dominio que varios servicios consumen y que querrás reprocesar → Kafka. Cola de trabajos, comandos a *workers*, enrutamiento fino → RabbitMQ. Estás en una nube, el volumen es moderado y no tienes equipo de plataforma → SQS/Pub/Sub, y migra a Kafka solo cuando necesites relectura o tasas que SQS no cubra.

**2. Particiones y grupos de consumidores (Kafka)**. Un tema se divide en **particiones**; cada mensaje va a una según su **clave** (`hash(clave) mod particiones`): los mensajes con la misma clave (por ejemplo, `pedido_id`) van siempre a la misma partición, y dentro de ella el orden está garantizado. Un **grupo de consumidores** reparte las particiones entre sus miembros: cada partición la lee **exactamente un** consumidor del grupo, así que el paralelismo máximo de un grupo es el número de particiones (12 particiones, 20 consumidores → 8 ociosos). Varios grupos leen el mismo tema de forma independiente (el servicio de facturación y el de analítica, cada uno con su *offset*). Decisiones: particiones suficientes para el paralelismo futuro (no se pueden reducir y aumentarlas cambia el reparto de claves: 12-30 para empezar es común), clave que reparta bien (una clave con pocos valores crea particiones calientes), y conciencia de que un **rebalanceo** (entra o sale un consumidor) pausa el consumo del grupo unos segundos (asignación cooperativa `CooperativeStickyAssignor` lo mitiga).

**3. No perder mensajes**:

- **Productor**: `acks=all` (el líder y las réplicas en sincronía confirman), `enable.idempotence=true` (reintentos sin duplicar en la partición), `retries` altos con `delivery.timeout.ms`; en el tema, `replication.factor=3` y `min.insync.replicas=2`. En RabbitMQ: *publisher confirms*, colas duraderas (quorum queues) y mensajes persistentes. En SQS, la escritura confirmada ya es duradera.
- **Consumidor**: confirma (**commit** del *offset*, `ack`, `DeleteMessage`) **después** de procesar, nunca antes (`enable.auto.commit=false` en Kafka: el *auto commit* confirma por tiempo, y un fallo entre el *commit* y el fin del procesamiento pierde el mensaje). Si el procesamiento falla, no confirmes: se reentrega.
- **Broker**: réplicas en distintos nodos/zonas, y para RabbitMQ *quorum queues* (Raft) en vez de las clásicas espejadas.

**4. No duplicar (o, más exactamente, tolerar duplicados)**: con confirmación después de procesar, un fallo entre procesar y confirmar provoca **reentrega**: la semántica natural es ***at-least-once***. La «exactamente una vez» global no existe entre sistemas distintos; lo que existe es hacer que el duplicado **no tenga efecto**: **idempotencia** en el consumidor. Formas: una **clave de idempotencia** por mensaje (el `id` del evento) guardada en la misma transacción de base de datos que el efecto (`INSERT ... ON CONFLICT DO NOTHING` en una tabla `eventos_procesados`, y el trabajo en la misma transacción), operaciones naturalmente idempotentes (`SET estado = 'enviado'` en vez de `incrementar`), o condiciones de versión. Kafka ofrece transacciones (`isolation.level=read_committed`, *exactly-once* entre temas de Kafka con Kafka Streams), útil para procesamiento de Kafka a Kafka; en cuanto el efecto sale a una base de datos o a una API externa, vuelves a la idempotencia.

**5. El patrón que evita el fallo clásico de «guardé en la base pero no publiqué el evento»** (o al revés): **outbox transaccional**: el servicio escribe el cambio y el evento en una tabla `outbox` **en la misma transacción**; un proceso aparte (o Debezium leyendo el WAL) publica los eventos de `outbox` al broker y los marca. Ni doble escritura sin transacción ni «publicar primero y rezar».

**6. Lo demás que hay que decidir desde el principio**: **esquema de los mensajes** (Avro/Protobuf/JSON Schema con un registro de esquemas y compatibilidad hacia atrás: los consumidores viejos deben poder leer eventos nuevos), **cola de mensajes muertos** (*dead letter*: tras N reintentos el mensaje va a una cola aparte con alerta, en vez de bloquear la partición para siempre: en Kafka hay que implementarlo; en RabbitMQ y SQS es nativo), **retención** (Kafka: días; con *compaction* por clave para «último estado por entidad»), **monitorización del retraso del consumidor** (*consumer lag* en Kafka, `ApproximateAgeOfOldestMessage` en SQS, profundidad de cola en RabbitMQ: es la métrica que dice que un consumidor murió o va lento), y **reproducción**: cómo volverías a procesar un día de eventos si un consumidor tuvo un bug (en Kafka, resetear el *offset* del grupo; en los otros, no se puede: guarda los eventos en un *bucket* si lo vas a necesitar).

**Verificación**: una prueba con 100 000 mensajes numerados en la que **matas** consumidores y un broker a mitad: al final, cada número está procesado al menos una vez (nada perdido) y el efecto en la base de datos aparece exactamente una vez (idempotencia funcionando, duplicados contados en una métrica); el *lag* vuelve a cero tras los reinicios; un mensaje envenenado (JSON inválido) acaba en la cola de muertos en N intentos sin frenar al resto; y en Kafka, resetear el *offset* del grupo de pruebas a hace una hora reprocesa sin crear efectos nuevos. Ese banco de pruebas, automatizado, es más valioso que cualquier comparativa.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Vamos a servir usuarios en Europa, América y Asia y quieren latencias bajas en todos lados. ¿Cómo se diseña un servicio multi-región y qué problemas fundamentales de sistemas distribuidos me voy a encontrar?"},
            {
                "role": "assistant",
                "content": """El problema de fondo es la **velocidad de la luz**: Fráncfort–Virginia son ~90 ms de ida y vuelta, Fráncfort–Singapur ~160 ms. Cualquier operación que necesite acuerdo entre regiones paga ese coste **por cada ronda**. Servir lecturas cerca del usuario es fácil (réplicas, caché, CDN); el diseño de verdad está en las **escrituras**: qué datos pueden escribirse en varias regiones a la vez y qué pasa cuando dos regiones no se ven. Los conceptos que lo gobiernan:

**1. Lo que no puedes esquivar**:

- **Consistencia frente a disponibilidad bajo partición** (CAP, mejor formulado por PACELC): cuando dos regiones no pueden comunicarse, o dejas de aceptar escrituras en una de ellas (consistencia) o aceptas en ambas y resuelves conflictos después (disponibilidad). Y aun **sin** partición, elegir consistencia fuerte entre regiones cuesta la latencia de la ronda intercontinental en cada escritura. No hay configuración que lo evite; hay decisión por tipo de dato.
- **Consenso**: para que varias réplicas acuerden un orden de escrituras sin perder ninguna hace falta un protocolo (Raft/Paxos) y una **mayoría** de nodos: 3 regiones → cada *commit* espera a 2; con la mayoría en una región, los *commits* desde las otras pagan la ida y vuelta. Es la base de etcd, CockroachDB, Spanner, Zookeeper, y de la elección de líder de Patroni.
- **Relojes**: los relojes de máquinas distintas no coinciden (NTP: decenas de ms; PTP: µs; Spanner usa GPS y relojes atómicos), así que **no puedes ordenar eventos de dos regiones por su marca de tiempo**. Se usan relojes lógicos (vector clocks, HLC), versiones monótonas por entidad, o se acepta que «el último gana» con marcas de tiempo es una aproximación que a veces pierde escrituras.
- **Fallos parciales**: una región lenta (no caída) es peor que una caída: los *timeouts* se agotan, las colas crecen, los reintentos duplican. Todo lo que cruza regiones necesita *timeouts* cortos, *circuit breakers*, reintentos con *backoff* y presupuesto, y **idempotencia** (la petición repetida no debe repetir el efecto).

**2. Los patrones, de simple a complejo**:

| Patrón | Escrituras | Lecturas | Cuándo |
|---|---|---|---|
| **Una región primaria + CDN y caché en el borde** | solo en la primaria (lat. intercontinental para usuarios lejanos en escrituras) | estático y cacheable desde el borde (< 30 ms en todo el mundo); dinámico desde la primaria | la mayoría de productos: las escrituras son el 5-10 % y toleran 150 ms; empieza aquí |
| **Primaria + réplicas de lectura regionales** | en la primaria | locales (con retraso de réplica de decenas de ms a segundos: la aplicación debe tolerar leer su propia escritura «vieja»: leer de la primaria justo tras escribir, o *session consistency*) | lecturas dinámicas dominantes y sensibles a latencia |
| **Particionado por región (*geo-sharding*)** | cada usuario/inquilino tiene su región «casa» donde se escribe y se lee; el resto de regiones solo enrutan | locales para su región | datos con dueño geográfico claro (usuarios, inquilinos, países) y requisitos de residencia de datos (RGPD): es el patrón más potente y más barato en complejidad, porque evita conflictos por diseño |
| **Activo-activo con resolución de conflictos** | en cualquier región, replicación asíncrona bidireccional y resolución (último gana, CRDT, lógica de negocio) | locales | datos que se pueden fusionar: contadores, carritos, preferencias, documentos colaborativos (CRDT); **no** para saldos, inventario ni unicidad |
| **Base de datos distribuida con consenso global** (Spanner, CockroachDB, YugabyteDB, DynamoDB Global Tables en modo fuerte) | en cualquier región, con consistencia fuerte; latencia de *commit* = ronda a la mayoría (50-150 ms) | locales con *follower reads* (ligeramente antiguas) o fuertes (pagan ronda) | cuando necesitas transacciones globales fuertes y aceptas la latencia de escritura y el coste operativo/económico |

**3. Un diseño típico combinado**: enrutamiento global por anycast/DNS geográfico a la región más cercana; **todo lo estático y lo cacheable** en CDN; **cada usuario asignado a una región casa** (geo-sharding) donde viven sus datos y se procesan sus escrituras (si viaja, su petición se reenvía a su región casa: 100 ms de más en vez de datos inconsistentes); **catálogo y configuración** (datos globales que cambian poco) replicados asíncronamente a todas las regiones y leídos en local; **inventario, pagos y unicidad** en un único lugar por entidad (la región casa del producto o del comercio, o un servicio con consenso) porque no se pueden fusionar; **eventos** entre regiones por un bus replicado (Kafka MirrorMaker, colas regionales) con idempotencia en los consumidores; y una **región de recuperación** por cada casa (la réplica asíncrona de la región casa en otra región, con conmutación: RPO de segundos).

**4. Los errores que se repiten**: *microservicios* que se llaman entre regiones en cada petición (una petición que cruza el océano tres veces son 450 ms: mantén las dependencias de una petición **dentro** de la región); contadores globales con *UPDATE* en varias regiones (usa CRDT o un dueño); unicidad (nombre de usuario, correo) comprobada localmente y escrita en dos regiones a la vez (siempre un dueño global: la región casa del *shard* de ese nombre, o un servicio de reserva); «último gana» por marca de tiempo entre regiones con relojes desincronizados (pierde escrituras y nadie lo ve); *timeouts* de 30 s que convierten una región lenta en una caída global; y probar solo con regiones sanas (inyecta latencia y particiones con `tc netem` o herramientas de caos entre regiones antes de producción).

**Verificación**: mide desde clientes reales o sintéticos en cada continente (catchpoint, los *probes* del proveedor, o VM pequeñas) la latencia p95 de las lecturas (< 50 ms con CDN/replica local) y de las escrituras (lo que el diseño prometió: local para la región casa); provoca una **partición** entre dos regiones (bloquea el tráfico entre ellas en el cortafuegos durante 10 minutos): cada región sigue sirviendo a sus usuarios casa, los usuarios «de viaje» reciben un error claro o una degradación conocida, nada se pierde ni se duplica al restablecer (compara recuentos y sumas por entidad); y una prueba de **conmutación de región casa** cronometrada (RTO) con el RPO medido en el último evento replicado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "¿Cómo diseño la red (VPC) de una cuenta de nube para producción? Subredes, NAT, acceso privado a servicios, conexión con la oficina y con otras cuentas."},
            {
                "role": "assistant",
                "content": """Una VPC bien diseñada tiene **direccionamiento que no se solapará** con nada que vayas a conectar, **capas** de subredes por exposición, salida a Internet controlada, acceso a los servicios del proveedor **sin pasar por Internet**, y una forma de conectar cuentas y oficinas que no sea un plato de espaguetis de *peerings*. Es barato hacerlo bien al principio y caro cambiar el direccionamiento después.

**1. Direccionamiento.** Un plan global en un documento (o en IPAM del proveedor): un bloque grande por **entorno y región** que no se solape con la oficina ni con otras cuentas: por ejemplo `10.0.0.0/8` para la nube repartido en `/16` por VPC (`10.10.0.0/16` prod eu-west-1, `10.11.0.0/16` prod us-east-1, `10.20.0.0/16` staging...), la oficina en `172.16.0.0/12`, y nada en `192.168.0.0/16` (es lo que usan todas las redes domésticas y las VPN de los portátiles). Un `/16` por VPC da 65 000 direcciones: parece mucho hasta que Kubernetes asigna una IP por pod; para clústeres, un CIDR secundario o subredes `/19` reservadas para pods.

**2. Subredes por capa, en **tres** zonas de disponibilidad** (una subred por capa y zona):

| Capa | Qué hay | Ruta por defecto | Ejemplo (por zona) |
|---|---|---|---|
| **Pública** | balanceadores de carga de Internet, NAT gateways, bastión (si lo hay) | Internet Gateway | `/24` |
| **Privada de aplicación** | servidores, contenedores, nodos de Kubernetes, funciones | NAT gateway (solo salida) | `/20` |
| **Privada de datos** | bases de datos, cachés, colas; **sin ruta a Internet** | ninguna (ni NAT) | `/22` |
| (Opcional) **Tránsito/gestión** | *endpoints* de VPN, herramientas | según uso | `/24` |

Los servidores **nunca** tienen IP pública: entran por el balanceador y salen por NAT. Las bases de datos **no** tienen ruta a Internet; sus parches llegan por el servicio gestionado o por un repositorio interno. **Grupos de seguridad** por rol que referencian otros grupos, no rangos de IP (`bd` acepta 5432 **desde el grupo** `app`; `app` acepta 8080 desde el grupo `balanceador`): así escalar o cambiar IPs no toca reglas. Las ACL de red solo para denegaciones amplias (bloquear un rango hostil), no para la lógica fina.

**3. Salida a Internet**: **un NAT gateway por zona** (si pones uno solo, la caída de su zona deja a las otras sin salida, y el tráfico entre zonas se cobra), y conciencia de su coste por GB: todo lo que la aplicación descargue de S3, del registro de contenedores, de las actualizaciones, pasa por él y se paga, salvo que lo saques por *endpoints* privados (siguiente punto). Para un control estricto de a qué dominios se puede salir, un proxy de salida o el cortafuegos de red del proveedor con reglas por FQDN.

**4. Acceso privado a los servicios del proveedor**: **VPC endpoints** (AWS: *gateway endpoints* para S3 y DynamoDB, gratis y obligatorios; *interface endpoints*/PrivateLink para el resto: ECR, Secrets Manager, STS, CloudWatch, SSM...; GCP: Private Google Access; Azure: Private Endpoints y Service Endpoints). El tráfico a esos servicios no sale a Internet ni pasa por NAT: más barato, más rápido y permite políticas de *endpoint* («desde esta VPC solo se puede acceder a estos buckets») que son una capa de defensa contra la exfiltración. La subred de datos puede alcanzar S3 para copias sin tener ruta a Internet.

**5. Conectar cuentas y oficinas**: con más de dos o tres VPC, el *peering* par a par no escala (no es transitivo: cada par necesita su conexión y sus rutas). Usa un **hub de tránsito** (AWS Transit Gateway, Azure Virtual WAN/hub, GCP Network Connectivity Center / VPC compartida): cada VPC se conecta al hub, el hub enruta entre ellas según tablas que tú controlas (prod no habla con dev; todo habla con la VPC de servicios compartidos: DNS, registros, herramientas). La **oficina** llega al hub por **VPN site-to-site** (IPsec, dos túneles para redundancia, BGP para rutas dinámicas) y, si necesita ancho de banda o latencia estables, por un **enlace dedicado** (Direct Connect, ExpressRoute, Interconnect) con la VPN como respaldo. Los **empleados remotos**, por una VPN de cliente (o mejor, un acceso *zero trust*/*identity-aware proxy* que no exige estar «en la red»). Y un **DNS privado** compartido (zonas privadas de Route 53 asociadas a todas las VPC, resolutores de entrada/salida para que la oficina resuelva nombres de la nube y viceversa).

**6. Multi-cuenta**: una cuenta por entorno (prod, staging, dev) y cuentas separadas para red, seguridad/registros y servicios compartidos (la *landing zone*: Control Tower / Azure Landing Zones / GCP organization folders), con la red en la cuenta de red y **compartida** a las demás (Resource Access Manager comparte subredes del Transit Gateway; VPC compartida en GCP). Así los equipos de aplicación despliegan en subredes que no pueden alterar, y las reglas de salida y los registros de flujo están en un solo sitio.

**7. Observabilidad y registro**: **flow logs** de la VPC a S3/CloudWatch (quién habla con quién; esencial en incidentes), registros de consultas DNS (Route 53 Resolver query logs: los dominios de mando y control se ven aquí), y alertas sobre cambios en grupos de seguridad, rutas y *gateways* (Config/EventBridge). Y todo en **Terraform**, con la VPC en su propia raíz de estado, porque es lo que menos cambia y lo que más daño hace al cambiar.

**Verificación**: desde una instancia en la subred de datos, `curl https://example.com` falla (sin ruta) y `aws s3 ls s3://bucket-copias` funciona (*endpoint*); desde una de aplicación, la salida a Internet pasa por el NAT de **su** zona (`curl ifconfig.me` devuelve la IP elástica de ese NAT) y `traceroute` a un servicio con *endpoint* no sale de la VPC; desde la oficina, `psql` a la base de datos privada por la VPN funciona y por Internet no (no tiene IP pública); una VPC de dev **no** alcanza a prod a través del hub (`nc -zv` con timeout); los flow logs muestran los rechazos (`REJECT`) de esas pruebas; y `terraform plan` sobre la raíz de red dice «No changes».""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "We're building a private cloud and want Ceph as the storage backend for VM disks, object storage and some shared filesystems. How should I design the cluster so it performs well and doesn't fall over?"},
            {
                "role": "assistant",
                "content": """Ceph gives you block (RBD), object (RGW, S3-compatible) and file (CephFS) from one pool of commodity servers, with no single point of failure, scaling by adding nodes. It falls over when people underprovision the parts that are not disks: network, the write journal/DB device, the number of nodes relative to the replication factor, and monitoring of the thing that actually matters (placement group health). Design from those constraints outward.

**1. Topology and failure domains.** Ceph places replicas according to the CRUSH map; tell it the truth about your physical layout (host → rack → room) so that three replicas never land in the same rack. Minimum sane production cluster: **5 OSD nodes** (3 is the bare minimum for size-3 replication, but one node down leaves you with no spare, and recovery needs somewhere to rebuild to), **3 or 5 monitors** (odd number; quorum-based; small, low-latency SSD for the monitor store; they can share hardware with managers but not with busy OSDs in small clusters), **2 managers** (active/standby), and MDS nodes only if you run CephFS (2 for active/standby, more for scale).

**2. Data protection**: **replication size 3, min_size 2** for RBD and anything latency-sensitive (3× raw capacity cost, best latency, fastest recovery). **Erasure coding** (e.g. 4+2: 1.5× overhead, tolerates two failures) for RGW object storage and cold data: lower cost, higher CPU and latency on writes, slower recovery; RBD on EC works (with a replicated metadata pool) but is not where you want your database VMs. Never run `size 2`: a single disk failure during a scrub mismatch leaves you with no way to know which copy is right.

**3. Hardware per OSD node** (the ratios matter more than the brands):

- **Disks**: one OSD per device. For VM disks, all-flash (NVMe or SATA SSD, enterprise-class with power-loss protection and high write endurance: consumer SSDs collapse under Ceph's sync-heavy write pattern). For capacity tiers, HDDs **with the BlueStore DB/WAL on NVMe**: roughly 1-4 % of the OSD size for the DB device (e.g. 60-120 GB per 4-8 TB HDD), one NVMe shared by 4-8 HDDs. Without it, HDD-only OSDs give painful small-write latency.
- **CPU**: ~2 cores (4 threads) per NVMe OSD, ~1 core per HDD OSD; EC and compression need more. Ceph is CPU-hungry on flash.
- **RAM**: 4-8 GB per OSD (`osd_memory_target`, default 4 GB) plus OS; a 12-OSD node wants 64-128 GB.
- **Network**: this is the usual bottleneck. Two networks: **public** (clients ↔ OSDs) and **cluster** (replication and recovery between OSDs), each **25 GbE minimum for flash nodes** (recovery of a failed 8 TB OSD moves 8 TB × replicas across the cluster network; on 10 GbE that is hours of degraded performance), bonded or dual-homed, jumbo frames end to end, and a leaf-spine fabric with little or no oversubscription between storage nodes. A 100 GbE cluster network on NVMe nodes is not extravagant.

**4. Pools and placement groups.** Create pools per use (`rbd-vms`, `rgw-*`, `cephfs-data`, `cephfs-metadata`), with the **PG autoscaler on** (`ceph osd pool set <pool> pg_autoscale_mode on`) and a target of ~100 PGs per OSD total; too few PGs means uneven data distribution, too many means memory and peering overhead. Set `target_size_ratio` on the pools you know will dominate so the autoscaler sizes them up front rather than splitting PGs under load later.

**5. Things that keep it from falling over**:

- **Free space**: Ceph stops writes at `full_ratio` (95 %) and degrades long before. Plan for the capacity you'd need after losing a whole node (`nearfull` at 85 % **after** a node failure, not before). A full cluster is a stuck cluster and recovery from it is unpleasant.
- **Recovery throttling**: defaults are reasonable in recent releases (mClock scheduler); if recovery crushes client latency, lower `osd_recovery_max_active`/use the `high_client_ops` profile; if you need faster rebuilds during a quiet window, raise them temporarily.
- **Scrubbing**: deep scrubs read everything and detect bit rot; keep them enabled (weekly deep scrub) and scheduled off-peak (`osd_scrub_begin_hour`/`end_hour`). A cluster with scrubs disabled "for performance" is silently rotting.
- **Clock sync** (chrony on all nodes: monitors refuse to form quorum with skew), **no swap** on OSD nodes, and a plan for **monitor store growth** during long recoveries.
- **Upgrades**: one release at a time, with `cephadm` orchestrating rolling restarts; read the release notes; never upgrade when `ceph health` is not `HEALTH_OK`.
- **Clients**: for VMs, librbd with `rbd_cache` writeback (safe with the VM's barriers) and `exclusive-lock`/`object-map` features; for Kubernetes, the Ceph CSI driver; for S3, RGW behind a load balancer with multiple instances. Keep clients off the cluster network.

**6. Monitoring**: `ceph -s` is your heartbeat: `HEALTH_OK`, all PGs `active+clean`, OSDs `up/in` count equal to total. Alert on anything else that persists more than a few minutes, on `nearfull`, on slow ops (`ceph health detail` shows `SLOW_OPS`), on monitor quorum changes, and on recovery lasting longer than expected. The built-in Prometheus exporter and Grafana dashboards (via `cephadm`) cover this out of the box; add per-OSD latency (`ceph osd perf`) to find a failing disk before SMART does.

**Verification**: after deployment, `ceph osd tree` reflects your physical racks; `ceph osd pool ls detail` shows size 3 / min_size 2 and EC profiles as intended; `rados bench -p rbd-vms 60 write -b 4K -t 16` and a `fio` run from inside a VM on an RBD volume establish your baseline (all-flash RBD should give sub-millisecond 4K read latency and low-single-digit ms sync writes); then **pull a disk and later power off an OSD node** under that load: the cluster goes `HEALTH_WARN`, recovery proceeds across the cluster network at the expected rate, client latency stays within your tolerance, and everything returns to `active+clean` without intervention. Record how long that took: it is your real recovery time, and it decides whether the cluster is big enough.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tenemos que migrar 40 aplicaciones del centro de datos propio a la nube en 18 meses. ¿Cómo lo planifico para no acabar con un desastre a medio camino?"},
            {
                "role": "assistant",
                "content": """Las migraciones fallan por tres cosas: inventario incompleto (la aplicación 27 dependía de un servidor que nadie sabía que existía), falta de una **plataforma de aterrizaje** antes de mover la primera carga (cada equipo inventa su red, sus permisos y sus copias), y querer «modernizar mientras se migra» todo a la vez (dos cambios grandes simultáneos, sin saber cuál rompió qué). El plan que funciona: **descubrir**, **preparar la plataforma**, **mover en oleadas con una estrategia por aplicación**, y **apagar lo viejo** de verdad.

**1. Descubrimiento (meses 1-2)**: inventario de **todo** lo que corre: servidores, VM, bases de datos, cargas programadas, dispositivos, licencias, certificados y, lo más importante, **dependencias** entre ellos (quién llama a quién, por qué puerto, con qué frecuencia). Las herramientas de descubrimiento de los proveedores (AWS Application Discovery, Azure Migrate, Google Migration Center) y los flujos de red reales (NetFlow, o 2-4 semanas de capturas de conexiones por servidor) son lo que descubre las dependencias que la documentación no tiene. Por aplicación: propietario, criticidad, ventana de parada tolerable, datos (volumen, residencia legal), tecnología (SO, versión, base de datos), y **estrategia** (siguiente punto). Un 20 % de lo descubierto suele poderse **apagar** sin migrar (servidores de pruebas olvidados, aplicaciones sin usuarios): es la migración más barata.

**2. Una estrategia por aplicación (las «R»)**:

| Estrategia | Qué es | Cuándo |
|---|---|---|
| **Retirar** | apagar | sin usuarios o sustituida |
| **Retener** | se queda en local (por ahora) | hardware específico, latencia local, licencias que no permiten nube, plan de sustitución ya en marcha |
| **Realojar** (*rehost*, «lift and shift») | la VM tal cual, a una VM en la nube (herramientas de replicación en bloque: MGN, Azure Migrate) | lo que funciona y no se va a tocar; rápido y de bajo riesgo; después se optimiza |
| **Replataformar** | pequeños cambios que aprovechan servicios gestionados: la base de datos a RDS/Cloud SQL, los archivos a objetos, el servidor web a contenedores | el caso más frecuente y con mejor relación beneficio/riesgo |
| **Recomprar** | sustituir por SaaS | correo, CRM, RR. HH., monitorización: lo que no es tu negocio |
| **Refactorizar** | reescribir para la nube (microservicios, serverless) | solo para las 2-3 aplicaciones donde el negocio lo justifique, **después** de migrarlas tal cual o en paralelo por un equipo distinto; nunca como condición para migrar |

Regla: **mover primero, modernizar después**, salvo cuando replataformar es trivial. Cambiar de centro de datos y de arquitectura a la vez duplica los riesgos y hace imposible atribuir un fallo.

**3. Plataforma de aterrizaje antes de la primera oleada (meses 2-4)**: cuentas/suscripciones por entorno con facturación y etiquetas, identidad federada con el directorio de la empresa (SSO + MFA; nada de usuarios locales), red (VPC/hub, conectividad con el centro de datos por VPN y enlace dedicado, DNS híbrido para que ambos lados se resuelvan), seguridad básica (registros de auditoría centralizados, cifrado por defecto, políticas que impidan buckets públicos y recursos sin etiqueta), copias de seguridad y recuperación estándar, monitorización y alertas, y todo ello en **infraestructura como código**. Y un **equipo de plataforma/migración** (4-6 personas) que la mantiene y acompaña a los equipos de aplicación: sin él, 40 equipos hacen 40 versiones.

**4. Oleadas (meses 4-16)**: agrupa aplicaciones por **dependencias** (lo que se habla mucho se mueve junto: el tráfico entre el centro de datos y la nube a través de la VPN añade latencia y coste y es la causa número uno de «desde que migramos va lento») y por **riesgo creciente**: primero 2-3 aplicaciones internas, poco críticas y representativas (una con base de datos, una con archivos, una con lotes) como piloto, que sirven para pulir el *runbook* de migración; luego oleadas de 5-8 aplicaciones cada 4-6 semanas; lo crítico (el núcleo transaccional) en la segunda mitad, cuando el proceso ya es rutina. Para cada aplicación, un *runbook* común: réplica de datos continua (de bloque para VM, de base de datos con DMS/réplica nativa, de archivos con `rsync`/DataSync) para que el corte final sea de minutos; pruebas en la nube con datos reales replicados **antes** del corte (funcionales, rendimiento, copias, monitorización); corte con DNS de TTL bajo y **plan de vuelta atrás** probado (la aplicación vieja sigue encendida y con los datos sincronizados al revés o congelados durante la ventana); hipercuidado de una semana; y apagado de lo viejo a los 30 días con una instantánea archivada.

**5. Datos y bases de datos**: es donde se decide el éxito. Mismo motor si es posible (PostgreSQL a PostgreSQL gestionado: réplica lógica o DMS, corte de minutos); cambio de motor (Oracle a PostgreSQL) solo como proyecto aparte con herramientas de conversión y meses de pruebas; archivos de red a almacenamiento de objetos requiere cambiar cómo la aplicación accede (o un *gateway* de archivos como paso intermedio); y residencia legal de datos decidida por abogados antes de elegir región.

**6. Personas, costes y lo que nadie planifica**: formación de los equipos **antes** (no se aprende la nube durante el corte de producción); un modelo de costes comparado con el real mes a mes (los primeros meses se paga doble: centro de datos y nube); licencias (Windows, SQL Server, Oracle en nube tienen reglas propias; a veces replataformar a algo sin licencia sale más barato que migrar la licencia); contratos del centro de datos y del hardware (la fecha de fin de contrato es a menudo la fecha real del proyecto); y la comunicación: un panel de progreso por oleada visible para todos, y una revisión tras cada oleada que ajuste el *runbook*.

**Verificación del plan**: el inventario con el 100 % de los servidores asignados a una estrategia, propietario y oleada; la plataforma de aterrizaje validada con la primera aplicación piloto de principio a fin (incluida la vuelta atrás ensayada); después de cada oleada, las métricas de la aplicación en la nube iguales o mejores que las de referencia tomadas en local (latencia p95, errores, tiempo de los lotes); el tráfico restante centro de datos ↔ nube medido y decreciente con cada oleada (si crece, la agrupación por dependencias está mal); y la última verificación, la que falta en la mitad de los proyectos: la factura del centro de datos a cero, con el hardware retirado y los contratos cancelados en el mes 18.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un ingeniero de fiabilidad (SRE) con experiencia operando plataformas grandes. Priorizas señales accionables y la reducción del ruido."},
            {"role": "user", "content": "Dirección quiere «99,99 % de disponibilidad» y yo quiero introducir SLO, presupuestos de error y un proceso de incidentes serio. ¿Cómo lo planteo y lo implanto?"},
            {
                "role": "assistant",
                "content": """Lo primero es traducir «99,99 %» a algo tangible: son **52 minutos de indisponibilidad al año**, 4,3 al mes. Cada «nueve» multiplica el coste por varias veces (redundancia multirregión, despliegues canarios, guardia 24×7, menos cambios), así que la conversación con dirección no es «sí o no» sino «¿qué cuesta cada minuto caído y cuánto estamos dispuestos a invertir?». Los SLO son el instrumento para que esa decisión se tome con datos y para que fiabilidad y velocidad de desarrollo se equilibren solas.

**1. Vocabulario**: **SLI** (indicador): una métrica medible de lo que el usuario percibe (fracción de peticiones correctas, fracción por debajo de 300 ms, frescura de datos). **SLO** (objetivo): el valor que te comprometes internamente (99,9 % de peticiones correctas en 30 días). **SLA** (acuerdo): el contrato con clientes, con penalizaciones; siempre **más laxo** que el SLO (SLA 99,9 % con SLO interno 99,95 %), para enterarte antes que el cliente. **Presupuesto de error**: `1 − SLO` en tiempo o peticiones: con 99,9 % mensual, 43 minutos (o el 0,1 % de las peticiones) de fallo «permitido» al mes para despliegues, experimentos e incidentes.

**2. Elegir SLI y SLO que signifiquen algo**: por **recorrido de usuario** crítico (iniciar sesión, buscar, pagar), no por servicio interno; medidos **lo más cerca del usuario** posible (en el balanceador o el *gateway*, no en el proceso que puede estar caído y no medir nada); 2-4 SLI por producto, no 40. Fórmula de disponibilidad: `peticiones correctas / peticiones válidas` (excluye los 4xx del cliente, incluye *timeouts* y 5xx). Latencia: `peticiones < umbral / total` (el umbral viene de lo que el usuario nota: 300 ms-1 s). El objetivo inicial: **lo que estás cumpliendo hoy** (mira 3 meses de datos) redondeado hacia abajo; un SLO que ya incumples el primer día solo genera alertas y descrédito. Se endurece después, deliberadamente, con las inversiones que lo permitan.

**3. El presupuesto de error como política escrita** (acordada con producto y dirección, de una página): si el presupuesto del mes se **agota**, el equipo congela lanzamientos de funcionalidades y dedica el *sprint* a fiabilidad (correcciones, pruebas, automatización, lo que el *postmortem* diga) hasta volver a tener presupuesto; si sobra mucho presupuesto de forma sistemática, se puede asumir **más** riesgo (despliegues más frecuentes, experimentos) o endurecer el SLO. Lo valioso es que la decisión está tomada **antes** y no se discute en caliente, y que da a desarrollo un incentivo real para la fiabilidad y a operaciones un argumento no emocional contra «lo lanzamos igual».

**4. Implantación**: define los SLI en código (Sloth/Pyrra/OpenSLO sobre Prometheus, o la función de SLO de tu proveedor de observabilidad) con *recording rules*; un panel por producto con el SLI, el objetivo, el presupuesto restante del periodo y la tasa de consumo; alertas de **burn rate** multiventana (página si consumes el presupuesto a 14× el ritmo sostenible durante 1 h, ticket a 1-2× durante 6 h) en sustitución de las alertas por umbral de recursos; y una revisión **mensual** de 30 minutos por producto: SLO cumplido o no, qué consumió el presupuesto, qué cambia.

**5. Proceso de incidentes**: lo que convierte una caída en 15 minutos en vez de 2 horas es la **coordinación**, no el heroísmo:

- **Guardia** con rotación justa (semanas, compensada), escalado definido (primario → secundario → responsable) y un número máximo de páginas aceptable (si una guardia recibe más de 2-3 páginas por noche, la prioridad del equipo siguiente es arreglar eso).
- **Roles** en el incidente: un **coordinador** (dirige, decide, no teclea), **operadores** (investigan y actúan), un **comunicador** (actualiza a dirección, soporte y la página de estado cada 15-30 min). En incidentes pequeños una persona hace los tres; en grandes, se separan explícitamente.
- **Niveles de severidad** con criterios claros (SEV1: recorrido crítico caído para la mayoría; SEV2: degradación o un segmento; SEV3: sin impacto en usuarios) que determinan a quién se despierta y si se abre canal, puente y página de estado.
- **Un canal por incidente**, con línea de tiempo escrita en el momento (qué se vio, qué se hizo, a qué hora): es la materia prima del *postmortem* y lo que permite relevos.
- **Mitigar antes que entender**: vuelta atrás, desactivar la función, desviar tráfico, escalar. La causa raíz se busca después con el servicio funcionando.
- ***Postmortem* sin culpa** en 48-72 h para cada SEV1/SEV2: cronología, impacto (minutos de presupuesto consumidos, usuarios afectados), causas (técnicas y de proceso: por qué no se detectó antes, por qué la mitigación tardó), y **acciones con dueño y fecha** que se siguen hasta cerrarse (una lista de acciones que nadie revisa es teatro). Sin culpa significa que se analizan sistemas y decisiones, no personas: es lo que hace que la gente cuente la verdad en la cronología.
- **Página de estado** pública o interna actualizada durante el incidente: reduce el ruido de soporte y la presión sobre quien está arreglando.

**6. Cómo plantearlo a dirección**: con una tabla de lo que cuesta cada nivel (99,9 %: lo actual con mejoras; 99,95 %: multi-AZ real, canarios, guardia reforzada, X €/año; 99,99 %: multirregión activa, equipo de plataforma dedicado, Y €/año y menos velocidad de entrega), el historial de los últimos 12 meses (cuántos minutos se perdieron y por qué), y la propuesta: SLO interno realista hoy, presupuesto de error con su política, proceso de incidentes y *postmortems*, revisión trimestral del objetivo con los datos. Es una decisión de negocio informada en vez de un número elegido porque suena bien.

**Verificación**: en 90 días debes poder mostrar, por producto, el SLI medido con su gráfica de 3 meses y el presupuesto restante; al menos un ciclo de la política aplicado (un mes con presupuesto agotado y la congelación respetada, o uno con sobra y una decisión deliberada); cada incidente SEV1/SEV2 con cronología, *postmortem* publicado en plazo y acciones cerradas o con fecha; páginas por guardia dentro del límite acordado; y la pregunta de control a tres personas de equipos distintos: «¿cuál es el SLO de tu servicio y cuánto presupuesto queda este mes?». Si lo saben, el sistema está vivo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Nuestra web tarda 2-3 segundos en cargar para usuarios de Asia y Sudamérica aunque el servidor en Europa responde en 100 ms. ¿Cómo uso CDN y computación en el borde para arreglarlo?"},
            {
                "role": "assistant",
                "content": """El servidor responde en 100 ms, pero un usuario en São Paulo está a ~200 ms de ida y vuelta de Europa, y una carga de página necesita **varias** rondas: DNS, conexión TCP, negociación TLS (1-2 rondas), la petición del HTML, y después decenas de recursos (CSS, JS, imágenes, fuentes) con sus propias rondas. 2-3 segundos son 10-15 rondas × 200 ms. La solución no es un servidor más rápido sino **acercar al usuario** todo lo que se pueda: las conexiones, los recursos estáticos, y parte de la lógica.

**1. Mide primero desde donde están los usuarios**: WebPageTest o Lighthouse desde nodos en Singapur y São Paulo (o los datos reales de RUM: `web-vitals` enviando TTFB, LCP, INP por país). Separa el **TTFB** (tiempo hasta el primer byte: DNS + conexión + TLS + respuesta del servidor) del resto. Si el TTFB es 800 ms y el LCP 2,5 s, hay dos problemas; ataca primero el que más pese.

**2. CDN delante de todo el dominio (no solo de los estáticos)**: con un CDN (Cloudflare, Fastly, CloudFront, Akamai, Bunny) como *proxy* de **todo** el tráfico, el usuario negocia TCP y TLS con un nodo a 10-20 ms de él, no con tu servidor a 200. El CDN mantiene conexiones **ya abiertas y calientes** con tu origen, así que incluso el HTML dinámico ahorra las rondas de conexión (de 3-4 rondas a 1: ~600 ms menos en Asia). Además: **HTTP/3 (QUIC)** y HTTP/2 hacia el usuario (menos rondas, mejor en redes móviles con pérdidas), TLS 1.3 con reanudación 0-RTT, compresión **Brotli**, y las imágenes optimizadas al vuelo (formato WebP/AVIF, tamaño según dispositivo).

**3. Cachear lo máximo y decirlo bien**:

- **Estáticos con nombre versionado** (`app.3f9a2c.js`): `Cache-Control: public, max-age=31536000, immutable`. Se cachean en el borde y en el navegador para siempre; un despliegue cambia el nombre.
- **HTML y respuestas dinámicas cacheables**: para páginas iguales para todos (portada, catálogo, artículos): `Cache-Control: public, s-maxage=300, stale-while-revalidate=600, stale-if-error=86400` (el CDN sirve la copia durante 5 minutos, la refresca en segundo plano otros 10 mientras sigue sirviendo la vieja, y si tu origen cae, sirve lo que tenga un día). Para invalidar al publicar contenido, **purga por etiqueta** (`Surrogate-Key`/`Cache-Tag: articulo-123`) desde el CMS.
- **Personalizado por usuario**: no cacheable entero, pero se puede **dividir**: la página pública cacheada y el fragmento personalizado (nombre, carrito) cargado por una API pequeña o insertado en el borde (siguiente punto). `Vary` con cuidado (un `Vary: Cookie` anula la caché para todos).
- **API**: `GET` idempotentes con `s-maxage` corto (5-60 s) absorben la mayoría del tráfico de lectura; `Cache-Control: private, no-store` en lo sensible.
- Comprueba la **tasa de aciertos** del CDN por tipo de contenido: la meta para estáticos es > 95 %; para HTML cacheable, > 80 %.

**4. Computación en el borde** (Cloudflare Workers, Fastly Compute, CloudFront Functions/Lambda@Edge, Vercel/Netlify Edge): código que corre en el nodo del CDN, a 10 ms del usuario, para lo que no requiere tu base de datos: redirecciones y localización por geografía, autenticación de tokens (verificar un JWT en el borde y rechazar sin llegar al origen), pruebas A/B y banderas de funcionalidad, **ensamblado de páginas** (la plantilla cacheada + el fragmento personalizado obtenido de una API o de un almacén en el borde), reescritura de cabeceras y de HTML, *rate limiting* y protección contra bots. Con un **almacén de datos en el borde** (KV replicado globalmente, con consistencia eventual de segundos: Workers KV, Fastly KV, DynamoDB global para lecturas) se sirven catálogos, configuraciones y sesiones ligeras sin ir a Europa. Lo que **no** va al borde: escrituras transaccionales e integridad (eso sigue en el origen, con la latencia que corresponde, y la interfaz debe hacerlas asíncronas y optimistas donde pueda).

**5. El resto de la cadena**: **DNS** en un proveedor anycast con TTL razonables (300 s) y los registros apuntando al CDN; **precarga** de lo crítico (`<link rel=preload>` para la fuente y el CSS principal; `preconnect` a los orígenes de terceros; HTTP 103 Early Hints desde el CDN); **menos terceros** (cada *script* de analítica o chat es otra conexión a otro continente: cárgalos diferidos o desde el mismo CDN); **JavaScript** dividido por ruta y diferido (`defer`/`module`), porque en un móvil de gama media en Asia el tiempo de ejecución de JS es tan importante como la red; y para APIs con muchas rondas desde el cliente, agrupar peticiones o usar HTTP/2 multiplexado por la misma conexión.

**6. Si el TTFB dinámico sigue siendo alto** tras el CDN (porque cada página necesita tu base de datos): réplicas de lectura regionales de la base de datos con la aplicación desplegada también en esas regiones (los *GET* se sirven en local; las escrituras van a la primaria), o la aplicación en el borde con una base de datos distribuida de lectura rápida. Es un paso de arquitectura; el CDN y la caché suelen resolver el 80 % antes de llegar ahí.

**Verificación**: WebPageTest desde Singapur y São Paulo antes y después: TTFB del HTML de ~800 ms a < 200 ms (o < 50 ms si está cacheado), LCP de 2,5 s a < 1,2 s; `curl -sI -H 'Accept-Encoding: br' https://tu.sitio/` muestra `cf-cache-status: HIT`/`x-cache: HIT` (o el equivalente) en estáticos y en HTML cacheable, `content-encoding: br`, y la negociación con `alt-svc: h3`; el panel del CDN con tasa de aciertos y ancho de banda servido desde el borde (debe ser > 90 % del total); los datos RUM por país convergiendo (la p75 de LCP de Asia acercándose a la de Europa); y una prueba de **origen caído** durante dos minutos: las páginas cacheables siguen sirviéndose (`stale-if-error`) y solo las personalizadas fallan.""",
            },
        ]
    },
]
