# Solución de problemas

## `ModuleNotFoundError: No module named 'django'`

**Causa probable:** el entorno virtual no está activo o faltan dependencias.

**Solución:** activa `.venv` y ejecuta `python -m pip install -r djago_auth/requirements.txt` desde la raíz, o usa `requirements.txt` si ya estás dentro de `djago_auth/`.

## `no such table: auth_user` o migraciones pendientes

**Causa probable:** la base de datos está nueva.

**Solución:** desde `djago_auth/`, ejecuta `python manage.py migrate`.

## Google OAuth no está configurado

**Causa probable:** faltan `GOOGLE_CLIENT_ID` o `GOOGLE_CLIENT_SECRET`.

**Solución:** define ambas variables en la misma terminal que ejecuta Django. `.env` solo se consume automáticamente por Docker Compose, no por `manage.py` local.

## `redirect_uri_mismatch`

**Causa probable:** host, puerto, ruta o barra final no coinciden con Google Cloud Console.

**Solución:** registra exactamente `http://127.0.0.1:8000/auth/google/callback/` o usa `localhost` en ambos lados, sin mezclarlos.

## Authlib rechaza HTTP local

**Causa probable:** OAuth espera HTTPS.

**Solución:** solo en desarrollo local define `OAUTH_ALLOW_INSECURE_HTTP=True` y conserva `DEBUG=True`. No uses esta excepción en producción.

## El superusuario de Docker no se crea

**Causa probable:** `DJANGO_CREATE_SUPERUSER` no es `True` o faltan usuario/contraseña.

**Solución:** completa esas variables en `.env` y reinicia con `docker compose up`. Revisa la salida del entrypoint.

## Puerto 8000 ocupado

**Causa probable:** otro servidor está usando el puerto.

**Solución:** usa `python manage.py runserver 8001` o cambia el mapeo de Compose a `8001:8000` y actualiza los callbacks registrados en Google.

## Docker Compose no está disponible

**Causa probable:** Docker no incluye el plugin Compose v2 o el daemon no está iniciado.

**Solución:** inicia Docker Desktop/Engine y verifica `docker compose version` antes de levantar el proyecto.
