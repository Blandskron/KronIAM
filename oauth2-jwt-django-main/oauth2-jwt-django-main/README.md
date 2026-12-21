# OAuth2 + JWT con Django

API educativa para aprender dos estrategias de autenticación en un proyecto Django real: JSON Web Tokens con Simple JWT y OAuth2 Authorization Code con PKCE mediante Django OAuth Toolkit. El repositorio privilegia código explícito, SQLite y una única aplicación web para que la infraestructura no oculte los conceptos.

## Qué aprenderás

- cómo DRF recibe, valida y serializa datos;
- registro, login por correo, refresh y acceso autenticado a un perfil;
- claims personalizados dentro de un JWT;
- diferencias entre JWT y OAuth2;
- flujo OAuth2 Authorization Code con PKCE y protección `state`;
- usuario personalizado, grupos, permisos y aplicaciones OAuth desde Django Admin;
- configuración segura mediante variables de entorno;
- migraciones, tests, OpenAPI y ejecución con Docker.

## Funcionalidades

| Ruta | Acceso | Propósito |
| --- | --- | --- |
| `/docs/` | Público | Swagger UI interactivo |
| `/redoc/` | Público | Referencia ReDoc |
| `/schema/` | Público | Esquema OpenAPI |
| `/api/auth/register/` | Público | Crear usuario |
| `/api/auth/login/` | Público | Obtener access y refresh JWT usando correo |
| `/api/auth/profile/` | JWT/OAuth2/sesión | Consultar el usuario actual |
| `/api/token/refresh/` | Refresh JWT | Rotar el par de tokens |
| `/api/auth/oauth/start/` | Público | Iniciar la demostración PKCE |
| `/api/auth/oauth/callback/` | Público + sesión | Intercambiar el código OAuth2 |
| `/o/` | Según endpoint | Servidor OAuth2 |
| `/admin/` | Staff | Administrar usuarios, permisos, tokens y clientes OAuth |

## Tecnologías y requisitos

- Python 3.12 (versión usada por el contenedor);
- Django 5.1.7 y Django REST Framework 3.15.2;
- Simple JWT, Django OAuth Toolkit, drf-spectacular y django-cors-headers;
- SQLite;
- Git;
- Docker con Compose, opcional.

Las versiones completas y reproducibles están fijadas en `requirements.txt`.

## Instalación local

Desde la raíz del repositorio:

```bash
python -m venv .venv
```

Activa el entorno en Linux/macOS:

```bash
source .venv/bin/activate
```

O en Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Instala y entra al proyecto Django:

```bash
python -m pip install -r requirements.txt
cd service_auth
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Si ya habías ejecutado una versión anterior del repositorio, no reutilices su SQLite: cambiar `AUTH_USER_MODEL` después de crear las tablas iniciales no es una migración automática segura. En un laboratorio sin datos importantes, elimina `service_auth/db.sqlite3` y vuelve a ejecutar `migrate`; en Docker usa `docker compose down --volumes`. Si existen datos reales, respáldalos y diseña una migración de datos específica en vez de borrarlos.

Abre [http://127.0.0.1:8000/](http://127.0.0.1:8000/); la raíz redirige a Swagger. El Admin está en [http://127.0.0.1:8000/admin/](http://127.0.0.1:8000/admin/).

> Ejecuta los comandos `manage.py` dentro de `service_auth/`. Si permaneces en la raíz, usa `python service_auth/manage.py ...`; para el descubrimiento automático de tests se recomienda entrar en la carpeta.

## Variables de entorno

`.env.example` enumera todas las variables y no contiene secretos reales. Django no carga archivos `.env` por sí solo: Compose sí lee un `.env` ubicado en la raíz; en ejecución local exporta solo las variables que necesites.

Ejemplo PowerShell:

```powershell
$env:SECRET_KEY = "una-clave-local-larga-y-unica"
$env:DEBUG = "True"
$env:ALLOWED_HOSTS = "localhost,127.0.0.1"
```

Ejemplo Linux/macOS:

```bash
export SECRET_KEY='una-clave-local-larga-y-unica'
export DEBUG=True
export ALLOWED_HOSTS='localhost,127.0.0.1'
```

Los defaults son únicamente para aprendizaje local. Producción requiere al menos `DEBUG=False`, una clave secreta nueva, hosts exactos, HTTPS y cookies seguras. Consulta [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Probar la API JWT

Registrar un usuario:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/register/ \
  -H "Content-Type: application/json" \
  -d '{"username":"ada","email":"ada@example.com","password":"una-clave-segura"}'
```

