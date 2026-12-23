# Instalar KronIAM para probarlo

Necesitas [Docker](https://docs.docker.com/get-started/get-docker/) en marcha y el puerto 8080 libre. Las órdenes sirven en Bash y PowerShell.

> Así se prueba en tu equipo. Para personas reales, [producción con TLS](produccion.md). Si quieres añadirlo a un proyecto y no sabes cómo, [pídeselo a tu agente de código](agente.md). ¿Prefieres el código a la imagen? [Levántalo desde él](codigo.md).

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

Lo siguiente es [conectar tu aplicación](integrar.md). Si la marcas como [propia](integrar.md#que-tus-usuarios-no-vean-kroniam), tus usuarios entran en ella sin ver KronIAM.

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

`latest` sigue a lo último de `main` y sirve para probar. Para personas reales, fija una [versión estable](../../CHANGELOG.md), como `1.0.0`. La 1.0.0 aún no enseña el enlace: pide el código con `docker exec kroniam kroniam setup-code`, abre `http://localhost:8080` y escríbelo.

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

Sigue con el paso 2. El volumen `kroniam-data` sigue siendo necesario: guarda las claves. Si ya usas KronIAM con SQLite, [pasa tus datos](postgresql.md).
