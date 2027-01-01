# 09. Imagen, persistencia y operación

Para usuarios reales, solo las versiones estables, por su número; `latest` sirve para probar e integrar.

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

**Trampa habitual:** si la aplicación cliente vive en otro contenedor, `localhost:8080` es ella misma. Para ella existe la [dirección interna](06-decisiones.md#adr-16): con `KRONIAM_INTERNAL_URL=http://kroniam:8000` y ese alias en una red de Docker solo para servidores, la aplicación lee el descubrimiento, las claves y los tokens por ella, y el issuer sigue siendo el público. Acceso, consentimiento y consola responden 400 por esa dirección: el navegador va siempre a la pública. Por HTTP, los tokens viajan sin cifrar: la red debe ser privada y su puerto no se publica.

Las variables, las órdenes y el manifiesto de una aplicación están en la [referencia](guias/referencia.md).

## Hosts, orígenes y proxies

- Hosts admitidos: el de la URL pública. Mientras esta sea local, también `localhost`, `127.0.0.1` y `[::1]`.
- Antes de inicializar, acceder por otro nombre o IP exige `KRONIAM_PUBLIC_URL`. Un host no permitido recibe 400. Las sondas `/health/*` responden con cualquier host, porque los orquestadores llaman por IP.
- Nunca `*` en hosts ni orígenes de confianza. CORS: `*` solo en descubrimiento y JWKS, que son públicos; en `token` y `revoke`, el origen exacto de un retorno de un frontend ([ADR-20](06-decisiones.md#adr-20)).
- `X-Forwarded-*` se descarta salvo que la conexión venga de `KRONIAM_TRUSTED_PROXIES`. `X-Forwarded-Host` se descarta siempre. De `X-Forwarded-For` vale la primera dirección no fiable desde la derecha.
- HTTP solo se admite con URL pública local. Cualquier otra exige `https://`, o el arranque falla con explicación.

## La imagen

```bash
uv run python deploy/build_image.py   # construye kroniam:<versión>
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data kroniam:<versión>
docker exec kroniam kroniam setup-code
```

| Requisito | Cómo se cumple |
|---|---|
| Sin compilar ni Node en el equipo de la persona | Estáticos y plantillas dentro |
| Construcción | Multietapa; bases Python 3.14.11 *slim* y uv fijadas por digest; dependencias con hash. Las entradas son fijas, pero el resultado no es idéntico byte a byte |
| Usuario | UID 10001 sin privilegios. Funciona con `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges` y `--tmpfs=/tmp` |
| Servidor | Gunicorn 27 en Python 3.14: 2 procesos de 8 hilos. Las contraseñas se calculan de dos en dos por proceso: hasta unos 400 MiB, además de la aplicación |
| Parada | SIGTERM termina las peticiones en curso, con 25 s de margen |
| Registros | JSON por salida estándar, sin secretos, correos ni cuerpos. Una línea por petición, con el patrón de la ruta y no la ruta real, su `request_id` y, si llega `traceparent`, el `trace_id` de quien llama. El registro de accesos de Gunicorn está apagado |
| Etiquetas | Cada versión estable es inmutable. `latest` se mueve a lo último de `main`, que puede ir por delante de la última estable. La construcción falla si la etiqueta y el paquete no coinciden |
| Metadatos | Etiquetas OCI de título, descripción, origen, versión, commit y fecha del commit. `-dirty` en el commit si el árbol tenía cambios. Licencia `Apache-2.0` |
| Arquitecturas | `linux/amd64` y `linux/arm64`, cada una construida y probada en su propio equipo de la CI, con su SBOM adjunto |

Lo demuestra [test_image.py](../tests/test_image.py), con contenedores reales. Una publicación expuesta a Internet necesita un proxy delante: limita clientes lentos y termina TLS.

### Contexto de construcción

`.dockerignore` empieza por `*` y solo readmite los módulos del producto, `pyproject.toml` y el archivo de bloqueo. Así **no entran** claves, bases locales ni `.env`. [check_image.py](../deploy/check_image.py) lo confirma en cada capa, aunque otra posterior borre el archivo.

### Cadena de suministro

El mismo control genera el SBOM CycloneDX con Trivy, lo compara con los paquetes de Python y Debian instalados y falla ante una vulnerabilidad crítica. Una excepción se escribe en [vulnerability-exceptions.yaml](../deploy/vulnerability-exceptions.yaml), con `id`, `statement` y `expired_at` a 90 días como mucho. **Límite:** Trivy no ve el propio intérprete de Python, que la imagen oficial compila; se actualiza cambiando su digest.

### Publicar

[publish_image.py](../deploy/publish_image.py) publica las dos arquitecturas bajo una etiqueta, sin construir nada:

```bash
uv run python deploy/publish_image.py --repository blandskron/kroniam --latest   # lo último de main
uv run python deploy/publish_image.py --repository blandskron/kroniam            # la versión del paquete
```

Con `--latest`, el commit tiene que ser el último de `main` en GitHub. Sin ella, la versión no puede estar ya en el registro: una estable no se sobrescribe.

1. Busca la ejecución de la CI del commit actual, que debe haber pasado entera, con los dos trabajos de la imagen.
2. Descarga sus artefactos: la imagen probada de cada arquitectura y su SBOM CycloneDX. Les quita la marca `library/kroniam`, que hacía a Docker Hub rechazar la subida, y comprueba arquitectura, versión y commit en las etiquetas OCI.
3. Enseña el plan y **solo sigue si se escribe la etiqueta completa**, o si ya se dio con `--confirm <etiqueta>`. Sin terminal ni `--confirm`, o con el árbol cambiado, no publica.
4. Sube `<etiqueta>-amd64` y `<etiqueta>-arm64`, con el SBOM de BuildKit adjunto, y crea el índice `<etiqueta>`.

Necesita `gh`, haber entrado con `docker login` y el almacén de imágenes de containerd, que conserva el SBOM adjunto; Docker Desktop lo usa por defecto. Lo prueba [test_publish.py](../tests/test_publish.py) con las órdenes simuladas. Publicar exige autorización del propietario; desde el 2026-12-22 la tiene `latest`, que el agente confirma con `--confirm` tras cada subida con la CI en verde. Las estables siguen pidiéndola cada vez.

**Desde GitHub.** El flujo [publish.yml](../.github/workflows/publish.yml), ejecuta ese mismo guion y firma la procedencia: qué commit y qué flujo la publicaron. Tras cada subida a `main` con la CI en verde mueve `latest` en los dos registros. Una versión estable solo sale si el propietario lo lanza a mano y elige `estable` y el registro:

| Registro | Qué necesita |
|---|---|
| GitHub Packages, `ghcr.io/blandskron/kroniam` | Nada: usa el token del propio flujo. |
| Docker Hub | El secreto `DOCKERHUB_TOKEN` en el entorno `docker-hub` del repositorio: un [token personal](https://docs.docker.com/security/access-tokens/reference/#personal-access-token-permissions) con «Read, Write, Delete». Sin él, avisa y no publica ahí |

Lo publicado así se comprueba con `gh attestation verify oci://ghcr.io/blandskron/kroniam:latest --repo Blandskron/KronIAM`. Demuestra de dónde sale la imagen, no que sea segura.

### Ficha de Docker Hub

El texto es [dockerhub.md](dockerhub.md) y la descripción corta está en [update_dockerhub.py](../deploy/update_dockerhub.py). El flujo [dockerhub.yml](../.github/workflows/dockerhub.yml) los sube al cambiar en `main`, con el mismo secreto; sin él, avisa y no hace nada. Las imágenes solo necesitan «Read & Write», pero con eso la ficha da 403. Va aparte: si falla, las imágenes y las versiones salen igual, y se repite con **Run workflow** o `gh workflow run dockerhub.yml`. La categoría se elige a mano en Docker Hub. No hacen falta *webhooks*: avisan a otro servicio cuando se sube una etiqueta, y ninguno lo espera.

### Versiones publicadas

En [Docker Hub](https://hub.docker.com/r/blandskron/kroniam/tags). Desde la `1.0.1`, también en GitHub Packages y con la procedencia firmada. En producción fija siempre un número. `latest` cambia sin aviso y dice la versión del paquete que lleva; el commit exacto está en su etiqueta `org.opencontainers.image.revision`. Las `.devN` son anteriores a la 1.0, no se usan y no habrá más.

| Etiqueta | Arquitecturas | Commit |
|---|---|---|
| `latest` | `amd64` y `arm64`, con SBOM | El último de `main` publicado |
| `1.1.0` | `amd64` y `arm64`, con SBOM y procedencia | `9bda1ab` |
| `1.0.1` | `amd64` y `arm64`, con SBOM y procedencia | `ad27446` |
| `1.0.0` | `amd64` y `arm64`, con SBOM. Tiene un fallo de seguridad corregido en la 1.0.1 | `7d62434` |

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
| Réplicas | 1 | 1 |
| Comandos | `docker run` o Compose, y el enlace del arranque | Compose con PostgreSQL, secretos y URL pública |
| Apto para | Probar, desarrollar | Usuarios reales |

La consola indica siempre el perfil activo. Con `KRONIAM_PROFILE=production`, el arranque falla si la URL es HTTP o la base es SQLite.

La [guía de producción](guias/produccion.md) da los pasos.

## Primera instalación

El recorrido está en [instalar](guias/instalar.md). Aquí, por qué es seguro ([services.py](../installation/services.py), [recovery.py](../installation/recovery.py)). El asistente solo admite `http://` local: para HTTPS u otro nombre hay que definir `KRONIAM_PUBLIC_URL`.

```mermaid
stateDiagram-v2
  [*] --> SinInicializar
  SinInicializar --> SinInicializar: setup-code sustituye al código anterior
  SinInicializar --> Inicializada: asistente o CLI, una sola vez
  Inicializada --> Inicializada: reinicio, actualización, restauración
  [*] --> Bloqueada: el volumen dice inicializada y la base está vacía
  Bloqueada --> Inicializada: restaurar la base correcta
  Bloqueada --> SinInicializar: recover reset-installation con confirmación escrita
```

Mientras no está inicializada solo responden la portada, `/setup/`, los estáticos y `/health/*`. Lo demás, incluido OIDC, devuelve 503. En estado bloqueado tampoco responde `/setup/`.

### El código

| Propiedad | Valor |
|---|---|
| Origen | Generador criptográfico del sistema, 128 bits o más, en grupos legibles |
| Emisión | Por CLI, por secreto montado (`KRONIAM_SETUP_CODE_FILE`, 20 caracteres o más) o, solo en una prueba local, en cada arranque |
| Almacenamiento | HMAC; nunca en claro. En los registros, solo el del arranque local ([ADR-25](06-decisiones.md#adr-25)) |
| Vida | 30 minutos desde su emisión. Un código montado cuenta desde el primer arranque que lo lee; reiniciar no lo renueva |
| Uso | Se consume en la misma transacción que crea al administrador |
| Reemisión | Invalida el anterior |
| Límite | 10 fallos por 15 minutos para **toda** la instancia, no por IP; contador atómico en la base |

Tras inicializar, un código montado se ignora y se avisa de que puede retirarse. Si se agotan los intentos, `setup-code` emite uno nuevo y reinicia el contador: quien lo ejecuta ya controla el servidor.

### Creación atómica

Dentro de una transacción:

1. `UPDATE … SET state='initialized', code_hash='' WHERE state='uninitialized'` y, desde el navegador, también con el código vigente. Una sola sentencia comprueba el código, lo consume y decide quién gana. Si no cambia una fila, se aborta.
2. Crear usuario, organización por defecto, membresía, rol `platform.owner` y evento de auditoría.

Después de confirmar se escribe el marcador en el volumen.

La condición del paso 1 funciona igual en SQLite y PostgreSQL y con varios procesos, sin bloqueos propios de un motor. Si falla cualquier paso, no queda usuario ni estado cambiado. Si el proceso cae antes de escribir el marcador, el siguiente arranque lo reconstruye desde la base.

El intento se cuenta antes y en una transacción aparte, para que el aborto no lo borre. El correo y la contraseña se validan antes de gastarlo. Un código erróneo, caducado, sustituido o usado da el mismo mensaje y deja un evento de auditoría.

### Qué ocurre después

| Situación | Comportamiento |
|---|---|
| Reinicio | Sigue inicializada; `/setup/` devuelve 404 |
| Actualización | Igual; las migraciones no tocan el estado |
| Restauración completa | Vuelve inicializada, con sus usuarios y claves |
| Base vacía con volumen antiguo | **Bloqueada**: no reabre el asistente |
| Base de una instancia con el volumen de otra | **Bloqueada**; `reset-installation` también se niega |
| Base antigua sin claves | No arranca. No genera otras en silencio |
| Base inaccesible | 503; nunca se interpreta como "sin inicializar" |
| Base y volumen nuevos | Es una instalación nueva: pide código |

Crear usuarios por registro, invitación o proveedor social **nunca** concede roles de plataforma, tampoco al primero. Lo comprueba [test_people.py](../tests/test_people.py). Solo otro propietario lo concede, desde la ficha de la persona.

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
| `kroniam backup restore` | Solo en un volumen vacío. Borra sesiones, enlaces y tokens, y migra una copia de una versión anterior |
| PostgreSQL | `pg_dump` del operador y copia de las claves; ambas imprescindibles |
| Volver atrás | **Restaurar la copia.** No se prometen migraciones inversas |

- La copia va cifrada con una contraseña de 15 caracteres como mínimo: Argon2id y AES-256-GCM ([sealed.py](../core/sealed.py)). Sin ella no se puede abrir. No la guardes junto a la copia.
- Una copia alterada o una contraseña errónea se rechazan antes de escribir nada.
- Al restaurar se borran los accesos vigentes, porque uno retirado después de la copia volvería a valer.
- La orden usa espacio temporal en `/data`: hasta tres veces el tamaño de la base al crear.

Las órdenes, para SQLite y PostgreSQL, están en la guía [Copiar, restaurar y actualizar](guias/copia.md).

## Mantenimiento

Una vez al día se borran solos las sesiones, los enlaces, los códigos, los tokens y los contadores de intentos caducados y se aplica la conservación de la auditoría, que queda anotada en ella ([maintenance.py](../installation/maintenance.py)). Lo mira cada proceso del servidor, cada media hora, y lo hace el primero que ve que toca, también con varias réplicas. `kroniam maintenance run` lo hace al momento ([guía](guias/auditoria.md#mantenimiento)).

## Claves de firma

Con ellas se firman los ID Token. La primera se crea sola; ninguna viene en la imagen. Cambiarlas no exige reiniciar ([keys.py](../oidc/management/commands/keys.py)).

| Orden | Efecto |
|---|---|
| `kroniam keys list` | Las publicadas y cuál firma |
| `kroniam keys rotate` | Publica otra, que firma a las 2 horas. La anterior se retira una hora después. Nadie nota el cambio |
| `kroniam keys rotate --compromised` | La anterior se ha filtrado: deja de publicarse y la nueva firma ya |

- Cada rotación queda en la auditoría.
- Tras una fuga, reinicia las aplicaciones: pueden recordar la lista de claves hasta una hora.
- **Si restauras una copia anterior a una fuga, vuelve la clave filtrada.** Repite `kroniam keys rotate --compromised`.
