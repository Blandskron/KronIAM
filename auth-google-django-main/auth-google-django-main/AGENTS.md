# Guía para agentes y colaboradores

## Objetivo

Mantener un laboratorio pequeño y comprensible que enseñe autenticación Google OpenID Connect integrada con usuarios y sesiones de Django.

## Antes de modificar

1. Lee `README.md`, `docs/ARCHITECTURE.md` y `docs/PROJECT_STATUS.md`.
2. Revisa `git status` y conserva cambios ajenos.
3. Mantén Django idiomático y Function-Based Views salvo que una lección justifique otra decisión.
4. No renombres `djago_auth` ni `autentication` sin un plan de compatibilidad completo.
5. No agregues modelos, servicios o dependencias si el caso de uso no los necesita.
6. No incluyas credenciales, `.env`, SQLite local, logs ni respuestas OAuth reales.
7. No elimines migraciones históricas. La app actualmente no tiene migraciones propias.

## Arquitectura rápida

- `djago_auth/djago_auth/settings.py`: variables, base de datos y configuración global.
- `djago_auth/autentication/views.py`: interfaz y ciclo OAuth.
- `djago_auth/autentication/urls.py`: namespace `autentication` y rutas nombradas.
- `djago_auth/templates/` y `static/`: presentación.
- `autentication/management/commands/`: automatización educativa.
- `Dockerfile`, `compose.yaml`, `docker-entrypoint.sh`: entorno reproducible.

## Comandos esenciales

Ejecuta desde `djago_auth/`, con el entorno virtual activo:

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --verbosity 2
```

Desde la raíz:

```bash
docker compose config
docker compose build
docker compose up
```

## Criterio de terminado

- No hay secretos ni artefactos locales en el diff.
- Las URLs se resuelven por nombre y namespace.
- Las acciones POST conservan CSRF.
- Los errores externos se registran sin exponer detalles al usuario.
- Tests, README, `.env.example` y Docker reflejan cualquier cambio de comportamiento.
- Se ejecutaron `check`, revisión de migraciones y tests; Docker se valida cuando el entorno lo permite.
