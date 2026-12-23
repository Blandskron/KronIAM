# Levantar KronIAM desde el código

Para quien hace un *fork*, quiere cambiar algo o prefiere no usar la imagen publicada. Nada de esto descarga `blandskron/kroniam`.

Clona el repositorio, o el tuyo si has hecho un *fork*. También sirve **Code → Download ZIP** en GitHub.

```bash
git clone https://github.com/Blandskron/KronIAM.git
cd KronIAM
```

| Quiero… | Cómo |
|---|---|
| Probarlo o cambiarlo, con Docker | [Con Docker](#con-docker) |
| Probarlo o cambiarlo, sin Docker | [Sin Docker](#sin-docker), en Windows, macOS o Linux |
| Usarlo con personas reales | [En producción](#en-producción) |

## Con Docker

```bash
docker compose up -d --build
docker compose logs kroniam
```

Construye la imagen en tu equipo y la arranca. Abre el enlace que aparece y crea tu cuenta de administrador: está en `http://localhost:8080`. Otro puerto, con `KRONIAM_PORT=9123` en un archivo `.env`. Después de cambiar el código, repite la primera orden: los datos siguen en su volumen.

Las demás guías escriben `docker exec kroniam kroniam …`; aquí es `docker compose exec kroniam kroniam …`.

## Sin Docker

Solo necesitas [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python 3.14 y las dependencias:

```bash
uv run --no-dev kroniam local
```

Abre el enlace que aparece. Otro puerto, con `--port 9123`; se detiene con Ctrl+C. Los datos y las claves quedan en la carpeta `data/`, que Git ignora: **si la borras, los pierdes**. Las demás [órdenes](referencia.md#órdenes) usan los mismos datos, por ejemplo `uv run --no-dev kroniam setup-code`.

`kroniam local` escucha solo en tu equipo, no recarga al cambiar el código y no sirve para producción. Para desarrollar, quita `--no-dev` y sigue [AGENTS.md](../../AGENTS.md), que tiene las pruebas.

## En producción

**Con Docker**, construye la imagen y sigue la guía de [producción](produccion.md) con ella:

```bash
uv run --no-dev python deploy/build_image.py
export KRONIAM_IMAGE=kroniam KRONIAM_VERSION=1.0.1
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

## Si haces un fork

- El código es [Apache-2.0](../../LICENSE): puedes cambiarlo y distribuirlo conservando `LICENSE` y `NOTICE`.
- **Los nombres y los logotipos de BLANDSKRON y de KronIAM no entran en la licencia.** Si distribuyes tu versión, pon los tuyos: están en `core/static/brand` y `core/templates/brand`.
- Los archivos de [deploy/local](../../deploy/local) y las guías nombran la imagen `blandskron/kroniam`. Cámbiala por la tuya si la publicas.
- Las correcciones de seguridad no te llegan solas: sigue el [registro de cambios](../../CHANGELOG.md).
