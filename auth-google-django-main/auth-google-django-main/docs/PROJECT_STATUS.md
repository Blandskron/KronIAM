# Estado del proyecto

## Estado actual

Laboratorio educativo funcional de autenticación Google OpenID Connect sobre Django 6.0 y SQLite. Incluye configuración por entorno, interfaz heredada, mensajes, Admin, tests aislados, Docker y CI.

## Entry points y archivos críticos

- Aplicación: `djago_auth/manage.py` y `djago_auth/djago_auth/settings.py`.
- Rutas y flujo OAuth: `djago_auth/autentication/urls.py` y `views.py`.
- Docker: `Dockerfile`, `compose.yaml` y `docker-entrypoint.sh`.
- Contrato operativo: `README.md`, `.env.example` y `AGENTS.md`.

## Decisiones vigentes

- SQLite y Function-Based Views mantienen visible el aprendizaje central.
- Se reutiliza `User`; no hay modelos ni migraciones propias.
- Docker aplica migraciones y puede crear un superusuario idempotente.
- Las respuestas externas se simulan en tests; no se necesitan credenciales para validarlos.

## Problemas conocidos

- El nombre histórico `djago_auth`/`autentication` contiene errores ortográficos y se conserva por compatibilidad.
- El contenedor usa el servidor de desarrollo; no es una imagen de producción.
- Un `.env` local no se carga desde `manage.py`; se usan variables de la terminal.

## Última validación (2026-08-25)

- `python manage.py check`: sin problemas.
- `python manage.py makemigrations --check --dry-run`: sin cambios.
- `python manage.py test --verbosity 1`: 13 tests aprobados.
- `docker-compose -f compose.yaml config`: configuración válida.
- `docker-compose -f compose.yaml build`: imagen construida.
- Inicio real: migraciones aplicadas, superusuario creado y `/login/?next=/` respondió HTTP 200.

La integración contra una cuenta real de Google no se ejecutó porque requiere credenciales externas; su lógica local está cubierta mediante mocks.

## Próximos pasos recomendados

1. Añadir una página de perfil y estudiar actualización de datos del usuario.
2. Proteger una vista con permisos o grupos creados desde Django Admin.
3. Agregar una prueba del comportamiento de una vista con y sin permiso.
4. Como ejercicio avanzado, diseñar settings separados y un despliegue HTTPS real.

Vuelve a ejecutar los comandos de `AGENTS.md` después de cualquier cambio; estos resultados describen únicamente la revisión indicada.
