# Troubleshooting

## `ModuleNotFoundError: No module named 'django'`

**Causa probable:** entorno virtual inactivo o dependencias sin instalar.

**Solución:** activa `.venv` y ejecuta `python -m pip install -r requirements.txt` desde la raíz.

## `no such table` / `OperationalError`

**Causa probable:** migraciones pendientes o base SQLite recién creada.

**Solución:** entra a `service_auth/` y ejecuta `python manage.py migrate`.

## `InconsistentMigrationHistory` después de actualizar

**Causa probable:** la base local fue creada antes de que el proyecto adoptara `users.User` como `AUTH_USER_MODEL`.

**Solución educativa sin datos importantes:** elimina `service_auth/db.sqlite3` y ejecuta nuevamente `python manage.py migrate`. En Docker usa `docker compose down --volumes` antes de levantar el servicio. Si hay datos que conservar, no borres la base: respáldala y crea un plan explícito de migración de usuarios y relaciones.

## `manage.py test` encuentra 0 tests

**Causa probable:** ejecutaste `service_auth/manage.py` permaneciendo en la raíz; el descubrimiento sin labels parte del directorio actual.

**Solución:** `cd service_auth` y luego `python manage.py test`.

## Puerto 8000 ocupado

**Síntoma:** Django o Docker no puede enlazar el puerto.

**Solución local:** `python manage.py runserver 8001`. En Compose cambia temporalmente el mapeo a `"8001:8000"` y abre el puerto 8001.

## `/api/auth/oauth/start/` responde 503

**Causa probable:** falta `OAUTH_CLIENT_ID`.

**Solución:** crea una Application en Admin, exporta su client ID y reinicia Django/Compose.

## OAuth devuelve `redirect_uri_mismatch` o rechaza el código

**Causa probable:** la URI no coincide exactamente, el tipo/grant de Application es incorrecto o se reutilizó un código/verifier.

**Solución:** usa `http://127.0.0.1:8000/api/auth/oauth/callback/` en Admin y `OAUTH_REDIRECT_URI`; inicia un flujo nuevo. No mezcles `localhost` y `127.0.0.1`.

## No se crea el superusuario Docker

**Síntoma:** el entrypoint indica "Superusuario omitido".

**Causa probable:** falta una variable `DJANGO_SUPERUSER_*` o Compose no encontró `.env` en la raíz.

**Solución:** copia `.env.example` a `.env`, cambia la contraseña y reinicia. También puedes ejecutar `docker compose exec web python manage.py createsuperuser`.

## Cambié la contraseña de `.env`, pero Admin conserva la anterior

**Causa:** `ensure_superuser` es idempotente y nunca sobrescribe un usuario existente.

**Solución:** cambia la clave conscientemente con `docker compose exec web python manage.py changepassword admin`.

## Docker daemon no disponible / `docker compose` desconocido

**Solución:** inicia Docker Desktop. Si tu instalación solo ofrece el binario legado, prueba `docker-compose config` y `docker-compose up --build`.

## Quiero reiniciar SQLite de Docker

`docker compose down --volumes` elimina deliberadamente el volumen y todos sus usuarios/tokens. Úsalo solo si no necesitas esos datos; después ejecuta `docker compose up --build`.

## CORS bloquea un frontend

**Causa:** CORS está cerrado por defecto.

**Solución:** agrega el origen exacto, con esquema y puerto, a `CORS_ALLOWED_ORIGINS`. `CORS_ALLOW_ALL_ORIGINS=True` sirve para una demostración controlada, no como configuración general de producción.
