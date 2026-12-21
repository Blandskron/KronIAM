---
name: rs256-auth-and-rbac
description: Cómo gestionar autenticación RS256, rotación de refresh tokens, grupos RBAC, ciclo de vida de cuenta y señales post_migrate en kronlearn-auth-service.
---

# Autenticación RS256 y RBAC en `kronlearn-auth-service`

## Procedimiento
1. Todo cambio de claims en el JWT (`accounts/tokens.py`) debe mantener `sub`, `user_id`, `username`, `email`, `groups`, `iss` y `token_type`.
2. Usar `accounts/cookies.py` para toda emisión o limpieza de cookies JWT (garantizando consistencia de `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE` y `max_age`).
3. Nunca introducir contraseñas por defecto ni imprimir secretos en `accounts/signals.py` o `accounts/management/commands/ensure_superuser.py`.
4. Validar siempre con:
   ```bash
   USE_SQLITE=1 python backend/kronlearn-auth-service/manage.py test accounts -v 2
   ```
