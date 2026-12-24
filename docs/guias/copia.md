# Copiar, restaurar y actualizar

Haz una copia antes de cada actualización, guárdala fuera del servidor y **prueba a restaurarla**. Las órdenes sirven en Bash y PowerShell y suponen que instalaste con la [guía](instalar.md).

Al restaurar, todo vuelve a la fecha de la copia. Las sesiones, los enlaces y los tokens anteriores dejan de valer. Repite los cambios posteriores, como contraseñas nuevas o personas suspendidas.

## SQLite: copiar

```bash
docker exec -it kroniam kroniam backup create /data/kroniam.kronbackup
docker cp kroniam:/data/kroniam.kronbackup .
docker exec kroniam rm /data/kroniam.kronbackup
```

La primera orden pide una contraseña de 15 caracteres o más y cifra la copia con ella. **Sin esa contraseña la copia no sirve**: guárdala en otro sitio. En una tarea programada, usa `--password-file` en lugar de `-it`.

## SQLite: restaurar

Se restaura en un volumen nuevo. Si la instalación anterior sigue en marcha en el mismo equipo, detenla antes con `docker stop kroniam`. En la carpeta donde está la copia:

```bash
docker run --rm --user 0 --entrypoint install -v kroniam-nuevo:/data -v "${PWD}:/copia:ro" blandskron/kroniam:1.0.1 -o 10001 -g 10001 -m 600 /copia/kroniam.kronbackup /data/
docker run --rm -it -v kroniam-nuevo:/data blandskron/kroniam:1.0.1 backup restore /data/kroniam.kronbackup
docker run -d --name kroniam-nuevo -p 8080:8000 -v kroniam-nuevo:/data blandskron/kroniam:1.0.1
```

La primera orden pone la copia en el volumen; la segunda pide su contraseña y restaura. Entra con tu cuenta de siempre.

`kroniam backup verify` comprueba una copia sin restaurarla.

## PostgreSQL: copiar

Primero la base y después las claves. **Hacen falta ambas.**

```bash
docker exec kroniam-db pg_dump -U postgres -Fc -f /tmp/kroniam.dump --exclude-table-data=django_session --exclude-table-data=accounts_usersession --exclude-table-data=accounts_passwordlink --exclude-table-data=accounts_recoverylink --exclude-table-data=accounts_verificationlink --exclude-table-data=accounts_emailchangelink --exclude-table-data=accounts_signuplink --exclude-table-data=accounts_logincode --exclude-table-data=organizations_invitation --exclude-table-data=oidc_authorizationcode --exclude-table-data=oauth2_provider_accesstoken --exclude-table-data=oauth2_provider_refreshtoken --exclude-table-data=oauth2_provider_idtoken kroniam
docker cp kroniam-db:/tmp/kroniam.dump .
docker cp kroniam:/data/keys .
docker cp kroniam:/data/instance.json .
```

`--exclude-table-data` deja fuera las sesiones, los enlaces, las invitaciones, los códigos y los tokens vigentes. **Estos archivos no van cifrados** y juntos dan acceso a todo: cífralos antes de sacarlos del servidor. Si montas las claves con `KRONIAM_MASTER_KEY_FILE` y `KRONIAM_SECRET_KEY_FILE`, copia también esos archivos.

## PostgreSQL: restaurar

Se restaura en una base vacía y un volumen nuevo. Detén la instalación anterior si usa el mismo puerto. Primero, la base:

```bash
docker run -d --name kroniam-db-nueva --network kroniam-red --env-file db.env -v kroniam-db-nueva:/var/lib/postgresql postgres:18
docker exec kroniam-db-nueva pg_isready -h 127.0.0.1 -U postgres
```

Repite la segunda orden hasta que responda `accepting connections`. En `app.env`, cambia `kroniam-db` por `kroniam-db-nueva`. Después:

```bash
docker cp kroniam.dump kroniam-db-nueva:/tmp/kroniam.dump
docker exec kroniam-db-nueva pg_restore -U postgres -d kroniam --no-owner --exit-on-error --single-transaction /tmp/kroniam.dump
docker run --rm --user 0 --entrypoint sh -v kroniam-nuevo:/data -v "${PWD}:/copia:ro" blandskron/kroniam:1.0.1 -c "cp -r /copia/keys /copia/instance.json /data/ && chown -R 10001:10001 /data/keys /data/instance.json && chmod 700 /data/keys && chmod 600 /data/keys/* /data/instance.json"
docker run -d --name kroniam-nuevo --network kroniam-red --env-file app.env -p 8080:8000 -v kroniam-nuevo:/data blandskron/kroniam:1.0.1
```

## Actualizar

1. Haz una copia.
2. Borra el contenedor con `docker rm -f kroniam`, sin borrar el volumen.
3. Créalo con la etiqueta nueva y las mismas opciones. Al arrancar, migra la base.

Para volver atrás, **restaura la copia** con la versión anterior. Una versión antigua se niega a abrir una base más nueva.
