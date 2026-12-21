# Estado del proyecto

## Estado actual

API educativa funcional con registro, login por correo, claims JWT personalizados, refresh con rotación/blacklist, perfil protegido, servidor OAuth2, cliente PKCE demostrativo, OpenAPI, Admin y entorno Docker de desarrollo con SQLite.

## Decisiones vigentes

- `users.User` extiende `AbstractUser`; email tiene unicidad en base de datos y existe una migración local inicial.
- SQLite local y en volumen Docker; no se agregó PostgreSQL porque no aporta al nivel actual.
- JWT, OAuth2 y sesión permanecen habilitados como mecanismos DRF.
- CORS cerrado por defecto; orígenes explícitos mediante entorno.
- `.env` lo interpreta Compose; Django local recibe variables exportadas.
- `runserver` dentro de Docker expresa que la imagen es educativa, no una receta de producción.

## Automatizaciones

- `docker-entrypoint.sh`: migra, asegura superusuario opcional y ejecuta el proceso.
- `ensure_superuser`: idempotente; no crea ni cambia usuarios si faltan variables o ya existe el nombre.
- `.github/workflows/django.yml`: instala dependencias y ejecuta checks/tests en pushes y PR a `main`.

## Problemas conocidos y límites

- El email es único con la semántica de comparación de SQLite; la API añade además una comprobación case-insensitive para una respuesta clara antes de insertar.
- La demostración OAuth completa requiere crear manualmente una Application. Es intencional y forma parte del aprendizaje.
- El contenedor usa `runserver`; una implantación productiva debe incorporar un servidor WSGI/ASGI, TLS/proxy, observabilidad y gestión externa de secretos.
- Si una credencial OAuth apareció en versiones históricas, debe considerarse comprometida y rotarse; retirar el valor del código actual no reescribe Git.

## Criterio de validación

Antes de cerrar cualquier cambio: `check`, `makemigrations --check --dry-run`, suite completa, validación Compose si aplica, `git diff --check` y revisión de secretos/artefactos. Los últimos resultados comprobados deben registrarse en el informe de la tarea o CI; este documento evita fijar conteos que quedarían obsoletos.

## Próximo paso recomendado

Comparar autorización basada en grupos/permisos entre JWT y access tokens OAuth2 y agregar pruebas de permisos concretos.
