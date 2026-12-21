# AGENTS.md — `kronlearn-auth-service`

## Responsabilidad del Servicio
Emite y rota tokens JWT asimétricos RS256, gestiona registro, login/logout (cookies `HttpOnly` + JSON), blacklist de refresh tokens y roles (`admin`, `user`).

## Restricciones y Convenciones
- **Cero credenciales hardcodeadas**: El signal `post_migrate` en `accounts/signals.py` solo crea superusuario si las variables `DJANGO_SUPERUSER_*` están definidas.
- **Claves asimétricas**: Solo este servicio posee la clave privada RSA; los demás microservicios solo leen la clave pública.
- **Cookies seguras**: `LoginView` lee `AUTH_COOKIE_SECURE` desde `settings.SIMPLE_JWT`.

## Protocolo de Trabajo
1. Consultar `docs/TECHNICAL.md`.
2. Validar siempre con `USE_SQLITE=1 python backend/kronlearn-auth-service/manage.py test accounts -v 2`.

## Al modificar el módulo
1. Todo cambio de claims en el JWT (`accounts/tokens.py`) debe mantener `sub`, `user_id`, `username`, `email`, `groups`, `iss` y `token_type`.
2. Usar `accounts/cookies.py` para toda emisión o limpieza de cookies JWT (garantizando consistencia de `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE` y `max_age`).
3. Nunca introducir contraseñas por defecto ni imprimir secretos en `accounts/signals.py` o `accounts/management/commands/ensure_superuser.py`.

## Criterios de aceptación
1. `GET /health` retorna `200` y rechaza `POST` (`405`); `GET /ready` valida DB y claves RSA (`200`/`503`).
2. No existe ningún superusuario con contraseña fija ni creación silenciosa sin variables `DJANGO_SUPERUSER_*`.
3. Claims RS256 (`sub`, `user_id`, `username`, `email`, `groups`, `token_type`, `iss`) emitidos en `login` y `refresh`.
4. Flujos completos `register` → `login` → `refresh` (rotación + replay `401`) → `me` (`GET`/`PATCH`/`DELETE`) → `me/export` → `logout` (anti-IDOR `403`) → `password/change` → `password/reset` pasan en pruebas automatizadas.
