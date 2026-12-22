# Instalar KronIAM para probarlo

Necesitas [Docker](https://docs.docker.com/get-started/get-docker/) en marcha y el puerto 8080 libre. Las órdenes sirven en Bash y PowerShell.

> Así se prueba en tu equipo. Para personas reales, [producción con TLS](produccion.md). Si quieres añadirlo a un proyecto y no sabes cómo, [pídeselo a tu agente de código](agente.md).

## 1. Arranca KronIAM

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:1.0.0
```

La primera vez, Docker descarga la imagen: unos 74 MB. Tus datos quedan en el volumen `kroniam-data`.

## 2. Consigue el código de instalación

```bash
docker exec kroniam kroniam setup-code
```

El código demuestra que controlas el servidor. Sirve una vez y caduca en 30 minutos; si lo pierdes, repite la orden.

## 3. Crea tu cuenta

1. Abre `http://localhost:8080`.
2. Escribe el código, tu nombre, tu correo y una contraseña de 15 caracteres o más.
3. Marca la casilla que confirma la dirección y pulsa **Instalar y entrar**.

Verás la consola con tu nombre. Ya está instalado.

## Parar, borrar y recrear

`docker stop kroniam` lo detiene y `docker start kroniam` lo arranca de nuevo. También puedes borrar el contenedor y crearlo otra vez: los datos siguen en el volumen.

```bash
docker rm -f kroniam
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:1.0.0
```

**`docker volume rm kroniam-data` borra tus datos para siempre.** Antes, [haz una copia](copia.md).

## Si algo falla

| Qué ves | Qué hacer |
|---|---|
| `port is already allocated` | Borra el contenedor con `docker rm -f kroniam` y usa otro puerto: `-p 9123:8000`. Abre entonces `http://localhost:9123` |
| `The container name "/kroniam" is already in use` | Ya lo habías creado: `docker start kroniam` |
| La página no carga | Espera unos segundos. Si sigue igual, `docker logs kroniam` explica el motivo |
| "El código no es válido o ha caducado" | Pide otro con el paso 2 |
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
docker run -d --name kroniam --network kroniam-red --env-file app.env -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:1.0.0
```

Sigue con el paso 2. El volumen `kroniam-data` sigue siendo necesario: guarda las claves. Si ya usas KronIAM con SQLite, [pasa tus datos](postgresql.md).
