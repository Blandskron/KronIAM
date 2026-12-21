# Documentación Técnica — `kronlearn-auth-service`

## Endpoints

| Método | Ruta | Auth | Throttling | Descripción |
|---|---|---|---|---|
| `GET` | `/health` | Pública | — | Liveness check del servicio |
| `GET` | `/ready` | Pública | — | Readiness check (PostgreSQL + claves RSA cargadas; retorna `503` si está degradado) |
| `POST` | `/auth/register/` | Pública | `register` (`10/min`) | Crea usuario de forma atómica y asigna grupo `user` (sin aviso de bienvenida: la persona está en pantalla) |
| `POST` | `/auth/login/` | Pública | `login` (`20/min`) | Emite `access_token` RS256 en el cuerpo; el refresh token solo en la cookie `HttpOnly` `kl_refresh` (ruta `AUTH_COOKIE_PATH`, por defecto `/`; detrás de nginx puede acotarse a `/api/auth/`); expira la cookie heredada `refresh_token` (`path=/`) |
| `POST` | `/auth/refresh/` | Pública | `refresh` (`60/min`) | Rota el refresh token **solo desde la cookie** `HttpOnly` (el cuerpo se ignora), valida `is_active`, actualiza claims RBAC y responde `access`/`access_token`. Sin cookie → 401 `refresh_missing`; token revocado o expirado → 401 y borra la cookie |
| `POST` | `/auth/logout/` | Cookie de refresh (+ Bearer opcional) | — | Revoca el refresh token de la cookie en blacklist (si hay Bearer, valida pertenencia para evitar IDOR) y limpia cookies en `/auth/` y en la ruta heredada `/` |
| `GET` | `/auth/me/` | JWT (`access`) | — | Retorna `{id, username, email, is_active, groups}` |
| `PATCH` | `/auth/me/` | JWT (`access`) | — | Actualiza `first_name`, `last_name` y `email` (unicidad case-insensitive) |
| `DELETE` | `/auth/me/` | JWT (`access`) | — | Derecho de Supresión (GDPR Art. 17 / Ley 21.719): anonimiza cuenta, limpia privilegios y revoca tokens atómicamente |
| `GET` | `/auth/me/export/` | JWT (`access`) | — | Derecho de Portabilidad: exporta identidad, fechas y grupos en JSON |
| `POST` | `/auth/password/change/` | JWT (`access`) | — | Cambia contraseña verificando la actual, revoca sesiones previas, devuelve un `access_token` nuevo y renueva la cookie de refresh |
| `POST` | `/auth/password/reset/` | Pública | `password_reset` (`5/min`) | Solicita restablecimiento (respuesta genérica anti-enumeración) |
| `POST` | `/auth/password/reset/confirm/` | Pública | `password_reset` (`5/min`) | Confirma restablecimiento con `uid` + `token` de un solo uso y revoca sesiones previas |
| `GET` | `/docs/schema/`, `/docs/swagger/`, `/docs/redoc/` | Pública (`ENABLE_API_DOCS=true`) | — | Documentación OpenAPI 3 |

## Contrato de Claims JWT (RS256)

Todos los tokens emitidos por `LoginView`, `RefreshView` y `ChangePasswordView` incluyen:
- `sub` (`str`): identificador canónico del usuario (`str(user.id)`).
- `user_id` (`int`): ID numérico del usuario.
- `username` (`str`): nombre de usuario.
- `email` (`str`): correo normalizado.
- `groups` (`list[str]`): grupos RBAC ordenados (ej. `["admin", "user"]`).
- `token_type` (`"access"` | `"refresh"`): validado por `kronlearn-shared` para impedir uso de refresh tokens como Bearer.
- `iss` (`str`): emisor (`JWT_ISSUER`, por defecto `"kronlearn-auth-service"`).
