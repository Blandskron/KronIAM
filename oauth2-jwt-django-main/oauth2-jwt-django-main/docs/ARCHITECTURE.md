# Arquitectura

## Alcance

El proyecto es una API Django monolítica y pequeña. SQLite, Django Admin y un solo proceso web son suficientes para enseñar autenticación sin introducir PostgreSQL, Redis, Celery, Nginx ni un frontend que el código no necesita.

## Componentes

### `service_auth/service_auth`

- `settings.py` lee variables de entorno, configura SQLite, DRF, JWT, OAuth Toolkit, CORS, OpenAPI e internacionalización.
- `urls.py` reúne Admin, API de usuarios, refresh JWT, servidor OAuth y documentación.
- `wsgi.py` y `asgi.py` son puntos de entrada estándar de Django.

### `service_auth/users`

- `serializers.py`: convierte JSON y valida registro/login. `RegisterSerializer.create()` usa `create_user()` para hashear la contraseña.
- `views.py`: endpoints DRF y cliente PKCE demostrativo.
- `tokens.py`: agrega nombre, correo, rol, grupos y permisos efectivos a JWT nuevos.
- `urls.py`: namespace `users` y rutas de la app.
- `management/commands/ensure_superuser.py`: inicialización idempotente para Docker/desarrollo.
- `tests.py`: especificación ejecutable del comportamiento.

`models.py` define `users.User`, una extensión mínima de `AbstractUser`. Conserva username, contraseña, grupos, permisos y Admin estándar; únicamente redefine `email` con `unique=True`. `AUTH_USER_MODEL` hace que Django, OAuth Toolkit y Simple JWT apunten al mismo modelo intercambiable.

### `service_auth/docs`

Solo compone las vistas de drf-spectacular para esquema OpenAPI, Swagger UI y ReDoc. No contiene datos ni lógica de negocio.

## Flujo JWT

```text
POST /api/auth/register/
  → RegisterView
  → RegisterSerializer valida
  → User.objects.create_user() hashea la contraseña
  → SQLite
  → JSON sin contraseña

POST /api/auth/login/
  → LoginSerializer valida forma y tipos
  → búsqueda case-insensitive por email + check_password()
  → CustomRefreshToken añade claims
  → access + refresh JWT

GET /api/auth/profile/
  → JWTAuthentication valida Bearer token
  → IsAuthenticated autoriza
  → UserSerializer
  → JSON
```

JWTAuthentication aparece antes que SessionAuthentication para que un cliente API anónimo reciba `401 Unauthorized`; las sesiones siguen disponibles para navegador y Admin.

## Flujo OAuth2

El servidor vive bajo `/o/` y persiste aplicaciones, grants y tokens usando modelos de Django OAuth Toolkit. El cliente de demostración vive en dos vistas de `users`: `oauth_start` y `oauth_callback`. Consulta `OAUTH2_PKCE.md`.

## Datos y administración

SQLite local está en `service_auth/db.sqlite3` y no se versiona. En Docker, `SQLITE_PATH=/data/db.sqlite3` apunta al volumen `auth_data`. Admin expone las configuraciones útiles aportadas por Django, OAuth Toolkit y la blacklist de Simple JWT: usuarios, grupos, aplicaciones y tokens.

## Decisiones educativas

- settings único: el tamaño no justifica separar módulos de configuración;
- variables con `os.getenv`: evita otra dependencia y hace visible el origen de cada valor;
- usuario personalizado mínimo: garantiza email único en la base sin ocultar el funcionamiento de `AbstractUser`;
- sin servidor de producción en Docker: `runserver` deja claro que el contenedor es para desarrollo y laboratorio;
- sin seed de clientes OAuth: crearlos desde Admin permite estudiar tipo de cliente, grant y redirect URI.

## Dónde modificar

| Objetivo | Archivo principal | Verificación |
| --- | --- | --- |
| Campo o validación de entrada | `users/serializers.py` | tests de registro/login |
| Campos persistentes del usuario | `users/models.py` | migración + tests de modelo |
| Autorización o respuesta | `users/views.py` | tests HTTP |
| Claims JWT | `users/tokens.py` | decodificar access en tests |
| Ruta | `users/urls.py` o URL raíz | `reverse()` + tests |
| Entorno/seguridad | `settings.py` y `.env.example` | `check`/`check --deploy` |
| Arranque Docker | Dockerfile/Compose/entrypoint | config + build + arranque |
