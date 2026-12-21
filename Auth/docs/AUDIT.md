# Seguimiento de Auth

Base local a4f83db, 13 de diciembre de 2026. Alcance de la primera entrega para el PR de codex/auth-audit. Inventario de 41 rutas y 73 operaciones obtenido del esquema de la imagen reconstruida en bd-final-check. Cada fila se cierra por separado. Se excluyen del recuento HEAD y OPTIONS implícitos, alias de formato y superficies del framework.

## Orden de trabajo

1. P0. Estado inicial y registro, después identidad, renovación, cierre y recuperación. Verificar primero el contrato de sesión que comparten las pantallas y los consumidores de identidad.
2. P1. Usuarios y permisos globales, empresas, áreas, membresías, grupos, asociaciones y auditoría. Validar persistencia con PostgreSQL y roles separados antes de cambiar contratos.
3. P2. Configuración y conectividad de proveedores. Diferenciar respuestas simuladas de conexiones reales y registrar tiempos antes de optimizar.
4. Superficies de infraestructura fuera del recuento. La raíz DRF /api/users/ sirve el índice. Django Admin /admin/ comparte el presupuesto de login. / y /docs/ redirigen a Swagger. Se prueban el esquema /docs/api/schema/ y sus vistas swagger-ui/ y redoc/ en test_documentation_urls_and_unknown_routes. El healthcheck de Compose verifica claves y socket TCP, sin ruta HTTP dedicada.

## Ciclo 1 · Estado inicial

Criterios de aceptación y evidencia funcional

- GET público, sin cuerpo ni argumentos. 200 con los cuatro campos de [API](API.md), POST 405. El esquema anuncia acceso anónimo. La lectura ignora credenciales residuales y devuelve Cache-Control con no-store. No incluye correo, claves ni datos de empresas.
- La condición anterior consultaba superusuarios y podía ofrecer configuración inicial a una instalación con cuentas estándar. Ahora coincide con el criterio de primera cuenta. La respuesta es informativa y puede cambiar entre lectura y registro. La decisión de alta permanece en el servidor.
- Una consulta EXISTS global sin escrituras, relaciones ni transacción adicional. La prueba fija una consulta para la ruta pública. No se atribuye una mejora de velocidad. SMTP y OIDC se leen del entorno sin E/S externa. No intervienen RAG, archivos ni modelos.
- LoginPage consume setupStatusRequest. Conserva la selección y la edición ante respuestas tardías. Informa de carga, permite reintentar con teclado y mantiene el acceso si la consulta falla. El cliente tipado ya coincide. No se identificó otro microservicio consumidor. El benchmark local y las pruebas de navegador también referencian la ruta.
- Se mantiene la vista DRF y el serializer del contrato. El cálculo cabe en la vista. La experiencia de recuperación se gestiona en la página sin introducir otro almacén de sesión.
- Evidencia reproducible en users.test_registration_and_oidc.SetupStatusTests y frontend/tests/browser/setup-status.spec.js. La suite Django users core pasó 78 pruebas en PostgreSQL. La llamada HTTP dentro del contenedor devolvió 200 y se comprobó el esquema. Ruff F401/F841/E721, Compose base y verificación, y enlaces correctos. pip-audit --no-deps --disable-pip sobre requirements.txt sin avisos conocidos para la lista consultada. No cubre la imagen ni dependencias fuera de esa lista.
- Formato, lint, tipos, comprobación de formato y build correctos. Pasaron 147 pruebas unitarias y 43 de Chromium con contratos sintéticos. La primera ejecución detectó pérdida del primer valor de usuario al cambiar de cuenta. Tras pasar de captura a onChange, la regresión y la suite completa pasaron. Evidencia local en .release-reports/final-*.log y .release-reports/auth-tests.log.
- Prueba adicional con Vite preview y Chromium a 360 px en oscuro y 1280 px en claro. Playwright reenvió el cuerpo real obtenido por HTTP dentro de bd-final-check-auth-service-1 vía docker exec. Se comprobó edición de usuario sin desbordamiento horizontal. El puente no valida CORS ni el transporte directo del navegador al servicio.
- Alcance acordado para todos los ciclos. Se verifican controles defensivos, dependencias, contratos y regresiones en desarrollo sintético. Sin búsqueda activa de vulnerabilidades ni certificación de ausencia de fallos críticos o altos. Los estados de validación se refieren a las pruebas indicadas en cada ciclo.
- Para revertir, retirar conjuntamente los cambios de la vista y de LoginPage y reconstruir sus imágenes. Sin migraciones ni cambios de variables.

