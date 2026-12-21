# 02. Inventario de las siete referencias

**Commit inspeccionado:** `9443bb166670fa20db97075c52f9b5e13b50a419` (462 archivos versionados). Se leyó el código, no solo los README. Nada de esto es código de KronIAM; todo lo útil está en estado `EXISTENTE EN REFERENCIA`.

**Retiradas del árbol el 2026-12-20**, con autorización del propietario: el producto no usa ninguna. Este documento conserva lo aprendido y sus enlaces apuntan al commit inspeccionado. Para recuperar una carpeta: `git checkout 9443bb1 -- Auth`. Retirarlas **no** las quita del historial.

## Resumen y decisión

| Referencia | Qué es en realidad | Pruebas (casos `def test`) | Resultado aquí | Licencia | Decisión |
|---|---|---|---|---|---|
| `Auth/` | Servicio de identidad extraído del monorepo KronDocs | 99 | No ejecutadas: faltan esquemas SQL | Sin archivo de licencia | **Adaptar** componentes sueltos |
| `auth-1/` | KronFlow Auth, multitenant | 104 | 103 pasan, 1 falla por archivo ausente | README dice Apache-2.0; falta `LICENSE` | **Adaptar** el dominio; excluir lo comercial |
| `kronlearn-auth-service/` | Servicio JWT para KronLearn | 9 | 9 pasan | `COPYRIGHT` indica MIT; falta `LICENSE` en la raíz del servicio | **Referencia**; adaptar privacidad y cookies |
| `allauth-google-github-django-main/` | Demo de cliente social | 0 | Nada que ejecutar | Sin licencia | **Referencia** (elección de allauth) |
| `auth-google-django-main/` | Demo de cliente Google con Authlib | 13 | No ejecutadas: Authlib no instalado | Sin licencia | **Excluir** su vinculación; referencia de UX de errores |
| `m6-l5-p2-identity-bridge-auth-django-main/` | Demo Django + gateway FastAPI | 5 (solo Django) | 5 pasan | MIT | **Referencia**; excluir claves y credenciales |
| `oauth2-jwt-django-main/` | Demo de servidor OAuth 2.0 | 13 (red simulada) | No ejecutadas: DOT no instalado | MIT | **Adaptar** la elección de DOT y el usuario propio |

Las pruebas se ejecutaron en copias aisladas con Python 3.13.14 y Django 5.2.15, **no con las versiones fijadas por cada proyecto**. Un resultado verde demuestra que esa lógica funciona en ese entorno; no demuestra conformidad OIDC, seguridad ni funcionamiento de sus imágenes, que no se construyeron.

Los cuatro proyectos con sufijo `-main` están anidados dos veces: `X-main/X-main/`.

### Autenticación, API y dependencias

| Referencia | Sesión y tokens | Papel OAuth/OIDC | Administrador inicial | API documentada | Dependencias externas |
|---|---|---|---|---|---|
| `Auth/` | JWT de SimpleJWT; sin JWKS | Cliente de Google | Primer registro o comando | OpenAPI, Swagger, ReDoc | PostgreSQL y SQL ausente; Groq y Ollama opcionales |
| `auth-1/` | JWT ligado a sesión en base | Cliente de Google | Comando | OpenAPI, Swagger | PostgreSQL; Redis y Celery declarados |
| `kronlearn` | JWT RS256; renovación en cookie | Ninguno | Señal al migrar y comando | OpenAPI, Swagger, ReDoc | PostgreSQL o SQLite; servicio de notificaciones |
| `allauth-google-github` | Sesión Django | Cliente de Google y GitHub | Manual | No | Credenciales de ambos |
| `auth-google-django` | Sesión Django | Cliente de Google | Variables | No | Credenciales de Google |
| Identity Bridge | Sesión Django y JWT RS256 en el gateway | Ninguno; lo declara su `llms.txt` | Valores por defecto | OpenAPI, Swagger, ReDoc | SQLite o PostgreSQL |
| `oauth2-jwt` | JWT HS256 y tokens opacos de DOT | Servidor OAuth 2.0, sin OIDC | Comando | OpenAPI, Swagger, ReDoc | SQLite |

## 1. `Auth/`

**Capacidades leídas:** registro, login, Google, recuperación, tenants, auditoría, límites de intentos, integraciones de IA.

**No es autónomo.** Ocho modelos declaran `managed = False` ([models.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/models.py)): tenants, áreas, membresías, grupos, permisos, integraciones y auditoría. Django no crea esas tablas. Faltan los SQL del monorepo (`003_tenants.sql`, `005_tenant_hierarchy.sql`, `006_tenant_user_links.sql`), la provisión de roles de PostgreSQL y varios documentos enlazados. Además, `user_id` es texto, sin clave foránea. Para hacerlo autónomo habría que reescribir modelos y migraciones; KronIAM define los suyos.

