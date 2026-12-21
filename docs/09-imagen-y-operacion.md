# 09. Imagen, persistencia y operación

Estado: funcionan la imagen local ([Dockerfile](../Dockerfile)), la configuración, los registros, la salud, las claves y la copia. El mantenimiento y el Compose de producción siguen siendo `PROPUESTA`. Publicada para probar: `blandskron/kroniam:0.1.0.dev0` en Docker Hub, solo `linux/amd64`, el 2026-12-21, con digest `sha256:42b3224c2cc30235b9a26dcf149aaf474d03a3dec295c3ece3c3440dc2d1b579`. No lleva firma ni procedencia.

## Seis conceptos distintos

| Concepto | Ejemplo | Se cambia con | Efecto |
|---|---|---|---|
| Puerto interno | 8000 | `KRONIAM_PORT` | Casi nunca hace falta |
| Puerto publicado | 8080 | `-p 8080:8000` | KronIAM no se entera; si la URL pública incluye el puerto, hay que cambiarla también |
| Dominio público | `id.example.org` | DNS y proxy | Invalida las passkeys del dominio anterior |
| URL pública | `https://id.example.org` | `KRONIAM_PUBLIC_URL` o asistente | Cambia enlaces y retornos |
| Issuer | Igual a la URL pública, sin barra final | Derivado | **Rompe cada cliente integrado** |
| Proxy inverso | Caddy, Nginx, Traefik | Su configuración | Termina TLS |

### Cambios en una instalación en uso

| Cambio | Sin clientes | Con clientes |
|---|---|---|
| Puerto publicado, con dominio y proxy delante | Libre | Libre |
| Puerto publicado en `localhost` | Actualizar la URL pública | Actualizar también el issuer en cada cliente |
| URL pública o issuer | Asistente y reinicio | Migración planificada: inventario de clientes, ventana, actualización de cada uno y nuevo inicio de sesión. **Sin doble issuer en v1** |

**Trampa habitual:** si la aplicación cliente vive en otro contenedor, `localhost:8080` es ella misma. Navegador y servidor deben ver el mismo issuer. T3-08 debe resolverlo y probarlo en la guía local.

## Variables

Cada una admite también la forma `*_FILE`, con la ruta de un archivo montado. Definir ambas impide arrancar. Una variable vacía cuenta como no definida.

| Variable | Por defecto | Contenido |
|---|---|---|
| `KRONIAM_PROFILE` | `local` | `local` o `production` |
| `KRONIAM_PUBLIC_URL` | Sin definir | Esquema, host y puerto, sin ruta. Obligatoria en producción |
| `KRONIAM_DATABASE_URL` | SQLite en el directorio de datos | `postgresql://usuario:clave@host:puerto/base`. Admite `sslmode`, `sslrootcert`, `sslcert`, `sslkey` y `connect_timeout` |
| `KRONIAM_DATA_DIR` | `/data` | Directorio persistente |
| `KRONIAM_TRUSTED_PROXIES` | Ninguno | IP o redes CIDR separadas por comas |
| `KRONIAM_MASTER_KEY` | Archivo del volumen | Clave maestra: 32 bytes en base64 (`openssl rand -base64 32`). Mejor montada con `_FILE` |
| `KRONIAM_SECRET_KEY` | Archivo del volumen | Clave de Django: 50 caracteres o más (`openssl rand -base64 48`). Mejor montada con `_FILE` |
| `KRONIAM_SETUP_CODE` | Sin definir | Código de instalación aportado por el operador, para plataformas sin `exec`. Mejor montado con `_FILE` |
| `KRONIAM_PORT` | `8000` | Puerto interno. Sin `_FILE` en la imagen: la sonda de salud lee la variable |
| `KRONIAM_AUTO_MIGRATE` | `true` | `false` para migrar aparte con `kroniam migrate` |
| `KRONIAM_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR` |

El arranque informa de todos los problemas juntos y no repite los valores.

## Hosts, orígenes y proxies

- Hosts admitidos: el de la URL pública. Mientras esta sea local, también `localhost`, `127.0.0.1` y `[::1]`.
- Antes de inicializar, acceder por otro nombre o IP exige `KRONIAM_PUBLIC_URL`. Un host no permitido recibe 400. Las sondas `/health/*` responden con cualquier host, porque los orquestadores llaman por IP.
- Nunca `*` en hosts, CORS ni orígenes de confianza.
- `X-Forwarded-*` se descarta salvo que la conexión venga de `KRONIAM_TRUSTED_PROXIES`. `X-Forwarded-Host` se descarta siempre. De `X-Forwarded-For` vale la primera dirección no fiable desde la derecha. Tres referencias confían siempre en `X-Forwarded-Proto`.
- HTTP solo se admite con URL pública local. Cualquier otra exige `https://`, o el arranque falla con explicación.

## La imagen

