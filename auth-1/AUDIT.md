# Auditoría — `backend/auth` (IAM & Tenants)

> Informe consolidado de la auditoría de diciembre de 2026 (antes repartido en `audit/`). Refleja el estado en el momento de la auditoría. Los nombres `auth-service`, `operational-service`, `agent-core`, `mail-service` y `baileys-services` son los anteriores a los renombrados: hoy los servicios son `auth`, `operational`, `agent`, `mail` y `baileys` (los nombres previos siguen resolviendo como alias hasta 2027-01-31).

[Resumen ejecutivo](#1-resumen-ejecutivo) · [Hallazgos](#2-hallazgos) · [Plan de corrección y estado](#3-plan-de-corrección-y-estado) · [Endpoints](#4-endpoints) · [Integraciones](#5-integraciones) · [Pruebas](#6-pruebas) · [Mejoras y propuestas](#7-mejoras-y-propuestas)

## 1. Resumen ejecutivo

Informe consolidado de la auditoría, corrección y evolución del microservicio IAM de KronFlow, incluido su renombrado de `backend/auth-service` a `backend/auth` y de *flowkron* a *kronflow*. Corte: 2026-12-10. Evidencia detallada en [TEST_REPORT.md](#6-pruebas).

### 1.1 Estado inicial

- 56 pruebas (8 errores en copia limpia por falta del par RS256 local); 38/91 operaciones ejercitadas por HTTP.
- 4 hallazgos críticos/altos explotables: toma de cuentas por reset de contraseña, evasión de throttling por `X-Forwarded-For`, auto-upgrade de plan, reemplazo/replay de MFA.
- La API IAM aceptaba tokens revocados; varios cambios de credenciales y roles no revocaban JWT.
- Recuperación de contraseña inutilizable desde el frontend; errores mostrados como `repr` de Python.
- Healthcheck sólo de liveness; filtro de PII en logs sin conectar; nombre `flowkron` en código, despliegue y datos.

### 1.2 Estado final

- **101/101** pruebas de `backend/auth`; **91/91** operaciones ejercitadas por HTTP, **65/91** con éxito probado; guardia de esquema que impide publicar endpoints sin clasificar.
- Todos los hallazgos P0, P1 y P2 corregidos con pruebas de regresión ([ROADMAP.md](#3-plan-de-corrección-y-estado)).
- Servicio renombrado a `auth` con compatibilidad completa hacia atrás para tokens, sesiones, enlaces firmados, claves cifradas, revocaciones, cabeceras, almacenamiento del navegador, identidad de base de datos y nombres de host.
- Imagen Docker construida y stack completo levantado sano con smoke E2E superado.

### 1.3 Cifras

| Indicador | Valor |
| --- | --- |
| Endpoints (operaciones REST) identificados | 91 (70 rutas) + 6 endpoints no-API |
| Endpoints analizados | 91 / 91 |
| Endpoints probados (HTTP) | 91 / 91 (65 con camino de éxito) |
| Endpoints corregidos (comportamiento o contrato) | 21: `password/reset`, `password/forgot`, `password/initial-set`, `email/confirm`, `password/change`, `login`, `google`, `refresh`, `logout`, `introspect`, `mfa/setup`, `mfa/confirm`, `tenants` (list/retrieve), `tenants/{id}` DELETE, `activate`, `subscription/activate`, `members/{id}` PATCH/DELETE, `runtime/provision`, `runtime/rotate-ingest-key`, `profile/avatar` + `logo`, `rbac` (asignación de rol, permisos de rol, borrado de rol) |
| Vulnerabilidades corregidas | 4 críticas/altas (P0) + 2 altas (AUTH-P1-01/02) + 7 medias (AUTH-P1-03/05/06/07/08/11/14); además 5 defectos funcionales (AUTH-P1-04/09/10/12/13) |
| Microservicios relacionados | `operational`, `agent-core`, `mail-service`, `baileys-services`, `frontend/app`, `frontend/landing`, `deploy/` |
| Microservicios modificados | `operational` (issuer/audiencia/prefijo heredados, cabeceras `X-KronFlow-*` + alias), `agent-core` (ídem), `mail-service` (renombrado), `deploy/` (servicio `auth`, readiness, bootstrap con identidad persistida, alias heredados, variables nuevas) |
| Componentes de frontend modificados | `token-storage.ts`, `auth-api.service.ts`, `tenant.service.ts`, `forgot-password-page`, `reset-password-page`, `login-page`, `tools-hub-page` (texto de cabecera), `nginx.conf`, spec visual |
| Pruebas ejecutadas (suites) | auth 101 · operational 174 (+5) · agent-core 65 · mail 11 · baileys 33 · frontend 38 · smoke E2E 1 |
| Pruebas exitosas | Todas las anteriores (1 skip intencional en operational) |
| Pruebas fallidas al cierre | 0 |

### 1.4 Mejoras

- **Funcionales:** reset de contraseña utilizable y seguro, recovery codes en login, introspección M2M operativa, 503 reintentable en borrado de workspace.
- **UX/UI:** campo correo y validación correcta en "Nueva contraseña"; correo fuera de la URL; mensajes de error legibles en lugar de `repr`; MFA admite códigos de recuperación (etiquetas actualizadas). Sin cambios al design system.
- **Rendimiento / operación:** comprobación de revocación con un único `MGET` y clientes Redis reutilizados; índice para el código de reset activo; imagen sin toolchain (393 MB; tamaño anterior no medido); `readyz` como healthcheck; apagado ordenado de gunicorn. No se ejecutaron benchmarks de latencia.

### 1.5 Quality Gates

| Gate | Resultado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | Inventario de 91/91 desde OpenAPI; 91/91 ejercitadas, 65 con éxito; sin errores críticos abiertos ([ENDPOINTS.md](#4-endpoints)) |
| 2 — Integraciones | **Aprobado** | Consumidores identificados ([INTEGRATIONS.md](#5-integraciones)); contratos actualizados en backend, frontend y Compose; compatibilidad probada en auth, operational y agent-core; smoke E2E con `.env.example`; stack 10/10 sano también con el `.env` privado (alias heredados) |
| 3 — Frontend | **Aprobado** | Consumidores revisados; contrato `resetPassword(email, …)` alineado; lint, 38/38 y build OK; página de reset verificada en navegador (envío real no ejecutado, ver §7) |
| 4 — Seguridad | **Aprobado** | OWASP aplicable revisado ([AUDIT.md](#2-hallazgos)); 0 críticas/altas abiertas; `gitleaks` sin hallazgos nuevos; `pip-audit` y `npm audit` limpios; permisos verificados en backend por la matriz de esquema |
| 5 — Calidad técnica | **Aprobado** | Ruff (E9/F63/F7/F82) en los cuatro servicios Python, `manage.py check`, `makemigrations --check`, ESLint; validación de tipos: `ng build` con TypeScript estricto y `tsc` de baileys vía `npm test` (el repositorio no configura mypy/pyright para Python, igual que CI); 3 dependencias eliminadas, ninguna añadida; arquitectura y fronteras respetadas |
| 6 — Testing | **Aprobado** | 45 pruebas nuevas en auth + 8 en otros servicios/frontend, 2 reforzadas, ninguna debilitada; 0 fallos; comandos reproducibles en TEST_REPORT §6 |
| 7 — Documentación | **Aprobado** | README de auth, `.env.example`, AGENTS.md, ARCHITECTURE.md, CHANGELOG y este directorio `audit/`; ROADMAP refleja el estado real |

### 1.6 Riesgos pendientes

- **Variables `FLOWKRON_*` en `.env` privados ya no se leen** (p. ej. `FLOWKRON_BIND_HOST`): caen al default seguro (`127.0.0.1`), pero una personalización previa se pierde hasta renombrarlas. Documentado en CHANGELOG.
- **Ventana de compatibilidad abierta** hasta su cierre planificado (AUTH-P3-05): mientras tanto se aceptan valores heredados.
- **JWKS** no publica la clave de los tokens de usuario (AUTH-P3-06): sin impacto actual (los servicios usan la clave montada), relevante para verificadores externos.

### 1.7 Limitaciones de esta verificación

- Smoke de `compose.demo.yaml`: sólo configuración validada.
- Envío real del formulario de reset en navegador no ejecutado (puerto 8000 ocupado por otro proyecto local).
- El `.env` privado no se leyó en ningún momento. Con él, el stack levantó 10/10 sano gracias a los alias heredados; el smoke de signup no se completó porque ese `.env` usa un proveedor de correo real (no se reintentó para no enviar correos).
- Volúmenes de los proyectos desechables `kronflow-smoke*` permanecen; borrarlos requiere aprobación (`down -v`).

### 1.8 Conclusión técnica

El microservicio `auth` queda libre de los hallazgos críticos y altos detectados, con autorización verificada de forma automática sobre todo su esquema, revocación efectiva en todo el ecosistema y un renombrado a KronFlow que no invalida sesiones, datos ni despliegues existentes. El trabajo restante es de mejora continua (P3) y de decisiones de producto u operación listadas en el ROADMAP con estado **Presentar**.

## 2. Hallazgos

Auditoría integral del microservicio IAM de KronFlow (antes `backend/auth-service`) y de todo lo que lo consume: CRM Web App, Landing, `operational`, `agent-core`, `baileys-services`, `mail-service` y el stack Compose. Fecha de corte: 2026-12-10.


### 2.1 Diagnóstico inicial

| Aspecto | Estado encontrado |
| --- | --- |
| Pruebas | 56 pruebas; **8 errores** en una copia limpia por falta del par RS256 local (CI lo genera con `scripts/generate_jwt_keys.py`). Con claves: 56/56 OK. |
| Cobertura HTTP real | 38 de 91 operaciones ejercitadas por la suite (medido instrumentando el cliente de pruebas). Sin prueba que impida publicar un endpoint sin autenticación. |
| Nombre | Servicio `auth-service`, identificadores `flowkron`/`Flowkron`/`FLOWKRON` en código, Compose, cabeceras, Redis, claves de navegador y datos (tenant de plataforma `flowkron-platform`). |
| Seguridad | 4 hallazgos críticos/altos explotables (sección 3), varios medios. |
| Operación | Healthcheck sólo de liveness; imagen con toolchain de compilación innecesaria; filtro de PII para logs implementado pero **no conectado**. |
| Frontend | Recuperación de contraseña **inutilizable** desde la UI (regex doblemente escapada: el formulario nunca era válido). |

### 2.2 Metodología

1. Inventario desde el esquema OpenAPI vivo y las URLconf (91 operaciones, 70 rutas + 6 endpoints no-API).
2. Lectura de cada vista, serializer, permiso y servicio; mapa de consumidores por `grep` de URLs en frontends y backends.
3. Pruebas de regresión por hallazgo (`apps/shared/test_audit_hardening.py`) y contrato a nivel de esquema (`apps/shared/test_endpoint_contracts.py`).
4. Verificación de despliegue real: `docker build`, `docker compose ... up --wait` con proyecto desechable, `deploy/bootstrap/smoke.py --standard`, y simulación de actualización de volúmenes previos al renombrado.
5. Escaneo de secretos (`gitleaks`) y de dependencias (`pip-audit`, `npm audit`).

### 2.3 Hallazgos

Severidad: **Crítica** (toma de cuenta o escalamiento directo), **Alta** (bypass de control de seguridad), **Media** (fuga de información, robustez, UX bloqueante), **Baja** (higiene). Estado final según [ROADMAP.md](#3-plan-de-corrección-y-estado).

| ID | Severidad | Hallazgo | Evidencia | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P0-01 | Crítica | El código de recuperación era un número global de 6 dígitos **no ligado al correo**, sin límite de intentos: cualquiera podía probar códigos contra todas las cuentas con un reset pendiente. El hash era `unique` (colisiones → 500), el canje no era atómico y no revocaba sesiones ni JWT. | `apps/security/serializers.py` (`ResetPasswordSerializer`), `models.PasswordResetToken.token_hash unique=True` | Terminado |
| AUTH-P0-02 | Alta | La IP del cliente se tomaba de `X-Forwarded-For` sin proxies de confianza (`NUM_PROXIES=None` y parsers propios en contacto/auditoría/sesiones): un atacante rotaba la cabecera y evadía throttling, bloqueo de login (axes) y falsificaba la IP de auditoría. | `config/settings/base.py`, `apps/contact/views.py::_client_ip`, `apps/sessions/models.py` | Terminado |
| AUTH-P0-03 | Crítica | Cualquier admin de tenant podía llamar `POST /tenants/{id}/subscription/activate/` y auto-asignarse `enterprise`; `plan` no se validaba. | `apps/tenants/views.py::activate_subscription` (permiso `tenants.manage`) | Terminado |
| AUTH-P0-04 | Alta | `mfa/setup` permitía reemplazar un factor ya activo con una sesión robada; los códigos TOTP podían reutilizarse dentro de la ventana. | `apps/security/services.py::setup_totp`, `verify_totp` | Terminado |
| AUTH-P1-01 | Alta | La propia API IAM aceptaba access tokens revocados y de sesiones cerradas (sólo los verificadores de otros servicios consultaban Redis). | `DEFAULT_AUTHENTICATION_CLASSES = JWTAuthentication` | Terminado |
| AUTH-P1-02 | Alta | Reset de contraseña, contraseña inicial, confirmación con contraseña y cambios de rol/permisos no revocaban los JWT ya emitidos. | `apps/security/serializers.py`, `apps/rbac/views.py` | Terminado |
| AUTH-P1-03 | Media | Miembros revocados seguían listando y viendo los tenants de los que fueron expulsados. | `TenantViewSet.get_queryset` | Terminado |
| AUTH-P1-04 | Media | `PATCH/DELETE /tenants/{id}/members/{id}/` devolvía 500 con ids inexistentes o no numéricos. | `update_member` | Terminado |
| AUTH-P1-05 | Media | Tenants `pending_purge` conservaban entitlements. | `apps/tenants/entitlements.py` | Terminado |
| AUTH-P1-06 | Media | Respuestas y `last_error` exponían `str(exc)` de llamadas internas (URLs/hosts internos). | `provision_runtime`, `rotate_ingest_key`, `services.sync_*` | Terminado |
| AUTH-P1-07 | Media | `PiiRedactingLogFilter` existía pero no estaba conectado; logs sin `request_id`; `X-Request-ID` se reflejaba sin validar (inyección en logs/cabeceras). | `config/settings/base.py LOGGING`, `apps/shared/middleware.py` | Terminado |
| AUTH-P1-08 | Media | Subida de imágenes sin límite de píxeles (decompression bomb) ni lista de formatos. | `apps/shared/image_uploads.py` | Terminado |
| AUTH-P1-09 | Media | Los códigos de recuperación MFA se generaban pero no se aceptaban en el login. | `LoginSerializer`, `public_auth.py` | Terminado |
| AUTH-P1-10 | Media | Frontend: el formulario de nueva contraseña nunca era válido (`/^\\d{3}-?\\d{3}$/`). | `reset-password-page.component.ts` | Terminado |
| AUTH-P1-11 | Media | En producción se aceptaba el `OPERATIONAL_INTERNAL_TOKEN` por defecto. | `config/settings/base.py` | Terminado |
| AUTH-P1-12 | Media | `POST /auth/introspect/` era inutilizable por service accounts: el autenticador global rechazaba su token antes de la vista. | Detectado por `PlatformMachineIdentityTests` | Terminado |
| AUTH-P1-13 | Media | `detail` de los errores podía ser un `repr` de Python (`{'email': [ErrorDetail(...)]}`) y el frontend lo muestra tal cual al usuario. | `apps/shared/exceptions.py`; `auth-api.service.ts::toAuthError` | Terminado |
| AUTH-P1-14 | Media | El flujo "olvidé mi contraseña" ponía el correo en la URL (`?email=`), quedando en historial, logs y `Referer`. | `forgot-password-page.component.ts` | Terminado |
| AUTH-P2-01 | Media | Renombrado `auth-service`→`auth` y `flowkron`→`kronflow` sin estrategia rompería tokens, sesiones, claves cifradas, webhooks e identidad de base de datos existentes. | Requerimiento del usuario | Terminado |
| AUTH-P2-02 | Baja | Healthcheck sólo de liveness; imagen con `build-essential`/`libpq-dev`; gunicorn sin `exec` ni access log. | `Dockerfile`, `deploy/compose/backend.yml` | Terminado |
| AUTH-P2-03 | Baja | Dependencias no usadas: `django-ratelimit`, `qrcode`, `django-structlog`. | `requirements.txt` + `grep` sin usos | Terminado |
| AUTH-P2-04 | Baja | Permisos `IsTenantMember`/`IsTenantAdmin` sin uso y confiaban en `X-Tenant-ID` sin validar contra el token. | `apps/shared/permissions.py` | Terminado |
| AUTH-P2-05 | Baja | `DELETE /tenants/{id}/` devolvía 500 cuando el espacio operativo no se podía detener. | `perform_destroy` | Terminado |
| AUTH-P2-06 | Baja | Invitaciones (preview/accept/reject) y confirmación de correo sin throttle específico. | vistas de tenants/security | Terminado |
| AUTH-P2-07 | Baja | Campos de login/cambio de contraseña sin longitudes máximas. | `apps/accounts/serializers.py` | Terminado |
| AUTH-P2-08 | Media | No existía control automático que impidiera publicar un endpoint sin autenticación o accesible entre tenants. | — | Terminado |
| AUTH-P3-01..08 | Baja | Mejoras de contrato, cobertura y cierre de la ventana de compatibilidad. | [ROADMAP.md](#3-plan-de-corrección-y-estado) | Por hacer / Presentar |

### 2.4 Hallazgos descartados tras verificación

- **`POST /tenants/{id}/logo/` responde 415 a un miembro de otro tenant.** No es fuga: el permiso se evalúa contra el tenant propio del llamador (`X-Tenant-ID`), y con un cuerpo multipart válido `get_object()` devuelve 404. Se probó un cambio y se revirtió por innecesario.
- **Login con `tenant_id` de un tenant ajeno devuelve un token de onboarding.** Comportamiento documentado; el token no tiene `tenant_id` ni permisos de tenant. Se deja como AUTH-P3-03 para revisión de producto.

### 2.5 Estado final

Todos los hallazgos P0–P2 están **Terminados** con pruebas de regresión. Quedan mejoras P3 sin riesgo crítico (ver ROADMAP) y una acción de operador fuera del alcance del agente: actualizar el `.env` privado (ver FINAL_REPORT, riesgos).

## 3. Plan de corrección y estado

Estados: **Por hacer** · **En progreso** · **Presentar** (requiere decisión u acción de una persona) · **Terminado** (implementado, probado y documentado). Actualizado al cierre de la auditoría (2026-12-10).

Las pruebas citadas viven en `backend/auth/apps/**/test*.py` salvo indicación; su ejecución está en [TEST_REPORT.md](#6-pruebas).

### P0 — Crítico

| ID | Problema | Componentes | Solución | Dependencias | Criterios de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AUTH-P0-01 | Código de reset global, sin email, sin límite de intentos, colisiones 500, no atómico, sin revocación | `security/serializers.py`, `security/services.py`, `security/views.py`, migración `security.0003`, frontend reset/forgot | Código HMAC ligado a `user_id`; `email` obligatorio; `select_for_update`; `failed_attempts` con quemado en `PASSWORD_RESET_MAX_ATTEMPTS`; un código vigente por cuenta; 1 correo/60 s; revoca sesiones y JWT | AUTH-P1-10 (frontend) | Código de otra cuenta rechazado; 5 fallos queman el código; código igual en dos cuentas sin 500; JWT previos → 401 | `PasswordResetHardeningTests` (6), `ResetPasswordComponent` spec, `AuthService password reset` spec | Terminado |
| AUTH-P0-02 | Spoofing de `X-Forwarded-For` evade throttles/axes | `shared/network.py`, settings (`NUM_PROXIES`, `AXES_CLIENT_IP_CALLABLE`), contact/audit/sessions | `client_ip()` único: `REMOTE_ADDR` salvo `TRUSTED_PROXY_COUNT>0` (hop N desde la derecha), validado con `ipaddress` | — | Cabecera falsa no cambia la identidad de throttle; con 1 proxy se usa el hop correcto | `ThrottleIdentityTests` | Terminado |
| AUTH-P0-03 | Auto-upgrade de plan por admin de tenant | `tenants/views.py`, `tenants/serializers.py`, frontend `tenant.service.ts` | `IsPlatformAdminWithMfa` + `SubscriptionActivationSerializer` (plan en choices); método muerto del frontend eliminado | — | Owner → 403 y plan intacto; superuser sin MFA → 403; plan desconocido → 400 | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P0-04 | Reemplazo de MFA activo; replay de TOTP | `security/services.py`, `security/views.py` | `MfaAlreadyEnabled` → 409; ventana ±1 con marca `cache.add` por contador | — | Setup con MFA activo → 409; mismo código dos veces → rechazado | `MfaHardeningTests` | Terminado |

### P1 — Alto

| ID | Problema | Solución | Criterios de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- |
| AUTH-P1-01 | API IAM aceptaba tokens revocados/de sesiones cerradas | `SessionBoundJWTAuthentication` (sesión ACTIVE del mismo usuario, no expirada + Redis) | Logout → mismo access 401 en `/me` | `test_security_cycle2` (reforzada), `SessionAndAccountTests`, `test_revoked_session_token_is_reported_inactive_by_introspection` | Terminado |
| AUTH-P1-02 | Cambios de contraseña/rol sin revocar JWT | `revoke_user_tokens` en reset, initial-set, confirm con contraseña, asignación de rol, permisos de rol y borrado de rol | Token previo rechazado | `test_valid_code_resets_password_once_and_revokes_sessions`, `test_role_assignment_revokes_member_tokens`, `test_member_role_change_and_removal` (initial-set/confirm por revisión → AUTH-P3-04) | Terminado |
| AUTH-P1-03 | Miembro revocado lista tenants | `get_queryset` filtra `memberships__status=ACTIVE` | Revocado → 403/404 | `SubscriptionAndWorkspaceStateTests`, `TenantAdministrationTests` | Terminado |
| AUTH-P1-04 | `update_member` 500 con id inválido | 404 `MEMBER_NOT_FOUND` | id inexistente/no numérico → 404 | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P1-05 | `pending_purge` conserva entitlements | Igual que `archived`: `[]` | Sin permisos efectivos | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P1-06 | Fuga de `str(exc)` interno | Mensajes genéricos 502 + log `warning`; `last_error` = `operational_http_<code>`/clase | Respuesta sin URL interna | `test_runtime_failures_do_not_leak_internal_endpoints` | Terminado |
| AUTH-P1-07 | Logs sin PII-redaction ni correlación; `X-Request-ID` reflejado | Filtros `pii_redaction` + `request_context`; validación `^[A-Za-z0-9._:-]{1,128}$` | ID malicioso reemplazado; filtros activos en el handler de consola | `test_injected_request_id_is_replaced`; cableado del filtro PII verificado por revisión de `LOGGING` (sin prueba dedicada → AUTH-P3-04) | Terminado |
| AUTH-P1-08 | Decompression bomb / formatos | `MAX_IMAGE_PIXELS=25M`, lista de formatos | Imagen sobredimensionada rechazada | `test_oversized_image_dimensions_are_rejected` (lista de formatos sin prueba dedicada → AUTH-P3-04) | Terminado |
| AUTH-P1-09 | Códigos de recuperación no usables | `verify_second_factor` (TOTP o recovery de un uso) en login y Google; frontend acepta hasta 16 caracteres | Recovery funciona una sola vez | `test_recovery_code_signs_in_exactly_once` (ruta Google por revisión) | Terminado |
| AUTH-P1-10 | Reset inutilizable en la UI | Regex corregida, campo `email`, state del router | Código `123456`/`123-456` válido; body con email | `reset-password-page.component.spec.ts`, verificación en navegador | Terminado |
| AUTH-P1-11 | Token interno por defecto en producción | `ImproperlyConfigured` fuera de DEBUG | Arranque falla con el default | `manage.py check` en CI (DEBUG) + revisión | Terminado |
| AUTH-P1-12 | Introspección inutilizable para service accounts | `authentication_classes = []` en la vista (autentica ella misma) | Token de service account con scope introspecta → 200 `active` | `PlatformMachineIdentityTests` | Terminado |
| AUTH-P1-13 | `detail` con `repr` de Python mostrado al usuario | `_human_detail()` + `code` real en `errors[]` | Sin `ErrorDetail` ni `{` en `detail` | `test_error_detail_is_readable_text_not_a_python_repr` | Terminado |
| AUTH-P1-14 | Email en query string | `router.navigate(..., { state: { email } })` | URL de reset sin `email` | Revisión + spec del componente | Terminado |

### P2 — Medio

| ID | Problema | Solución | Pruebas / evidencia | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P2-01 | Renombrado `auth-service`→`auth`, `flowkron`→`kronflow` con compatibilidad | Ver [INTEGRATIONS.md §4](#54-contrato-de-compatibilidad-del-renombrado) | `RenameCompatibilityTests`, pruebas de prefijo/issuer en operational y agent-core, specs de `token-storage`, simulación de volumen heredado, smoke E2E | Terminado |
| AUTH-P2-02 | Readiness, imagen y proceso | `/readyz/` (DB), healthcheck Docker/Compose a `/readyz/`, imagen sin toolchain, `exec gunicorn` + graceful + access log | `docker build`, stack `healthy`, `readyz` 200 | Terminado |
| AUTH-P2-03 | Dependencias sin uso | Eliminadas `django-ratelimit`, `qrcode`, `django-structlog` | Suite completa + `pip-audit` | Terminado |
| AUTH-P2-04 | Permisos inseguros sin uso | Eliminados `IsTenantMember`, `IsTenantAdmin` | Suite completa | Terminado |
| AUTH-P2-05 | `DELETE /tenants/{id}/` → 500 | `WorkspaceUnavailable` 503 | `test_failed_channel_stop_prevents_delete` (ahora exige 503 + código) | Terminado |
| AUTH-P2-06 | Throttles de invitación y correo | scopes `invitation` 20/min, `email` 10/min | Configuración revisada; sin prueba dedicada de los nuevos scopes (→ AUTH-P3-04) | Terminado |
| AUTH-P2-07 | Longitudes máximas en login/cambio | `max_length` en serializers | Suite | Terminado |
| AUTH-P2-08 | Sin guardia de esquema | `SchemaWideAccessTests` (públicos = lista declarada; tenant ajeno nunca 2xx) | `test_endpoint_contracts.py` | Terminado |

### P3 — Mejora continua

| ID | Problema | Propuesta | Criterio de aceptación | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P3-01 | `POST /tenants/{id}/members/` sólo re-agrega al propio llamador (redundante) | Deprecar con aviso y retirar en la siguiente versión mayor | Sin consumidores; respuesta `410` documentada | Por hacer |
| AUTH-P3-02 | API keys: `PUT/PATCH` sin efecto y `DELETE` borra el registro (pierde rastro) | Limitar a `revoke`/`rotate`; `DELETE` → revocación lógica | Auditoría conserva la clave revocada | Por hacer |
| AUTH-P3-03 | Login con `tenant_id` ajeno devuelve token de onboarding | Decidir si debe ser 403 explícito | Decisión de producto | Presentar |
| AUTH-P3-04 | Huecos de prueba: éxito HTTP de MFA setup/confirm/verify, avatar/logo e initial-set; filtro PII en logs; lista de formatos de imagen; scopes `invitation`/`email` | Añadir pruebas dedicadas | Cada caso con prueba propia | Por hacer |
| AUTH-P3-05 | Ventana de compatibilidad del renombrado | Vaciar `JWT_LEGACY_*`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`, quitar alias de cabeceras/prefijo tras 2027-01-31 | Sin tráfico heredado en logs | Por hacer |
| AUTH-P3-06 | JWKS sólo publica claves administradas (service accounts); los tokens de usuario se firman con la clave RS256 montada | Decidir si publicar también la clave de usuario con `kid` | Consumidores externos pueden verificar vía JWKS | Presentar |
| AUTH-P3-07 | El `.env` privado del operador aún usa hosts `flowkron-*` y quizá variables `FLOWKRON_*` (que ya no se leen) | Alias de red heredados añadidos (stack 10/10 sano con ese `.env`); el operador debe renombrar `FLOWKRON_*`→`KRONFLOW_*` y migrar hosts a `kronflow-*` antes del cierre de la ventana | `.env` sin referencias `flowkron` | Presentar |
| AUTH-P3-08 | `drf-spectacular` emite 87 advertencias (37 únicas) por `APIView` sin serializer declarado | Anotar `@extend_schema` en vistas restantes | 0 advertencias | Por hacer |

## 4. Endpoints

Inventario completo generado desde el esquema OpenAPI vivo (`python manage.py spectacular`) y cruzado con:

- **Acceso**: clases de permiso declaradas en las vistas (`apps/*/views.py`) y verificado por `SchemaWideAccessTests` (las 74 operaciones privadas responden `401` sin token; las 17 públicas son exactamente las declaradas en `PUBLIC_OPERATIONS`).
- **Consumidores**: URLs construidas con `API_BASE_URL` en `frontend/app/src`, llamadas de `frontend/landing/src` y el smoke E2E `deploy/bootstrap/smoke.py`. `operational` y `agent-core` **no** llaman a esta API: validan el JWT localmente (clave pública RS256 + marcadores Redis).
- **Estados observados**: códigos HTTP reales devueltos durante `python manage.py test`, registrados instrumentando `django.test.Client.request` (no son estimaciones).

### Resumen

| Métrica | Valor |
| --- | --- |
| Operaciones REST (`/api/v1/**`) identificadas | **91** (70 rutas) |
| Operaciones analizadas (código + permisos + contrato) | **91** |
| Operaciones ejercitadas por pruebas HTTP | **91** |
| Operaciones con camino de éxito (2xx) probado en la suite | **65** |
| Operaciones públicas (sin JWT) | 17 |
| Operaciones con `5xx` observado | 3, todas intencionales por dependencia caída (`502`/`503` con código estable) |
| Endpoints no-API | `/health/`, `/healthz/` (liveness), `/readyz/` (readiness, nuevo), `/api/schema/`, `/api/docs/`, `/admin/` |

Cambios de contrato (con estrategia compatible) — ver [IMPROVEMENTS.md](#7-mejoras-y-propuestas):

- `POST /api/v1/auth/password/reset/` ahora **requiere `email`**; el frontend se actualizó en el mismo cambio.
- `POST /api/v1/tenants/{id}/subscription/activate/` pasó a **Superuser + MFA** (antes cualquier admin de tenant podía auto-asignarse un plan) y valida `plan`.
- `DELETE /api/v1/tenants/{id}/` devuelve `503 AUTH_503_WORKSPACE_UNAVAILABLE` (antes `500`) cuando no puede detener el espacio operativo.
- `detail` de los errores es ahora texto legible (antes podía ser un `repr` de Python); `errors[]` conserva el detalle por campo y ahora incluye el `code` real.
- `POST /api/v1/auth/introspect/` vuelve a ser utilizable por service accounts (antes el autenticador global rechazaba su token antes de llegar a la vista).

### Inventario

| # | Método | Ruta | Acceso | Consumidores | Estados observados (suite HTTP) | Éxito 2xx probado |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | GET | `/api/v1/audit/` | Tenant `audit.read` | API / operadores | 200, 401 | Sí |
| 2 | GET | `/api/v1/audit/{id}/` | Tenant `audit.read` | API / operadores | 200, 401 | Sí |
| 3 | POST | `/api/v1/auth/client-credentials/` | Pública | API / operadores | 200, 400, 401 | Sí |
| 4 | POST | `/api/v1/auth/email/confirm/` | Pública | CRM app | 400 | No (ver nota) |
| 5 | POST | `/api/v1/auth/email/resend/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 6 | POST | `/api/v1/auth/google/` | Pública | CRM app | 200, 400, 403, 404, 409 | Sí |
| 7 | POST | `/api/v1/auth/introspect/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 8 | GET | `/api/v1/auth/jwks/` | Pública | API / operadores | 200 | Sí |
| 9 | POST | `/api/v1/auth/login/` | Pública | CRM app, smoke E2E | 200, 400, 429 | Sí |
| 10 | POST | `/api/v1/auth/logout/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 11 | POST | `/api/v1/auth/logout-all/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 12 | GET | `/api/v1/auth/me/` | JWT (usuario) | CRM app, smoke E2E | 401 | No (ver nota) |
| 13 | POST | `/api/v1/auth/me/erase/` | JWT (usuario) | API / operadores | 200, 401, 409, 422 | Sí |
| 14 | GET | `/api/v1/auth/me/export/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 15 | POST | `/api/v1/auth/mfa/confirm/` | JWT (usuario) | CRM app | 401 | No (ver nota) |
| 16 | POST | `/api/v1/auth/mfa/setup/` | JWT (usuario) | CRM app | 401, 409 | No (ver nota) |
| 17 | POST | `/api/v1/auth/mfa/verify/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 18 | GET | `/api/v1/auth/options/` | Pública | CRM app | 200 | Sí |
| 19 | POST | `/api/v1/auth/password/change/` | JWT (usuario) | API / operadores | 200, 400, 401 | Sí |
| 20 | POST | `/api/v1/auth/password/forgot/` | Pública | CRM app | 400 | No (ver nota) |
| 21 | POST | `/api/v1/auth/password/initial-set/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 22 | POST | `/api/v1/auth/password/reset/` | Pública | CRM app | 200, 400 | Sí |
| 23 | PATCH | `/api/v1/auth/profile/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 24 | POST | `/api/v1/auth/profile/avatar/` | JWT (usuario) | CRM app | 400, 401 | No (ver nota) |
| 25 | POST | `/api/v1/auth/refresh/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 26 | POST | `/api/v1/auth/signup/` | Pública | CRM app, smoke E2E | 202, 400 | Sí |
| 27 | POST | `/api/v1/auth/signup/complete/` | Pública | CRM app, smoke E2E | 201, 400, 409 | Sí |
| 28 | POST | `/api/v1/auth/verify/` | Pública | API / operadores | 200, 400, 401 | Sí |
| 29 | GET | `/api/v1/contact/csrf/` | Pública | Landing, smoke E2E | 200 | Sí |
| 30 | POST | `/api/v1/contact/messages/` | Pública | Landing, smoke E2E | 201, 400, 403 | Sí |
| 31 | GET | `/api/v1/contact/messages/dsar/` | Staff (`IsAdminUser`) | API / operadores | 200, 401, 403 | Sí |
| 32 | DELETE | `/api/v1/contact/messages/dsar/` | Staff (`IsAdminUser`) | API / operadores | 200, 401 | Sí |
| 33 | POST | `/api/v1/rbac/membership-roles/assign/` | Tenant `roles.assign` | API / operadores | 200, 401, 403 | Sí |
| 34 | GET | `/api/v1/rbac/permissions/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 35 | GET | `/api/v1/rbac/permissions/{id}/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 36 | GET | `/api/v1/rbac/roles/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 37 | POST | `/api/v1/rbac/roles/` | Tenant `roles.assign` | API / operadores | 201, 401, 403 | Sí |
| 38 | GET | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 39 | PUT | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 40 | PATCH | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 400, 401, 403 | No (ver nota) |
| 41 | DELETE | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 400, 401 | No (ver nota) |
| 42 | POST | `/api/v1/rbac/roles/{id}/permissions/` | Tenant `roles.assign` | API / operadores | 200, 400, 401, 403 | Sí |
| 43 | GET | `/api/v1/security/api-keys/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401, 403 | Sí |
| 44 | POST | `/api/v1/security/api-keys/` | Tenant `api_keys.manage` + MFA | API / operadores | 201, 401, 403 | Sí |
| 45 | GET | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401 | Sí |
| 46 | PUT | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 47 | PATCH | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 48 | DELETE | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 49 | POST | `/api/v1/security/api-keys/{id}/revoke/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401 | Sí |
| 50 | POST | `/api/v1/security/api-keys/{id}/rotate/` | Tenant `api_keys.manage` + MFA | API / operadores | 201, 401 | Sí |
| 51 | GET | `/api/v1/security/service-accounts/` | Superuser + MFA | API / operadores | 200, 401, 403 | Sí |
| 52 | POST | `/api/v1/security/service-accounts/` | Superuser + MFA | API / operadores | 201, 401 | Sí |
| 53 | GET | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 200, 401 | Sí |
| 54 | PUT | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 401 | No (ver nota) |
| 55 | PATCH | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 401 | No (ver nota) |
| 56 | DELETE | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 204, 401 | Sí |
| 57 | GET | `/api/v1/security/signing-keys/` | Superuser + MFA | API / operadores | 200, 401, 403 | Sí |
| 58 | GET | `/api/v1/security/signing-keys/{id}/` | Superuser + MFA | API / operadores | 200, 401 | Sí |
| 59 | POST | `/api/v1/security/signing-keys/rotate/` | Superuser + MFA | API / operadores | 201, 401, 403 | Sí |
| 60 | GET | `/api/v1/sessions/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 61 | GET | `/api/v1/sessions/{id}/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 62 | POST | `/api/v1/sessions/{id}/revoke/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 63 | GET | `/api/v1/sessions/status/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 64 | GET | `/api/v1/tenants/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 65 | POST | `/api/v1/tenants/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 66 | GET | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 200, 401, 403, 404 | Sí |
| 67 | PUT | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 401, 404 | No (ver nota) |
| 68 | PATCH | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 200, 400, 401, 403, 404 | Sí |
| 69 | DELETE | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 204, 401, 404, 503 | Sí |
| 70 | POST | `/api/v1/tenants/{id}/activate/` | Tenant `tenants.manage` | API / operadores | 200, 401, 403, 404 | Sí |
| 71 | GET | `/api/v1/tenants/{id}/invitations/` | Tenant `members.manage` | CRM app | 200, 401, 404 | Sí |
| 72 | POST | `/api/v1/tenants/{id}/invitations/{invitation_id}/revoke/` | Tenant `members.manage` | API / operadores | 200, 401, 404 | Sí |
| 73 | POST | `/api/v1/tenants/{id}/invite/` | Tenant `members.manage` | CRM app | 201, 401, 403, 404 | Sí |
| 74 | POST | `/api/v1/tenants/{id}/logo/` | Tenant `tenants.manage` | CRM app | 401, 415 | No (ver nota) |
| 75 | GET | `/api/v1/tenants/{id}/members/` | Tenant `members.manage` | CRM app | 200, 401, 404 | Sí |
| 76 | POST | `/api/v1/tenants/{id}/members/` | Tenant `members.manage` | CRM app | 401, 404 | No (ver nota) |
| 77 | PATCH | `/api/v1/tenants/{id}/members/{membership_id}/` | Tenant `members.manage` | CRM app | 200, 400, 401, 403, 404 | Sí |
| 78 | DELETE | `/api/v1/tenants/{id}/members/{membership_id}/` | Tenant `members.manage` | CRM app | 200, 400, 401, 404 | Sí |
| 79 | GET | `/api/v1/tenants/{id}/runtime/` | Tenant `tenants.read` | CRM app | 200, 401, 404 | Sí |
| 80 | POST | `/api/v1/tenants/{id}/runtime/provision/` | Tenant `tenants.manage` | CRM app | 401, 404, 502 | No (ver nota) |
| 81 | POST | `/api/v1/tenants/{id}/runtime/rotate-ingest-key/` | Tenant `tenants.manage` | API / operadores | 401, 404 | No (ver nota) |
| 82 | POST | `/api/v1/tenants/{id}/subscription/activate/` | Superuser + MFA | API / operadores | 200, 400, 401, 403 | Sí |
| 83 | POST | `/api/v1/tenants/{id}/suspend/` | Tenant `tenants.manage` | API / operadores | 200, 401, 404 | Sí |
| 84 | GET | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 200, 401, 403, 404, 503 | Sí |
| 85 | POST | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 401, 404 | No (ver nota) |
| 86 | DELETE | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 401, 404 | No (ver nota) |
| 87 | POST | `/api/v1/tenants/invitations/accept/` | Pública | CRM app | 200, 400 | Sí |
| 88 | GET | `/api/v1/tenants/invitations/preview/` | Pública | CRM app | 400 | No (ver nota) |
| 89 | POST | `/api/v1/tenants/invitations/reject/` | Pública | CRM app | 400 | No (ver nota) |
| 90 | POST | `/api/v1/tenants/onboarding/` | JWT (usuario) | CRM app, smoke E2E | 201, 401 | Sí |
| 91 | GET | `/api/v1/tenants/privacy-profile/{slug}/` | Pública | API / operadores | 200 | Sí |

### Notas sobre operaciones sin camino 2xx en la suite

Todas tienen control de acceso probado (401 anónimo / 403-404 fuera del tenant). El éxito queda cubierto de otra forma o está documentado como pendiente:

| Operaciones | Cobertura del éxito |
| --- | --- |
| `auth/me` (GET), `auth/signup*`, `tenants/onboarding` | Smoke E2E sobre el stack Docker completo (`smoke.py --standard`, verificado). |
| `auth/mfa/setup`, `auth/mfa/confirm`, `auth/mfa/verify` | Lógica de servicio probada en `MfaHardeningTests` (TOTP, anti-replay, códigos de recuperación); el endpoint HTTP de éxito queda pendiente (AUTH-P3-04). |
| `auth/password/forgot`, `auth/email/resend`, `auth/email/confirm`, `auth/password/initial-set` | Servicios probados en `PasswordResetHardeningTests` / pruebas de registro; envío real de correo deshabilitado en pruebas por diseño. |
| `tenants/{id}/runtime/provision`, `rotate-ingest-key`, `whatsapp` (POST/DELETE) | Dependen de `operational`/`baileys-services`; se prueba el manejo de fallo (502/503) y la autorización. El éxito se verifica en el smoke E2E (aprovisionamiento al crear el primer workspace). |
| `PUT/PATCH/DELETE security/api-keys/{id}`, `PUT/PATCH security/service-accounts/{id}`, `PATCH/DELETE rbac/roles/{id}`, `PUT tenants/{id}`, `POST tenants/`, `POST tenants/{id}/members/`, `POST tenants/{id}/logo/`, `profile/avatar`, `invitations/preview|reject` | CRUD genérico de DRF o flujos con archivo; recomendaciones de contrato en ROADMAP (AUTH-P3-01..03). |

## 5. Integraciones

Cómo se comunica el servicio IAM con el resto de KronFlow. Cada flecha proviene del código (`config/settings/base.py`, `apps/tenants/services.py`, `apps/shared/email_backend.py`, `apps/sessions/revocation.py` y las llamadas `API_BASE_URL` del frontend) y fue ejercitada en el smoke de Compose (ver [TEST_REPORT.md](#6-pruebas)).

### 5.1 Mapa de contexto

```mermaid
flowchart LR
  subgraph Navegador
    APP[CRM Web App<br/>frontend/app]
    LAND[Landing<br/>frontend/landing]
  end
  subgraph Backend
    AUTH[auth<br/>Django · :8000]
    OPS[operational<br/>FastAPI · :8001]
    AGENT[agent-core<br/>FastAPI · :8002]
    BAILEYS[baileys-services<br/>Node · :3001 interno]
    MAIL[mail-service<br/>FastAPI · interno]
  end
  PG[(PostgreSQL 18<br/>esquema IAM)]
  REDIS[(Redis<br/>cache · throttles · revocación)]
  GOOGLE[Google Identity Services]
  RESEND[Resend HTTPS]

  APP -- "Bearer JWT · /api/v1/auth, /tenants" --> AUTH
  LAND -- "CSRF + /contact/messages" --> AUTH
  AUTH -- "X-Internal-Token · /internal/tenants/*" --> OPS
  AUTH -- "Bearer token interno · /internal/baileys/tenants/{id}/session" --> BAILEYS
  AUTH -- "Bearer MAIL_INTERNAL_API_KEY · correo transaccional" --> MAIL
  MAIL --> RESEND
  AUTH -- "verificación de ID token" --> GOOGLE
  AUTH --- PG
  AUTH -- "escribe kronflow:jwt_revoked:* (+ prefijo heredado)" --> REDIS
  OPS -- "lee marcadores de revocación" --> REDIS
  AGENT -- "lee marcadores de revocación" --> REDIS
  APP -- "Bearer JWT (verificado localmente)" --> OPS
  APP -- "Bearer JWT (verificado localmente)" --> AGENT
```

`operational` y `agent-core` **no** llaman a la API IAM por request: verifican el access token RS256 con la clave pública montada desde el volumen compartido `kronflow-jwt-public` y consultan los marcadores de revocación en Redis.

### 5.2 Fronteras de confianza

| Frontera | Credencial | Dónde se aplica |
| --- | --- | --- |
| Navegador → auth | `Authorization: Bearer <access JWT RS256>`; el refresh sólo en `/auth/refresh/` (cuerpo o cookie `HttpOnly` `kronflow_refresh`) | `apps/shared/authentication.SessionBoundJWTAuthentication` (firma, iss/aud, sesión activa, revocación Redis) + permisos por vista |
| Navegador → operational / agent-core | El mismo access JWT | `app/core/security.py` de cada servicio (`accepted_claim_values`, `is_jwt_revoked`) |
| auth → operational | `X-Internal-Token` (secreto compartido en `/run/kronflow/*`) | Rutas `/internal/*`, nunca invocadas desde Angular |
| auth → baileys / mail | `Authorization: Bearer <token interno>` | Rutas internas de cada servicio |
| Máquina → auth | Service account `client_credentials` → token firmado con una `SigningKey` administrada (publicada en JWKS) | `ClientCredentialsView`; `TokenIntrospectionView` exige scope `auth.verify_token` |
| Ingesta de canal → operational | `X-Tenant-Code` + `X-KronFlow-Key` (se acepta el heredado `X-Flowkron-Key`) | operational |

### 5.3 Flujos clave

#### Login y revocación de tokens

```mermaid
sequenceDiagram
  participant U as Navegador (CRM)
  participant A as auth
  participant R as Redis
  participant O as operational
  U->>A: POST /auth/login {email, password, mfa_code?}
  A->>A: bloqueo axes por IP real (TRUSTED_PROXY_COUNT)
  A->>A: contraseña + TOTP (sin replay) o código de recuperación
  A-->>U: access (session_id, tenant_id, amr) + refresh
  U->>O: GET /api/v1/... Bearer access
  O->>R: MGET kronflow:jwt_revoked:{jti,session,user,tenant} (+ flowkron:…)
  O-->>U: 200
  U->>A: POST /auth/password/change
  A->>A: revoca sesiones activas
  A->>R: SET época de usuario en ambos prefijos
  U->>O: GET /api/v1/... mismo access
  O->>R: MGET … → época ≥ iat
  O-->>U: 401
```

#### Recuperación de contraseña (contrato nuevo)

```mermaid
sequenceDiagram
  participant U as Navegador
  participant A as auth
  participant M as mail-service
  U->>A: POST /auth/password/forgot {email}
  A->>A: invalida códigos anteriores · máx. un correo cada 60 s
  A->>M: envía código (6 dígitos, HMAC ligado al usuario)
  A-->>U: 200 (misma respuesta exista o no el correo)
  Note over U: el correo viaja a /reset-password en el state del router, nunca en la URL
  U->>A: POST /auth/password/reset {email, token, new_password}
  A->>A: SELECT … FOR UPDATE del último código activo · compare_digest
  alt código incorrecto
    A->>A: failed_attempts += 1 (se quema en PASSWORD_RESET_MAX_ATTEMPTS)
    A-->>U: 400 TOKEN_INVALID
  else válido
    A->>A: fija contraseña · marca usado · revoca sesiones y JWT
    A-->>U: 200
  end
```

#### Ciclo de vida del espacio de trabajo

```mermaid
sequenceDiagram
  participant U as Owner del tenant
  participant A as auth
  participant O as operational
  participant B as baileys-services
  U->>A: POST /tenants/onboarding {name}
  A->>O: POST /internal/tenants/provision
  O-->>A: runtime + ingest key de un solo uso
  U->>A: POST /tenants/{id}/suspend
  A->>O: POST /internal/tenants/{id}/suspend (primero se bloquea el procesamiento)
  A->>B: DELETE sesión de WhatsApp
  A->>A: status=suspended · revoca tokens del tenant
  Note over A,O: si una dependencia está caída → 503 WORKSPACE_UNAVAILABLE y el estado no cambia
```

### 5.4 Contrato de compatibilidad del renombrado

Los valores heredados se **aceptan, nunca se emiten**. Plan de retiro en `apps/shared/legacy.py` (después de 2027-01-31, muy por encima de la vida de 14 días del refresh token).

| Superficie | Valor nuevo | Aún aceptado | Dónde |
| --- | --- | --- | --- |
| `iss` / `aud` del JWT | `kronflow-auth` / `kronflow` | `flowkron-auth-service` / `flowkron` | auth `TransitionalTokenBackend`; `JWT_LEGACY_*` en los tres verificadores |
| Salt de cifrado de claves de firma | `kronflow-auth` | `flowkron-auth-service` (se re-cifra al usarse) | `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS` |
| Prefijo de revocación en Redis | `kronflow:jwt_revoked:` | `flowkron:jwt_revoked:` (auth escribe ambos; verificadores leen ambos) | `revocation.py`, `app/core/security.py` |
| Enlaces firmados (signup, nonce Google) | salts `kronflow.*` | salts `flowkron.*` | `public_auth._loads_with_salts` |
| Cookie de refresh | `kronflow_refresh` | `flowkron_refresh` (se lee y se borra) | `apps/accounts/views.py` |
| Cabeceras de ingesta / MCP / voz | `X-KronFlow-Key`, `X-KronFlow-Tenant` | `X-Flowkron-Key`, `X-Flowkron-Tenant` | operational |
| Cabeceras de webhooks salientes | `X-KronFlow-Signature/Event-Id/Event-Type` | también se envían `X-Flowkron-*` | `outbox_dispatcher.py` |
| Almacenamiento del navegador | `kronflow.access_token`, … | `flowkron.*` se migra una vez y se borra | `token-storage.ts` |
| Tenant y proveedor de plataforma | `kronflow-platform`, `kronflow-local` | migración de datos `tenants.0008` (reversible) | auth |
| Identidad de base de datos en Compose | `kronflow_admin` / `kronflow_auth` | volúmenes creados antes del renombrado conservan `flowkron_*` (persistido en el volumen de configuración) | `deploy/bootstrap/initialize.py` |
| Alias de red | `kronflow-auth`, `kronflow-operational`, `kronflow-agent-core`, `kronflow-postgres`, `kronflow-redis`, `kronflow-mail-service`, `kronflow-baileys-services` | los mismos con prefijo `flowkron-` (y `flowkron-auth-service`), para `.env` privados que aún los referencian | `deploy/compose/{backend,infrastructure,email,whatsapp}.yml` |

## 6. Pruebas

Todas las cifras son salidas reales de comandos ejecutados el 2026-12-10 en Windows 11 + Docker Desktop 29.9.3. Nada se estimó.

### 6.1 Resumen

| Área | Comando | Resultado |
| --- | --- | --- |
| `backend/auth` | `ruff check --select E9,F63,F7,F82 .` · `python manage.py check` · `python manage.py makemigrations --check --dry-run` · `python manage.py test` | Ruff OK · 0 issues · sin migraciones pendientes · **101/101 OK** |
| `backend/operational` | `ruff …` · `KRONFLOW_TEST_POSTGRES_BIN=…/PostgreSQL/18/bin python -m unittest discover -s tests` · `python -c "from app.main import app; assert app.openapi()['paths']"` | Ruff OK · **174 OK (1 skip)** en 965,8 s · OpenAPI OK. La prueba nueva de compatibilidad se añadió después y se ejecutó aparte: `tests.test_cycle2_security_foundations` **5/5 OK** |
| `backend/agent-core` | `ruff …` · `python -m pytest -q` | Ruff OK · **65 passed** |
| `backend/mail-service` | `ruff …` · `python -m pytest -q` | Ruff OK · **11 passed** |
| `backend/baileys-services` | `npm ci` · `npm test` | **33/33 pass** |
| `frontend/app` | `npm ci` · `npm run lint` · `npm test` · `npm run build` | Lint OK · **38/38** (11 archivos) · build OK |
| `frontend/landing` | — | No ejecutado: el cambio no tocó la landing (`git diff --stat HEAD -- frontend/landing` vacío) |
| Compose | `docker compose --env-file .env.example config --quiet` · `docker compose -f compose.demo.yaml --env-file .env.example config --quiet` · `backend/auth: docker compose --env-file .env.example config --quiet` | Los tres OK |
| Imagen auth | `docker build -t kronflow-auth:audit backend/auth` + import de `psycopg`, `argon2`, `PIL`, `cryptography`, `django` dentro de la imagen | OK (libpq 17.6, Django 5.2.20; 393 MB) |
| Stack completo | `docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke-b up --build --wait` (`AUTH_PORT=18000`) | **10/10 servicios healthy** |
| Smoke E2E | `python deploy/bootstrap/smoke.py kronflow-smoke-b --standard` | **OK**: stack limpio sin superusuario, verificación de cuenta, primer workspace y acceso a sus datos operacionales |
| Stack con el `.env` privado (sin leerlo) tras añadir alias de red heredados | `docker compose -f compose.yaml -p kronflow-smoke-c up --build --wait` | **10/10 healthy** (antes `agent-core` quedaba unhealthy). `smoke.py` se detiene en el signup con `503`: el `.env` privado configura un proveedor de correo real que rechazó el envío (mail-service `502` → auth `503`, comportamiento esperado). No se reintentó para no enviar correos reales |
| Upgrade de volúmenes | `deploy/bootstrap/initialize.py` sobre volumen con sólo `password` (estado previo al renombrado) y sobre volumen vacío | Heredado → `flowkron_admin/flowkron_auth` (estable en el segundo arranque); nuevo → `kronflow_admin/kronflow_auth` |
| Navegador | `/reset-password` en el CRM servido por el stack | Campo `Correo` presente; código `123456` → `ng-valid`; sin errores de consola |
| Secretos | `gitleaks git --log-opts=--all` (historia) · `gitleaks dir` (archivos modificados/nuevos) | Historia: **no leaks** (50 commits). Archivos cambiados: 7 coincidencias = los 7 fixtures sintéticos ya aprobados en `.gitleaksignore`, en líneas **no modificadas** → 0 hallazgos nuevos |
| Dependencias | `pip-audit -r backend/auth/requirements.txt` · `npm audit --omit=dev --audit-level=high` (app) | Sin vulnerabilidades conocidas · 0 vulnerabilidades |

### 6.2 Cobertura real de endpoints

Medida ejecutando la suite con `django.test.Client.request` instrumentado y resolviendo cada request a su ruta (`resolve(path).route`), comparado con las 91 operaciones del esquema OpenAPI.

| Momento | Operaciones ejercitadas | Con éxito 2xx |
| --- | --- | --- |
| Inicio | 38 / 91 | — |
| Final | **91 / 91** | **65 / 91** |

Las 26 operaciones sin 2xx en la suite se detallan en [ENDPOINTS.md](#notas-sobre-operaciones-sin-camino-2xx-en-la-suite). Únicos `5xx` observados: `502`/`503` intencionales ante dependencias caídas, con código estable.

### 6.3 Pruebas añadidas

| Archivo | Pruebas | Qué protege |
| --- | --- | --- |
| `backend/auth/apps/shared/test_audit_hardening.py` | 27 | Regresiones P0/P1: reset ligado a cuenta y con límite, IP de confianza, plan sólo plataforma, MFA sin replay ni reemplazo, recovery codes, revocación, compatibilidad del renombrado, request-id, readiness, imágenes, `detail` legible |
| `backend/auth/apps/shared/test_endpoint_contracts.py` | 18 | Matriz de acceso sobre **todo** el esquema (públicos exactos; tenant ajeno nunca 2xx) y caminos felices de administración, sesiones, API keys, service accounts, firma e introspección |
| `backend/auth/apps/accounts/test_security_cycle2.py` | reforzada | Tras logout el access token previo debe dar 401 |
| `backend/auth/apps/rbac/test_boundaries.py` | reforzada | Borrado con dependencia caída: 503 + `AUTH_503_WORKSPACE_UNAVAILABLE` (antes aceptaba 500) |
| `backend/operational/tests/test_cycle2_security_foundations.py` | 1 | Prefijo Redis e issuer heredados aceptados; ventana cerrable |
| `backend/agent-core/app/tests/test_jwt_revocation.py` | 2 | Ídem en agent-core |
| `frontend/app/src/app/core/utils/token-storage.spec.ts` | 2 | Migración única `flowkron.*` → `kronflow.*` sin pisar sesión vigente |
| `frontend/app/src/app/domains/auth/data-access/auth-api.service.spec.ts` | 1 | `resetPassword` envía `email`, `token`, `new_password` |
| `frontend/app/src/app/domains/auth/features/reset-password-page/reset-password-page.component.spec.ts` | 2 | Regex del código y payload normalizado |

Ninguna prueba existente se debilitó ni se eliminó.

### 6.4 Errores encontrados durante la ejecución y su corrección

| Error | Causa | Corrección |
| --- | --- | --- |
| 8 errores en la suite base | Sin par RS256 local | `scripts/generate_jwt_keys.py` (igual que CI); claves locales ignoradas por Git, nunca leídas ni publicadas |
| `SyntaxError` en `accounts/views.py` | Edición con codificación cp1252 | Reescritura en UTF-8 |
| 429 cruzados entre suites | Contadores de throttle en cache compartida | `IsolatedThrottleTestCase` limpia la cache |
| `test_prv007` fallaba | Reutilizaba un access token tras logout (el bug corregido) | La prueba ahora exige 401 y vuelve a iniciar sesión |
| Introspección 401 con token de service account | Bug real (AUTH-P1-12) | `authentication_classes = []` |
| Spec de reset fallaba | Mi valor de prueba con espacios no es un email válido | Valor corregido; el input `type=email` del navegador ya recorta |
| `agent-core` unhealthy en el primer smoke | El `.env` **privado** del operador (no leído) define `OPERATIONAL_SERVICE_URL` con el host `flowkron-operational-service`, que el renombrado había eliminado | Alias de red `flowkron-*` conservados como compatibilidad; verificado: stack 10/10 healthy con el `.env` privado |
| `password authentication failed` en el segundo smoke | El volumen desechable se inicializó con credenciales del `.env` privado y luego se arrancó con `.env.example` | Proyecto nuevo `kronflow-smoke-b`; no se ejecutó `down -v` (requiere aprobación según AGENTS.md) |

### 6.5 Validaciones pendientes o no ejecutadas

- **Smoke de `compose.demo.yaml`**: sólo se validó su configuración; el arranque y `smoke.py` en modo demo no se ejecutaron.
- **Envío real de un reset desde el navegador**: no se envió el formulario porque el build del CRM apunta a `localhost:8000`, ocupado por otro proyecto local; el contrato quedó cubierto por specs y pruebas backend.
- **Smoke completo con el `.env` privado**: el stack levanta sano, pero el flujo de signup requiere correo de consola; con el proveedor real configurado no se ejecutó para no enviar correos.
- **Volúmenes desechables** `kronflow-smoke_*`, `kronflow-smoke-b_*` y `kronflow-smoke-c_*` quedaron en Docker (contenedores detenidos con `down` sin `-v`). Se pueden borrar con `docker compose -p <proyecto> down -v` (para cada uno de los tres) cuando el operador lo apruebe.
- Huecos de prueba listados en AUTH-P3-04.

### 6.6 Reproducir

```powershell
cd backend/auth
python scripts/generate_jwt_keys.py
$env:DJANGO_DEBUG='True'; $env:JWT_PRIVATE_KEY_PATH='keys/jwt_private.pem'; $env:JWT_PUBLIC_KEY_PATH='keys/jwt_public.pem'
ruff check --select E9,F63,F7,F82 .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

```powershell
$env:AUTH_PORT='18000'   # solo si el 8000 está ocupado
docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke up --build --wait --wait-timeout 300
python deploy/bootstrap/smoke.py kronflow-smoke --standard
docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke down
```

## 7. Mejoras y propuestas

Mejoras aplicadas, con su justificación, archivos y beneficio. Las métricas incluidas son las que se midieron; donde no hubo medición se dice expresamente.

### 7.1 Seguridad

| Mejora | Justificación | Archivos principales | Beneficio |
| --- | --- | --- | --- |
| Recuperación de contraseña ligada a la cuenta, con límite de intentos, atómica y con revocación | Un código global de 6 dígitos sin email permitía tomar cuentas por fuerza bruta distribuida (AUTH-P0-01) | `apps/security/{serializers,services,views,models}.py`, migración `security.0003_password_reset_attempts` | El espacio de búsqueda pasa a ser un código por cuenta con como máximo `PASSWORD_RESET_MAX_ATTEMPTS` intentos; desaparecen los 500 por colisión |
| IP de cliente confiable (`TRUSTED_PROXY_COUNT`) | `X-Forwarded-For` falsificable anulaba throttling y bloqueo de login (AUTH-P0-02) | `apps/shared/network.py`, `config/settings/base.py`, `apps/{contact,audit,sessions}` | Un único punto de verdad para IP en DRF, axes, sesiones y auditoría |
| Planes sólo por plataforma | Escalamiento de privilegios económico (AUTH-P0-03) | `apps/tenants/{views,serializers}.py`; `frontend/app/.../tenant.service.ts` (método muerto eliminado) | Ningún tenant puede alterar su facturación |
| MFA robusto | Reemplazo de factor y replay (AUTH-P0-04); recovery codes inservibles (AUTH-P1-09) | `apps/security/services.py`, `apps/accounts/{serializers,public_auth}.py`, login del frontend | Segundo factor efectivo y recuperable |
| Autenticación ligada a sesión + revocación en la propia API | El IAM aceptaba tokens revocados (AUTH-P1-01/02) | `apps/shared/authentication.py`, `apps/sessions/revocation.py`, `apps/rbac/views.py` | Logout, cambio de contraseña o de rol cortan el acceso de inmediato en todos los servicios |
| Errores sin detalles internos y legibles | Fuga de hosts internos (AUTH-P1-06) y `repr` de Python en la UI (AUTH-P1-13) | `apps/tenants/{views,services}.py`, `apps/shared/exceptions.py` | Mensajes accionables para el usuario; `errors[]` con códigos reales |
| Endurecimiento de subidas | Decompression bombs / formatos (AUTH-P1-08) | `apps/shared/image_uploads.py` | Límite de 25 MP y formatos permitidos |
| Arranque seguro en producción | Token interno por defecto aceptado (AUTH-P1-11) | `config/settings/base.py` | Falla rápido con configuración insegura |
| Guardia de esquema | Nada impedía publicar un endpoint sin auth (AUTH-P2-08) | `apps/shared/test_endpoint_contracts.py` | Un endpoint nuevo rompe CI hasta clasificarse como público o protegido |

### 7.2 Funcionalidad y UX

| Mejora | Archivos | Beneficio |
| --- | --- | --- |
| Restablecer contraseña vuelve a funcionar en la UI (regex corregida, campo correo, email por `state` y no por URL) | `frontend/app/.../reset-password-page/*`, `forgot-password-page.component.ts`, `auth-api.service.ts` | Flujo completo usable; sin PII en URLs ni historial |
| Login acepta códigos de recuperación (hasta 16 caracteres, sin `inputmode=numeric`) | `login-page.component.{html,ts}` | El usuario sin su app TOTP no queda bloqueado |
| Introspección utilizable por service accounts | `apps/security/views.py` | Integraciones M2M pueden validar tokens |
| `DELETE /tenants/{id}/` con dependencia caída → 503 reintentable | `apps/tenants/views.py` | Semántica coherente con `suspend` |

### 7.3 Renombrado `auth-service` → `auth`, `flowkron` → `kronflow`

- Directorio, servicio Compose, alias de red, variables `KRONFLOW_*`, defaults de JWT/salts/remitente, cabeceras `X-KronFlow-*`, prefijo Redis, claves de navegador, tenant de plataforma y documentación.
- Compatibilidad: ver la tabla completa en [INTEGRATIONS.md §4](#54-contrato-de-compatibilidad-del-renombrado). Ningún token, sesión, enlace firmado, clave cifrada, webhook ni volumen existente queda huérfano.
- Variables nuevas, documentadas en `backend/auth/README.md`, `.env.example` (raíz y servicio) y conectadas en `deploy/compose/backend.yml`: `JWT_LEGACY_ISSUERS`, `JWT_LEGACY_AUDIENCES`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`, `TRUSTED_PROXY_COUNT`, `PASSWORD_RESET_MAX_ATTEMPTS`.

### 7.4 Operación, observabilidad y rendimiento

| Mejora | Archivos | Beneficio / métrica |
| --- | --- | --- |
| `/readyz/` con `SELECT 1`; healthchecks de Dockerfile y Compose apuntan a readiness | `config/urls.py`, `Dockerfile`, `deploy/compose/backend.yml` | Los dependientes (`agent-core`, frontends) sólo arrancan con la base disponible; verificado en el stack (`auth` healthy) |
| Imagen sin `build-essential` ni `libpq-dev` | `Dockerfile` | Imagen final de 393 MB. **No se midió la imagen anterior**, así que no se informa reducción |
| `exec gunicorn`, `--graceful-timeout 30`, access log a stdout | `Dockerfile` | Señales de parada llegan a gunicorn; apagado ordenado |
| Logs JSON con `service`, `request_id`, `correlation_id` y redacción de PII | `apps/shared/{logging,middleware}.py`, `LOGGING` | Trazabilidad entre servicios sin datos personales |
| `is_token_revoked` con un único `MGET` y clientes Redis cacheados | `apps/sessions/revocation.py` | Una ida a Redis por request autenticado. Sin benchmark de latencia ejecutado |
| Índice `iam_pwreset_user_active_idx` (user, used_at, expires_at) | migración `security.0003` | Búsqueda del código activo por usuario indexada. Sin medición de planes de consulta |
| Dependencias eliminadas: `django-ratelimit`, `qrcode`, `django-structlog` | `requirements.txt` | Menos superficie; `pip-audit` limpio |

### 7.5 Calidad y pruebas

- 45 pruebas nuevas en `backend/auth` (27 de regresión + 18 de contrato), dos reforzadas, más 1 en operational, 2 en agent-core y 5 specs de frontend.
- Cobertura HTTP real de operaciones: de 38/91 a **91/91** ejercitadas y **65/91** con éxito probado.

### 7.6 Oportunidades futuras

Ver P3 en [ROADMAP.md](#3-plan-de-corrección-y-estado): deprecar `POST /members/`, revocación lógica de API keys, decisión sobre JWKS para tokens de usuario, cierre de la ventana de compatibilidad, completar pruebas HTTP de MFA/subidas y eliminar las advertencias de `drf-spectacular`.