## Ciclo 2 · Registro

POST /api/users/register/ es público. LoginPage envía los campos mediante useAuth y registerRequest. En sesión bearer se conserva la respuesta de registro y en modo cookie se inicia sesión con el usuario canónico. Ningún consumidor backend identificado. No hay llamadas a IA ni a almacenamiento externo.

El alta usa una transacción y un bloqueo asesor global de PostgreSQL que incluye el hash de contraseña y la emisión de tokens. Serializa altas concurrentes. La primera cuenta recibe la administración y una membresía. Las siguientes nacen sin privilegios globales. El alta no es idempotente, repetir el correo produce 409. Un fallo al abrir sesión por cookie después del alta no revierte la cuenta. Ante ese fallo, usar el inicio de sesión.

Criterios de aceptación en test_registration_password_contract_and_atomic_conflict y setup-status.spec.js. Rechazar 129 caracteres antes de escribir, conservar espacios al abrir ambas sesiones, impedir caché de tokens y conservar el formulario tras un 409. El ajuste del serializer JWT afecta al login por cookie, que antes normalizaba la contraseña. Sin cambio de esquema SQL.

Pasaron 79 pruebas Django, 147 unitarias web y 44 de navegador. El esquema HTTP confirmó 201, 400 y 409. Evidencia local en auth-tests.log y cycle-*.log de .release-reports.

## Ciclos 3 y 73 · Recuperación por correo

La solicitud pública acepta un correo válido y responde 202 de forma uniforme con transporte configurado. Solo una cuenta activa inequívoca y con contraseña utilizable recibe el enlace. Sin SMTP u origen aprobado devuelve 503. Se limitan las solicitudes por dirección e IP. La confirmación valida el enlace firmado de 30 minutos y la nueva contraseña bajo bloqueo de fila e invalida los refresh anteriores. La página de acceso consume el fragmento del enlace.

Se probaron ambos contratos en users.test_password_reset y el formulario en Chromium. Con un receptor SMTP en loopback se verificaron la recepción del enlace, la confirmación 200, el rechazo de reutilización 400 y el ingreso 200. El receptor local no acredita entrega comercial.

## Ciclos 4 a 12 · Identidad y sesiones

- GoogleLogin carga el SDK cuando el proveedor está habilitado. Auth valida firma y atributos antes de vincular por subject único mediante la migración 0005. El modo cookie exige nonce y origen autorizado. Un conflicto de correo devuelve 409. Dos solicitudes concurrentes con claves sintéticas y PostgreSQL generaron una sola identidad y una cuenta. Chromium probó ambos modos y la recuperación ante fallo de carga del SDK simulado.
- LoginForm y useAuth gestionan error, espera e identidad. Las pruebas cubren los dos transportes, límite concurrente, CSRF, prioridad de cabecera, cambio de cuenta y rechazo de sesión antigua. Login, perfil y renovación excluyen caché. El cambio de clave bloquea la cuenta durante la validación. El cierre bearer exige un refresh propio y devuelve 205 vacío. El cliente acepta 205 sin intentar leer JSON. Un refresh de cookie inválido devuelve 401.
- Las consultas del perfil son globales para la identidad y acotan las relaciones a membresías vigentes. Los consumidores HTTP de identidad incluyen conversación, acceso, biblioteca, búsqueda, transferencias, embeddings, chat documental y orquestación. No se alteraron claims ni tiempos de vida. Se comprobó el DTO y la recomputación en Auth. No se arrancaron esos ocho servicios.

## Ciclos 13 a 58 · Administración y auditoría