| Conservar como idea | Evidencia |
|---|---|
| Límite de intentos atómico en base de datos, sin Redis | [login_protection.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/login_protection.py) |
| Cifrado con sobre versionado y rotación de clave | [secrets_cipher.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/secrets_cipher.py) |
| Creación atómica de claves | [jwt_keys.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/core/jwt_keys.py) |
| Limpieza de metadatos de auditoría | [audit_logs.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/audit_logs.py) |
| CLI de arranque idempotente que no muestra secretos | [bootstrap_admin.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/management/commands/bootstrap_admin.py) |

| No repetir | Evidencia |
|---|---|
| **El primer registro público pasa a superusuario**. `ALLOW_WEB_SETUP` solo se consulta en el comando, no en la vista | [registration.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/registration.py) líneas 142-151 |
| Coordinación por *advisory lock*, que solo protege en PostgreSQL | mismo archivo, línea 33 |
| Nonce opcional y aportado por el cliente en Google | [google_oidc.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/google_oidc.py) |
| Integraciones de IA (Groq, Ollama) dentro del servicio de identidad | [ai_integrations.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/ai_integrations.py) |
| Permisos `documents.*` y claims pesados en el token; sin `aud`, `kid` ni JWKS | [serializers.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/Auth/users/serializers.py) |

## 2. `auth-1/`

Es la **mejor referencia de dominio**: tenants, membresías con estados, invitaciones con hash, roles por tenant, sesiones, cuentas de servicio, claves de API, MFA, claves de firma y auditoría.

| Conservar como idea | Evidencia |
|---|---|
| Nadie concede más autoridad de la que tiene | [rbac/services.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-1/apps/rbac/services.py), `assert_delegable` |
| Prueba que obliga a clasificar el acceso de cada endpoint | [test_endpoint_contracts.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-1/apps/shared/test_endpoint_contracts.py) |
| Membresía separada del usuario; invitación con hash | [tenants/models.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-1/apps/tenants/models.py) |
| Clave de API con prefijo visible y hash | [security/models.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-1/apps/security/models.py) |

**Separación entre IAM general y KronFlow**

| General (adaptar) | KronFlow (excluir) |
|---|---|
| Tenant básico, membresía, invitación, rol, permiso | Campos de plan y suscripción de `Tenant` |
| Sesión, MFA, recuperación, claves, auditoría | [entitlements.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-1/apps/tenants/entitlements.py): WhatsApp, CRM, agentes |
| `assert_delegable`, último propietario | `TenantOperationalRuntime` y `provision_operational_runtime` |
| | App `contact`, desconexión de Baileys, tenant semilla "BLANDSKRON", datos de demostración |

**Debilidades que no se heredan:** secreto TOTP en texto plano (`security/models.py:112`); JWKS que no publica la clave que firma los tokens de usuario; claves de API administrables pero sin autenticar peticiones; antirrepetición apoyada en caché local, no compartida entre procesos; `SECURE_PROXY_SSL_HEADER` incondicional; borrar una clave elimina su rastro.

**El fallo de la prueba 104** es `AuthPiiInventoryParityTests.test_auth_models_match_declarative_pii_inventory`: busca `compliance/data_inventory.yaml`, que vivía en el monorepo.

## 3. `kronlearn-auth-service/`

Sin modelos propios: usa `User` y `Group`. Su contrato de claims es `sub, user_id, username, email, groups, token_type, iss`; no lleva `aud` ni `kid`. Los consumidores son los servicios KronLearn (`kronlearn-shared`, notificaciones), que **no se migran** en este plan.

- **Conservar:** refresh solo en cookie HttpOnly ([cookies.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/kronlearn-auth-service/accounts/cookies.py)), recomprobar usuario activo al renovar, exportar y anonimizar la cuenta propia, `/health` y `/ready`.
- **No repetir:** superusuario creado por la señal `post_migrate` ([signals.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/kronlearn-auth-service/accounts/signals.py)) y comando que asciende a un usuario existente ([ensure_superuser.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/kronlearn-auth-service/accounts/management/commands/ensure_superuser.py)).

## 4 y 5. Los dos ejemplos sociales

Ambos son **clientes** de proveedores externos; ninguno es proveedor OIDC.

| | `allauth-google-github` | `auth-google-django` |
|---|---|---|
| Biblioteca | django-allauth 65.15.0 | Authlib 1.6.9 |
| Clave de la cuenta externa | proveedor + uid (allauth) | **correo como `username`** |
| Problema | GitHub pide `user, repo, read:org`; cierre de sesión por GET; instala a la vez `jwt` y `PyJWT`, que chocan | `get_or_create(username=email)` ignora `sub`: permite tomar una cuenta si el correo coincide. Callback derivado del `Host` |
| Decisión | Adoptar la biblioteca, no la configuración | Excluir la estrategia; conservar la buena respuesta cuando falta configuración |

Evidencia: [settings.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/allauth-google-github-django-main/allauth-google-github-django-main/config/settings.py) líneas 111 y 124; [views.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/auth-google-django-main/auth-google-django-main/djago_auth/autentication/views.py) líneas 59 y 82.

