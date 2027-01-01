# Instalar KronIAM

Necesitas [Docker](https://docs.docker.com/get-started/get-docker/) en marcha y el puerto 8080 libre. Las órdenes sirven en Bash y PowerShell.

> Así se prueba en tu equipo. Para personas reales, [producción con TLS](produccion.md). Si quieres añadirlo a un proyecto y no sabes cómo, [pídeselo a tu agente de código](agente.md). ¿Prefieres el código a la imagen? [Levántalo desde él](#desde-el-código).

## 1. Arranca KronIAM

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:latest
```

La primera vez, Docker descarga la imagen: unos 74 MB. Tus datos quedan en el volumen `kroniam-data`. ¿Ya tienes un `compose.yaml`? [Añádelo ahí](#con-docker-compose).

## 2. Crea tu cuenta de administrador

Al arrancar, KronIAM enseña un enlace de un solo uso:

```bash
docker logs kroniam
```

Ábrelo, escribe tu nombre, tu correo y una contraseña de 15 caracteres o más, marca la casilla que confirma la dirección y pulsa **Crear cuenta y entrar**. Verás la consola: ya está instalado.

El código del enlace demuestra que controlas el servidor. Caduca en 30 minutos y vale una vez; para otro, `docker exec kroniam kroniam setup-code`.

**¿Prefieres la terminal?** En lugar del enlace, con tu correo:

```text
docker exec -it kroniam kroniam create-owner --email tu@correo.com
```

## 3. Lo que tienes

| Dirección | Para qué |
|---|---|
| `http://localhost:8080` | Portada, con los enlaces a todo. Si ya has entrado, tu consola |
| `http://localhost:8080/console/` | Aplicaciones, personas, organizaciones y auditoría |
| `http://localhost:8080/api/docs/` | Swagger |
| `http://localhost:8080/api/redoc/` | ReDoc |

Lo siguiente es [conectar tu aplicación](integrar.md). Si la marcas como [propia](integrar.md#que-tus-usuarios-no-vean-kroniam), tus usuarios entran en ella sin ver KronIAM. ¿Prefieres hacer tú todas las pantallas? KronIAM puede quedar en una red privada, [detrás de tu front](front.md).

## Con Docker Compose

Añade esto a tu `compose.yaml`, junto a tus servicios:

```yaml
services:
  kroniam:
    image: blandskron/kroniam:latest
    environment:
      KRONIAM_PUBLIC_URL: http://localhost:8080
    ports:
      - "127.0.0.1:8080:8000"
    volumes:
      - kroniam-data:/data

volumes:
  kroniam-data:
```

Después, `docker compose up -d` y `docker compose logs kroniam`, que enseña el enlace del paso 2. Para la terminal, `docker compose exec kroniam kroniam create-owner --email tu@correo.com`.

La dirección ya va en el archivo, así que el formulario no la pregunta. Si cambias el puerto, cámbialo en los dos sitios. Los servidores de tu aplicación necesitan además la [dirección interna](integrar.md#en-un-contenedor).

## Qué versión usar

`latest` sigue a lo último de `main` y sirve para probar. Para personas reales, fija una [versión estable](../../CHANGELOG.md), como `1.1.0`.

## Parar, borrar y recrear

`docker stop kroniam` lo detiene y `docker start kroniam` lo arranca de nuevo. También puedes borrar el contenedor y crearlo otra vez: los datos siguen en el volumen.

```bash
docker rm -f kroniam
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:latest
```

**`docker volume rm kroniam-data` borra tus datos para siempre.** Antes, [haz una copia](copia.md).

## Si algo falla

| Qué ves | Qué hacer |
|---|---|
| `port is already allocated` | Borra el contenedor con `docker rm -f kroniam` y usa otro puerto: `-p 9123:8000`. Abre entonces `http://localhost:9123` |
| `The container name "/kroniam" is already in use` | Ya lo habías creado: `docker start kroniam` |
| La página no carga | Espera unos segundos. Si sigue igual, `docker logs kroniam` explica el motivo |
| "El código no es válido o ha caducado" | Pide otro: `docker exec kroniam kroniam setup-code` |
| Olvidaste la contraseña | [Recupera el acceso](recuperar.md) |

## Con PostgreSQL

KronIAM usa SQLite si no se indica otra base. Para probar con PostgreSQL, crea dos archivos en la carpeta donde ejecutas las órdenes. En ambos, cambia `<clave>` por la misma contraseña larga, solo con letras y cifras.

```text
# db.env
POSTGRES_PASSWORD=<clave>
POSTGRES_DB=kroniam
```

```text
# app.env
KRONIAM_DATABASE_URL=postgresql://postgres:<clave>@kroniam-db/kroniam
```

Contienen una contraseña: no los compartas ni los subas a Git. Después:

```bash
docker network create kroniam-red
docker run -d --name kroniam-db --network kroniam-red --env-file db.env -v kroniam-db:/var/lib/postgresql postgres:18
docker run -d --name kroniam --network kroniam-red --env-file app.env -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:latest
```

Sigue con el paso 2. El volumen `kroniam-data` sigue siendo necesario: guarda las claves. Si ya usas KronIAM con SQLite, [pasa tus datos](copia.md#pasar-a-postgresql).

## Desde el código

Para quien hace un *fork*, quiere cambiar algo o prefiere no usar la imagen publicada. Nada de esto descarga `blandskron/kroniam`.

Clona el repositorio, o el tuyo si has hecho un *fork*. También sirve **Code → Download ZIP** en GitHub.

```bash
git clone https://github.com/Blandskron/KronIAM.git
cd KronIAM
```

### Con Docker

```bash
docker compose up -d --build
docker compose logs kroniam
```

Construye la imagen en tu equipo y la arranca. Abre el enlace que aparece y crea tu cuenta de administrador: está en `http://localhost:8080`. Otro puerto, con `KRONIAM_PORT=9123` en un archivo `.env`. Después de cambiar el código, repite la primera orden: los datos siguen en su volumen.

Las demás guías escriben `docker exec kroniam kroniam …`; aquí es `docker compose exec kroniam kroniam …`.

### Sin Docker, en Windows, macOS o Linux

Solo necesitas [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python 3.14 y las dependencias:

```bash
uv run --no-dev kroniam local
```

Abre el enlace que aparece. Otro puerto, con `--port 9123`; se detiene con Ctrl+C. Los datos y las claves quedan en la carpeta `data/`, que Git ignora: **si la borras, los pierdes**. Las demás [órdenes](referencia.md#órdenes) usan los mismos datos, por ejemplo `uv run --no-dev kroniam setup-code`.

`kroniam local` escucha solo en tu equipo, no recarga al cambiar el código y no sirve para producción. Para desarrollar, quita `--no-dev` y sigue [AGENTS.md](../../AGENTS.md), que tiene las pruebas.

### El código, en producción

**Con Docker**, construye la imagen y sigue la guía de [producción](produccion.md) con ella:

```bash
uv run --no-dev python deploy/build_image.py
export KRONIAM_IMAGE=kroniam KRONIAM_VERSION=1.1.0
```

El número es el de `pyproject.toml`. Para actualizar, trae el código nuevo, construye otra vez y repite `docker compose up -d --wait`, sin `pull`.

**Sin Docker**, solo en Linux, con PostgreSQL y un proxy que termine TLS en el mismo servidor. Define las [variables](referencia.md#variables), con los secretos en archivos que solo lea el usuario de KronIAM:

```text
KRONIAM_PROFILE=production
KRONIAM_PUBLIC_URL=https://id.example.org
KRONIAM_DATA_DIR=/var/lib/kroniam
KRONIAM_DATABASE_URL_FILE=/etc/kroniam/database_url
KRONIAM_MASTER_KEY_FILE=/etc/kroniam/master_key
KRONIAM_SECRET_KEY_FILE=/etc/kroniam/secret_key
KRONIAM_TRUSTED_PROXIES=127.0.0.1
```

```bash
uv sync --locked --no-dev
uv run --no-dev kroniam serve
```

`serve` migra la base y escucha en el puerto 8000 de **todas** las direcciones: ciérralo en el cortafuegos, para que solo llegue el proxy. Mantenerlo en marcha, por ejemplo con systemd, corre de tu cuenta. Sin el contenedor pierdes su aislamiento: sistema de archivos de solo lectura y sin privilegios. Por eso se recomienda Docker.

### Si haces un fork

- El código es [Apache-2.0](../../LICENSE): puedes cambiarlo y distribuirlo conservando `LICENSE` y `NOTICE`.
- **Los nombres y los logotipos de BLANDSKRON y de KronIAM no entran en la licencia.** Si distribuyes tu versión, pon los tuyos: están en `core/static/brand` y `core/templates/brand`.
- Los archivos de [deploy/local](../../deploy/local) y las guías nombran la imagen `blandskron/kroniam`. Cámbiala por la tuya si la publicas.
- Las correcciones de seguridad no te llegan solas: sigue el [registro de cambios](../../CHANGELOG.md).
