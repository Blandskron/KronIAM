# 12. Interfaces y documentación

Estado: funcionan el inicio de la consola, Organizaciones, Aplicaciones, Personas, Sistema, la cuenta personal, Django Admin y la base visual ([core/templates](../core/templates/core/base.html)). Lo demás es `PROPUESTA`.

## Tres superficies

| | Consola | Cuenta personal | Django Admin |
|---|---|---|---|
| Ruta | `/console/` | `/account/` | `/django-admin/` |
| Para | Administradores según rol | Cualquier usuario activo | Propietario, como herramienta técnica |
| Contiene | Aplicaciones, usuarios, roles, capacidades, auditoría | Nombre, contraseña, sesiones y permisos dados a aplicaciones. Después, MFA y cuentas vinculadas (E4) | Diagnóstico: los campos listados en [admin.py](../console/admin.py) |
| Escritura | Por servicios de dominio | Por servicios de dominio | **Ninguna**, para no saltarse reglas ni auditoría |
| No es | — | Una versión reducida de la consola | La interfaz del producto |

Un usuario normal que abre `/console/` recibe 404. Cada vista declara su acceso con el mismo decorador que lo comprueba: `public`, `session_required` ([core/access.py](../core/access.py)) o `permission_required` ([authorization/access.py](../authorization/access.py)).

### Mapa inicial de la consola

- **Inicio:** estado real de la instancia y siguiente paso recomendado.
- **Aplicaciones** (E3, [hecho](../console/applications.py)): las de la organización del selector. Registrar de tipo web, frontend o API; issuer y descubrimiento con botón de copia; el secreto se ve una vez y pide la contraseña reciente; retornos, activar y desactivar; roles y a quién se conceden, a personas con caducidad o a grupos. La guía es [integrar](guias/integrar.md).
- **Personas** (E2): alta, suspensión, baja, roles y cierre de sesiones.
- **Capacidades** (E4): activas arriba; el resto tras "Añadir capacidad".
- **Auditoría** (E2) y **Sistema** (E1): versión, base, URL pública, copia y mantenimiento.
- **Organizaciones** (E5, [hecho](../console/organizations.py)): la plataforma las crea y suspende; quien administra una ve solo las suyas, con sus miembros, roles y grupos. El selector de la cabecera aparece si la persona administra más de una. La navegación muestra solo los apartados permitidos ([context.py](../console/context.py)).

## Tecnología

Plantillas Django con componentes reutilizables y poco JavaScript, servido localmente. Todo formulario funciona sin JavaScript. El único guion sigue el tema del sistema; sin él se usa el claro o el elegido a mano. No hay SPA: ninguna pantalla prevista la necesita.

## KronDesignSystem

Consultado el 2026-12-20 y, sin cambios, el 2026-12-21: `HEAD` `980c1229320e7b8849ce16c708780378ea0d41a2`, licencia MIT.

| Hecho verificado | Consecuencia |
|---|---|
| Única versión útil en npm: `@blandskron/design-system` **0.1.0-alpha.1** | Estado `EXPERIMENTAL`; se fija exacta y puede cambiar |
| El paquete trae la hoja ya compilada y no necesita Node | Los archivos usados están en [core/static/kds](../core/static/kds/origin.json) con la integridad de npm y el hash de cada uno; una prueba los compara |
| Identidad `kroniam` registrada con acento **`#0891B2`**, provisional | Se usa sin inventar otros colores; el texto sobre el acento lo calcula el sistema |
| Activación: `.kron`, `data-brand="kroniam"`, `data-theme`, `data-density` | Plantilla base |
| Tipografías OFL e iconos ISC/MIT | Se incluyen con sus avisos |
| WCAG 2.2 AA es su objetivo, no una certificación | KronIAM hace sus propias pruebas |
| Los logotipos requieren autorización aparte | El propietario entregó el de BLANDSKRON y forma la firma del pie; está fuera de la licencia del código ([NOTICE](../core/static/brand/NOTICE)) |

