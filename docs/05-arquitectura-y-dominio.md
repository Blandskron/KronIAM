# 05. Arquitectura, dominio y capacidades

Describe lo que existe; lo previsto está en el [roadmap](13-roadmap.md) y en [agentes](11-agentes-mcp-a2a.md). Las decisiones y sus alternativas están en [06](06-decisiones.md).

## Alcance

KronIAM es un proveedor de identidad y acceso autohospedable, para equipos con varias aplicaciones propias y para productos con varios clientes. Quien se integra puede usar cualquier lenguaje: el contrato son OIDC y OAuth 2.0, y **no necesita Agnara, Django ni bibliotecas de BLANDSKRON**.

| Dentro | Fuera |
|---|---|
| Identidad local, sesiones, roles y permisos | Planes, suscripciones, cobros y *entitlements* comerciales |
| Proveedor OIDC/OAuth 2.0 | Provisión operativa de otros productos (WhatsApp, CRM, IA) |
| Consola, panel personal, Django Admin técnico | Gateway de API: el patrón de Identity Bridge es una opción del consumidor |
| Capacidades opcionales: correo, MFA, passkeys, proveedores externos, invitaciones | Directorio de red (LDAP/Kerberos), gestión de dispositivos y PAM |
| Identidad para agentes y servidores MCP/A2A (previsto) | Ejecutar o alojar modelos de IA |

## Forma general

**Monolito modular Django, un proceso web y una base de datos.** Una sola autoridad de identidad, sesiones y tokens.

```mermaid
flowchart LR
  P[Persona / navegador] -->|HTTPS| X[Proxy inverso opcional]
  C[Aplicación cliente OIDC] -->|HTTPS| X
  X --> K
  subgraph K[Contenedor KronIAM]
    UI[Consola, cuenta y asistente]
    OP[Proveedor OIDC]
    API[API de administración]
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
| `installation` | Estado de instalación, código de arranque, recuperación, copia y paso a PostgreSQL | todos los anteriores |
| `email_access` | Recuperar, verificar, registrarse y entrar con lo que llega al correo. Sus tablas están en `accounts` | core, audit, capabilities, accounts, organizations, installation |
| `social_access` | Entrar, vincular y desvincular con Google, Microsoft, GitHub y OpenID Connect. Sus tablas son las de allauth | core, audit, capabilities, accounts, authorization, installation, email_access |
| `passkeys` | Crear, usar y retirar passkeys. Se guardan en la tabla de allauth | core, audit, capabilities, accounts, authorization, installation, email_access |
| `importing` | `kroniam import-users` y la correspondencia con los identificadores de origen | core, audit, accounts, organizations, authorization, installation, social_access |
| `invitations` | Invitar a una organización y aceptar, con cuenta o creándola. La tabla es de `organizations` | core, audit, capabilities, accounts, organizations, authorization, installation, email_access |
| `applications` | Aplicación, cliente OAuth y qué organizaciones la usan | core, accounts, organizations, authorization, audit |
| `oidc` | Integración con DOT: autorización, tokens, claims, descubrimiento, consentimiento | core, accounts, organizations, applications, authorization, installation, capabilities, audit |
| `console`, `account_portal`, `api` | Presentación | servicios de los anteriores |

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
| MFA y proveedores | django-allauth 65.23.3, sin sus páginas; `qrcode` para el código QR; `requests` y `urllib3` para salir | [ADR-06](06-decisiones.md#adr-06) |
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
  Application ||--o{ Role : define
  Role }o--o{ Permission : incluye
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
| **ApplicationRole**, **ApplicationRoleAssignment** | Rol que define una aplicación, con código único en ella; se asigna a una persona en una organización que la usa, con caducidad opcional. En `applications`, no en `authorization`: KronIAM no decide nada con ellos, solo los comunica |
| **Permission** | Código estable `aplicación:recurso:acción`. Los de KronIAM se declaran en código ([catalog.py](../authorization/catalog.py)), sin tabla; los de aplicación los crea su administrador |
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
| Aplicación | Roles propios de cada aplicación | Los define quien la administra; los concede quien tiene `kroniam:roles:assign` en la organización que la usa | Solo esa aplicación y esa organización. No dan permisos en KronIAM |
| Recurso | "Editar el documento 42" | La propia aplicación | KronIAM no lo conoce |

- Nadie concede ni retira un rol con permisos que no tiene en ese ámbito ([people.py](../authorization/people.py)).
- Los cambios de personas y roles van de uno en uno, y se deshace el que deje la instancia sin propietario activo.
- `platform.owner` **no** obtiene acceso automático a los datos de las aplicaciones.
- La consola usa roles, no `is_superuser`. Ese indicador solo abre Django Admin y se da al propietario inicial.
- Denegación por defecto. La única decisión es `is_allowed` ([services.py](../authorization/services.py)): exige persona activa y asignación sin caducar. Un rol de organización exige además membresía activa y organización activa, y vale igual si llega por un grupo.
- Una organización no se queda sin propietario: no se retira, saca ni suspende al último `org.owner`, directo o por un grupo ([people.py](../authorization/people.py)).

### Roles del sistema

| Permiso | `platform.owner` | `platform.auditor` | `org.owner` | `org.admin` |
|---|---|---|---|---|
| `kroniam:system:read` | Sí | Sí | — | — |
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

## Capacidades y configuración

Una capacidad opcional nace **desactivada** y se añade en **Consola → Capacidades** ([services.py](../capabilities/services.py), [test_capabilities.py](../tests/test_capabilities.py)). Se declara con sus campos, su prueba y sus dependencias en [catalog.py](../capabilities/catalog.py), o la registra al arrancar el módulo que la usa ([email_access](../email_access/capabilities.py)). La ve quien tiene `kroniam:system:read` y la cambia quien tiene `kroniam:system:manage`.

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
