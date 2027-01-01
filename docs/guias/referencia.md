# Referencia: variables, órdenes y manifiesto

Desde la 1.0, las variables y el manifiesto son parte del [contrato](contrato.md#qué-no-cambiará-sin-aviso).

## Variables

Cada una admite también la forma `*_FILE`, con la ruta de un archivo montado. Definir ambas impide arrancar. Una variable vacía cuenta como no definida.

| Variable | Por defecto | Contenido |
|---|---|---|
| `KRONIAM_PROFILE` | `local` | `local` o `production` |
| `KRONIAM_PUBLIC_URL` | Sin definir | Esquema, host y puerto, sin ruta. Obligatoria en producción |
| `KRONIAM_INTERNAL_URL` | Sin definir | Dirección para otros contenedores, por ejemplo `http://kroniam:8000`. Admite HTTP y un nombre distinto del público. Por ella solo responden los extremos entre servidores |
| `KRONIAM_DATABASE_URL` | SQLite en el directorio de datos | `postgresql://usuario:clave@host:puerto/base`. Admite `sslmode`, `sslrootcert`, `sslcert`, `sslkey` y `connect_timeout` |
| `KRONIAM_DATA_DIR` | `/data` | Directorio persistente. [Desde el código](instalar.md#desde-el-código), la carpeta `data/` del repositorio |
| `KRONIAM_TRUSTED_PROXIES` | Ninguno | IP o redes CIDR separadas por comas |
| `KRONIAM_MASTER_KEY` | Archivo del volumen | Clave maestra: 32 bytes en base64 (`openssl rand -base64 32`). Mejor montada con `_FILE` |
| `KRONIAM_SECRET_KEY` | Archivo del volumen | Clave de Django: 50 caracteres o más (`openssl rand -base64 48`). Mejor montada con `_FILE` |
| `KRONIAM_SETUP_CODE` | Sin definir | Código de instalación aportado por el operador, para plataformas sin `exec`. Mejor montado con `_FILE` |
| `KRONIAM_PORT` | `8000` | Puerto interno. Sin `_FILE` en la imagen: la sonda de salud lee la variable |
| `KRONIAM_AUTO_MIGRATE` | `true` | `false` para migrar aparte con `kroniam migrate` |
| `KRONIAM_AUDIT_RETENTION_DAYS` | `365` | Días que se conserva la auditoría, entre 30 y 36500 |
| `KRONIAM_SMTP_HOST` | Sin definir | Servidor de correo. Si se define, toda la conexión es del despliegue y la consola no la cambia |
| `KRONIAM_SMTP_PORT`, `KRONIAM_SMTP_SECURITY` | `587`, `starttls` | `starttls`, `tls` (puerto 465) o `none`, que no admite contraseña |
| `KRONIAM_SMTP_USERNAME`, `KRONIAM_SMTP_PASSWORD` | Sin definir | Los dos o ninguno. La contraseña, mejor montada con `_FILE` |
| `KRONIAM_SMTP_SENDER` | Sin definir | Remitente: una dirección o `Nombre <dirección>`. Se puede fijar solo |
| `KRONIAM_PRIVATE_PROVIDERS` | Ninguno | Nombres de proveedores OpenID Connect de tu red privada, separados por comas, como `sso.interno`. Sin `https://` ni puerto. Su certificado debe ser de confianza para el contenedor |
| `KRONIAM_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR` |

El arranque informa de todos los problemas juntos y no repite los valores.

## Órdenes

Se ejecutan en el servidor, con `docker exec kroniam kroniam …`. Quien puede hacerlo ya controla la instancia. Los cambios quedan auditados con `actor=cli`.

| Orden | Efecto |
|---|---|
| `kroniam setup-code` | Código de un uso, 30 minutos, para el asistente. Invalida el anterior. En una prueba local, el arranque ya enseña uno en un enlace |
| `kroniam create-owner --email …` | Crea al propietario sin navegador. Pide la contraseña o la lee de `--password-file`; no existe `--password`, que quedaría en el historial. Si ya hay propietario, sale con código 3; con `--exists-ok`, con 0 sin cambiar nada |
| `kroniam register-application <archivo>` | Registra o actualiza una [aplicación](#manifiesto-de-una-aplicación) |
| `kroniam config apply <archivo>` | Deja las [capacidades](#archivo-de-capacidades) como dice un archivo. Desde la 1.1.0 |
| `kroniam import-users <archivo>` | [Trae personas](importar.md) de otro sistema |
| `kroniam backup create`, `verify`, `restore` | [Copia](copia.md) cifrada, solo con SQLite |
| `kroniam maintenance run` | Borra ya lo caducado. El servidor lo hace solo [una vez al día](auditoria.md#mantenimiento) |
| `kroniam keys list`, `rotate` | [Claves de firma](../09-imagen-y-operacion.md#claves-de-firma) |
| `kroniam migrate`, `serve` | Las ejecuta la imagen al arrancar |
| `kroniam local` | Prepara y levanta KronIAM [desde el código](instalar.md#desde-el-código), solo para probar en tu equipo. `--port` cambia el 8080 |
| `kroniam recover owner --email …` | Enlace de un uso, 15 minutos, para que un propietario **existente** fije contraseña. Al usarlo se cierran sus sesiones y se desbloquea el acceso |
| `kroniam recover grant-owner --email …` | Da el rol a un usuario existente, solo si no queda ningún propietario activo |
| `kroniam recover reset-installation` | Solo en estado bloqueado y con la base vacía: olvida la instancia anterior del volumen. Pide escribir su identificador, o `--confirm` |
| `kroniam auth restore-local --email …` | Para un propietario activo que no puede entrar: retira su segundo factor y sus passkeys, cierra sus sesiones y tokens y da un enlace de 15 minutos para fijar contraseña |
| `kroniam database from-sqlite` | Con el servidor parado, copia la base de SQLite del volumen en la de PostgreSQL de `KRONIAM_DATABASE_URL`, que debe estar vacía ([guía](copia.md#pasar-a-postgresql)) |
| `kroniam config rollback <capacidad>` | Vuelve a la última configuración que funcionó. `kroniam config list` dice el estado de cada una |

Las de recuperación no reabren `/setup/` en una instancia inicializada, no crean cuentas ni quitan el segundo factor en silencio: solo `restore-local`, que avisa por correo si está activo.

## Manifiesto de una aplicación

Un archivo TOML sin secretos, que se puede repetir. El de [deploy/local](../../deploy/local/app.toml) sirve de ejemplo.

```bash
docker exec kroniam kroniam register-application /data/notas.toml
```

| Clave | Contenido |
|---|---|
| `code`, `name` | Código único en la instancia y nombre visible |
| `resource` | Opcional. Identificador de su API: la audiencia de sus tokens |
| `requires_resource` | Opcional. `true` para un [servidor MCP](servicios.md#un-servidor-mcp): sin `resource` no se emite nada. Desde la 1.1.0 |
| `first_party` | Opcional. `true` si es [tuya](integrar.md#que-tus-usuarios-no-vean-kroniam): sus usuarios no ven KronIAM. Desde la 1.0.1 |
| `organization` | Opcional. Si falta, la predeterminada |
| `[[permissions]]` | `code`, como `facturas:leer`, y `name` de cada permiso que define la aplicación. Desde la 1.2.0 |
| `[[roles]]` | `code` y `name` de cada rol. Con `permissions`, una lista de los de arriba, el rol da esos y ningún otro; sin ella, no se tocan |
| `[[clients]]` | `name`, `kind` (`web`, `frontend`, `api`, `service` o `agent`), `redirect_uris`, `post_logout_redirect_uris` y `secret_file`. Un [servicio o agente](servicios.md) admite `roles` y `expires`, una fecha sin comillas; un agente necesita `expires` y `responsible`, un correo |

Si el archivo de `secret_file` existe, su contenido es el secreto (32 caracteres o más); si no, se genera uno y se escribe allí una sola vez, legible solo por su dueño. Repetirlo dice qué cambió o «Sin cambios.». Lo que no está en el manifiesto se conserva y se avisa, salvo los roles de un servicio o agente, que quedan como dice; `--prune` retira esos permisos y roles y desactiva esos clientes. `--renew-secret <cliente>` crea otro secreto; el anterior deja de valer, salvo que `--keep-previous <horas>`, 24 como mucho, lo mantenga también para el que cambies en su archivo ([cómo](integrar.md#cambiar-el-secreto-sin-parar)). Todo queda auditado con `actor=cli`.

## Archivo de capacidades

Un archivo TOML sin secretos, que se puede repetir. Hace lo mismo que **Consola → Capacidades**, con sus mismas validaciones y pruebas. La instancia tiene que estar inicializada.

```text
# capacidades.toml
test_recipient = "sistemas@example.org"

[email]
host = "smtp.example.org"
port = 587
security = "starttls"
username = "kroniam"
password_file = "/run/secrets/smtp"
sender = "Tareas <hola@example.org>"

[recovery]

[signup]
```

```bash
docker exec kroniam kroniam config apply /data/capacidades.toml
```

| Clave | Contenido |
|---|---|
| `test_recipient` | A quién se envía el mensaje de prueba del correo. Solo hace falta si hay algo que probar |
| `[capacidad]` | Una tabla por cada una: `email`, `recovery`, `signup`, `login-code`, `invitations`, `passkeys`, `second-factor`, `google`, `microsoft`, `github` y `oidc`. Con nombrarla se activa |
| `enabled` | Opcional. `false` la desactiva y conserva sus datos |
| `<secreto>_file` | El archivo montado con el secreto, desde la carpeta del TOML si la ruta es relativa. Escribir el secreto en el TOML es un error |

Los datos de cada una:

| Capacidad | Datos |
|---|---|
| `email` | `host`, `port` (587), `security` (`starttls`, `tls` o `none`), `username`, `password_file`, `sender` |
| `google`, `github` | `client_id`, `client_secret_file` |
| `microsoft` | Los mismos y `tenant` |
| `oidc` | Los mismos y `label`, `issuer`, `domains` |
| Las demás | Ninguno |

- **Repetirla** sin cambios dice «Sin cambios.» y no envía nada.
- **Todo o nada:** el correo se prueba antes de guardar. Si falla la prueba, un secreto o cualquier dato, sale con error y sigue funcionando lo que había. El fallo de la prueba queda en la auditoría.
- **Dependencias:** el registro, la recuperación y el código necesitan el correo activo, en el archivo o de antes. El orden no importa. No se activa nada que no esté escrito.
- **Lo que no está** en el archivo se conserva y se avisa, sea una capacidad o un dato.
- **Lo que fijan las variables** `KRONIAM_SMTP_*` no se repite aquí: deja `[email]` sin esos datos.
- **Google, Microsoft, GitHub y OpenID Connect:** su prueba es que una persona entre en el proveedor, así que la orden los deja guardados, dice «Pendiente» y **no los activa**. Alguien los prueba y activa en la consola. Con una configuración ya probada, la orden sí los vuelve a activar. Lo pendiente no es un error: la orden termina con código 0.