## 6. Identity Bridge

Patrón de demostración: la sesión Django es la verdad y un gateway FastAPI emite un JWT RS256 derivado. **No es un requisito de KronIAM.** Se conserva una idea: renovar exige que la sesión siga viva.

No repetir: credenciales por defecto `admin/admin1234` en [docker-compose.yml](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/m6-l5-p2-identity-bridge-auth-django-main/m6-l5-p2-identity-bridge-auth-django-main/docker-compose.yml) y en el `entrypoint.sh`; login sin CSRF; access y refresh indistinguibles; verificación con la clave privada. Su documentación se contradice: `llms.txt` habla de PostgreSQL y el README de SQLite.

### Tratamiento de `jwt_private.pem`

| Hecho | Detalle |
|---|---|
| Archivos versionados | `fastapi-gateway/app/keys/jwt_private.pem` y `fastapi-gateway/keys/jwt_private.pem` |
| Relación | Son **la misma clave** (mismo SHA-256, prefijo `94e8f6da`) |
| Exposición | Está en el historial del repositorio remoto: se considera **comprometida** |
| Uso real | No confirmado; nada en el repositorio lo demuestra |

- Material de ejemplo. No se usará para firmar nada en KronIAM.
- El contexto de construcción será una lista de permitidos que solo incluye el producto ([imagen](09-imagen-y-operacion.md#contexto-de-construcción)); T1-13 lo comprueba.
- Si el propietario confirma que algún despliegue la usó: generar un par nuevo, desplegar la pública nueva junto a la antigua, firmar con la nueva, retirar la antigua al caducar los tokens, invalidar sesiones y registrar la fecha. Borrarla del árbol **no** la revoca.

**Hallazgo adicional:** en este equipo existen, ignorados por Git, `auth-1/keys/jwt_private.pem` (otra clave), su pública y `auth-1/db.sqlite3`, que no tiene tablas. Nunca se mostró su contenido. Al retirar las referencias se borró la base, de 0 bytes; el par de claves sigue en el equipo, ignorado por Git, hasta que el propietario decida. No están en el repositorio, pero entrarían en una imagen con `COPY . .`.

## 7. `oauth2-jwt-django-main/`

Usa django-oauth-toolkit (DOT) con PKCE obligatorio, pero **sin OIDC**: no hay `OIDC_ENABLED` ni clave de firma.

**Dos autoridades de tokens.** La API acepta a la vez JWT HS256 de SimpleJWT, firmados con `SECRET_KEY`, y tokens opacos de DOT ([settings.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/oauth2-jwt-django-main/oauth2-jwt-django-main/service_auth/service_auth/settings.py) líneas 67-68 y 93). Revocar en una no afecta a la otra. KronIAM tendrá una sola ([ADR-04](06-decisiones.md#adr-04)).

Se adopta la idea de definir un usuario propio desde la primera migración ([models.py](https://github.com/Blandskron/KronIAM/blob/9443bb166670fa20db97075c52f9b5e13b50a419/oauth2-jwt-django-main/oauth2-jwt-django-main/service_auth/users/models.py)).

## Matriz de reutilización

| Capacidad | Mejor referencia | Forma | Destino |
|---|---|---|---|
| Usuario propio desde la migración 1 | oauth2-jwt | Reescribir | E1 |
| CLI de administrador | Auth | Adaptar sin depender de PostgreSQL | E1 |
| Cifrado de secretos | Auth | Adaptar con pruebas | E1 |
| Límite de intentos atómico | Auth | Adaptar a los dos motores | E1 |
| Membresía, roles, delegación | auth-1 | Reescribir modelo, adaptar reglas | E2 y E5 |
| Contrato de acceso por endpoint | auth-1 | Adaptar | E2 |
| Auditoría | Auth y auth-1 | Reescribir | E2 |
| Proveedor OAuth/OIDC | oauth2-jwt (DOT) | Reemplazar por DOT 3.4 con OIDC | E3 |
| Login social | allauth-google-github | Usar la biblioteca | E4 |
| MFA y códigos | auth-1 | Reemplazar por `allauth.mfa` | E4 |
| Exportación y anonimización | kronlearn | Adaptar | E4 |
| Invitaciones | auth-1 | Reescribir | E5 |
| Cuentas de servicio y claves de API | auth-1 | Reescribir | E6 |
| Gateway FastAPI | identity-bridge | Excluir del producto | — |

**Regla de licencia:** hasta que exista un `LICENSE` en la raíz y el titular confirme el relicenciamiento, no se copia código de las referencias sin licencia; se reescribe a partir de la idea. De las dos MIT se conservaría el aviso.

## Reglas históricas frente a reglas del producto

Los `AGENTS.md`, `SKILL.md`, `llms.txt` y README dentro de las siete carpetas describían **otros productos**. Tenían enlaces rotos al monorepo y normas incompatibles entre sí. No aplican a KronIAM. Las reglas vigentes están en [AGENTS.md](../AGENTS.md).
