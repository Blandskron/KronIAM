# AGENTS.md

## Proyecto

API educativa Django/DRF para estudiar autenticación JWT y OAuth2 Authorization Code con PKCE. Usa SQLite, un `users.User` basado en `AbstractUser` y dos apps locales: `users` implementa autenticación; `docs` publica OpenAPI. Lee `README.md` y `docs/ARCHITECTURE.md` antes de modificar.

## Entradas y archivos críticos

- `service_auth/manage.py`: CLI Django; ejecutarla normalmente desde `service_auth/`.
- `service_auth/service_auth/settings.py`: configuración por entorno y controles de seguridad.
- `service_auth/service_auth/urls.py`: composición de rutas.
- `service_auth/users/`: serializers, vistas, JWT, PKCE, tests y `ensure_superuser`.
- `Dockerfile`, `compose.yaml`, `docker-entrypoint.sh`: entorno educativo con SQLite en `/data`.
- `.env.example`: contrato de configuración; nunca versionar `.env` ni credenciales reales.

## Comandos esenciales

```bash
python -m pip install -r requirements.txt
cd service_auth
python manage.py migrate
python manage.py runserver
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

Desde la raíz:

```bash
docker compose config
docker compose build
docker compose up
```

## Reglas de modificación

1. Mantener Django idiomático y proporcional al objetivo educativo; evitar capas y dependencias innecesarias.
2. No eliminar ni reescribir migraciones históricas de Django, OAuth Toolkit o Simple JWT.
3. `users.User` es el modelo intercambiable configurado en `AUTH_USER_MODEL`. Todo cambio debe justificarse y acompañarse de su migración; nunca importar el User concreto desde `django.contrib.auth.models`.
4. Preservar los tres mecanismos aceptados por DRF: JWT, OAuth2 y sesión.
5. Mantener PKCE con S256, verificación `state`, verifier en sesión, timeout HTTP y secretos solo en el entorno.
6. No abrir CORS globalmente por defecto ni convertir defaults de desarrollo en recomendaciones de producción.
7. Actualizar README/docs/tests si cambia una ruta, variable, comando o comportamiento observable.
8. No afirmar que Docker o una integración externa funciona si no se ejecutó realmente.

## Validación mínima antes de terminar

Ejecutar desde `service_auth/`:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

Si se modifica Docker, ejecutar `docker compose config` y, cuando el daemon esté disponible, `docker compose build`. Revisar además `git diff --check` y buscar secretos/artefactos (`.env`, SQLite, logs, caches) antes del commit.

## Estado y límites

`docs/PROJECT_STATUS.md` contiene el estado retomable, decisiones y problemas conocidos. La configuración local usa HTTP y una clave fallback deliberadamente insegura; producción debe definir todas las variables de seguridad. El flujo OAuth completo requiere que el operador cree una Application válida en Admin; no se automatiza porque crear y comprender el cliente es parte del ejercicio.
