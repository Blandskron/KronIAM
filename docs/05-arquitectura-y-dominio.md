# 05. Arquitectura y modelo de dominio

Lo que lleva una etapa (E6 a E8) todavía no existe: es el diseño previsto. Las decisiones y sus alternativas están en [06](06-decisiones.md).

## Alcance

KronIAM es un proveedor de identidad y acceso autohospedable, para equipos con varias aplicaciones propias y para productos con varios clientes. Quien se integra puede usar cualquier lenguaje: el contrato son OIDC y OAuth 2.0, y **no necesita Agnara, Django ni bibliotecas de BLANDSKRON**.

| Dentro | Fuera |
|---|---|
| Identidad local, sesiones, roles y permisos | Planes, suscripciones, cobros y *entitlements* comerciales |
| Proveedor OIDC/OAuth 2.0 | Provisión operativa de otros productos (WhatsApp, CRM, IA) |
| Consola, panel personal, Django Admin técnico | Gateway de API: el patrón de Identity Bridge es una opción del consumidor |
| Capacidades opcionales: correo, MFA, social, organizaciones, agentes | Directorio de red (LDAP/Kerberos), gestión de dispositivos y PAM |
| Emisión de identidad para agentes y servidores MCP/A2A | Ejecutar o alojar modelos de IA |

Registrar un agente no equivale a implementar A2A, y el perfil SQLite es de un solo nodo.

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
| `capabilities` | Centro de configuración y correo SMTP. Quien lo llama comprueba el permiso: está por debajo de `authorization` | core, audit |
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
| `oidc` | Integración con DOT: autorización, tokens, claims, descubrimiento, consentimiento | core, accounts, organizations, applications, authorization, installation, audit |
| `machine` (E6) | Cuentas de servicio, agentes, claves de API | applications, authorization |
| `delegation` (E7) | Delegación y aprobaciones | machine, authorization |
| `console`, `account_portal`, `api` | Presentación | servicios de los anteriores |
| `integrations/agnara` (E6, opcional) | Superficie administrativa MCP/A2A | servicios; **nadie depende de él** |

Reglas:

1. Las interfaces llaman a servicios; no escriben modelos.
2. Cada servicio recibe un **actor** explícito y comprueba la autorización dentro.
3. Las dependencias van en un solo sentido; lo verifica una prueba de imports.
4. Toda operación con efecto escribe su evento de auditoría en la misma transacción, con `audit.services.record`, que falla fuera de una.

### Tecnología de partida