La prueba check_resource aplica secuencialmente listado, creación, consulta, sustitución, cambio parcial y eliminación. Comprueba 403 como miembro común antes de cada operación, respuesta de superadministrador, identidad persistente y 404 después de la baja. Se ejecuta para siete recursos. Las dos lecturas de permisos se comprueban por separado. La provisión cubre alta y rechazos por empresa, área y atributos globales. La consulta de auditoría acota la empresa, sanea metadatos, limita la página y desempata por identificador. La paginación por desplazamiento no garantiza una instantánea entre lecturas concurrentes.

AdminPage y DocumentSearchPage consumen usuarios. Los clientes de gestión global y edición de membresías sin llamada actual se conservan. Los estados inválidos de empresa, rol y membresía se rechazan antes del SQL. Las asignaciones exponen user_group_id de solo lectura para identificar la fila en AdminPage. Se mantiene compatibilidad con respuestas anteriores. La carga de listas conserva el contrato de arreglo completo. El volumen transferido aún crece con la cardinalidad.

| Listado | Filas | SQL antes | SQL después |
|---|---:|---:|---:|
| Usuarios | 3 | 10 | 3 |
| Grupos globales | 5 | 11 | 2 |
| Permisos | 69 | 70 | 1 |
| Grupos de empresa | 5 | 6 | 2 |

Medición con CaptureQueriesContext, PostgreSQL y superadministrador autenticado en el cliente Django. Mismos datos sintéticos antes y después. Línea base local en .release-reports/before.log. test_list_query_budget fija los cuatro recuentos finales y comprueba que las relaciones se conservan. No se ha medido latencia de red ni carga sostenida.

## Ciclos 59 a 72 · Proveedores

SettingsAIPage selecciona proveedor, configura Groq y administra credenciales. OllamaConfigPanel muestra catálogo y progreso. La autorización de ambos proveedores la resuelve Auth para la empresa activa y manage_ai_settings. Un superadministrador sin contexto usa la primera empresa activa. Se conservan los contratos con el chat. No se realizaron consultas RAG, embeddings ni ejecuciones de agentes o sandbox.

- El selector actualiza la ruta y la activación de Ollama en una transacción. Las escrituras de Groq bloquean la fila y actualizan la fecha. El resultado de una prueba tardía no sustituye una configuración más reciente. Se cubren clave cifrada, revocación, aislamiento, falta de cifrado, catálogo malformado y límite de pruebas. Los fallos de registro de auditoría se notifican sin incluir credenciales.
- Ollama valida los parámetros antes de escribir. Los modelos locales se consultan con cinco segundos de timeout. Las pruebas de conexión usan mensajes sintéticos, hasta cuatro tokens para Ollama y uno para Groq. Se simularon los proveedores. Estas pruebas no miden calidad de generación.
- El progreso se guarda por empresa y modelo en tenant_integrations.config. El bloqueo de fila y el arranque tras commit coordinan workers. Se conserva un identificador interno de intento, se limita la frecuencia de escritura y se exige confirmación explícita de éxito. Se probaron aislamiento, truncamiento, reintento y respuesta tardía. Dos conexiones PostgreSQL con auth_runtime y solicitudes simultáneas devolvieron 202 y un único arranque simulado. El navegador actualiza el catálogo sin perder el texto editado.
- Al arrancar Gunicorn se puede reintentar una vez una descarga autorizada. Con dos procesos y un receptor local se observó una única solicitud y estado completado. Véanse los criterios de [reanudación](OPERATIONS.md).

## Verificación y continuidad

Prueba HTTP adicional desde el contenedor contra Gunicorn en loopback, sin mocks HTTP y con PostgreSQL del proyecto sintético. Configuración 200, registro 201, login JWT 200, perfil 200, renovación 200, cierre 205 y refresh revocado 401. Login por cookie 200, perfil 200, renovación 200, cierre con CSRF 200 y perfil posterior 401. Cambio de contraseña 200, recuperación 503 y Google deshabilitado 503. Se retiró la cuenta efímera. Esta prueba no pasa por el gateway del navegador.

