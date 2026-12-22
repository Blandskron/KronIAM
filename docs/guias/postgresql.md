# Pasar de SQLite a PostgreSQL

Se pasa todo: personas con su contraseña y su identificador, aplicaciones con sus secretos, permisos, sesiones, configuración y auditoría. Las aplicaciones no notan el cambio, y nadie tiene que volver a entrar. KronIAM está parado mientras dura.

Las órdenes sirven en Bash y PowerShell y suponen que instalaste con la [guía](instalar.md). Antes, [haz una copia](copia.md#sqlite-copiar) y comprueba que ya usas esta versión.

## 1. Prepara la base

Crea `db.env` y `app.env` como en [Con PostgreSQL](instalar.md#con-postgresql). Si arrancabas KronIAM con más opciones, como `KRONIAM_PUBLIC_URL`, añádelas a `app.env`. Después:

```bash
docker network create kroniam-red
docker run -d --name kroniam-db --network kroniam-red --env-file db.env -v kroniam-db:/var/lib/postgresql postgres:18
docker exec kroniam-db pg_isready -h 127.0.0.1 -U postgres
```

Repite la última hasta que responda `accepting connections`.

## 2. Pasa los datos

```bash
docker rm -f kroniam
docker run --rm --network kroniam-red --env-file app.env -v kroniam-data:/data blandskron/kroniam:0.6.0.dev1 database from-sqlite
```

Compara cada fila con su original y termina con `Copiadas y comprobadas … filas`. Si algo no coincide, no se guarda ninguna y dice por qué. La base de PostgreSQL debe estar vacía.

## 3. Arranca con PostgreSQL

```bash
docker run -d --name kroniam --network kroniam-red --env-file app.env -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:0.6.0.dev1
```

Entra y mira **Consola → Sistema**: la base de datos es PostgreSQL. El volumen `kroniam-data` sigue siendo necesario, porque guarda las claves. Desde ahora, copia con [PostgreSQL: copiar](copia.md#postgresql-copiar).

## Volver atrás

La base de SQLite sigue intacta en el volumen. Arranca sin `app.env` y KronIAM la usa como antes:

```bash
docker rm -f kroniam
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:0.6.0.dev1
```

**Lo que haya cambiado en PostgreSQL no vuelve**: personas nuevas, contraseñas, suspensiones y permisos retirados. Si pasaste otras opciones en `app.env`, repítelas aquí.

Cuando estés conforme, borra el archivo antiguo, que conserva datos personales. **No se puede deshacer:**

```text
docker exec kroniam rm /data/kroniam.sqlite3
```