Iniciar sesión:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"email":"ada@example.com","password":"una-clave-segura"}'
```

Usa el valor `access` devuelto:

```bash
curl http://127.0.0.1:8000/api/auth/profile/ \
  -H "Authorization: Bearer PEGA_EL_ACCESS_TOKEN"
```

El modelo `users.User` extiende `AbstractUser`: conserva `username` como identificador interno y declara `email` único en la base de datos. El login enseña una búsqueda explícita por correo sin distinguir mayúsculas.

## OAuth2 y PKCE

Este repositorio es servidor OAuth2 y contiene además un pequeño cliente demostrativo. Primero crea una aplicación en `/admin/o/applications/` con:

- client type: `Public` para practicar PKCE sin secreto, o `Confidential` si el ejercicio lo requiere;
- authorization grant type: `Authorization code`;
- redirect URI: `http://127.0.0.1:8000/api/auth/oauth/callback/`.

Configura el `client_id` entregado por el Admin y reinicia el servidor:

```powershell
$env:OAUTH_CLIENT_ID = "client-id-del-admin"
$env:OAUTH_REDIRECT_URI = "http://127.0.0.1:8000/api/auth/oauth/callback/"
```

Luego visita `/api/auth/oauth/start/`. La vista crea `code_verifier`, `code_challenge` y `state`, los vincula a la sesión y redirige a `/o/authorize/`. No escribas verificadores ni secretos en el repositorio. La explicación paso a paso está en [docs/OAUTH2_PKCE.md](docs/OAUTH2_PKCE.md).

## Docker

Prepara las variables educativas y levanta el único servicio:

```bash
cp .env.example .env
docker compose up --build
```

En PowerShell, el primer comando equivalente es:

```powershell
Copy-Item .env.example .env
```

Antes de compartir el entorno, cambia `SECRET_KEY` y `DJANGO_SUPERUSER_PASSWORD` en `.env`. El entrypoint ejecuta migraciones y `ensure_superuser`; este último crea el usuario solo si las tres variables `DJANGO_SUPERUSER_*` existen y el nombre aún no está registrado. SQLite se conserva en el volumen `auth_data`.

Detener:

```bash
docker compose down
```

Reiniciar desde una base vacía elimina datos locales de forma intencional:

```bash
docker compose down --volumes
docker compose up --build
```

Algunas instalaciones antiguas exponen `docker-compose` en lugar de `docker compose`; los argumentos son los mismos.

## Tests y controles de calidad

Desde `service_auth/`:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

Las pruebas cubren registro, contraseña hasheada, correo único, login, claims JWT, permisos del perfil, inicio/callback PKCE, documentación y superusuario idempotente. No dependen de servicios externos: el intercambio OAuth se simula en el test.

Valida Docker desde la raíz:

```bash
docker compose config
docker compose build
```

## Arquitectura

```text
oauth2-jwt-django/
├── .github/workflows/django.yml     # CI mínima
├── docs/                            # Guías educativas y estado
├── service_auth/
│   ├── service_auth/                # settings y URL raíz
│   ├── users/                       # API, JWT, PKCE, tests y comandos
│   ├── docs/                        # endpoints OpenAPI
│   └── manage.py
├── .env.example
├── compose.yaml
├── docker-entrypoint.sh
├── Dockerfile
├── credential.py                    # generador PKCE manual opcional
└── requirements.txt
```

Flujo principal de esta API:

```text
URL → View de DRF → Serializer → User/SQLite → Response JSON
```

No hay templates de aplicación propios: Swagger/ReDoc y las pantallas OAuth/Admin provienen de las dependencias instaladas. `users.User` es el único modelo local y extiende `AbstractUser` únicamente para hacer obligatorio y único el correo, sin reemplazar el resto del comportamiento conocido de Django. Consulta [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) para ubicar cada responsabilidad.

## Siguiente recorrido recomendado

1. Ejecuta los tests y lee `users/tests.py` junto a cada vista.
2. Registra un usuario y decodifica su access token en un entorno local.
3. Crea grupos/permisos en Admin y observa los claims de un token nuevo.
4. Completa el flujo PKCE y compara el access token OAuth2 con el JWT.
5. Como práctica siguiente, compara autorización basada en grupos y permisos entre access tokens JWT y OAuth2.

## Documentación

- [Arquitectura](docs/ARCHITECTURE.md)
- [OAuth2 Authorization Code + PKCE](docs/OAUTH2_PKCE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Estado del proyecto](docs/PROJECT_STATUS.md)
- [Reglas para agentes](AGENTS.md)

Licencia MIT; consulta [LICENSE](LICENSE).