En la primera ronda del 13 de diciembre de 2026 pasaron 94 pruebas de Django con PostgreSQL, 148 de Node y 45 de Chromium con API simulada. Pasaron formato, lint, tipos, formato en modo comprobación, compilación web, sintaxis Python, Ruff, Compose base y verificación, migraciones con auth_migrate, verify_roles.sql y generación OpenAPI con --validate --fail-on-warn. Las bitácoras de la ejecución local se conservan en .release-reports/delivery-*.log. El inventario compara conjuntos de método y ruta, no solo sumas.

En la ronda final del mismo día pasaron 99 pruebas Django con PostgreSQL, 148 de Node y 48 de Chromium con API simulada. Evidencia local en .release-reports/auth-final-django.log, oidc-test.log y oidc-test-browser.log. Se repitieron las verificaciones de roles, migraciones, Compose, sintaxis, Ruff y OpenAPI. La migración desde 0004 se aplicó una vez y la segunda ejecución no tuvo trabajo pendiente. Por separado se verificó HTTP a través de Nginx contra Auth y PostgreSQL con cookies, CSRF, renovación y cierre. Se contrastaron método, ruta y códigos de las 73 operaciones con el esquema generado.

La suite crea tablas compartidas con schema_editor y no reproduce todos los triggers históricos. Quedan por verificar la entrega SMTP externa, un cliente registrado de Google, Groq y descargas reales de Ollama. No se realizaron pruebas ofensivas ni se certificaron la imagen completa o producción. Para revertir, detener las descargas y volver a las imágenes previas de Auth y web. Conservar la tabla de identidades y sus vínculos. El estado adicional de descargas en JSON es opcional.

## Registro por operación

Las 73 filas se contrastaron con OpenAPI. Los códigos son los declarados, no una enumeración exhaustiva de errores. Cada referencia identifica una prueba de API, un módulo o una bitácora local. La cobertura de navegador corresponde a recorridos compartidos con contratos sintéticos. Las operaciones sin consumidor web se conservan por compatibilidad.