| Pieza | Elección | Evidencia | Se confirma en |
|---|---|---|---|
| Python | 3.14 | [Correcciones activas, soporte hasta 2030-10](https://devguide.python.org/versions/); Agnara exige ≥ 3.14 | En uso |
| Django | 5.2 LTS (5.2.20 al consultar) | [Soporte hasta abril de 2028](https://www.djangoproject.com/download/); [Python 3.14 desde 5.2.8](https://docs.djangoproject.com/en/5.2/faq/install/) | En uso |
| Proveedor OIDC | django-oauth-toolkit 3.4.2 | [Cambios 3.4](https://raw.githubusercontent.com/django-oauth/django-oauth-toolkit/3.4.2/CHANGELOG.md) | En uso, con `oauthlib` 4.0 y `jwcrypto` 1.6. Lo que se le cambia está en [ADR-03](06-decisiones.md#adr-03) |
| MFA y proveedores | django-allauth 65.23.2, sin sus páginas; `qrcode` para el código QR; `requests` y `urllib3` para salir | [MFA](https://docs.allauth.org/en/latest/mfa/introduction.html) | En uso ([ADR-06](06-decisiones.md#adr-06)) |
| Passkeys | `fido2` 2.3 | [Biblioteca de Yubico](https://github.com/Yubico/python-fido2) | En uso, directa ([ADR-06](06-decisiones.md#adr-06)) |
| API | DRF 3.18.3 y drf-spectacular 0.30.0 con *sidecar* | Sin su explorador: sus estáticos no se publican | En uso |
| Contraseñas | Argon2id (`argon2-cffi` 25.1.0) | OWASP | En uso |
| Cifrado | `cryptography` 51 (AES-256-GCM) | Biblioteca establecida | En uso |
| Estáticos | WhiteNoise 6.12, sin paso de recopilación | Metadatos de PyPI | En uso |
| Servidor | Gunicorn 27.0.1, hilos | Sus clasificadores llegan a Python 3.13; pasa las pruebas de la imagen en 3.14 | En uso |
| Interfaz | Plantillas Django y KronDesignSystem | [12](12-interfaces-y-documentacion.md) | En uso |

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
  Organization ||--o{ ServiceAccount : posee
  Organization ||--o{ AgentIdentity : posee
  User ||--o{ AgentIdentity : responde_por
  ServiceAccount ||--o{ Credential : usa
  AgentIdentity ||--o{ Credential : usa
  User ||--o{ Consent : otorga
  AgentIdentity ||--o{ Delegation : recibe
  Delegation ||--o{ Approval : exige
```

| Entidad | Campos y reglas esenciales | Etapa |
|---|---|---|
| **InstallationState** | Fila única. `uninitialized` → `initialized`. `instance_id`, fecha, versión | E1 |
| **User** | UUID propio desde la primera migración, que es el `sub`. Correo normalizado único, en minúsculas y solo ASCII; sin nombre de usuario. Estado: `invited`, `active`, `suspended`, `deleted` | E1 |
| **AuditEvent** | Solo inserción: actor, sujeto, acción, objetivo, organización, resultado, correlación. Guarda identificadores, no claves foráneas ni correos | E1 |
| **PasswordLink**, **RecoveryLink**, **VerificationLink**, **SignupLink**, **LoginCode** | De un uso y con caducidad; solo guardan el hash. El enlace entregado en mano y el pedido por correo van aparte: pedir uno no anula el otro. Con otra contraseña dejan de valer los de entrar | E1 y E4 |
| **Organization** | UUID, slug, estado y políticas de acceso. Existe siempre una **por defecto** | E1 (tabla), E2 (reglas) |
| **Membership** | Única por (usuario, organización). `invited`, `active`, `suspended`, `revoked` | E1 (tabla), E2 (reglas) |
| **Invitation** | Una pendiente por correo y organización, con el hash del enlace y si salió por correo. Se borra al usarla, anularla o caducar | E5 |
| **Role**, **RoleAssignment** | Ámbito `platform` u `organization`. Asignación: sujeto, rol, ámbito, quién la concedió y caducidad opcional. Los roles del sistema no se editan | E1 (tablas), E2 (roles del sistema) |
| **ApplicationRole**, **ApplicationRoleAssignment** | Rol que define una aplicación, con código único en ella; se asigna a una persona en una organización que la usa, con caducidad opcional. En `applications`, no en `authorization`: KronIAM no decide nada con ellos, solo los comunica | E3 |
| **Permission** | Código estable `aplicación:recurso:acción`. Los de KronIAM se declaran en código ([catalog.py](../authorization/catalog.py)), sin tabla; los de aplicación los crea su administrador | E2 y E3 |
| **UserSession** | Sesión de servidor, hora de la contraseña, dirección y navegador. La última actividad y cómo se entró salen de la sesión de Django | E2 |
| **Authenticator** (allauth), **TotpUse** | Secreto TOTP y semilla de los códigos de recuperación, cifrados. La segunda tabla guarda el último código usado, para que no valga dos veces | E4 |
| **Application**, **ApplicationAccess** | Producto registrado; pertenece a una organización. Declara un código único en la instancia y su identificador de recurso (audiencia). La segunda tabla dice qué organizaciones la usan, incluida la dueña; un rol de aplicación se asigna a un usuario en una de ellas | E3 |
| **Client** | Modelo intercambiable de DOT ligado a la aplicación, que puede tener varios: hoy, web con secreto o frontend sin él. Retornos exactos | E3 |
| **SigningKey** | `kid`, clave privada cifrada con la maestra y desde cuándo firma. Siguiente, activa o retirándose se deduce de las fechas | E3 |
| **Consent** | Único por (usuario, cliente): alcances y fecha. Retirarlo borra la fila y lo emitido; la auditoría lo conserva | E3 |
| **SocialAccount** (allauth) | Única por (proveedor, `sub` externo), y una por persona y proveedor. Solo guarda además el correo, informativo, nunca clave. Sin tokens del proveedor | E4 |
| **CapabilityConfig** | Capacidad, ámbito, revisión, datos y secretos cifrados | E4 |
| **Group**, **GroupMember**, **GroupRole** | Pertenece a una organización, con nombre único en ella. No concede nada por sí mismo: sus miembros, que deben serlo de la organización, reciben sus roles de organización. Nunca de plataforma ([ADR-21](06-decisiones.md#adr-21), [groups.py](../authorization/groups.py)) | E5 |
| **ApplicationRoleGroupAssignment** | Rol de aplicación concedido a un grupo: lo tienen sus miembros mientras sigan en él | E5 |
| **ServiceAccount** | Identidad no humana con organización y responsable | E6 |
| **AgentIdentity** | Como la anterior, más responsable humano obligatorio, propósito, caducidad y suspensión inmediata | E6 |
| **Credential** | Secreto de cliente, clave de API o clave pública. Solo hash o parte pública | E6 |
| **Delegation**, **Approval** | [11](11-agentes-mcp-a2a.md) | E7 |

### Autoridad y ámbitos

| Nivel | Ejemplo | Quién lo concede | Límite |
|---|---|---|---|
| Plataforma | `platform.owner`, `platform.auditor` | Otro propietario | Al menos un propietario activo |
| Organización | `org.owner`, `org.admin` | Propietario de la organización | Solo su organización |
| Aplicación | Roles propios de cada aplicación | Los define quien la administra; los concede quien tiene `kroniam:roles:assign` en la organización que la usa | Solo esa aplicación y esa organización. No dan permisos en KronIAM |
| Recurso | "Editar el documento 42" | La propia aplicación | KronIAM no lo conoce hasta E8 |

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

Toda entidad propia de una organización lleva su clave **no nula** desde que se crea y apunta a la organización por defecto. Crear más organizaciones no reescribe filas: la nueva nace vacía (T5-01, comprobado contando las sentencias `UPDATE`).

El aislamiento se aplica en tres sitios:

1. **Consultas.** Todo modelo con organización usa `OrganizationManager` ([models.py](../organizations/models.py)): `in_organization(…)` es la forma normal, y consultar sin decir el alcance falla siempre, también en producción. Los archivos que cruzan organizaciones se declaran, con su motivo, en [test_isolation.py](../tests/test_isolation.py).
2. **Servicio.** `is_allowed` recibe la organización.
3. **Pruebas.** Cada ruta se prueba desde otra organización, también mezclando la propia en la ruta con objetos ajenos, y se comprueba que no cambia ninguna fila ([test_crossing.py](../tests/test_crossing.py)). Una ruta nueva entra sola en esa batería.

**Límite:** una consulta que parte de otro modelo, como `User.objects.filter(memberships__…)`, no pasa por ese gestor y depende de la revisión.

La seguridad por filas de PostgreSQL queda para E8 como refuerzo; SQLite no la ofrece.
