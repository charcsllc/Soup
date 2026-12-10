"""05_sistemas/02: Windows Server y Directorio Activo (operación, GPO, DNS/DHCP, Kerberos, recuperación)."""

SISTEMA = (
    "Eres un asistente experto en programación, análisis y razonamiento. Respondes en el "
    "idioma del usuario (español por defecto), con precisión y sin relleno, y verificas tu "
    "trabajo antes de responder."
)

ROWS = [
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Varios usuarios se quedan bloqueados en el dominio cada pocos minutos aunque no se equivocan de contraseña. ¿Cómo encuentro qué los bloquea?"},
            {
                "role": "assistant",
                "content": """Un bloqueo que se repite sin que la persona teclee nada viene de **algo que guarda la contraseña vieja**: una sesión abierta en otro equipo, una tarea programada, un servicio, una unidad de red mapeada, un móvil con el correo configurado. El dominio te dice desde qué equipo llegan los intentos; a partir de ahí es ir a ese equipo.

**1. Pregunta al controlador que lleva la cuenta: el emulador de PDC.** Todos los bloqueos se replican a él de inmediato, así que es el único sitio donde la foto está completa.

```powershell
$pdc = (Get-ADDomain).PDCEmulator
Search-ADAccount -LockedOut -Server $pdc | Select-Object Name, SamAccountName, LockedOut, LastLogonDate
```

**2. Busca el evento 4740 (cuenta bloqueada) en el PDC**, que trae el nombre del equipo origen:

```powershell
Get-WinEvent -ComputerName $pdc -FilterHashtable @{LogName='Security'; Id=4740; StartTime=(Get-Date).AddHours(-24)} |
  ForEach-Object {
    [pscustomobject]@{
      Hora    = $_.TimeCreated
      Cuenta  = $_.Properties[0].Value
      Origen  = $_.Properties[1].Value   # "Caller Computer Name"
    }
  } | Sort-Object Hora -Descending | Format-Table -AutoSize
```

Si `Origen` es el nombre de una estación, ahí está la sesión o la tarea vieja. Si es el propio controlador o está vacío, el intento vino por una ruta sin nombre de equipo: normalmente **Exchange/OWA, un servidor RADIUS/VPN o un IIS con autenticación básica**. Entonces pasa a los 4771 (fallo de preautenticación Kerberos) y 4776 (NTLM) del mismo controlador, que traen la dirección IP:

```powershell
Get-WinEvent -ComputerName $pdc -FilterHashtable @{LogName='Security'; Id=4771,4776; StartTime=(Get-Date).AddHours(-2)} |
  Where-Object { $_.Message -match 'usuario\\.bloqueado' } |
  Select-Object TimeCreated, Id, @{n='Detalle';e={$_.Message -split "`n" | Select-String 'Dirección|Address|Estación|Workstation'}}
```

**3. En el equipo origen**, lo que suele guardar credenciales viejas, en orden de frecuencia:

- Sesiones abiertas o desconectadas de RDP: `query user /server:EQUIPO` y `logoff ID /server:EQUIPO`.
- Credenciales guardadas: `cmdkey /list` en la sesión del usuario (y `cmdkey /delete:destino`).
- Unidades mapeadas con credenciales explícitas: `net use`.
- Servicios y tareas con esa cuenta: `Get-CimInstance Win32_Service | Where-Object StartName -like '*usuario*'` y `Get-ScheduledTask | Where-Object { $_.Principal.UserId -like '*usuario*' }`.
- Móviles con Exchange ActiveSync o correo IMAP con la contraseña anterior.

**4. Mientras lo encuentras**, desbloquea sin esperar al tiempo de bloqueo: `Unlock-ADAccount -Identity usuario -Server $pdc`.

Para no volver a hacer este trabajo a mano, activa la auditoría «Audit Account Lockout» y «Audit Kerberos Authentication Service» en la GPO de controladores de dominio (Default Domain Controllers Policy) y guarda el script del paso 2 como herramienta de soporte. La política de bloqueo también influye: un umbral de 5 intentos con ventana de 30 minutos castiga más a un móvil mal configurado que a un ataque real; Microsoft recomienda 10 o más.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "He creado una GPO que mapea una unidad de red y la he vinculado a la OU de los usuarios, pero a nadie le aparece la unidad. gpupdate /force no cambia nada."},
            {
                "role": "assistant",
                "content": """Empieza por saber si la GPO llega al usuario; después mira por qué no se aplica el ajuste. Son dos preguntas distintas y cada una tiene su herramienta.

**1. ¿La GPO se aplica a ese usuario en ese equipo?**

En el equipo del usuario, con su sesión abierta:

```powershell
gpresult /h C:\\temp\\gp.html /f
```

Abre el HTML y busca la GPO en «Objetos de directiva de grupo aplicados» de la sección **Configuración de usuario**. Si está en «Denegados», la columna «Motivo» lo explica:

- *Filtrado de seguridad*: el usuario (o `Usuarios autenticados`) no tiene «Aplicar directiva de grupo» en la pestaña Delegación. Desde 2016 (MS16-072), además, el grupo **Equipos del dominio** o `Usuarios autenticados` necesita permiso de *Lectura* en la GPO, aunque el filtrado sea por grupo de usuarios; es la causa número uno de GPO de usuario que «no hacen nada».
- *Filtro WMI*: la consulta no devuelve nada en ese equipo.
- *Vínculo deshabilitado* o *vacío*: la GPO existe pero no tiene configuración de usuario habilitada (en el panel de la GPO, «Estado de GPO» debe ser «Habilitado», no «Configuración de usuario deshabilitada»).

Si la GPO ni aparece en denegados, el usuario no está debajo de la OU vinculada. `Get-ADUser usuario -Properties DistinguishedName | Select-Object -ExpandProperty DistinguishedName` te dice en qué OU está realmente; mucha gente vincula a la OU de equipos pensando en usuarios.

**2. Si la GPO se aplica pero la unidad no aparece**, son las Preferencias (Drive Maps) y sus manías:

- La acción debe ser **Update** o **Replace**, no Create, si la letra ya existe de otro mapeo.
- La ruta debe ser UNC completa (`\\\\servidor\\recurso`) y el usuario necesita permisos en el recurso compartido *y* en NTFS; una unidad sin acceso no se mapea y no avisa.
- Marca «Reconectar» y, si usas «Destinatarios» (item-level targeting) por grupo, comprueba que el usuario esté en el grupo desde antes de iniciar sesión (los grupos se evalúan al crear el token).
- El procesamiento de Preferencias de unidades requiere que la red esté disponible al iniciar sesión. En portátiles con Wi-Fi, activa «Esperar siempre a la red al iniciar el equipo e iniciar sesión» (Configuración del equipo → Plantillas → Sistema → Inicio de sesión) o acepta que la unidad aparezca en el segundo inicio.

**3. El registro que lo cuenta todo:** Visor de eventos → Registros de aplicaciones y servicios → Microsoft → Windows → GroupPolicy → Operational. Los eventos 4016/5016 marcan el inicio y fin de cada extensión (busca «Group Policy Drive Maps») con el tiempo que tardó y el resultado. Para rastrear las Preferencias en detalle, habilita el seguimiento en Configuración del equipo → Plantillas → Sistema → Directiva de grupo → Registro y seguimiento → Directiva de unidades.

**Comprobación final:** desde el equipo, `gpresult /r /scope:user` debe listar la GPO como aplicada y, tras cerrar e iniciar sesión (no basta `gpupdate` para unidades: las Preferencias de unidad se procesan en el inicio de sesión), `net use` muestra la letra.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué comprobaciones hago para saber si mis dos controladores de dominio están sanos? Heredé el dominio y no confío en nada."},
            {
                "role": "assistant",
                "content": """Cuatro comandos cubren el 90 % y se ejecutan desde cualquier DC con permisos de administrador del dominio. Guarda la salida de hoy: es tu línea base para comparar.

**1. Salud general de cada DC:**

```powershell
dcdiag /c /v /e /q
```

`/e` recorre todos los DC del bosque, `/c` incluye las pruebas no predeterminadas, `/q` imprime solo fallos. Salida vacía = bien. Los fallos que más pesan: `Replications`, `Advertising` (el DC no se anuncia como tal: suele ser SYSVOL), `SysVolCheck`, `FrsEvent`/`DFSREvent`, `KccEvent` y `Services`. El resto (como `SystemLog` con eventos ruidosos) se mira, pero no para la noche.

**2. Replicación:**

```powershell
repadmin /replsummary
repadmin /showrepl * /csv | ConvertFrom-Csv | Where-Object { $_.'Number of Failures' -gt 0 } | Format-Table Source*, Destination*, 'Last Failure Status', 'Number of Failures'
```

En el resumen, `fails/total` debe ser `0 / N` para todos y el `largest delta` menor que el intervalo de replicación entre sitios (15 minutos por defecto en la misma site; según programación entre sites). Un delta de horas o días con fallos = ese DC lleva tiempo aislado; si supera el *tombstone lifetime* (`Get-ADObject` sobre `CN=Directory Service,...` muestra `tombstoneLifetime`, 180 días en bosques modernos), ya no se puede recuperar y hay que degradarlo.

**3. SYSVOL y la replicación de GPO.** Todas las GPO viven en `\\\\dominio\\SYSVOL`; si no replica, cada DC sirve una versión distinta:

```powershell
Get-WmiObject -Namespace root\\microsoftdfs -Class DfsrReplicatedFolderInfo | Select-Object ReplicatedFolderName, State   # 4 = Normal
dfsrdiag replicationstate
```

Si el dominio todavía usa FRS (muy viejo), `dcdiag` lo dirá en `FrsEvent`; migrar a DFSR es obligatorio antes de añadir controladores de Windows Server 2019 o posterior.

**4. Tiempo, DNS y roles.** Kerberos tolera 5 minutos de desvío; a partir de ahí, nadie inicia sesión.

```powershell
w32tm /monitor                       # desvío de cada DC respecto al PDC
w32tm /query /source                 # en el PDC debe ser una fuente externa (NTP), no "Local CMOS Clock"
netdom query fsmo                    # quién tiene los 5 roles; los 5 deben estar en DC vivos
Get-ADDomainController -Filter * | Select-Object Name, IPv4Address, IsGlobalCatalog, OperatingSystem, Site
```

En cada DC, el DNS preferido debe ser **el otro DC** y el alternativo él mismo (`127.0.0.1` como alternativo, no como preferido): así un DC que arranca solo no se queda esperando a su propio DNS.

**Lo que haría la primera semana además de mirar:** activar la Papelera de reciclaje de AD si no lo está (`Enable-ADOptionalFeature 'Recycle Bin Feature' -Scope ForestOrConfigurationSet -Target (Get-ADForest).Name`; es irreversible pero no tiene contras), documentar los dos DC y sus roles, y hacer una copia de estado del sistema de uno de ellos (`wbadmin start systemstatebackup -backupTarget:E:`) para tener un camino de recuperación autoritativa. Un dominio con dos DC sanos y una copia reciente del estado del sistema es un dominio del que ya puedes fiarte.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Eres un administrador de Windows Server con años de experiencia. Respondes en español, con comandos exactos y la razón de cada uno."},
            {"role": "user", "content": "Un equipo dice 'La relación de confianza entre esta estación de trabajo y el dominio principal falló'. El usuario no puede entrar. ¿Lo saco del dominio y lo vuelvo a meter?"},
            {
                "role": "assistant",
                "content": """No hace falta, y sacarlo del dominio tiene un coste: pierdes el SID del equipo (permisos que tuviera en recursos, pertenencias a grupos, GPO por grupo de equipos) y el perfil del usuario puede quedar desvinculado. Lo que ha pasado es que la **contraseña de la cuenta de equipo** no coincide entre el cliente y el dominio; se repara en un comando.

**Por qué ocurre:** cada equipo tiene una cuenta en AD con una contraseña que renueva solo cada 30 días. Si el equipo se restauró desde una copia o una instantánea anterior al cambio, o se clonó, o estuvo meses apagado y luego otro proceso tocó la cuenta, el secreto local y el del dominio divergen. Nadie puede entrar porque el canal seguro con el DC no se establece.

**Reparar sin salir del dominio.** En el equipo afectado, inicia sesión con una cuenta local de administrador (o con un usuario de dominio que tenga credenciales en caché) y:

```powershell
Test-ComputerSecureChannel -Verbose          # debe decir False
Test-ComputerSecureChannel -Repair -Credential (Get-Credential DOMINIO\\admin)
Test-ComputerSecureChannel                   # True
```

`-Repair` restablece la contraseña de la cuenta de equipo en el DC y en el equipo a la vez. Reinicia y el usuario entra con normalidad; el perfil, los permisos y el SID siguen ahí. Alternativa equivalente en cmd: `netdom resetpwd /server:DC01 /userd:DOMINIO\\admin /passwordd:*`.

**Si no tienes cuenta local** y no hay credenciales en caché: desconecta el cable de red, inicia sesión con el usuario de dominio (entrará con las credenciales cacheadas si alguna vez entró en ese equipo), reconecta la red y haz la reparación de arriba.

**Comprueba la causa antes de dar por cerrado**, porque si es sistémica volverá:

- `Get-ADComputer EQUIPO -Properties PasswordLastSet` frente a la fecha de la copia o instantánea que se restauró: si coinciden, ya sabes por qué.
- Equipos clonados sin `sysprep /generalize`: dos máquinas con el mismo SID y la misma cuenta pelean por la contraseña; cada vez que una la cambie, la otra se rompe. La solución es volver a hacer la imagen bien.
- Máquinas virtuales con instantáneas que se revierten a menudo (laboratorios, aulas): desactiva la rotación en el cliente con la directiva «Miembro de dominio: deshabilitar los cambios de contraseña de cuentas de equipo» solo en esa OU, y asume el pequeño riesgo que supone.

Cuándo sí quitar y volver a unir: si la cuenta de equipo ya no existe en AD (alguien la borró y pasó el tiempo de la papelera) o si el equipo cambió de nombre fuera del dominio. En ese caso, antes de unirlo, elimina el objeto viejo para no heredar un conflicto.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Borré sin querer una OU con 40 usuarios en Active Directory. ¿Hay forma de recuperarlos con sus grupos y todo?"},
            {
                "role": "assistant",
                "content": """Depende de una cosa: si la **Papelera de reciclaje de AD** estaba activada antes del borrado. Compruébalo primero y no toques nada más mientras tanto.

```powershell
Get-ADOptionalFeature -Filter 'Name -like "Recycle Bin Feature"' | Select-Object Name, EnabledScopes
```

**Caso A: `EnabledScopes` no está vacío (papelera activa).** Los objetos están en `CN=Deleted Objects` con todos sus atributos, incluidas las pertenencias a grupos. Restaura primero la OU y después lo que contenía, porque un hijo no puede volver a un padre que no existe:

```powershell
$ou = Get-ADObject -Filter 'IsDeleted -eq $true -and Name -like "Ventas*" -and ObjectClass -eq "organizationalUnit"' -IncludeDeletedObjects
Restore-ADObject -Identity $ou.ObjectGUID

Get-ADObject -Filter 'IsDeleted -eq $true -and LastKnownParent -eq $ou.DistinguishedName' -IncludeDeletedObjects |
  Restore-ADObject
```

`LastKnownParent` es exactamente el DN de la OU borrada, así que esa consulta devuelve solo lo que vivía dentro. Si había sub-OU, repite el proceso de arriba abajo. Verifica con `Get-ADUser -SearchBase $ou.DistinguishedName -Filter * | Measure-Object` (debe dar 40) y, para un usuario al azar, `Get-ADPrincipalGroupMembership usuario`. Las contraseñas también vuelven: nadie tiene que cambiarla.

**Caso B: papelera desactivada.** Los objetos son *tombstones*: conservan el SID y unos pocos atributos, pero pierden la mayoría (grupos, descripción, teléfono, UPN...). Tienes dos caminos:

1. **Reanimar los tombstones** con `ldp.exe` o con `Restore-ADObject` (funciona también sobre tombstones) y rellenar a mano los atributos perdidos. Recuperas el SID, que es lo que importa para los permisos en carpetas y recursos, pero no los grupos: tendrás que volver a asignarlos desde documentación o desde una copia.

2. **Restauración autoritativa** desde una copia de estado del sistema de un DC anterior al borrado: arrancas ese DC en modo de restauración de servicios de directorio (DSRM), restauras con `wbadmin`, y marcas la OU como autoritativa con `ntdsutil` (`authoritative restore` → `restore subtree "OU=Ventas,DC=empresa,DC=local"`). Al reiniciar, esa OU manda sobre la de los demás DC y vuelve completa, con grupos. Es el camino laborioso y el que recupera todo. Si no hay copia de estado del sistema, no hay restauración autoritativa.

**Después de recuperar, dos cosas:**

- Activa la papelera (si estaba apagada): `Enable-ADOptionalFeature 'Recycle Bin Feature' -Scope ForestOrConfigurationSet -Target (Get-ADForest).Name`. Requiere nivel funcional de bosque 2008 R2 o superior y no se puede desactivar; no tiene inconvenientes prácticos.
- Protege las OU contra borrados accidentales: `Get-ADOrganizationalUnit -Filter * | Set-ADObject -ProtectedFromAccidentalDeletion $true`. La consola pone esa marca por defecto en las OU nuevas, pero no en las antiguas; con la marca, borrar una OU exige quitarla antes a mano, que es justo el segundo de reflexión que faltó.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo que copiar 2 TB de un servidor de archivos viejo a uno nuevo conservando permisos NTFS y sin parar el servicio más de una hora. ¿Robocopy sirve?"},
            {
                "role": "assistant",
                "content": """Sirve y es la herramienta correcta. La clave para no parar el servicio es hacerlo en **dos pasadas**: una larga con el servicio en marcha y una corta, con el recurso en solo lectura, que copia solo lo que cambió.

**Pasada 1 (en caliente, puede durar horas):**

```bat
robocopy D:\\Datos \\\\NUEVO\\D$\\Datos /MIR /COPYALL /DCOPY:DAT /R:2 /W:5 /MT:16 /XJ /ZB /LOG+:C:\\logs\\robocopy1.log /TEE /NP
```

Qué hace cada opción y por qué está:

- `/MIR`: copia recursiva y borra en destino lo que ya no exista en origen. Es lo que quieres para una migración; es también lo que destruye el destino si confundes el orden de las rutas. Comprueba dos veces origen y destino antes de pulsar Enter.
- `/COPYALL`: datos, atributos, marcas de tiempo, permisos NTFS, propietario e información de auditoría (equivale a `/COPY:DATSOU`). Necesitas ser administrador y tener el privilegio de copia de seguridad; `/ZB` usa el modo reiniciable y cae al modo copia de seguridad si un archivo deniega acceso.
- `/DCOPY:DAT`: conserva también las fechas de los directorios (por defecto solo copia sus atributos).
- `/R:2 /W:5`: dos reintentos con 5 s. Los valores por defecto (un millón de reintentos, 30 s) convierten un archivo bloqueado en una noche perdida.
- `/MT:16`: 16 hilos. Con muchos archivos pequeños multiplica el rendimiento; con pocos archivos enormes no aporta y puedes bajarlo a 4.
- `/XJ`: excluye puntos de unión y enlaces simbólicos (evita bucles).
- `/LOG+ /TEE /NP`: log acumulativo, salida también en pantalla, sin porcentajes que ensucian el log.

**Pasada 2 (ventana de corte, minutos):** pon el recurso compartido en solo lectura o quita el permiso de escritura temporalmente (`Grant-SmbShareAccess`/`Revoke-SmbShareAccess`), cierra sesiones abiertas (`Get-SmbOpenFile | Close-SmbOpenFile -Force`) y repite **exactamente el mismo comando**. Robocopy compara tamaño y fecha y solo copia las diferencias; para 2 TB con actividad normal son unos minutos.

**Verificación antes de dar el corte por bueno:**

```bat
robocopy D:\\Datos \\\\NUEVO\\D$\\Datos /MIR /COPYALL /L /NJH /NDL /NFL /LOG:C:\\logs\\diff.log
```

`/L` lista sin copiar; el resumen final debe mostrar 0 archivos en «Copied», «Extras» y «Failed». Para los permisos, compara una carpeta sensible con `icacls origen /save` e `icacls destino /save` y haz un `fc` de los dos archivos, o abre ambas propiedades de seguridad y mira la pestaña Efectivo con un usuario normal.

**Lo que Robocopy no migra:** los recursos compartidos (nombres, permisos de share, descripciones) viven en el registro, no en el disco. Expórtalos del servidor viejo (`reg export HKLM\\SYSTEM\\CurrentControlSet\\Services\\LanmanServer\\Shares shares.reg`) o recréalos con `New-SmbShare` desde un script generado con `Get-SmbShare | Get-SmbShareAccess`. Y si los usuarios acceden por nombre de servidor, un alias DNS (CNAME `viejo` → `nuevo`) más `Set-SmbServerConfiguration` con `DisableStrictNameChecking` evita cambiar cientos de accesos directos y GPO el día del corte.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Los usuarios tardan 3-4 minutos en iniciar sesión en el dominio. Antes eran 30 segundos. ¿Por dónde empiezo?"},
            {"role": "assistant", "content": """Mide antes de tocar. Windows registra cuánto tarda cada fase del inicio de sesión; con eso sabes si el tiempo se va en directivas, en el perfil, en scripts o en la red.

**1. El desglose del inicio de sesión**, en un equipo afectado:

```powershell
Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-GroupPolicy/Operational'; Id=8001} -MaxEvents 3 |
  Select-Object TimeCreated, @{n='SegundosGPO';e={$_.Properties[0].Value}}
```

El evento 8001 dice cuánto tardó el procesamiento de directivas de usuario. Si son 150 s, ya tienes el culpable principal; si son 5 s, mira el perfil.

En el mismo registro, los eventos 5016 enumeran cada extensión (Scripts, Drive Maps, Folder Redirection, Printers...) con su duración en milisegundos:

```powershell
Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-GroupPolicy/Operational'; Id=5016} -MaxEvents 40 |
  ForEach-Object { [pscustomobject]@{ Extension = $_.Properties[3].Value; ms = $_.Properties[0].Value } } |
  Sort-Object ms -Descending | Select-Object -First 8
```

**2. Causas típicas según lo que salga arriba:**

- *Scripts de inicio de sesión* con decenas de segundos: un script que mapea impresoras una a una o consulta un servidor caído (espera el tiempo de espera completo por cada intento).
- *Folder Redirection* lenta: la primera vez mueve el perfil; después debería ser instantánea. Si siempre es lenta, el servidor de archivos o la red.
- *Group Policy Drive Maps* lenta: una ruta UNC a un servidor que no responde.
- Tiempo total alto pero todas las extensiones rápidas: **DNS o localización del DC**. `nltest /dsgetdc:dominio` desde el equipo debe responder al instante con un DC del mismo sitio; si tarda o devuelve uno de otra ciudad, los subredes del sitio en «Sitios y servicios» están incompletas.

**3. Si GPO es rápido, es el perfil.** `Microsoft-Windows-User Profile Service/Operational` registra la carga (eventos 1 y 2 marcan inicio y fin). Perfiles móviles de varios GB, o un `AppData` enorme sin redirigir, tardan en copiarse en cada inicio.

Dime qué números te salen en el 8001 y en los 5016 y afinamos."""},
            {"role": "user", "content": "El 8001 da 190 segundos. En los 5016, 'Group Policy Scripts' tarda 178000 ms. Hay un script .bat de toda la vida que mapea unidades e impresoras."},
            {
                "role": "assistant",
                "content": """Ahí está: 178 s de los 190 son el `.bat`. Un script así normalmente pierde el tiempo esperando a algo que no responde, no haciendo trabajo. Dos pasos: averiguar qué línea espera, y luego sustituir el script por Preferencias de directiva, que es la forma moderna y asíncrona de hacer exactamente eso.

**1. Qué línea tarda.** Ejecuta el `.bat` a mano en el equipo con marcas de tiempo:

```bat
@echo off
echo %time% inicio >> C:\\temp\\logon.log
net use H: \\\\srv-archivos\\home\\%username% /persistent:no >> C:\\temp\\logon.log 2>&1
echo %time% H: >> C:\\temp\\logon.log
rundll32 printui.dll,PrintUIEntry /in /n \\\\srv-print-viejo\\Planta2 >> C:\\temp\\logon.log 2>&1
echo %time% impresora >> C:\\temp\\logon.log
```

Lo habitual: una impresora o un recurso en un servidor que ya no existe. `net use` a un host sin DNS espera unos segundos; a un host con DNS pero apagado, el tiempo de espera de SMB completo (puede ser más de un minuto) y `rundll32 printui` contra un servidor de impresión caído también. Tres recursos muertos son tres minutos.

**2. Quita lo muerto hoy mismo** (es el arreglo de cinco minutos) y comprueba el 8001 en el próximo inicio de sesión.

**3. Migra el resto a Preferencias de directiva de grupo**, que se procesan en paralelo, con *item-level targeting* por grupo, y no bloquean el escritorio:

- Unidades: Configuración de usuario → Preferencias → Configuración de Windows → Asignaciones de unidad. Acción *Update*, ruta `\\\\srv-archivos\\home\\%LogonUser%`, reconectar.
- Impresoras: Configuración de usuario → Preferencias → Configuración del Panel de control → Impresoras → Impresora compartida. O, mejor, impresoras desplegadas por el servidor de impresión (consola «Administración de impresión» → «Implementar con directiva de grupo»), que se gestionan desde el servidor y se quitan solas cuando dejas de desplegarlas.

Una vez migrado, elimina el `.bat` del campo «Script de inicio de sesión» del usuario (atributo `scriptPath` en AD) o de la GPO donde esté. `Get-ADUser -Filter 'scriptPath -like "*"' -Properties scriptPath | Group-Object scriptPath` te dice cuántos usuarios lo tienen asignado por atributo; para quitarlo en bloque: `Set-ADUser -ScriptPath $null`.

**4. Dos ajustes de directiva que acompañan:** «Ejecutar scripts de inicio de sesión de forma asíncrona» (Configuración de usuario → Plantillas → Sistema → Scripts) para que, si queda algún script, no retenga el escritorio; y «Configurar el retardo de script de inicio de sesión» (Configuración del equipo → Plantillas → Sistema → Directiva de grupo), que en Windows 8.1 y posteriores es de 5 minutos por defecto y a veces se confunde con lentitud.

**Verificación:** `gpresult /h` en un equipo tras cerrar e iniciar sesión, y el evento 8001 por debajo de 10-15 s. Si queda por encima, el siguiente 5016 más alto es el siguiente objetivo.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo configuro bien la hora en un dominio Windows? Tengo quejas de que algunos equipos van 2 minutos adelantados."},
            {
                "role": "assistant",
                "content": """La jerarquía de hora en un dominio ya existe y es automática: los clientes y servidores miembros sincronizan con el DC que los autenticó, los DC sincronizan con el **emulador de PDC**, y el PDC es el único que debe mirar hacia fuera. Si algo va 2 minutos adelantado, o el PDC no tiene fuente externa (y deriva), o algún equipo tiene configuración manual que rompe la cadena.

**1. Averigua quién es el PDC y qué fuente usa:**

```powershell
$pdc = (Get-ADDomain).PDCEmulator
w32tm /query /source /computer:$pdc
w32tm /query /status /computer:$pdc
```

Si la fuente es `Local CMOS Clock` o `Free-running System Clock`, el dominio entero sigue a un reloj de placa base. Eso es el fallo.

**2. Configura el PDC con fuentes NTP externas** (y solo el PDC):

```powershell
w32tm /config /manualpeerlist:"0.es.pool.ntp.org,0x9 1.es.pool.ntp.org,0x9 2.es.pool.ntp.org,0x9" /syncfromflags:manual /reliable:yes /update
Restart-Service w32time
w32tm /resync /rediscover
w32tm /query /status      # Fuente: uno de los pool; Estrato: 2 o 3
```

El sufijo `0x9` combina `0x1` (SpecialInterval, usa el intervalo de sondeo configurado) y `0x8` (modo cliente). `/reliable:yes` anuncia el PDC como fuente fiable para el resto del dominio. Abre UDP/123 de salida en el cortafuegos del PDC hacia esos servidores.

Si el PDC es una máquina virtual, desactiva la sincronización de hora con el hipervisor (en Hyper-V, el servicio de integración «Sincronización de hora»; en VMware, la opción de VMware Tools), o tendrás dos fuentes peleando.

**3. El resto de equipos deben seguir la jerarquía**, que es la configuración por defecto (`NT5DS`). Comprueba en uno de los adelantados:

```powershell
w32tm /query /configuration | Select-String "Type|NtpServer"
```

`Type: NT5DS` es lo correcto. Si dice `NTP` con un `NtpServer` fijo, alguien lo configuró a mano (o una GPO antigua); vuelve al dominio con `w32tm /config /syncfromflags:domhier /update` y `w32tm /resync`. Si fue una GPO, está en Configuración del equipo → Plantillas → Sistema → Servicio de hora de Windows → Proveedores de hora; déjala «No configurada» para miembros.

**4. Mide el resultado desde el PDC**, que pregunta a todos los DC y a los equipos que le indiques:

```powershell
w32tm /monitor /computers:EQUIPO1,EQUIPO2,DC02
```

Cada línea muestra el desvío respecto al equipo local en segundos; con todo bien, son milisegundos. Kerberos tolera 300 s por defecto, así que 2 minutos todavía no rompe inicios de sesión, pero sí marcas de tiempo en logs, certificados de corta vida, MFA basada en tiempo y cualquier correlación entre equipos.

Un detalle del hardware: un PC que gana 2 minutos en días tiene la pila del reloj agotada o un cuarzo malo. Mientras el servicio de hora funcione se corrige solo cada sincronización, pero si es un servidor, cámbiale la pila antes de que un apagado largo le ponga la fecha en 2010 y nada arranque por certificados.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Un servicio de una aplicación corre con una cuenta de dominio cuya contraseña caduca cada 90 días, y cada vez que caduca se cae el servicio hasta que alguien la cambia en 6 servidores. ¿Cuál es la forma correcta?"},
            {
                "role": "assistant",
                "content": """La forma correcta es una **cuenta de servicio administrada de grupo (gMSA)**: AD genera y rota la contraseña (240 caracteres, cada 30 días por defecto) y los servidores autorizados la recuperan solos. Nadie conoce la contraseña, nada caduca a mano, y la cuenta no puede iniciar sesión interactiva. Funciona con servicios de Windows, tareas programadas, grupos de aplicaciones de IIS y SQL Server.

**1. Requisito único (una vez por bosque):** la clave raíz del KDS.

```powershell
Get-KdsRootKey
# Si no hay ninguna:
Add-KdsRootKey -EffectiveImmediately
```

Oficialmente tarda 10 horas en estar disponible en todos los DC; en un laboratorio con un solo DC se puede forzar con `-EffectiveTime ((Get-Date).AddHours(-10))`.

**2. Grupo con los servidores que pueden usar la cuenta**, y la cuenta:

```powershell
New-ADGroup -Name "gMSA-AppVentas-Hosts" -GroupScope Global -Path "OU=Grupos,DC=empresa,DC=local"
Add-ADGroupMember "gMSA-AppVentas-Hosts" -Members (Get-ADComputer -Filter 'Name -like "APP0*"')

New-ADServiceAccount -Name "svc-appventas" -DNSHostName "svc-appventas.empresa.local" `
  -PrincipalsAllowedToRetrieveManagedPassword "gMSA-AppVentas-Hosts" `
  -ManagedPasswordIntervalInDays 30 -Enabled $true
```

Si el servicio necesita Kerberos (por ejemplo, IIS con autenticación integrada bajo `https://ventas.empresa.local`), añade `-ServicePrincipalNames "HTTP/ventas.empresa.local"`.

**3. En cada servidor** (tras reiniciarlo, para que el equipo tenga el nuevo grupo en su token):

```powershell
Install-WindowsFeature RSAT-AD-PowerShell
Install-ADServiceAccount -Identity "svc-appventas"
Test-ADServiceAccount -Identity "svc-appventas"      # True
```

**4. Asignar la cuenta al servicio** con el nombre `EMPRESA\\svc-appventas$` (con el dólar) y **la contraseña en blanco**:

```powershell
sc.exe config "AppVentas" obj= "EMPRESA\\svc-appventas$" password= ""
Restart-Service AppVentas
```

Para una tarea programada: `Register-ScheduledTask ... -Principal (New-ScheduledTaskPrincipal -UserId "EMPRESA\\svc-appventas$" -LogonType Password)`. En IIS, en la identidad del grupo de aplicaciones, cuenta personalizada con ese nombre y contraseña vacía.

**Permisos:** la gMSA es una cuenta como otra; dale lo que necesite en carpetas, bases de datos (`CREATE LOGIN [EMPRESA\\svc-appventas$] FROM WINDOWS`) y, si debe iniciar sesión como servicio, la directiva «Iniciar sesión como servicio» en esos servidores (`Install-ADServiceAccount` no lo hace solo; con la GPO de servidores es un minuto).

**Verificación del fin del problema:** `Get-ADServiceAccount svc-appventas -Properties PasswordLastSet` cambiará solo cada 30 días y el servicio seguirá arrancando. Para la rotación de hoy, nada que hacer: en 30 días compruebas que la fecha cambió y que `Get-Service AppVentas` sigue en Running.

Si la aplicación no soporta cuentas con contraseña vacía (algunas Java antiguas que piden usuario/contraseña en su propio fichero), la gMSA no te sirve; en ese caso la alternativa decente es una cuenta de servicio normal con contraseña larga y `PasswordNeverExpires`, en el grupo **Protected Users** no (rompe NTLM), pero sí con *logon workstations* restringido a esos 6 servidores (`Set-ADUser -LogonWorkstations`) para acotar dónde vale.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "El disco C: de un Windows Server 2019 se llena solo. Ya borré temporales. Tiene 80 GB y el sistema ocupa 70."},
            {
                "role": "assistant",
                "content": """Primero mide dónde están los 70 GB, después actúa sobre los tres sitios que casi siempre son: WinSxS (actualizaciones), perfiles de usuario y registros o volcados. Borrar «temporales» rara vez mueve la aguja en un servidor.

**1. Mapa del disco por carpeta de primer nivel**, con permisos de administrador:

```powershell
Get-ChildItem C:\\ -Directory -Force | ForEach-Object {
  $bytes = (Get-ChildItem $_.FullName -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
  [pscustomobject]@{ Carpeta = $_.Name; GB = [math]::Round($bytes / 1GB, 2) }
} | Sort-Object GB -Descending
```

Compara la suma con lo que dice el disco: si faltan muchos GB, son archivos ocultos del sistema que esa consulta no ve (`pagefile.sys`, `hiberfil.sys`, instantáneas de volumen) o datos de los que no tienes permiso (`System Volume Information`).

**2. Según lo que aparezca:**

- **`Windows\\WinSxS` enorme.** No lo borres a mano jamás: no son copias, son los binarios reales del sistema con enlaces duros. Limpia las versiones reemplazadas de componentes:

  ```bat
  Dism /Online /Cleanup-Image /AnalyzeComponentStore
  Dism /Online /Cleanup-Image /StartComponentCleanup /ResetBase
  ```

  `/ResetBase` impide desinstalar actualizaciones ya aplicadas; úsalo solo cuando el servidor lleve semanas estable con ellas. Suele liberar de 5 a 15 GB.

- **`Users\\*`**: perfiles de administradores que entraron una vez y dejaron descargas o cachés. Elimina los perfiles antiguos desde Sistema → Configuración avanzada → Perfiles de usuario (o `Get-CimInstance Win32_UserProfile | Where-Object { -not $_.Loaded -and $_.LastUseTime -lt (Get-Date).AddDays(-90) } | Remove-CimInstance`), nunca borrando la carpeta a mano, que deja el perfil roto en el registro.

- **`Windows\\SoftwareDistribution\\Download`**: caché de Windows Update, se regenera. `Stop-Service wuauserv; Remove-Item C:\\Windows\\SoftwareDistribution\\Download\\* -Recurse -Force; Start-Service wuauserv`.

- **`Windows\\Memory.dmp` y `Windows\\Minidump`**: volcados de pantallazos azules. Si ya se analizaron, bórralos y cambia el tipo de volcado a «Volcado de memoria automático» o «pequeño» para que no vuelva a ocupar la RAM entera.

- **`inetpub\\logs\\LogFiles`** o logs de la aplicación: años de accesos de IIS sin rotación. Programa su borrado o activa la rotación en IIS.

- **Instantáneas de volumen**: `vssadmin list shadowstorage` muestra el espacio reservado; si una copia de seguridad las deja huérfanas, `vssadmin resize shadowstorage /for=C: /on=C: /maxsize=10%` limita el daño.

- **`pagefile.sys`** del tamaño de la RAM en un servidor con 64 GB: muévelo a otro disco o fíjalo (Sistema → Rendimiento → Memoria virtual) a un tamaño razonable, por ejemplo 4-8 GB si el servidor no hace swap de verdad (compruébalo con el contador `Memory\\Pages/sec` en el Monitor de rendimiento).

**3. La causa de fondo:** 80 GB para C: en un servidor 2019 con actualizaciones acumulativas es justo. Si es una máquina virtual, lo barato es ampliar el disco en el hipervisor y extender el volumen (`Resize-Partition` o Administración de discos → Extender). Hazlo y deja además la limpieza de componentes programada mensualmente; el espacio volverá a bajar poco a poco si no.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Diferencia entre permisos de recurso compartido y permisos NTFS? Tengo una carpeta donde pongo 'Control total' a Todos en el share y aun así la gente no puede escribir."},
            {
                "role": "assistant",
                "content": """Son dos puertas en serie y el usuario necesita pasar las dos: el **permiso del recurso compartido** se evalúa al entrar por la red, el **permiso NTFS** se evalúa sobre el archivo. El resultado efectivo es el **más restrictivo** de ambos. Si en el share tienes Control total para Todos y la gente no escribe, el que corta es el NTFS.

Compruébalo desde el servidor con el usuario concreto:

```powershell
Get-SmbShareAccess -Name Proyectos                       # permisos del share
icacls D:\\Proyectos                                      # permisos NTFS (y si están heredados, (I))
```

Y la respuesta definitiva, en la pestaña Seguridad → Opciones avanzadas → **Acceso efectivo**, eligiendo el usuario: te dice qué puede hacer de verdad y por qué regla.

**La práctica que evita este lío**, usada en casi todas las organizaciones:

- Share: `Usuarios autenticados` con **Cambiar** (o Control total si gestionas todo por NTFS, da igual). Nunca `Todos`: incluye sesiones anónimas donde estén permitidas.
- NTFS: ahí está el control real, con grupos de dominio y nunca usuarios sueltos:
  - `Administradores del dominio` → Control total.
  - `SYSTEM` → Control total (lo necesitan copias de seguridad y antivirus).
  - `GRP-Proyectos-RW` → Modificar (no Control total: Control total permite cambiar permisos y el propietario, y es como aparecen los «todos pueden todo» con los años).
  - `GRP-Proyectos-RO` → Lectura y ejecución.

Aplica con herencia desde la raíz del recurso y resiste la tentación de romper la herencia en subcarpetas; cada excepción es una futura incidencia. Si de verdad una subcarpeta necesita otro acceso, crea otro recurso compartido para ella.

Comando equivalente para dejar la carpeta así:

```powershell
$acl = Get-Acl D:\\Proyectos
$acl.SetAccessRuleProtection($true, $false)    # corta herencia del disco raíz, sin copiar
$reglas = @(
  @('EMPRESA\\Administradores del dominio','FullControl'),
  @('NT AUTHORITY\\SYSTEM','FullControl'),
  @('EMPRESA\\GRP-Proyectos-RW','Modify'),
  @('EMPRESA\\GRP-Proyectos-RO','ReadAndExecute')
)
foreach ($r in $reglas) {
  $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($r[0], $r[1], 'ContainerInherit,ObjectInherit', 'None', 'Allow')))
}
Set-Acl D:\\Proyectos $acl
```

Dos trampas más que explican «no puedo escribir» con permisos aparentemente bien:

1. Pertenencia a grupos **recién añadida**: el token del usuario se construye al iniciar sesión. Hasta que cierre y vuelva a entrar (o `klist purge` y reconectar), no tiene el grupo nuevo.
2. **Acceso basado en enumeración** (ABE) activado en el share: oculta carpetas donde no hay permiso de lectura. No afecta a escribir, pero hace que la gente diga «no veo la carpeta» cuando el problema es NTFS.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Necesito alta disponibilidad para DHCP en una red con 400 equipos. Tengo dos Windows Server. ¿Dos servidores con la mitad del ámbito cada uno?"},
            {
                "role": "assistant",
                "content": """La partición 80/20 es el método antiguo; desde Windows Server 2012 existe **conmutación por error de DHCP** (DHCP failover), que mantiene los dos servidores con la base de concesiones sincronizada y el ámbito completo. Es lo que debes usar.

Dos modos; elige según lo que quieras conseguir:

- **Hot standby** (activo/pasivo): el principal atiende; el secundario solo responde si el principal no contesta durante el tiempo de espera. Más simple de razonar. Adecuado cuando el segundo servidor está en otra sede y quieres que lo normal sea que atienda el local.
- **Load balance** (activo/activo): los dos responden, repartiendo clientes por un *hash* de la MAC (50/50 por defecto). Ambos están siempre probados y no hay «servidor que nunca trabaja». Para dos servidores en la misma red, este.

**Configuración** desde el servidor que ya tiene el ámbito (el segundo solo necesita el rol instalado y estar autorizado en AD):

```powershell
Install-WindowsFeature DHCP -IncludeManagementTools        # en el nuevo
Add-DhcpServerInDC -DnsName dhcp02.empresa.local            # autorizar

Add-DhcpServerv4Failover -ComputerName dhcp01 -PartnerServer dhcp02 `
  -Name "LAN-Failover" -ScopeId 192.168.10.0 `
  -LoadBalancePercent 50 -MaxClientLeadTime 1:00:00 `
  -StateSwitchInterval 00:10:00 -AutoStateTransition $true `
  -SharedSecret 'una-frase-larga-y-aleatoria'
```

Qué significan los dos tiempos que importan:

- `MaxClientLeadTime` (MCLT, 1 h): cuánto puede un servidor extender una concesión del otro sin confirmación. Es el tiempo máximo que un cliente podría quedarse con una dirección que el otro servidor no conoce tras una caída. Una hora es el valor habitual.
- `StateSwitchInterval` (10 min) con `AutoStateTransition`: si un servidor deja de ver a su pareja durante ese tiempo, pasa solo a *partner down* y asume todo el ámbito, incluidas las direcciones que estaba gestionando el otro. Sin esto, tras una caída tendrías que cambiar el estado a mano.

El secreto compartido autentica los mensajes entre los dos (puerto TCP 647; ábrelo en el cortafuegos entre ambos). Asegura que los dos servidores tienen la hora sincronizada: la relación falla con desvíos de más de un minuto.

**Verificar:**

```powershell
Get-DhcpServerv4Failover                          # State: Normal en ambos
Get-DhcpServerv4ScopeStatistics -ScopeId 192.168.10.0   # en los dos, el mismo ámbito, con InUse coherente
```

Prueba de fuego: para el servicio en `dhcp01` (`Stop-Service DHCPServer`), renueva en un cliente (`ipconfig /renew`) y comprueba que recibe dirección del 02 (`ipconfig /all` muestra el servidor DHCP). Tras 10 minutos, `Get-DhcpServerv4Failover -ComputerName dhcp02` debe mostrar `PartnerDown`. Arranca el 01: vuelve a `Normal` solo y resincroniza concesiones.

**Lo que la conmutación por error no replica:** las opciones y reservas se sincronizan al crear la relación y después cuando cambias algo *en la consola*; si editas un ámbito, haz clic derecho → «Replicar ámbito» (o `Invoke-DhcpServerv4FailoverReplication`) para empujar el cambio al compañero. Y los agentes de retransmisión (`ip helper-address` en los switches/routers) deben apuntar a las dos direcciones, o el failover no sirve de nada en las VLAN remotas.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Nuestro servidor de archivos todavía permite SMB1 porque hay una impresora multifunción vieja que escanea a carpeta. ¿Cómo lo desactivo sin romper el escaneo?"},
            {
                "role": "assistant",
                "content": """Primero averigua quién usa SMB1 de verdad, porque la impresora puede ser la única o puede que haya tres cosas más. Después apaga SMB1 en el servidor y resuelve la impresora por otro camino; no al revés.

**1. Auditoría de SMB1 en el servidor** (sin cortar nada):

```powershell
Set-SmbServerConfiguration -AuditSmb1Access $true -Force
```

Déjalo una o dos semanas y mira quién aparece:

```powershell
Get-WinEvent -LogName "Microsoft-Windows-SMBServer/Audit" | Select-Object TimeCreated, Message
```

Cada evento 3000 trae la dirección del cliente que negoció SMB1. Si solo sale la impresora, bien; si salen un PLC, un NAS antiguo o un Windows XP escondido, ya tienes la lista completa antes de tocar nada.

**2. La impresora.** Casi todas las multifunción de los últimos diez años soportan SMB2 o SMB3 con una actualización de firmware; es lo primero que miraría (menú de red → protocolo SMB → versión). Si no lo soporta ni actualizada:

- **Escaneo a correo (SMTP)** hacia un buzón o relé interno: sin SMB. Es la opción más limpia.
- **Escaneo por FTP/SFTP** a una carpeta del servidor, si lo admite (muchas sí): habilita un servidor FTP local solo para esa IP.
- **Un equipo intermedio** pequeño (un Raspberry o una máquina virtual mínima) con Samba configurado para aceptar SMB1 **solo desde la IP de la impresora** (`server min protocol = NT1` en Samba y una regla de cortafuegos), que a su vez monta la carpeta del servidor real por SMB3 y copia los escaneos. Aísla el protocolo inseguro en un dispositivo prescindible. Es la solución cuando la impresora se queda por contrato de alquiler y no se puede cambiar.

**3. Desactivar SMB1 en el servidor** una vez la auditoría está limpia:

```powershell
Set-SmbServerConfiguration -EnableSMB1Protocol $false -Force
Disable-WindowsOptionalFeature -Online -FeatureName SMB1Protocol -NoRestart
Get-SmbServerConfiguration | Select-Object EnableSMB1Protocol, EnableSMB2Protocol
```

En los clientes Windows 10 y 11 SMB1 ya viene desinstalado; en Windows Server 2016 o 2019 aún puede estar como característica (la segunda línea lo quita). Reinicio pendiente para que la eliminación de la característica se complete.

**4. Verificación con un cliente:** `Get-SmbConnection` en un equipo conectado al servidor muestra `Dialect` 3.1.1 (o 3.0.2). Y desde la auditoría, que ya no haya eventos 3000. Mientras SMB1 está habilitado, el servidor acepta además autenticación sin firma y es vulnerable a lo que ya conoces de 2017; es de las pocas desactivaciones que no admiten «ya lo haré».

Aprovecha para endurecer el resto en la misma sesión: `Set-SmbServerConfiguration -RequireSecuritySignature $true` (firma SMB obligatoria) y, si todos los clientes son Windows 10 1709 o posteriores, `-EncryptData $true` por recurso compartido sensible con `Set-SmbShare -EncryptData $true`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": "Respondes en español, de forma directa, con los comandos exactos y sin rodeos."},
            {"role": "user", "content": "Tengo que crear 120 usuarios de dominio desde un CSV de RR. HH. con nombre, apellidos, departamento y correo. Nombre de usuario = inicial + apellido. ¿Script?"},
            {
                "role": "assistant",
                "content": """Script completo con PowerShell y el módulo de AD. Hace tres cosas que un script rápido suele olvidar: resolver colisiones de nombre de usuario (dos «M. García»), generar una contraseña inicial distinta por persona y **no crear nada** hasta que has revisado lo que haría.

CSV esperado (`usuarios.csv`, UTF-8 con cabecera): `Nombre,Apellidos,Departamento,Correo`.

```powershell
#requires -Modules ActiveDirectory
param(
    [Parameter(Mandatory)] [string] $Csv,
    [string] $Dominio = 'empresa.local',
    [string] $OUBase = 'OU=Usuarios,DC=empresa,DC=local',
    [switch] $Ejecutar       # sin este switch solo muestra el plan
)

function Quitar-Acentos([string] $t) {
    $n = $t.Normalize([Text.NormalizationForm]::FormD)
    -join ($n.ToCharArray() | Where-Object { [Globalization.CharUnicodeInfo]::GetUnicodeCategory($_) -ne 'NonSpacingMark' })
}

function Nueva-Contrasena {
    $alfabeto = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789!$%&*'
    -join (1..16 | ForEach-Object { $alfabeto[(Get-Random -Maximum $alfabeto.Length)] })
}

$filas = Import-Csv $Csv -Encoding UTF8
$plan = foreach ($f in $filas) {
    $base = (Quitar-Acentos ($f.Nombre.Substring(0,1) + ($f.Apellidos -split '\\s+')[0])).ToLower() -replace '[^a-z0-9]', ''
    $sam = $base; $i = 2
    while (Get-ADUser -Filter "SamAccountName -eq '$sam'" -ErrorAction SilentlyContinue) { $sam = "$base$i"; $i++ }
    [pscustomobject]@{
        Sam          = $sam
        Nombre       = $f.Nombre
        Apellidos    = $f.Apellidos
        Departamento = $f.Departamento
        Correo       = $f.Correo
        OU           = "OU=$($f.Departamento),$OUBase"
        Contrasena   = Nueva-Contrasena
    }
}

$plan | Format-Table Sam, Nombre, Apellidos, Departamento, OU -AutoSize
$repetidos = $plan | Group-Object Sam | Where-Object Count -gt 1
if ($repetidos) { throw "Nombres de usuario repetidos dentro del propio CSV: $($repetidos.Name -join ', ')" }

if (-not $Ejecutar) { Write-Host "`nPlan de $($plan.Count) usuarios. Añade -Ejecutar para crearlos."; return }

$resultado = foreach ($u in $plan) {
    if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$($u.OU)'" -ErrorAction SilentlyContinue)) {
        Write-Warning "$($u.Sam): no existe la OU $($u.OU); se omite"; continue
    }
    New-ADUser -SamAccountName $u.Sam -UserPrincipalName "$($u.Sam)@$Dominio" `
        -Name "$($u.Nombre) $($u.Apellidos)" -GivenName $u.Nombre -Surname $u.Apellidos `
        -DisplayName "$($u.Nombre) $($u.Apellidos)" -EmailAddress $u.Correo -Department $u.Departamento `
        -Path $u.OU -AccountPassword (ConvertTo-SecureString $u.Contrasena -AsPlainText -Force) `
        -ChangePasswordAtLogon $true -Enabled $true
    Add-ADGroupMember -Identity "GRP-$($u.Departamento)" -Members $u.Sam -ErrorAction SilentlyContinue
    [pscustomobject]@{ Usuario = $u.Sam; Contrasena = $u.Contrasena; Correo = $u.Correo }
}
$salida = "altas-$(Get-Date -Format yyyyMMdd-HHmm).csv"
$resultado | Export-Csv $salida -NoTypeInformation -Encoding UTF8
Write-Host "Creados $($resultado.Count). Contraseñas iniciales en $salida: entrégalas por un canal seguro y borra el archivo."
```

Uso: `.\\Alta-Usuarios.ps1 -Csv .\\usuarios.csv` para ver el plan; con `-Ejecutar`, crea.

Decisiones que conviene conocer:

- `ChangePasswordAtLogon` fuerza el cambio en el primer inicio; la contraseña del CSV de salida vive lo que tarde la persona en entrar.
- La colisión de `SamAccountName` se resuelve con sufijo numérico (`mgarcia`, `mgarcia2`) comprobando contra AD y contra el propio lote. Si RR. HH. prefiere `nombre.apellido`, cambia una línea; el resto no se toca.
- Los acentos y la ñ se eliminan del nombre de usuario (`Quitar-Acentos`) pero se conservan en `Name` y `DisplayName`, que es lo que ve la gente.
- Una OU inexistente omite al usuario con aviso en lugar de abortar los 120; revisa los avisos al final.

Prueba primero con un CSV de dos filas en una OU de pruebas; `Get-ADUser -SearchBase 'OU=Pruebas,...' -Filter *` y `Remove-ADUser` para limpiar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Cómo averiguo qué GPO está aplicando un ajuste concreto? Hay una pantalla de bloqueo que se activa a los 5 minutos y nadie sabe de dónde sale."},
            {
                "role": "assistant",
                "content": """Dos caminos: desde el equipo (qué GPO ganó para ese ajuste) o desde el dominio (qué GPO contienen ese ajuste). Para uno concreto, el primero es más rápido.

**Desde el equipo afectado:**

```powershell
gpresult /h C:\\temp\\gp.html /f
```

Abre el HTML y usa el buscador del navegador con el nombre del ajuste («Tiempo de espera del protector de pantalla» o «Screen saver timeout»). Cada ajuste aparece con la columna **GPO ganadora**: esa es la que lo impone. Si en «Configuración de usuario» no lo encuentras, mira también en «Configuración del equipo»: el bloqueo por inactividad puede venir de la directiva de seguridad «Inicio de sesión interactivo: límite de inactividad de la máquina» (`InactivityTimeoutSecs`), que es de equipo, no del protector de pantalla.

**Desde el dominio**, para encontrar todas las GPO que tocan un valor, aunque no estén vinculadas a ese equipo:

```powershell
Import-Module GroupPolicy
Get-GPO -All | ForEach-Object {
    $xml = Get-GPOReport -Guid $_.Id -ReportType Xml
    if ($xml -match 'ScreenSaveTimeOut|InactivityTimeoutSecs|Screen saver timeout|límite de inactividad') {
        $_.DisplayName
    }
}
```

El informe XML contiene tanto los ajustes de plantillas administrativas como los de seguridad y las Preferencias; buscar por el nombre del valor del registro (`ScreenSaveTimeOut`) encuentra el ajuste con independencia del idioma de la consola.

**Si ninguna GPO lo contiene**, hay tres sitios más de donde puede salir un bloqueo a los 5 minutos:

1. **Directiva local** del equipo (`gpedit.msc` → Configuración de usuario → Plantillas → Panel de control → Personalización). `gpresult` la muestra como «Directiva de grupo local».
2. **Un perfil de Intune/MDM** si el equipo está inscrito: `dsregcmd /status` dice si lo está; los ajustes aparecen en Configuración → Cuentas → Obtener acceso a trabajo → Información y en el registro bajo `HKLM\\SOFTWARE\\Microsoft\\PolicyManager\\current\\device\\DeviceLock`.
3. **Software de terceros** o un script antiguo que escribe directamente `HKCU\\Control Panel\\Desktop\\ScreenSaveTimeOut`. Si ese valor existe pero no hay ninguna GPO ni directiva local que lo imponga, es eso: `Get-ItemProperty 'HKCU:\\Control Panel\\Desktop' ScreenSaveTimeOut` y, para ver quién lo escribe, el auditor del registro (`Set-Acl` con auditoría sobre esa clave y evento 4657) o Process Monitor filtrando por la ruta.

**Verificar cuál es la ganadora de verdad:** cambia el valor en la GPO sospechosa a 600 segundos, `gpupdate /force` en el equipo, cierra sesión y vuelve a entrar, y `Get-ItemProperty 'HKCU:\\Software\\Policies\\Microsoft\\Windows\\Control Panel\\Desktop' ScreenSaveTimeOut` debe mostrar 600. Si sigue en 300, no era esa.

Para el futuro: una convención de nombres (`U-Seguridad-Bloqueo-Pantalla`, con el prefijo U/E para usuario/equipo) y el campo *Comentario* de cada GPO (quién la pidió y cuándo) hacen que estas búsquedas duren un minuto.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Mi DNS interno de Windows está lleno de registros de equipos que ya no existen y a veces un portátil nuevo coge el nombre de uno viejo y hay conflictos. ¿Cómo lo limpio y mantengo limpio?"},
            {
                "role": "assistant",
                "content": """Lo que describes lo resuelve el **borrado de registros obsoletos** (*aging/scavenging*) del DNS de Windows, que viene desactivado por defecto. Bien configurado, los registros dinámicos que nadie refresca se borran solos; los estáticos (servidores, impresoras con reserva) no se tocan.

**Cómo funciona, en una frase:** cada registro dinámico lleva una marca de tiempo; el cliente lo refresca cada 24 h; el servidor solo acepta refrescar la marca pasado el *intervalo de no actualización* (evita escrituras constantes); si pasa ese intervalo más el *intervalo de actualización* sin refresco, el registro es candidato a borrarse en la siguiente pasada.

**1. Activa el envejecimiento en la zona** (DC01 como ejemplo):

```powershell
Set-DnsServerZoneAging -Name "empresa.local" -Aging $true -NoRefreshInterval 7.00:00:00 -RefreshInterval 7.00:00:00
```

7 + 7 días: un equipo que lleve más de 14 días sin aparecer pierde su registro. Ajusta al ciclo de tu organización (si hay portátiles que viajan un mes, 14 + 14).

**2. Activa el borrado en un solo servidor DNS** (y solo en uno, para que la pasada sea predecible):

```powershell
Set-DnsServerScavenging -ComputerName DC01 -ScavengingState $true -ScavengingInterval 7.00:00:00 -ApplyOnAllZones
```

**3. Mira qué se borraría antes de que ocurra.** Los registros con marca anterior a hoy menos 14 días son los candidatos:

```powershell
$limite = (Get-Date).AddDays(-14)
Get-DnsServerResourceRecord -ZoneName "empresa.local" -RRType A |
  Where-Object { $_.Timestamp -and $_.Timestamp -lt $limite } |
  Select-Object HostName, @{n='IP';e={$_.RecordData.IPv4Address}}, Timestamp | Sort-Object Timestamp
```

Los registros con `Timestamp` vacío son estáticos y nunca se borran. Si en la lista hay servidores que deberían ser estáticos, conviértelos antes (abre el registro en la consola y desmarca «Eliminar este registro cuando quede obsoleto», o recréalo sin marca de tiempo).

**4. Fuerza la primera pasada y comprueba** (`Start-DnsServerScavenging -ComputerName DC01 -Force`; evento 2501 en el registro DNS Server con el número de registros borrados).

**Para el conflicto de nombres**, dos ajustes que completan la limpieza:

- Que el **servidor DHCP** sea el dueño de los registros de los clientes, en vez de cada equipo: en las propiedades IPv4 del DHCP → DNS, «Actualizar siempre dinámicamente los registros DNS» y «Descartar registros A y PTR cuando se elimine la concesión». Así, cuando una concesión caduca, su registro desaparece en el acto. Para que el DHCP pueda sobrescribir registros creados por otros, pon al servidor DHCP en el grupo **DnsUpdateProxy** y configura una cuenta de credenciales de actualización dinámica (`Set-DhcpServerDnsCredential`).
- Zonas con **actualizaciones dinámicas solo seguras**: ya es el valor por defecto en zonas integradas en AD; compruébalo (`Get-DnsServerZone empresa.local | Select-Object DynamicUpdate` → `Secure`). Con eso un equipo no puede pisar el registro de otro porque no es su propietario; el conflicto desaparece aunque el nombre se repita.

Verificación a la semana siguiente: `Get-DnsServerStatistics -ComputerName DC01 | Select-Object -ExpandProperty ZoneQueryStatistics` para ver que las consultas no se resienten, y la lista del paso 3 vacía o con solo los que aún no han caducado.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "I'm standing up a new Windows Server 2022 file server and I'm not sure which Windows Firewall profile applies to it, or whether to just disable the firewall like the old server had. What's the right approach?"},
            {
                "role": "assistant",
                "content": """Keep the firewall on and manage it by rules. A disabled firewall on a domain member is a flat network waiting for one compromised laptop; the cost of doing it properly is about twenty minutes.

**Which profile applies.** Windows picks the profile per network interface using Network Location Awareness: if the NIC can reach a domain controller, the interface is on the **Domain** profile; otherwise Private or Public. A server joined to the domain almost always ends up on Domain, but check, because a server that boots before the network is ready can get stuck on Public with much stricter inbound rules:

```powershell
Get-NetConnectionProfile | Select-Object InterfaceAlias, NetworkCategory
Get-NetFirewallProfile | Select-Object Name, Enabled, DefaultInboundAction, DefaultOutboundAction
```

If the NIC shows `Public` on a domain member, `Restart-Service NlaSvc` usually re-evaluates it; if it happens at every boot, set the NLA service to Automatic (Delayed Start) and make sure DNS points at the domain controllers.

**Rules a file server actually needs**, scoped to the Domain profile and to your internal address space:

```powershell
# SMB: the built-in group already exists; just enable it for the Domain profile
Enable-NetFirewallRule -DisplayGroup "File and Printer Sharing" -Profile Domain

# Remote management from the admin subnet only
New-NetFirewallRule -DisplayName "WinRM from admin subnet" -Direction Inbound -Protocol TCP -LocalPort 5985,5986 `
  -RemoteAddress 10.20.0.0/24 -Profile Domain -Action Allow
New-NetFirewallRule -DisplayName "RDP from admin subnet" -Direction Inbound -Protocol TCP -LocalPort 3389 `
  -RemoteAddress 10.20.0.0/24 -Profile Domain -Action Allow

# Everything else inbound stays blocked (default), outbound stays allowed (default)
Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True -DefaultInboundAction Block -LogBlocked True `
  -LogFileName %SystemRoot%\\System32\\LogFiles\\Firewall\\pfirewall.log -LogMaxSizeKilobytes 16384
```

Scoping RDP and WinRM to the admin subnet is the single biggest win: the SMB ports have to be open to every client, but nothing says the whole network needs to manage the server.

**Don't configure this by hand on each server.** Put the same rules in a GPO (Computer Configuration → Policies → Windows Settings → Security Settings → Windows Defender Firewall with Advanced Security) linked to the servers OU, and tick "Apply local firewall rules: No" so that a rule somebody adds locally during an incident doesn't quietly live forever. Installers that add their own rules (backup agents, monitoring) then need their rule in the GPO too, which is exactly the review step you want.

**Verify from a client**, not from the server itself:

```powershell
Test-NetConnection fs01 -Port 445      # TcpTestSucceeded : True from a workstation
Test-NetConnection fs01 -Port 3389     # False from a workstation outside the admin subnet
```

And watch the blocked-packet log for a week (`Get-Content pfirewall.log -Tail 50` or import it into Excel): anything legitimate you forgot shows up there as a DROP with a source address you recognise, and you add a rule instead of switching the firewall off.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "Quiero dar permisos a un técnico de soporte para que pueda restablecer contraseñas y desbloquear cuentas de los usuarios de una OU, pero nada más. ¿Lo meto en Opers. de cuentas?"},
            {
                "role": "assistant",
                "content": """No. *Operadores de cuentas* puede crear y modificar cualquier usuario y grupo del dominio (salvo administradores) y añadirse a grupos con permisos elevados de forma indirecta; es un grupo heredado que ya nadie debería usar. Lo que quieres es una **delegación en la OU** con exactamente esos dos permisos.

**1. Un grupo para el papel**, nunca el usuario directamente:

```powershell
New-ADGroup -Name "ROL-Soporte-Contrasenas-Ventas" -GroupScope Global -Path "OU=Roles,DC=empresa,DC=local"
Add-ADGroupMember "ROL-Soporte-Contrasenas-Ventas" -Members tecnico1
```

**2. La delegación con el asistente** (clic derecho en la OU → Delegar control → añadir el grupo → «Restablecer contraseñas de usuario y forzar el cambio de contraseña en el siguiente inicio de sesión»). Ese asistente da los permisos de *Reset Password* y de escritura en `pwdLastSet`, que es lo que necesita para «cambiar en el siguiente inicio». No incluye desbloquear.

**3. Desbloqueo**, que no está en el asistente: es escritura sobre el atributo `lockoutTime` de los objetos usuario. Con `dsacls`:

```bat
dsacls "OU=Ventas,DC=empresa,DC=local" /I:S /G "EMPRESA\\ROL-Soporte-Contrasenas-Ventas:WP;lockoutTime;user"
```

`/I:S` aplica a los objetos hijos del tipo indicado (usuarios), no a la OU en sí. Para hacer también el restablecimiento de contraseña por línea de comandos en lugar del asistente:

```bat
dsacls "OU=Ventas,DC=empresa,DC=local" /I:S /G "EMPRESA\\ROL-Soporte-Contrasenas-Ventas:CA;Reset Password;user"
dsacls "OU=Ventas,DC=empresa,DC=local" /I:S /G "EMPRESA\\ROL-Soporte-Contrasenas-Ventas:WP;pwdLastSet;user"
```

**4. Verificar con la cuenta del técnico** (tras cerrar e iniciar sesión, para que el token tenga el grupo):

```powershell
Set-ADAccountPassword -Identity usuarioventas -Reset -NewPassword (Read-Host -AsSecureString)   # debe funcionar
Unlock-ADAccount -Identity usuarioventas                                                        # debe funcionar
Set-ADUser -Identity usuarioventas -Description "prueba"        # debe fallar: acceso denegado
Set-ADAccountPassword -Identity usuariodeotraOU -Reset ...       # debe fallar
```

Y lo que no puede hacer aunque lo intente: restablecer la contraseña de un administrador. Los miembros de grupos protegidos (Admins. del dominio, Operadores de cuentas, etc.) tienen la ACL sobrescrita cada hora por **AdminSDHolder**, así que la delegación en la OU no les afecta aunque estén dentro. Compruébalo también; es la prueba que demuestra que el técnico no puede escalar.

**5. Auditoría:** activa «Auditar administración de cuentas de usuario» en la GPO de los DC. Cada restablecimiento genera un 4724 con quién lo hizo y a quién; es lo que convierte la delegación en algo que se puede revisar.

Para ver qué delegaciones hay ya en una OU (y descubrir sorpresas heredadas): `dsacls "OU=Ventas,DC=empresa,DC=local"` lista la ACL completa, o `(Get-Acl "AD:OU=Ventas,DC=empresa,DC=local").Access | Where-Object IsInherited -eq $false`.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "Tengo tres VM en Hyper-V con puntos de control (checkpoints) de hace meses porque un compañero los usaba 'como backup'. El disco del host se está llenando. ¿Los borro sin más?"},
            {
                "role": "assistant",
                "content": """Sí, pero entendiendo lo que hace «borrar» en Hyper-V, porque no es borrar: es **fusionar**. Y el compañero se equivocaba: un punto de control no es una copia de seguridad, y usarlo como tal es precisamente lo que llena el disco y degrada el rendimiento.

**Qué es un punto de control.** Al crearlo, el disco virtual original (`.vhdx`) se congela y la VM empieza a escribir en un disco diferencial (`.avhdx`). Cada lectura tiene que consultar la cadena completa; cada escritura va al último eslabón. Meses después, el `.avhdx` puede ser mayor que el `.vhdx` y las operaciones de disco son más lentas por cada eslabón de la cadena. Y si pierdes el `.vhdx` base o un `.avhdx` intermedio, pierdes toda la cadena: es lo contrario de una copia de seguridad.

**Qué hace «Eliminar punto de control».** Fusiona los cambios del `.avhdx` hacia el disco padre y después borra el diferencial. El estado actual de la VM se conserva; lo que pierdes es la posibilidad de volver al momento del punto de control, que es lo que quieres. **Necesitas espacio libre temporal** aproximadamente del tamaño del `.avhdx` mientras fusiona; si el disco está al límite, libera o mueve algo antes.

**Procedimiento seguro para cada VM:**

```powershell
Get-VMCheckpoint -VMName SRV-APP01 | Select-Object Name, CreationTime, ParentCheckpointName
Get-VMHardDiskDrive -VMName SRV-APP01 | Select-Object Path     # debe acabar en .avhdx si hay puntos de control
```

Borra desde el **más reciente al más antiguo** o todos de una vez (Hyper-V fusiona en el orden correcto):

```powershell
Get-VMCheckpoint -VMName SRV-APP01 | Remove-VMCheckpoint
```

La fusión ocurre en segundo plano con la VM encendida (desde 2012 R2). Mira el progreso en la consola (columna Estado: «Combinando en curso 37 %») o con `Get-VM SRV-APP01 | Select-Object Status`. No apagues el host ni la VM mientras dice «Combinando». Cuando termina, `Get-VMHardDiskDrive` muestra de nuevo el `.vhdx` y los `.avhdx` desaparecen de la carpeta.

**Si en la carpeta quedan `.avhdx` huérfanos** sin punto de control en la consola (pasa cuando una copia de seguridad mal terminada deja uno a medias): comprueba con `Get-VHD ruta.avhdx | Select-Object ParentPath` a qué cadena pertenece; si no pertenece a la configuración actual de ninguna VM (`Get-VMHardDiskDrive -VMName *`), se puede eliminar. Si pertenece, fusiónalo a mano con la VM apagada: `Merge-VHD -Path hijo.avhdx -DestinationPath padre.vhdx`.

**Después:** una copia de seguridad de verdad. Windows Server Backup con el rol Hyper-V hace copias consistentes de VM en caliente (usa puntos de control de *producción* internos que se eliminan solos), y cualquier producto de copia para Hyper-V también. Y una regla de equipo: los puntos de control se crean antes de un cambio y se eliminan al día siguiente, cuando el cambio se ha dado por bueno. `Get-VMCheckpoint -VMName * | Where-Object CreationTime -lt (Get-Date).AddDays(-7)` en una tarea semanal que avise por correo evita que vuelva a pasar.""",
            },
        ]
    },
    {
        "messages": [
            {"role": "user", "content": "¿Qué hay que revisar en el Visor de eventos de un servidor cada semana? Tengo 20 servidores y no puedo leerlo todo."},
            {
                "role": "assistant",
                "content": """No se lee el Visor de eventos; se consultan **seis o siete identificadores** que cubren casi todo lo que importa, y se hace desde una máquina para los veinte servidores. El resto del registro solo se abre cuando uno de esos identificadores salta.

**Los que yo miraría cada semana:**

| Registro | ID | Qué dice |
|---|---|---|
| System | 41, 6008 | Reinicio sucio (apagón, cuelgue, BSOD) sin apagado limpio |
| System | 1074 | Quién reinició o apagó y con qué motivo |
| System | 7034, 7031 | Un servicio terminó inesperadamente (y cuántas veces) |
| System | 51, 129, 153 | Errores de disco o controlador que preceden a un fallo de hardware |
| Security | 4625 | Inicios de sesión fallidos (picos = ataque de fuerza bruta o una tarea con contraseña vieja) |
| Security | 4720, 4728, 4732, 4756 | Usuario creado; añadido a grupo global, local o universal (revisa los grupos de administradores) |
| Security | 4740 | Cuentas bloqueadas |
| Application | 1000, 1001 | Aplicaciones que se cierran con error |

**El script que lo hace por ti** (desde un equipo con permisos; WinRM abierto a los servidores):

```powershell
$servidores = Get-ADComputer -Filter 'OperatingSystem -like "*Server*" -and Enabled -eq $true' | Select-Object -ExpandProperty Name
$desde = (Get-Date).AddDays(-7)
$filtros = @(
  @{LogName='System';      Id=41,6008,1074,7034,7031,51,129,153},
  @{LogName='Security';    Id=4625,4720,4728,4732,4756,4740},
  @{LogName='Application'; Id=1000,1001}
)
$informe = Invoke-Command -ComputerName $servidores -ErrorAction SilentlyContinue -ScriptBlock {
    param($filtros, $desde)
    foreach ($f in $filtros) {
        $f['StartTime'] = $desde
        Get-WinEvent -FilterHashtable $f -ErrorAction SilentlyContinue |
          Group-Object Id | ForEach-Object {
            [pscustomobject]@{ Servidor=$env:COMPUTERNAME; Registro=$f.LogName; Id=$_.Name; Veces=$_.Count; Ultimo=($_.Group | Sort-Object TimeCreated -Descending)[0].TimeCreated }
          }
    }
} -ArgumentList $filtros, $desde
$informe | Sort-Object Servidor, Registro, Id | Format-Table -AutoSize
$informe | Export-Csv "eventos-$(Get-Date -Format yyyyMMdd).csv" -NoTypeInformation
```

Con la tabla delante, la lectura es rápida: un servidor con 3000 eventos 4625 en una semana tiene algo que probar contraseñas contra él; uno con un 41 se reinició sin avisar; uno con 153 tiene el almacenamiento a punto de dar problemas. Lo normal es que 17 de los 20 salgan vacíos.

**Para no depender del script semanal**, dos mejoras que valen el esfuerzo:

1. **Reenvío de eventos** (Windows Event Forwarding): los servidores envían solo esos ID a un recopilador (`wecutil qc` en el recopilador, suscripción desde una GPO en los orígenes). Un solo lugar y un solo registro `ForwardedEvents` que consultar o alimentar a lo que uses de monitorización.
2. **Tareas adjuntas a eventos** para lo urgente: en el Visor, clic derecho en un evento 41 o 7034 → «Adjuntar tarea a este evento» → ejecutar un script que envíe correo. Es tosco pero gratis y funciona en el servidor aislado que no está en la monitorización.

Y una revisión mensual de dos cosas que no son eventos: `Get-ScheduledTask | Where-Object { $_.State -eq 'Ready' -and (Get-ScheduledTaskInfo $_).LastTaskResult -ne 0 }` (tareas que fallan en silencio) y `Get-Service | Where-Object { $_.StartType -eq 'Automatic' -and $_.Status -ne 'Running' }` (servicios automáticos parados). Esas dos consultas sorprenden siempre la primera vez.""",
            },
        ]
    },
]