No se abrió su sitio web; los datos salen del repositorio y de npm. Las [piezas](19-evolucion-visual.md#piezas) reúnen sus clases en una capa propia, para absorber cambios de la versión alfa en un solo lugar; las pantallas anteriores pasan a ellas en T9-04 y T9-05.

Cómo evolucionan la identidad, el tema y las pantallas está en [19](19-evolucion-visual.md).

### Accesibilidad

Teclado completo, foco visible, errores asociados a su campo, contraste AA, respeto a movimiento reducido, claro y oscuro según el sistema con selección manual. [test_browser.py](../tests/test_browser.py) recorre la instalación, la consola, las personas y la recuperación en Chrome solo con teclado, pasa axe en ambos temas y comprueba 320 y 1280 px. Faltan otros navegadores y una revisión manual con lector de pantalla (T9-06).

## API

- OpenAPI 3.1 con `drf-spectacular`, versión en ruta: `/api/v1/`. Ofrece la cuenta propia, las personas con sus roles y la auditoría, y el directorio de miembros para aplicaciones ([ADR-23](06-decisiones.md#adr-23)).
- **Solo lectura.** Suposición: hasta E3 no hay tokens, y con la sola sesión un cambio sensible se saltaría la confirmación de la contraseña. Consecuencia: los cambios se hacen en la consola, y añadirlos después no rompe v1.
- Usa la sesión de la consola, salvo el directorio, que solo acepta el token de un cliente API. Sin ellos responde 401 y sin permiso, 403, a diferencia de las páginas, que dan 404: el contrato es público y un programa necesita distinguirlos.
- Todo error lleva `code`, estable, y `detail`, para personas. Un parámetro desconocido se rechaza. Las listas se paginan por cursor.
- Swagger UI (`/api/docs/`) y ReDoc (`/api/redoc/`) con activos locales, tras iniciar sesión con rol. ReDoc inserta estilos: solo en su página, la política los admite con un valor de un solo uso.
- La suite valida el esquema, compara cada respuesta con él y falla si cambia sin actualizar [la copia versionada](api/openapi-v1.json): `uv run python tests/openapi.py`.
- Cada endpoint declara su acceso; uno sin clasificar rompe la suite, idea tomada de `auth-1`.
- **OAuth/OIDC se documenta aparte**: son protocolos estándar, no parte del CRUD, y Swagger no los explica bien.

## Contrato de introspección

Estado: `IMPLEMENTADO` en T3-05, T3-06 y T5-07 ([services.py](../oidc/services.py), [test_tokens.py](../tests/test_tokens.py), [test_organizations.py](../tests/test_organizations.py)).

Quien pregunta se identifica con el identificador y el secreto de un cliente confidencial de la aplicación destinataria. Petición `POST` con `token`, según RFC 7662.

| Campo | Contenido |
|---|---|
| `active` | `false`, sin nada más, si el token caducó, se revocó, es de otra audiencia o de un servicio, o su usuario, cliente u organización no están activos, o la persona ya no puede usar la aplicación por esa organización |
| `iss` | La URL pública |
| `sub` | UUID del usuario |
| `aud` | Recursos registrados para los que vale |
| `client_id`, `scope`, `exp` | Los del token |
| `organization` | UUID de la organización elegida al entrar ([ADR-23](06-decisiones.md#adr-23)). El ID Token y `userinfo` la dicen también |
| `roles` | Códigos de los roles del usuario **en la aplicación de `aud` y esa organización**. Se calculan al preguntar |

Nunca incluye correo, roles de otra aplicación ni roles de plataforma.

**Varios servicios por petición.** Cada servicio valida el token que recibe y puede guardar la respuesta un máximo de 60 s y nunca más allá de `exp`, con el SHA-256 del token como clave. Ese es el retraso con que notará una suspensión. Las respuestas `active: false` no hace falta guardarlas. Los servicios de una misma aplicación comparten audiencia; si deben aislarse entre sí, son aplicaciones distintas.

**Cómo se pide.** La aplicación pide `resource` con su identificador de recurso al autorizar o al canjear; solo admite el suyo. Sin él, el token sirve para `userinfo` pero ninguna API lo acepta. Un token de renovación o desconocido responde `active: false`. Sin identificarse, o con un cliente sin secreto, la respuesta es 401.

**Latencia medida** el 2026-12-21: mediana de 15 ms por consulta en SQLite y en PostgreSQL 18, con el servidor de pruebas de Django en un portátil, sin red ni TLS; como mucho seis consultas a la base ([test_tokens.py](../tests/test_tokens.py)). No incluye la red ni un servidor de producción: T3-08 lo medirá de extremo a extremo.

**Access token JWT (RFC 9068).** Sigue fuera ([ADR-05](06-decisiones.md#adr-05)): la latencia medida no lo justifica.

## Documentación del producto

| Documento | Público | Etapa |
|---|---|---|
| [Instalar en local](guias/instalar.md) | Todos | E1, hecha |
| [Copia, restauración y actualización](guias/copia.md) | Operadores | E1, hecha |
| [Recuperar el acceso de administrador](guias/recuperar.md) | Operadores | E1, hecha |
| [Personas y roles](guias/personas.md) | Propietarios | E2 |
| [Auditoría, mantenimiento y API](guias/auditoria.md) | Propietarios y operadores | E2, hecha |
| [Producción con Compose y TLS](guias/produccion.md) | Operadores | E3, hecha |
| [Integrar una aplicación](guias/integrar.md): Django, FastAPI, frontend con PKCE y Node | Integradores | E3, hecha |
| [Organizaciones, grupos y administración delegada](guias/organizaciones.md) | Propietarios | E5, hecha |
| Conceptos OIDC de KronIAM: endpoints, claims, revocación | Integradores | E3 |
| Guías de proveedores | Administradores | E4 |
| Proteger un servidor MCP | Integradores | E6 |
| Limitaciones y matriz de capacidades | Todos | Cada etapa |

[test_guides.py](../tests/test_guides.py) ejecuta las órdenes de las guías de E1 tal como están escritas. Cada quickstart es un proyecto ejecutable de [examples/](../examples) que la CI prueba contra la imagen en Chrome ([test_examples.py](../tests/test_examples.py)); el Compose de producción, con TLS ([test_production.py](../tests/test_production.py)). Una guía cuya prueba falla no se publica.

## Documentación para agentes de código

`AGENTS.md` en la raíz es la única fuente de reglas. Si se añade `llms.txt`, será un índice generado que enlaza a los mismos documentos, sin reglas propias. Los archivos equivalentes dentro de las referencias son históricos.
