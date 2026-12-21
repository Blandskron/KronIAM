# Contrato de Auth

Base local: `http://localhost:8001`. Consulta [OpenAPI](http://localhost:8001/docs/api/schema/), [Swagger](http://localhost:8001/docs/api/schema/swagger-ui/) o [ReDoc](http://localhost:8001/docs/api/schema/redoc/). Las rutas de la API están en [users/urls.py](../users/urls.py) y las de documentación interactiva en [core/openapi.py](../core/openapi.py).

`/` y `/docs/` redirigen a Swagger. Una ruta desconocida devuelve 404.

## Sesión y perfil

`POST /api/users/google/login/` recibe `id_token`, `nonce`, `redirect_uri` y `session_mode`. La web genera un nonce por intento. El modo predeterminado `bearer` conserva la compatibilidad con clientes sin nonce y entrega 200 con `access`, `refresh`, `user` y `created`. En modo `cookie` exige nonce y origen autorizado, fija cookies HttpOnly y devuelve solo `authenticated`, `csrf_token` y `user`. Responde 400 por formato, 401 por identidad no verificada, 403 por cuenta inactiva u origen de sesión no autorizado, 409 por correo en conflicto y 503 sin proveedor o conexión.

La vinculación se resuelve por el identificador estable de Google, no se otorgan permisos por coincidencia de correo. Una dirección ya utilizada sin vinculación comprobable requiere el método habitual de la cuenta. Las cuentas nuevas de Google nacen sin contraseña utilizable, sin administración ni membresías.

La ruta pública `POST /api/users/password-reset/request/` valida `email` (máximo 254 caracteres). Devuelve 400 por formato, 429 por límite y 503 sin SMTP u origen autorizado. Con configuración válida devuelve 202 y un mensaje genérico, incluso si la cuenta no existe o falla el transporte. Solo se intenta enviar a una única cuenta activa con contraseña utilizable. La aceptación no acredita entrega.

`POST /api/users/password-reset/confirm/` recibe `uid`, `token` y `new_password` sin recortar. El enlace dura 30 minutos. La comprobación y el cambio se realizan bajo bloqueo de la cuenta. Devuelve 200 sin abrir sesión, 400 por validación o enlace caducado o reutilizado, y 429 por límite. Los enlaces previos y el refresh anterior dejan de servir al cambiar la contraseña.

El registro público usa `POST /api/users/register/` con `email` (hasta 254) y `password` (8 a 128 caracteres, incluidos espacios). Admite `username`, `first_name` y `last_name` de hasta 150 caracteres y `workspace_name` de hasta 120 para el primer espacio. Devuelve 201 con `user`, `access`, `refresh` e `is_initial_admin`, 400 por validación o 409 por correo o usuario duplicado. El modo cookie abre después su propia sesión.

| Método y ruta | Entrada | Respuesta |
|---|---|---|
| `GET /api/users/setup-status/` | Público, sin parámetros ni cuerpo. Ignora JWT. | 200 sin caché. `needs_setup` indica que aún no hay cuentas. `google_login_enabled` y `smtp_configured` indican configuración local, sin comprobar conectividad. `google_client_id` contiene el identificador público o null. |
| `POST /api/users/login/` | `username`, `password` | 200 con `access`, `refresh` y `user`. 400 con credenciales inválidas. 429 con `Retry-After` si excede el límite. |
| `POST /api/users/token/refresh/` | `refresh` | 200 con `access` y permisos actuales. 401 si el refresh es inválido, expiró, fue revocado o cambió la contraseña. |
| `GET /api/users/me/` | JWT de acceso en `Authorization: Bearer` | 200 con el perfil vigente, roles y membresías. |
| `POST /api/users/logout/` | JWT de acceso y `refresh` de la misma cuenta | 205 vacío al revocar. 400 si falta, es inválido o pertenece a otra cuenta. |
| `POST /api/users/change-password/` | JWT de acceso, `old_password`, `new_password` | 200 al guardar. 400 si la contraseña actual o la nueva no pasa la validación. |

El JWT usa RS256. El access dura 10 minutos y el refresh dura 24 horas desde el login. Renovar recalcula roles y permisos, y conserva el vencimiento del refresh. El acceso ya emitido puede seguir funcionando hasta su vencimiento en verificadores sin estado. Las contraseñas nuevas tienen un máximo de 128 caracteres y conservan los espacios ingresados.

El perfil incluye identidad global, `roles`, `tenant_memberships`, `active_tenant_id`, `active_area_id`, `active_role` y `active_permissions`. Auth selecciona el contexto activo entre membresías activas de empresas activas, con prioridad `TENANT_ADMIN`, `LEADER`, `USER`. El JWT conserva estos nombres para los consumidores documentales y el frontend. Consulta los campos y tipos en el esquema OpenAPI.

### Modo cookie HttpOnly (opcional)

El login por cookie no entrega tokens en el cuerpo. Deja el access en `bd_access_token` y el refresh en `bd_refresh_token`, ambas HttpOnly, `SameSite=Lax` y `Secure` en producción.

| Método y ruta | Entrada | Respuesta |
|---|---|---|
| `POST /api/users/session/login/` | `username`, `password` | 200 con `authenticated`, `csrf_token` y `user`. Fija las cookies de sesión y `csrftoken`. |
| `POST /api/users/session/refresh/` | Cookie `bd_refresh_token` | 200 y cookies renovadas. 401 si falta o no es válida. No exige CSRF. |
| `GET /api/users/me/` | Cookie `bd_access_token` | 200 con el mismo perfil que en modo Bearer. |
| `POST /api/users/session/logout/` | Cookie `bd_access_token` y `X-CSRFToken` | 200, revoca el refresh de la cookie y borra ambas cookies. |

Auth acepta la cookie de acceso solo si la petición no trae `Authorization`. Con la cabecera presente manda el flujo Bearer y no se pide CSRF. Una cookie vencida o inválida se trata como petición anónima, así que no bloquea un login nuevo. En `POST`, `PUT`, `PATCH` y `DELETE` autenticados por cookie, `X-CSRFToken` debe corresponder a la cookie `csrftoken` y el `Origin`, si viene, debe ser el del sitio; si no, responde 403. Auth acepta tanto el valor de la cookie como el `csrf_token` enmascarado del login, pero el gateway web compara contra la cookie, por eso el cliente debe enviar el valor de `csrftoken`. La configuración del gateway está en la [guía del frontend](../../../frontend/docs/DEVELOPMENT.md#modo-de-sesión-cookie-httponly).

## Administración

Las empresas admiten `ACTIVE`, `SUSPENDED` y `DISABLED`. Las membresías admiten `ACTIVE`, `PENDING` y `DISABLED` con rol `TENANT_ADMIN`, `LEADER` o `USER`. Los permisos de un grupo de empresa no pueden repetirse. Las asignaciones devuelven `user_group_id` de solo lectura para las operaciones de detalle.

`GET /api/audit-logs/` admite filtros exactos `action` y `resource_type`, `limit` de 1 a 100 y `offset` no negativo. Devuelve `total`, `limit`, `offset` e `items` en orden descendente de fecha e identificador. El administrador de empresa solo recibe registros de sus empresas administradas.

| Ruta | Límite de autorización |
|---|---|
| `/api/users/crud/` | El superadministrador gestiona identidades globales. El administrador de empresa puede consultar a sus miembros. |
| `/api/users/groups/`, `/api/users/permissions/` | La lectura requiere staff. Las mutaciones de grupos globales requieren superadministrador. |
| `/api/users/tenants/` | Gestión reservada al superadministrador. |
| `/api/users/tenant-memberships/provision/` | Crea una cuenta y su membresía en una transacción. Recibe `tenant`, `username`, `password`, `role` y opcionalmente `area`, `email`, `first_name` y `last_name`. Devuelve la membresía. |
| `/api/users/tenant-memberships/` | Solo el superadministrador puede vincular una cuenta existente. Las mutaciones por empresa se limitan a la empresa administrada y conservan la identidad de la membresía. |
| `/api/users/tenant-areas/`, `/api/users/tenant-groups/`, `/api/users/tenant-user-groups/` | Las referencias respetan la empresa del recurso. El borrado de áreas requiere superadministrador. |

Un JWT válido identifica al actor. El alcance de la operación se resuelve en [users/views.py](../users/views.py) y [users/serializers.py](../users/serializers.py). Evita incluir tokens reales en ejemplos o diagnósticos.

### Conflictos de relaciones multiempresa

Si una referencia desaparece entre validación y escritura, las mutaciones de empresa/áreas/membresías/grupos/asignaciones pueden devolver 409 con un detalle genérico. Recargar antes de reintentar; no hay reintento automático ni valores SQL en la respuesta. La validación normal de una referencia de otra empresa sigue devolviendo 400. OpenAPI incluye 409 también en provision. La activación SQL y su alcance se describen en [la guía compartida](../../../scripts/database/docs/OPERATIONS.md#áreas-y-documentos--segundo-incremento-plat-001b).

Con las restricciones de jerarquía activadas por defecto, un área puede cambiar de padre o quedar sin padre, pero no formar ciclos. El padre debe existir previamente en la misma empresa. Un ciclo rechazado por SQL devuelve el mismo 409 saneado: elegir una relación válida y recargar. La identidad y empresa del área son inmutables. Conflictos de serialización, deadlock o espera de lock agotada también devuelven 409; revisar el estado antes de enviar una nueva mutación. Los errores de conexión o restricciones desconocidas no se reclasifican. No se exponen contador interno, SQL ni identificadores del conflicto.

### Ciclo de vida de cuentas y membresías

Al vincular una cuenta existente, `user_id` conserva el contrato textual y debe identificar una cuenta Auth existente mediante su ID decimal positivo canónico (hasta diez dígitos, sin ceros iniciales, espacios ni dígitos Unicode). Una referencia inválida devuelve 400. Si la cuenta desaparece después de validar con la migración 006 aplicada por el arranque vigente, la escritura devuelve 409 saneado y no crea la membresía. La referencia tipada interna no forma parte del DTO.

Con esa migración, eliminar una cuenta retira sus membresías de todas las empresas y sus asignaciones de grupos. No borra grupos, documentos, storage ni sus IDs históricos de propietario. Deshabilitar una cuenta conserva su configuración; Auth rechaza sus sesiones según el contrato vigente. Los verificadores sin estado mantienen la limitación de vencimiento del access indicada arriba. La eliminación no constituye una operación de borrado documental: esa operación usa el contrato de DocAccess.

## Integraciones de IA

Todas las rutas bajo `/api/integrations/` requieren identidad vigente y permisos para administrar IA. El acceso denegado devuelve 401 o 403. Los clientes deben revisar el resultado funcional de las pruebas incluso con HTTP 200.

| Recurso | Operación y contrato |
|---|---|
| `ai/provider/` | GET devuelve proveedor activo y opciones. PATCH acepta `active_provider` con `groq` u `ollama`. |
| `groq/` | GET devuelve estado, huella y parámetros. PATCH acepta modelo y parámetros parciales. |
| `groq/credentials/` | PUT acepta `api_key` y requiere cifrado configurado. DELETE revoca. Ambos devuelven la configuración sin la clave. |
| `groq/models/` y `groq/test/` | GET lista modelos de chat. POST prueba el modelo opcional y puede responder 429. Consultar `result` y `reason`. |
| `ollama/` | GET lee configuración. PATCH valida `base_url`, `model` y `params`. Los rangos son 64 a 8192 tokens, temperatura 0 a 1,5 y timeout 10 a 300 segundos. |
| `ollama/models/` | GET devuelve `reachable`, `installed`, `catalog` y `reason`. |
| `ollama/pull/` | POST con `model` del catálogo devuelve 202 con progreso. Una solicitud repetida mientras se descarga devuelve el trabajo activo. 400 por modelo no admitido y 429 por límite. |
| `ollama/pull/status/` | GET devuelve `downloads` de la empresa con estado `downloading`, `completed` o `error`. Tras 1800 segundos sin progreso se puede reintentar. |
| `ollama/test/` | POST con modelo opcional devuelve `result`, `model`, `reason` y `checked_at`. Una respuesta sin opciones de generación se informa como error del proveedor. |

El progreso de Ollama puede volver a actualizarse tras un reinicio de Gunicorn. Consultar el estado antes de repetir la solicitud. Los datos internos para la [reanudación](OPERATIONS.md) no forman parte del contrato público.
