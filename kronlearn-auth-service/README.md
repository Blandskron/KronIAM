# `kronlearn-auth-service`

Microservicio de **Identidad, Autenticación RS256, Roles y Gestión de Sesiones** de **KronLearn** (puerto `8000`, Django + DRF + SimpleJWT).

## Instalación y Ejecución

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

## Variables de Entorno
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`
- `JWT_PRIVATE_KEY_PATH`, `JWT_PUBLIC_KEY_PATH`, `JWT_ACCESS_TOKEN_LIFETIME_MINUTES`, `JWT_REFRESH_TOKEN_LIFETIME_DAYS`, `AUTH_COOKIE_SECURE`
- `DEFAULT_GROUPS`, `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_PASSWORD`, `DJANGO_SUPERUSER_EMAIL`
- `CORS_ALLOWED_ORIGINS`, `INTERNAL_API_KEYS` (identidad `auth:` para llamadas internas)

## Pruebas

```bash
USE_SQLITE=1 python backend/kronlearn-auth-service/manage.py test accounts -v 2
```