```bash
uv run python deploy/build_image.py   # construye kroniam:<versión>
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data kroniam:0.1.0.dev0
docker exec kroniam kroniam setup-code
```

| Requisito | Cómo se cumple |
|---|---|
| Sin compilar ni Node en el equipo de la persona | Estáticos y plantillas dentro |
| Construcción | Multietapa; bases Python 3.14.11 *slim* y uv fijadas por digest; dependencias con hash. Las entradas son fijas, pero el resultado no es idéntico byte a byte |
| Usuario | UID 10001 sin privilegios. Funciona con `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges` y `--tmpfs=/tmp` |
| Servidor | Gunicorn 27 en Python 3.14: 2 procesos de 8 hilos. Las contraseñas se calculan de dos en dos por proceso: hasta unos 400 MiB, además de la aplicación |
| Parada | SIGTERM termina las peticiones en curso, con 25 s de margen |
| Registros | JSON por salida estándar, sin secretos ni cuerpos. Una línea por petición, con el patrón de la ruta y no la ruta real. El registro de accesos de Gunicorn está apagado |
| Etiquetas | `0.1.0` inmutable; `0.1` y `latest` móviles, al publicar. La construcción falla si la etiqueta y el paquete no coinciden |
| Arquitecturas | `linux/amd64`. `linux/arm64` se construye en la CI, sin compromiso hasta que esté verde |

Lo demuestra [test_image.py](../tests/test_image.py), con contenedores reales. Una publicación expuesta a Internet necesita un proxy delante: limita clientes lentos y termina TLS.

### Contexto de construcción

`.dockerignore` empieza por `*` y solo readmite los módulos del producto, `pyproject.toml` y el archivo de bloqueo. Así **no entran** claves, bases locales ni `.env`. [check_image.py](../deploy/check_image.py) lo confirma en cada capa, aunque otra posterior borre el archivo.

### Cadena de suministro

El mismo control genera el SBOM CycloneDX con Trivy, lo compara con los paquetes de Python y Debian instalados y falla ante una vulnerabilidad crítica. Una excepción se escribe en [vulnerability-exceptions.yaml](../deploy/vulnerability-exceptions.yaml), con `id`, `statement` y `expired_at` a 90 días como mucho. **Límite:** Trivy no ve el propio intérprete de Python, que la imagen oficial compila; se actualiza cambiando su digest.

 Procedencia y firma al publicar. Publicar exige autorización del propietario.

## Persistencia

```text
/data
├── kroniam.sqlite3      solo en el perfil local
├── keys/                0700; archivos 0600
│   ├── master.key       cifra los secretos guardados en la base
│   └── secret.key       SECRET_KEY de Django
└── instance.json        identidad de instancia y marcador, sin secretos
```

- Los secretos se generan una vez, justo antes de crear las tablas, y son únicos por instalación. Cada archivo aparece completo o no aparece, así que dos procesos simultáneos terminan con la misma clave.
- Si hay tablas o `instance.json` y falta una clave, se ha perdido: KronIAM no arranca ni genera otra. Si la base no responde, tampoco crea nada.
- **Rotar:** añadir la clave nueva en la primera línea del archivo y reiniciar. La primera cifra; las demás solo leen. No se retira la antigua hasta volver a cifrar lo que la usa.
- Un archivo de claves del volumen accesible para cualquier usuario impide arrancar.
- Sin volumen, los datos se pierden al eliminar el contenedor. La consola avisa cuando puede detectarlo y la guía siempre incluye `-v`.
- Con PostgreSQL, `/data/keys` sigue siendo necesario salvo que las claves se monten.

## Perfiles

| | Local | Producción |
|---|---|---|
| Base | SQLite, WAL, transacciones inmediatas | PostgreSQL con versión en soporte |
| Acceso | `http://localhost:<puerto>` | HTTPS por proxy |
| Réplicas | 1 | 1 en v1; varias en E8 |
| Comandos | `docker run` y `setup-code` | Compose con PostgreSQL, secretos y URL pública |
| Apto para | Probar, desarrollar | Usuarios reales |

La consola indica siempre el perfil activo. Con `KRONIAM_PROFILE=production`, el arranque falla si la URL es HTTP o la base es SQLite.

### Recorrido de producción

1. Dominio que apunta al servidor.
2. Crear los archivos de secretos.
3. Descargar el Compose versionado y fijar `KRONIAM_PUBLIC_URL` y `KRONIAM_TRUSTED_PROXIES`.
4. Levantar base, KronIAM y proxy con TLS.
5. `setup-code`, asistente y consola.
6. Programar la copia y **probar una restauración** antes de integrar la primera aplicación.

## Arranque, salud y migraciones

`kroniam serve`, la orden de la imagen: comprobar configuración, esperar a la base hasta 60 s, cargar o crear claves, migrar con un solo ejecutor y servir. En PostgreSQL el turno lo da un bloqueo consultivo, que necesita conexión directa o un intermediario en modo sesión. La base va antes que las claves porque solo ella dice si la instalación es nueva. `kroniam migrate` ya hace los pasos de claves y migración; el servidor no arranca sin claves.