| Prioridad | Método | Ruta | HTTP | Cliente | Evidencia y límites |
|---|---|---|---|---|---|
| P0 | GET | `/api/users/me/` | 200, 401 | useAuth / LoginPage | Perfil actual por JWT y cookie. me.log |
| P0 | GET | `/api/users/setup-status/` | 200 | useAuth / LoginPage | Configuración sin caché. SetupStatusTests |
| P0 | POST | `/api/users/change-password/` | 200, 400, 401, 403 | ProfilePage | Bloqueo y validación. change-password.log |
| P0 | POST | `/api/users/google/login/` | 200, 400, 401, 403, 409, 503 | GoogleLogin / useAuth | JWKS y SDK simulados. google-login.spec.js |
| P0 | POST | `/api/users/login/` | 200, 400, 429 | useAuth / LoginPage | JWT y presupuesto de intentos. login.log |
| P0 | POST | `/api/users/logout/` | 205, 400, 401 | useAuth / LoginPage | Propiedad y revocación. logout.log |
| P0 | POST | `/api/users/password-reset/request/` | 202, 400, 429, 503 | PasswordRecovery | test_password_reset y SMTP local |
| P0 | POST | `/api/users/password-reset/confirm/` | 200, 400, 429 | PasswordRecovery | test_password_reset y rechazo de reutilización |
| P0 | POST | `/api/users/register/` | 201, 400, 409 | useAuth / LoginPage | Alta y conflicto. RegistrationAndGoogleOidcTests |
| P0 | POST | `/api/users/session/login/` | 200, 400, 401, 429 | useAuth / LoginPage | Cookies y límite. cookie-login.log |
| P0 | POST | `/api/users/session/logout/` | 200, 401, 403 | useAuth / LoginPage | CSRF y borrado. cookie-logout.log |
| P0 | POST | `/api/users/session/refresh/` | 200, 401 | useAuth / LoginPage | Renovación y 401. cookie-refresh.log |
| P0 | POST | `/api/users/token/refresh/` | 200, 400, 401 | useAuth / LoginPage | Claims vigentes. refresh.log |
| P1 | DELETE | `/api/users/crud/{id}/` | 204 | Solo adaptador | API baja y 404. test_crud_contract |
| P1 | DELETE | `/api/users/groups/{id}/` | 204 | Solo adaptador | API baja y 404. test_groups_contract |
| P1 | DELETE | `/api/users/tenant-areas/{id}/` | 204, 409 | Sin llamada web directa | API baja y 404. test_areas_contract |
| P1 | DELETE | `/api/users/tenant-groups/{id}/` | 204, 409 | Sin llamada web directa | API baja y 404. test_teams_contract |
| P1 | DELETE | `/api/users/tenant-memberships/{id}/` | 204, 409 | Sin llamada web directa | API baja y 404. test_memberships_contract |
| P1 | DELETE | `/api/users/tenant-user-groups/{id}/` | 204, 409 | Sin llamada web directa | API baja y 404. test_assignments_contract |
| P1 | DELETE | `/api/users/tenants/{id}/` | 204, 409 | Sin llamada web directa | API baja y 404. test_tenants_contract |
| P1 | GET | `/api/audit-logs/` | 200, 401, 403 | AuditLogsPage | Filtros, aislamiento y límites. audit-page.log |
| P1 | GET | `/api/users/crud/{id}/` | 200 | Sin llamada web directa | API detalle. test_crud_contract |
| P1 | GET | `/api/users/crud/` | 200 | AdminPage y DocumentSearchPage | API lista. test_crud_contract |
| P1 | GET | `/api/users/groups/{id}/` | 200 | Sin llamada web directa | API detalle. test_groups_contract |
| P1 | GET | `/api/users/groups/` | 200 | Solo adaptador | API lista. test_groups_contract |
| P1 | GET | `/api/users/permissions/{id}/` | 200 | Sin llamada web directa | API detalle. test_permissions_contract |
| P1 | GET | `/api/users/permissions/` | 200 | Solo adaptador | API lista. test_permissions_contract |
| P1 | GET | `/api/users/tenant-areas/{id}/` | 200 | Sin llamada web directa | API detalle. test_areas_contract |
| P1 | GET | `/api/users/tenant-areas/` | 200 | AdminPage | API lista. test_areas_contract |
| P1 | GET | `/api/users/tenant-groups/{id}/` | 200 | Sin llamada web directa | API detalle. test_teams_contract |
| P1 | GET | `/api/users/tenant-groups/` | 200 | AdminPage | API lista. test_teams_contract |
| P1 | GET | `/api/users/tenant-memberships/{id}/` | 200 | Sin llamada web directa | API detalle. test_memberships_contract |
| P1 | GET | `/api/users/tenant-memberships/` | 200 | AdminPage | API lista. test_memberships_contract |
| P1 | GET | `/api/users/tenant-user-groups/{id}/` | 200 | Sin llamada web directa | API detalle. test_assignments_contract |
| P1 | GET | `/api/users/tenant-user-groups/` | 200 | AdminPage | API lista. test_assignments_contract |
| P1 | GET | `/api/users/tenants/{id}/` | 200 | Sin llamada web directa | API detalle. test_tenants_contract |
| P1 | GET | `/api/users/tenants/` | 200 | AdminPage | API lista. test_tenants_contract |
| P1 | PATCH | `/api/users/crud/{id}/` | 200 | Solo adaptador | API edición. test_crud_contract |
| P1 | PATCH | `/api/users/groups/{id}/` | 200 | Solo adaptador | API edición. test_groups_contract |
| P1 | PATCH | `/api/users/tenant-areas/{id}/` | 200, 409 | Sin llamada web directa | API edición. test_areas_contract |
| P1 | PATCH | `/api/users/tenant-groups/{id}/` | 200, 409 | AdminPage | API edición. test_teams_contract |
| P1 | PATCH | `/api/users/tenant-memberships/{id}/` | 200, 409 | Solo adaptador | API edición. test_memberships_contract |
| P1 | PATCH | `/api/users/tenant-user-groups/{id}/` | 200, 409 | Sin llamada web directa | API edición. test_assignments_contract |
| P1 | PATCH | `/api/users/tenants/{id}/` | 200, 409 | Sin llamada web directa | API edición. test_tenants_contract |
| P1 | POST | `/api/users/crud/` | 201 | Solo adaptador | API alta. test_crud_contract |
| P1 | POST | `/api/users/groups/` | 201 | Solo adaptador | API alta. test_groups_contract |
| P1 | POST | `/api/users/tenant-areas/` | 201, 409 | AdminPage | API alta. test_areas_contract |
| P1 | POST | `/api/users/tenant-groups/` | 201, 409 | AdminPage | API alta. test_teams_contract |
| P1 | POST | `/api/users/tenant-memberships/` | 201, 409 | Sin llamada web directa | API alta. test_memberships_contract |
| P1 | POST | `/api/users/tenant-memberships/provision/` | 201, 409 | AdminPage | Alta transaccional y rechazo de relaciones externas. provision.log |
| P1 | POST | `/api/users/tenant-user-groups/` | 201, 409 | AdminPage | API alta. test_assignments_contract |
| P1 | POST | `/api/users/tenants/` | 201, 409 | AdminPage | API alta. test_tenants_contract |
| P1 | PUT | `/api/users/crud/{id}/` | 200 | Sin llamada web directa | API reemplazo. test_crud_contract |
| P1 | PUT | `/api/users/groups/{id}/` | 200 | Sin llamada web directa | API reemplazo. test_groups_contract |
| P1 | PUT | `/api/users/tenant-areas/{id}/` | 200, 409 | Sin llamada web directa | API reemplazo. test_areas_contract |
| P1 | PUT | `/api/users/tenant-groups/{id}/` | 200, 409 | Sin llamada web directa | API reemplazo. test_teams_contract |
| P1 | PUT | `/api/users/tenant-memberships/{id}/` | 200, 409 | Sin llamada web directa | API reemplazo. test_memberships_contract |
| P1 | PUT | `/api/users/tenant-user-groups/{id}/` | 200, 409 | Sin llamada web directa | API reemplazo. test_assignments_contract |
| P1 | PUT | `/api/users/tenants/{id}/` | 200, 409 | Sin llamada web directa | API reemplazo. test_tenants_contract |
| P2 | DELETE | `/api/integrations/groq/credentials/` | 200 | SettingsAIPage | GroqIntegrationApiTests |
| P2 | GET | `/api/integrations/ai/provider/` | 200 | SettingsAIPage | provider.log |
| P2 | GET | `/api/integrations/groq/` | 200 | SettingsAIPage | GroqIntegrationApiTests |
| P2 | GET | `/api/integrations/groq/models/` | 200 | SettingsAIPage | GroqIntegrationApiTests |
| P2 | GET | `/api/integrations/ollama/` | 200 | OllamaConfigPanel | OllamaIntegrationApiTests |
| P2 | GET | `/api/integrations/ollama/models/` | 200 | OllamaConfigPanel | OllamaIntegrationApiTests |
| P2 | GET | `/api/integrations/ollama/pull/status/` | 200 | OllamaConfigPanel | pull.log |
| P2 | PATCH | `/api/integrations/ai/provider/` | 200 | SettingsAIPage | provider.log |
| P2 | PATCH | `/api/integrations/groq/` | 200 | SettingsAIPage | GroqIntegrationApiTests |
| P2 | PATCH | `/api/integrations/ollama/` | 200 | OllamaConfigPanel | OllamaIntegrationApiTests |
| P2 | POST | `/api/integrations/groq/test/` | 200, 429 | SettingsAIPage | GroqIntegrationApiTests |
| P2 | POST | `/api/integrations/ollama/pull/` | 202 | OllamaConfigPanel | pull.log |
| P2 | POST | `/api/integrations/ollama/test/` | 200 | OllamaConfigPanel | OllamaIntegrationApiTests |
| P2 | PUT | `/api/integrations/groq/credentials/` | 200, 503 | SettingsAIPage | GroqIntegrationApiTests |
