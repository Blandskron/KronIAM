# 05. Arquitectura, dominio y capacidades

Describe lo que existe; lo que falta está en el [roadmap](13-roadmap.md). Las decisiones y sus alternativas están en [06](06-decisiones.md).

## Alcance

KronIAM es un proveedor de identidad y acceso autohospedable, para equipos con varias aplicaciones propias y para productos con varios clientes. Quien se integra puede usar cualquier lenguaje: el contrato son OIDC y OAuth 2.0, y **no necesita Agnara, Django ni bibliotecas de BLANDSKRON**.

| Dentro | Fuera |
|---|---|
| Identidad local, sesiones, roles y permisos | Planes, suscripciones, cobros y *entitlements* comerciales |
| Proveedor OIDC/OAuth 2.0 | Provisión operativa de otros productos (WhatsApp, CRM, IA) |
| Consola, cuenta personal, Django Admin técnico y una [API](#api) que hace lo mismo que las páginas, para un [front propio](guias/front.md) | Gateway de API: el patrón de Identity Bridge es una opción del consumidor |
| Capacidades opcionales: correo, MFA, passkeys, proveedores externos, invitaciones | Directorio de red (LDAP/Kerberos), gestión de dispositivos y PAM |
| Identidad para servicios, agentes y servidores MCP | Ejecutar o alojar modelos de IA |
| Roles y permisos que cada aplicación define para sí misma | Decidir por ella: los comunica, y ella los aplica |

## Forma general

**Monolito modular Django, un proceso web y una base de datos.** Una sola autoridad de identidad, sesiones y tokens.

```mermaid
flowchart LR
  P[Persona / navegador] -->|HTTPS| X[Proxy inverso, o el servidor web de un front propio]
  C[Aplicación cliente OIDC] -->|HTTPS| X
  X --> K
  subgraph K[Contenedor KronIAM]
    UI[Consola, cuenta y asistente]
    OP[Proveedor OIDC]
    API[API de acceso, cuenta y administración]
    SV[Servicios de dominio]
    UI --> SV
    OP --> SV
    API --> SV
  end
  SV --> DB[(SQLite o PostgreSQL)]
  SV --> V[/Volumen: claves e identidad de instancia/]
  SV -.opcional.-> M[SMTP]
  SV -.opcional.-> G[Google y otros]
```

### Módulos

Cada módulo es una carpeta en la raíz del repositorio. `config/` los compone: ajustes, rutas y la orden `kroniam`; ningún módulo lo importa.

| Módulo | Responsabilidad | Puede depender de |
|---|---|---|
| `core` | Configuración, peticiones salientes protegidas, reloj, cifrado, claves de firma, límites de intentos, errores, plantilla base y estáticos | — |
| `audit` | Eventos | core |
| `capabilities` | Centro de configuración, su archivo (`kroniam config apply`) y correo SMTP. Quien lo llama comprueba el permiso: está por debajo de `authorization` | core, audit |
| `accounts` | Usuario, correo, sesiones y segundo factor | core, audit, capabilities |
| `organizations` | Organización, membresía e invitación | core, accounts, audit |
| `authorization` | Permisos, roles, asignaciones, decisión | core, accounts, organizations, audit |
| `installation` | Estado de instalación, código de arranque, recuperación, mantenimiento, copia y paso a PostgreSQL | todos los anteriores y applications |
| `email_access` | Recuperar, verificar, registrarse y entrar con lo que llega al correo. Sus tablas están en `accounts` | core, audit, capabilities, accounts, organizations, installation |
| `social_access` | Entrar, vincular y desvincular con Google, Microsoft, GitHub y OpenID Connect. Sus tablas son las de allauth | core, audit, capabilities, accounts, authorization, installation, email_access |
| `passkeys` | Crear, usar y retirar passkeys. Se guardan en la tabla de allauth | core, audit, capabilities, accounts, authorization, installation, email_access |
| `importing` | `kroniam import-users` y la correspondencia con los identificadores de origen | core, audit, accounts, organizations, authorization, installation, social_access |
| `invitations` | Invitar a una organización y aceptar, con cuenta o creándola. La tabla es de `organizations` | core, audit, capabilities, accounts, organizations, authorization, installation, email_access |
| `applications` | Aplicación, cliente OAuth, sus roles y permisos y qué organizaciones la usan | core, accounts, organizations, authorization, audit |
| `oidc` | Integración con DOT: autorización, tokens, claims, descubrimiento, consentimiento | core, accounts, organizations, applications, authorization, installation, capabilities, audit |
| `account_portal` | Cuenta personal y descarga de los datos propios | core, audit, capabilities, accounts, organizations, authorization, applications, oidc, email_access, social_access, passkeys |
| `console` | Consola y Django Admin de solo lectura | core, audit, capabilities, accounts, organizations, authorization, applications, oidc, installation, invitations |
| `api` | Lo que hacen las páginas, para un front propio, y su documentación | los de account_portal, installation, invitations y account_portal |

Reglas:

1. Las interfaces llaman a servicios; no escriben modelos.
2. Cada servicio recibe un **actor** explícito y comprueba la autorización dentro.
3. Las dependencias van en un solo sentido; lo verifica una prueba de imports.
4. Toda operación con efecto escribe su evento de auditoría en la misma transacción, con `audit.services.record`, que falla fuera de una.

### Tecnología

| Pieza | Elección | Notas |
|---|---|---|
| Python | 3.14 | [Correcciones activas, soporte hasta 2030-10](https://devguide.python.org/versions/); Agnara exige ≥ 3.14 |
| Django | 5.2 LTS | [Soporte hasta abril de 2028](https://www.djangoproject.com/download/); [Python 3.14 desde 5.2.8](https://docs.djangoproject.com/en/5.2/faq/install/) |
| Proveedor OIDC | django-oauth-toolkit 3.4.2 | Con `oauthlib` 4.0 y `jwcrypto` 1.6. Lo que se le cambia está en [ADR-03](06-decisiones.md#adr-03) |
| MFA y proveedores | django-allauth 65.23.4, sin sus páginas; `qrcode` para el código QR; `requests` y `urllib3` para salir | [ADR-06](06-decisiones.md#adr-06) |
| Passkeys | `fido2` 2.3 | [Biblioteca de Yubico](https://github.com/Yubico/python-fido2), usada directamente |
| API | DRF 3.18.3 y drf-spectacular 0.30.0 con *sidecar* | Sin su explorador: sus estáticos no se publican |
| Contraseñas | Argon2id (`argon2-cffi` 25.1.0) | OWASP |
| Cifrado | `cryptography` 51 (AES-256-GCM) | Biblioteca establecida |
| Estáticos | WhiteNoise 6.12, sin paso de recopilación | |
| Servidor | Gunicorn 27.0.1, hilos | Sus clasificadores llegan a Python 3.13; pasa las pruebas de la imagen en 3.14 |
| Interfaz | Plantillas Django y KronDesignSystem | [Interfaces](12-interfaces-y-documentacion.md) |

Las versiones exactas se fijan con archivo de bloqueo y hashes y se comprueban en la CI.

## Modelo de dominio

```mermaid
erDiagram
  User ||--o{ ExternalIdentity : tiene
  User ||--o{ Membership : pertenece
  Organization ||--o{ Membership : agrupa
  Organization ||--o{ Group : contiene
  Membership }o--o{ Group : integra
  Organization ||--o{ Application : posee
  Application ||--o{ Client : usa
  Organization ||--o{ ApplicationAccess : usa
  Application ||--o{ ApplicationAccess : se_da
  Application ||--o{ ApplicationRole : define
  Application ||--o{ DefinedPermission : define
  ApplicationRole }o--o{ DefinedPermission : incluye
  ApplicationRole ||--o{ ApplicationRoleAssignment : asigna
  Role ||--o{ RoleAssignment : asigna
  User ||--o{ UserSession : abre
  User ||--o{ Consent : otorga
```

| Entidad | Campos y reglas esenciales |
|---|---|
| **InstallationState** | Fila única. `uninitialized` → `initialized`. `instance_id`, fecha, versión |
| **User** | UUID propio desde la primera migración, que es el `sub`. Correo normalizado único, en minúsculas y solo ASCII; sin nombre de usuario. Estado: `invited`, `active`, `suspended`, `deleted` |
| **AuditEvent** | Solo inserción: actor, sujeto, acción, objetivo, organización, resultado, correlación. Guarda identificadores, no claves foráneas ni correos |
| **PasswordLink**, **RecoveryLink**, **VerificationLink**, **SignupLink**, **LoginCode** | De un uso y con caducidad; solo guardan el hash. El enlace entregado en mano y el pedido por correo van aparte: pedir uno no anula el otro. Con otra contraseña dejan de valer los de entrar |
| **Organization** | UUID, slug, estado y políticas de acceso. Existe siempre una **por defecto** |
| **Membership** | Única por (usuario, organización). `invited`, `active`, `suspended`, `revoked` |
| **Invitation** | Una pendiente por correo y organización, con el hash del enlace y si salió por correo. Se borra al usarla, anularla o caducar |
| **Role**, **RoleAssignment** | Ámbito `platform` u `organization`. Asignación: sujeto, rol, ámbito, quién la concedió y caducidad opcional. Los roles del sistema no se editan |
| **Permission** | Lo que se puede hacer en KronIAM: `kroniam:recurso:acción`. Se declaran en código ([catalog.py](../authorization/catalog.py)), sin tabla |
| **ApplicationRole**, **ApplicationRoleAssignment** | Rol que define una aplicación, con código único en ella; se asigna a una persona en una organización que la usa, con caducidad opcional. En `applications`, no en `authorization`: KronIAM no decide nada con ellos, solo los comunica |
| **DefinedPermission** | Lo que se puede hacer en una aplicación: `recurso:acción`, como `facturas:leer`. Lo define quien la administra y se da solo dentro de sus roles ([permissions.py](../applications/permissions.py)). También se comunica y nada más |
| **ApplicationPermission** | Permiso de KronIAM que una organización da a una aplicación. Hoy, solo leer sus miembros ([ADR-23](06-decisiones.md#adr-23)) |
| **UserSession** | Sesión de servidor, hora de la contraseña, dirección y navegador. La última actividad y cómo se entró salen de la sesión de Django |
| **Authenticator** (allauth), **TotpUse** | Secreto TOTP y semilla de los códigos de recuperación, cifrados. La segunda tabla guarda el último código usado, para que no valga dos veces |
| **Application**, **ApplicationAccess** | Producto registrado; pertenece a una organización. Declara un código único en la instancia y su identificador de recurso (audiencia). La segunda tabla dice qué organizaciones la usan, incluida la dueña; un rol de aplicación se asigna a un usuario en una de ellas |
| **Client**, **ClientRole** | Modelo intercambiable de DOT ligado a la aplicación, que puede tener varios: web, frontend sin secreto, API, cuenta de servicio o agente. Retornos exactos en los que inician sesión. Un servicio o un agente puede caducar y tener roles de la aplicación; un agente lleva responsable ([ADR-27](06-decisiones.md#adr-27)) |
| **SigningKey** | `kid`, clave privada cifrada con la maestra y desde cuándo firma. Siguiente, activa o retirándose se deduce de las fechas |
| **Consent** | Único por (usuario, cliente): alcances y fecha. Retirarlo borra la fila y lo emitido; la auditoría lo conserva |
| **SocialAccount** (allauth) | Única por (proveedor, `sub` externo), y una por persona y proveedor. Solo guarda además el correo, informativo, nunca clave. Sin tokens del proveedor |
| **CapabilityConfig** | Capacidad, ámbito, revisión, datos y secretos cifrados |
| **Group**, **GroupMember**, **GroupRole** | Pertenece a una organización, con nombre único en ella. No concede nada por sí mismo: sus miembros, que deben serlo de la organización, reciben sus roles de organización. Nunca de plataforma ([ADR-21](06-decisiones.md#adr-21), [groups.py](../authorization/groups.py)) |
| **ApplicationRoleGroupAssignment** | Rol de aplicación concedido a un grupo: lo tienen sus miembros mientras sigan en él |

### Autoridad y ámbitos

| Nivel | Ejemplo | Quién lo concede | Límite |
|---|---|---|---|
| Plataforma | `platform.owner`, `platform.auditor` | Otro propietario | Al menos un propietario activo |
| Organización | `org.owner`, `org.admin` | Propietario de la organización | Solo su organización |
| Aplicación | Roles y permisos propios de cada aplicación | Los define quien la administra; los roles los concede quien tiene `kroniam:roles:assign` en la organización que la usa | Solo esa aplicación y esa organización. No dan permisos en KronIAM |
| Recurso | "Editar el documento 42" | La propia aplicación | KronIAM no lo conoce |

- Nadie concede ni retira un rol con permisos que no tiene en ese ámbito, tampoco dando un rodeo: metiendo a alguien en un grupo que lo da, o suspendiendo o sacando a quien lo tiene ([people.py](../authorization/people.py)). Intentarlo queda en la auditoría.
- Los cambios de personas y roles van de uno en uno, y se deshace el que deje la instancia sin propietario activo.
- `platform.owner` **no** obtiene acceso automático a los datos de las aplicaciones.
- La consola usa roles, no `is_superuser`. Ese indicador solo abre Django Admin y se da al propietario inicial.
- Denegación por defecto. La única decisión es `is_allowed` ([services.py](../authorization/services.py)): exige persona activa y asignación sin caducar. Un rol de organización exige además membresía activa y organización activa, y vale igual si llega por un grupo.
- Una organización no se queda sin propietario: no se retira, saca ni suspende al último `org.owner`, directo o por un grupo ([people.py](../authorization/people.py)).

### Roles del sistema

| Permiso | `platform.owner` | `platform.auditor` | `org.owner` | `org.admin` |
|---|---|---|---|---|
| `kroniam:system:read` | Sí | Sí | — | — |
| `kroniam:system:manage` | Sí | — | — | — |
| `kroniam:audit:read` | Sí | Sí | — | — |
| `kroniam:users:read` | Sí | Sí | — | — |
| `kroniam:users:manage` | Sí | — | — | — |
| `kroniam:members:read` | Sí | Sí | Sí | Sí |
| `kroniam:members:manage` | Sí | — | Sí | Sí |
| `kroniam:roles:assign` | Sí | — | Sí | — |
| `kroniam:policies:manage` | Sí | — | Sí | — |
| `kroniam:applications:read` | Sí | Sí | Sí | Sí |
| `kroniam:applications:manage` | Sí | — | Sí | Sí |
| `kroniam:organizations:read` | Sí | Sí | — | — |
| `kroniam:organizations:manage` | Sí | — | — | — |

- *Users* son las cuentas de la instancia; *members*, la pertenencia a una organización. Suspender una cuenta afecta a todas sus organizaciones, así que no lo puede hacer quien administra una.
- Una aplicación la administra quien tiene el permiso en su organización dueña. Darla a otra lo exige en las dos.
- **Suposición:** en una aplicación entra quien es miembro activo de una organización activa que la usa ([services.py](../applications/services.py)). Consecuencia: el propietario de la plataforma tampoco entra si no es miembro, y retirar la membresía corta el acceso en la petición siguiente.
- **Suposición:** un rol de plataforma vale también dentro de cada organización, aunque esté suspendida. Consecuencia: el propietario puede reactivarla, y el auditor ve los miembros de todas.
- Los roles del sistema no se editan: su contenido sale del código y la fila de la base solo sirve para asignarlos. Un rol que no está en el catálogo no concede nada.

### Multitenencia sin migración destructiva

Toda entidad propia de una organización lleva su clave **no nula** desde que se crea y apunta a la organización por defecto. Crear más organizaciones no reescribe filas: la nueva nace vacía.

El aislamiento se aplica en tres sitios:

1. **Consultas.** Todo modelo con organización usa `OrganizationManager` ([models.py](../organizations/models.py)): `in_organization(…)` es la forma normal, y consultar sin decir el alcance falla siempre, también en producción. Los archivos que cruzan organizaciones se declaran, con su motivo, en [test_isolation.py](../tests/test_isolation.py).
2. **Servicio.** `is_allowed` recibe la organización.
3. **Pruebas.** Cada ruta se prueba desde otra organización, también mezclando la propia en la ruta con objetos ajenos, y se comprueba que no cambia ninguna fila ([test_crossing.py](../tests/test_crossing.py)). Una ruta nueva entra sola en esa batería.

**Límite:** una consulta que parte de otro modelo, como `User.objects.filter(memberships__…)`, no pasa por ese gestor y depende de la revisión.

## API

`/api/v1/` hace lo mismo que las páginas: entrar, la cuenta propia y administrar. El porqué está en [ADR-31](06-decisiones.md#adr-31) y cómo usarla, en [Tu propio front](guias/front.md).

- **Una declaración por operación** ([operations.py](../api/operations.py)): quién puede llamarla, qué confirmación pide, el cuerpo, la respuesta y los errores. De ella salen la comprobación y el esquema, así que no se contradicen. Un método sin declarar impide cargar la ruta.
- **Quién llama:** la sesión de una persona, en una cookie, y `X-CSRFToken` en cada cambio. El directorio de miembros admite además el token de un cliente API ([ADR-23](06-decisiones.md#adr-23)).
- **Los mismos servicios que la consola,** con sus límites, su contraseña reciente y su auditoría. Lo que falta por confirmar responde 403 con `confirmation_required`: se confirma y se repite la llamada.
- **Todo error** lleva `code`, estable, y `detail`, para personas. 401 es que no ha entrado; 403, que no puede; 404, que no existe o que es de una organización que no administra. Las páginas responden siempre 404: aquí el contrato es público y un programa necesita distinguirlos.
- Un campo o un parámetro desconocido se rechaza. Las listas largas van por páginas, con cursor.
- **`x-kroniam` dice qué hace cada operación** antes de llamarla: `effect`, `risk`, `confirmation` e `idempotent`, con los nombres de Agnara ([ADR-13](06-decisiones.md#adr-13)), y quién puede, en `access`, `permission`, `scope` y `recent`.
- **Contrato:** OpenAPI 3.1, con la versión en la ruta. Incluye los extremos de OAuth y OpenID Connect. La suite compara cada respuesta con el esquema y falla si cambia sin actualizar [la copia versionada](api/openapi-v1.json): `uv run python tests/openapi.py`.
- **No se queda atrás:** [test_parity.py](../tests/test_parity.py) falla si una página hace algo que la API no puede, o al revés.
- **Su documentación,** Swagger UI (`/api/docs/`) y ReDoc (`/api/redoc/`), es pública y sale de activos locales; los datos piden sesión o token. ReDoc inserta estilos: solo en su página, la política los admite con un valor de un solo uso.

## Capacidades y configuración

Una capacidad opcional nace **desactivada** y se añade en **Consola → Capacidades**, por la API o con un archivo ([services.py](../capabilities/services.py), [test_capabilities.py](../tests/test_capabilities.py)). Se declara con sus campos, su prueba y sus dependencias en [catalog.py](../capabilities/catalog.py), o la registra al arrancar el módulo que la usa ([email_access](../email_access/capabilities.py)). La ve quien tiene `kroniam:system:read` y la cambia quien tiene `kroniam:system:manage`.

**Ocultar una opción no la protege:** desactivada, cada vista, API y flujo suyo responde 404 o un error de protocolo, con una prueba por capacidad.

| Estado | Significado |
|---|---|
| Disponible | Incluida en esta versión, sin tocar |
| Sin configurar | Se eligió, falta todo |
| Configuración incompleta | Faltan datos, una dependencia o la prueba |
| Lista para activar | Datos válidos y prueba correcta |
| Activa | En uso |
| Error de conexión | Activa, pero falla la última comprobación. No la apaga: dice desde cuándo y qué falla |
| Desactivada | Conserva los datos, no se usa |

El estado se calcula de los datos reales. Lo guardado no se usa hasta probarlo y activarlo; mientras tanto sigue lo anterior.

### De dónde sale cada valor

| Prioridad | Origen | En la consola |
|---|---|---|
| 1 | Archivo montado (`*_FILE`) o variable de entorno | Solo lectura |
| 2 | Consola, en la base de datos | Editable |
| 3 | Valor por defecto seguro | Visible |

Definir a la vez el archivo y la variable del mismo dato impide arrancar. Base de datos, directorio de datos, claves, proxies, puerto y URL pública exigen reiniciar; lo demás se cambia en marcha.

### Reglas

- **Ámbito:** lo global fija el mínimo exigido; una organización solo puede restringir más.
- **Secretos:** se cifran al guardar y nunca se devuelven. Uno guardado solo vale para la conexión con la que se escribió: si cambia el servidor, hay que escribirlo otra vez.
- **Auditoría:** quién, cuándo, qué campo y, si no es secreto ni puede ser un correo, valor anterior y nuevo.
- **Vuelta atrás:** cada cambio crea una revisión y se puede volver a la última que pasó la prueba, también con `kroniam config rollback`. Se conservan las 10 últimas y la que esté en uso.
- **Sin bloqueos:** se rechaza suspender, dar de baja o quitar el rol a un propietario, y desactivar un proveedor o las passkeys, si después ningún propietario activo puede entrar con contraseña, passkey o un proveedor activo ([reach.py](../accounts/reach.py), [test_second_factor.py](../tests/test_second_factor.py)). El correo no cuenta: puede fallar justo entonces.