- `/health/live`: el proceso responde.
- `/health/ready`: base accesible, migraciones al día y claves cargadas. El fallo se explica en los registros, no en la respuesta. No depende de correo ni proveedores.
- `KRONIAM_AUTO_MIGRATE=false` permite migrar como paso aparte.
- Un binario más antiguo que la base se niega a arrancar.

## Copia, restauración y actualización

| Operación | Contrato |
|---|---|
| `kroniam backup create` | SQLite: copia coherente de base, claves e identidad, con el servidor en marcha. Comprueba el resultado antes de darlo por bueno |
| `kroniam backup verify` | Comprueba contraseña, integridad, versión y que base, claves e identidad se corresponden |
| `kroniam backup restore` | Solo en un volumen vacío. Borra sesiones y enlaces, y migra una copia de una versión anterior |
| PostgreSQL | `pg_dump` del operador y copia de las claves; ambas imprescindibles |
| Actualizar | Copia, nueva etiqueta, migración, salud |
| Volver atrás | **Restaurar la copia.** No se prometen migraciones inversas |

- La copia va cifrada con una contraseña de 15 caracteres como mínimo: Argon2id y AES-256-GCM ([sealed.py](../core/sealed.py)). Sin ella no se puede abrir. No la guardes junto a la copia.
- Una copia alterada o una contraseña errónea se rechazan antes de escribir nada.
- Al restaurar se borran los accesos vigentes, porque uno retirado después de la copia volvería a valer. Lo demás vuelve a como estaba: **repite los cambios posteriores**, como contraseñas cambiadas o personas suspendidas.
- La orden usa espacio temporal en `/data`: hasta tres veces el tamaño de la base al crear.

Los ejemplos sirven en Bash y PowerShell.

### SQLite

Copiar. Las órdenes piden la contraseña; en una tarea programada, usa `--password-file`:

```bash
docker exec -it kroniam kroniam backup create /data/kroniam.kronbackup
docker cp kroniam:/data/kroniam.kronbackup .
docker exec kroniam rm /data/kroniam.kronbackup
```

Restaurar en un volumen nuevo. La primera orden deja la copia en el volumen con el propietario correcto:

```bash
docker run --rm --user 0 --entrypoint install -v kroniam-nuevo:/data -v "${PWD}:/copia:ro" kroniam:0.1.0.dev0 -o 10001 -g 10001 -m 600 /copia/kroniam.kronbackup /data/
docker run --rm -it -v kroniam-nuevo:/data kroniam:0.1.0.dev0 backup restore /data/kroniam.kronbackup
docker run -d --name kroniam-nuevo -p 8080:8000 -v kroniam-nuevo:/data kroniam:0.1.0.dev0
```

### PostgreSQL

En los ejemplos, `kroniam-db` es el contenedor de PostgreSQL y `kroniam`, el nombre de la base. Copiar, **primero la base y después las claves**:

```bash
docker exec kroniam-db pg_dump -U postgres -Fc -f /tmp/kroniam.dump --exclude-table-data=django_session --exclude-table-data=accounts_passwordlink kroniam
docker cp kroniam-db:/tmp/kroniam.dump .
docker cp kroniam:/data/keys .
docker cp kroniam:/data/instance.json .
```

Las opciones `--exclude-table-data` dejan fuera las sesiones y los enlaces vigentes. **Estos archivos no van cifrados**: juntos dan acceso a todo. Cífralos antes de sacarlos del servidor. Si montas las claves con `KRONIAM_MASTER_KEY_FILE` y `KRONIAM_SECRET_KEY_FILE`, copia esos archivos.

Restaurar en una base vacía y un volumen nuevo, antes de arrancar KronIAM:

```bash
docker cp kroniam.dump kroniam-db-nueva:/tmp/kroniam.dump
docker exec kroniam-db-nueva pg_restore -U postgres -d kroniam --no-owner --exit-on-error --single-transaction /tmp/kroniam.dump
docker run --rm --user 0 --entrypoint sh -v kroniam-nuevo:/data -v "${PWD}:/copia:ro" kroniam:0.1.0.dev0 -c "cp -r /copia/keys /copia/instance.json /data/ && chown -R 10001:10001 /data/keys /data/instance.json && chmod 700 /data/keys && chmod 600 /data/keys/* /data/instance.json"
```

Después, arranca KronIAM con ese volumen y la URL de la base nueva. [test_image.py](../tests/test_image.py) sigue las dos guías completas con contenedores reales.

## Mantenimiento

`kroniam maintenance run` limpia sesiones, códigos y tokens caducados y aplica la retención. En v1 lo programa el operador (cron del servidor o equivalente); la guía incluye el ejemplo y la consola muestra la última ejecución.
