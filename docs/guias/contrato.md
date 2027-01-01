# Contrato para aplicaciones

Lo que una aplicación de terceros puede dar por seguro, en cualquier lenguaje. Para empezar con código, [integrar](integrar.md). Si las pantallas son tuyas y hablan con la API, [tu propio front](front.md).

## Qué configurar

Con una biblioteca de OpenID Connect bastan el issuer, el `client_id` y, si es de servidor, el secreto. Todo lo demás se lee de `<issuer>/.well-known/openid-configuration`: **no escribas las direcciones a mano**.

| Dato | Valor |
|---|---|
| Issuer | La URL pública de KronIAM, sin barra final |
| Flujo | Código de autorización (`response_type=code`). No hay flujo implícito, híbrido ni de contraseña |
| PKCE | `S256`, **obligatorio también con secreto** |
| Autenticación del cliente | `client_secret_basic` o `client_secret_post`. Un frontend, `none` |
| Retorno | Registrado de antemano y comparado carácter a carácter. HTTPS, o HTTP solo en la propia máquina. Se envía siempre |
| Alcances | `openid`, `profile`, `email`, `roles` |
| Firma del ID Token | RS256. Las claves cambian: usa `jwks_uri` y vuelve a leerlo ante un `kid` desconocido |

`state` y `nonce` no son obligatorios, pero envíalos: la biblioteca los comprueba al volver. La respuesta lleva `iss` (RFC 9207).

Si no usas una biblioteca, compruébalo tú: `state` e `iss` de la respuesta, también si trae un error; y del ID Token, la firma, `iss`, `aud`, `exp` y que `nonce` sea el que enviaste. Generar el `nonce` y no compararlo no protege de nada. `iss` llega siempre: si falta, rechaza la respuesta. El [ejemplo de frontend](../../examples/frontend/app.js) no comprueba la firma, porque recibe el ID Token directamente de KronIAM y solo lo usa para mostrar el nombre.

## Enviar a crear una cuenta

Un botón «Crear cuenta» usa la misma petición que «Entrar», con `prompt=create` ([especificación](https://openid.net/specs/openid-connect-prompt-create-1_0.html)). Desde la 1.1.0. La persona crea su cuenta, entra y vuelve a tu aplicación con tu `state`, tu `nonce` y tu PKCE.

| Caso | Qué ocurre |
|---|---|
| El registro abierto está apagado | `invalid_request`, como con cualquier `prompt` que no se admite. **Mira antes** si `prompt_values_supported` contiene `create` y, si no, no muestres el botón |
| Ya hay una sesión abierta | No se crea nada ni se cierra la sesión: la persona ve con qué cuenta va a entrar, también en una aplicación propia, y continúa, cancela o cambia de cuenta |
| Junto a otro valor, como `create login` | `invalid_request`: va solo |
| El correo ya tiene cuenta | La página responde lo mismo. Solo lo dice el mensaje que llega a ese correo |
| Abre el enlace del correo en otro navegador, o pasada una hora | La cuenta se crea, pero no vuelve sola a tu aplicación: que pulse «Entrar» en ella |

Volver con un código no demuestra que la cuenta sea nueva: búscala por `iss` y `sub`, como siempre. Y quien se registra entra en la organización inicial; si esa organización no usa tu aplicación, vuelve con `access_denied`.

## Cuánto duran

| Qué | Duración |
|---|---|
| Código | 60 segundos y un uso. Usarlo dos veces revoca lo emitido con él |
| ID Token | 5 minutos: demuestra un inicio de sesión, no una sesión |
| Token de acceso | 10 minutos |
| Token de renovación | 30 días. Cambia en cada uso; repetir uno gastado revoca toda su familia |

**Guarda el token de renovación nuevo antes de usar el de acceso**, y no renueves dos veces a la vez.

## Qué recibes de la persona

| Claim | Alcance | Contenido |
|---|---|---|
| `sub` | `openid` | UUID que no cambia. **Es la clave de la persona; el correo no lo es** |
| `organization` | `openid` | UUID de la organización por la que entró |
| `name` | `profile` | Nombre visible, que puede estar vacío |
| `email` | `email` | Correo, que puede cambiar |
| `email_verified` | `email` | `true`, o no aparece. Si falta, no está verificado |
| `roles` | `roles` | Códigos de sus roles en tu aplicación y esa organización |
| `permissions` | `roles` | Lo que esos roles le permiten en tu aplicación, como `facturas:leer`, si [los defines](organizaciones.md#permisos-de-una-aplicación). Solo en `userinfo` y en la introspección. Desde la 1.2.0 |
| `amr`, `acr`, `auth_time` | `openid` | [Cómo y cuándo entró](#introspección) |

**Un rol vale solo en la `organization` que lo acompaña.** Lo concede quien administra esa organización, no el propietario de KronIAM. No des con él acceso a otras organizaciones ni permisos sobre toda tu aplicación, aunque se llame `superadmin`: cualquier organización podría concedérselo a los suyos. Los privilegios globales guárdalos en tu aplicación, por `sub`.

Los tokens de acceso son **opacos**: no los descifres. Una API los comprueba con la [introspección](#introspección), y su token se pide con `resource`.

## Introspección

Cómo comprueba una API el token que recibe. En [services.py](../../oidc/services.py), probado en [test_tokens.py](../../tests/test_tokens.py) y [test_organizations.py](../../tests/test_organizations.py).

Quien pregunta se identifica con el identificador y el secreto de un cliente confidencial de la aplicación destinataria. Petición `POST` con `token`, según RFC 7662.

| Campo | Contenido |
|---|---|
| `active` | `false`, sin nada más, si el token caducó, se revocó, es de otra audiencia, o su usuario, servicio, cliente u organización no están activos, o la persona ya no puede usar la aplicación por esa organización |
| `iss` | La URL pública |
| `sub` | UUID del usuario. De un [servicio o agente](servicios.md), su `client_id` |
| `subject_type` | `person`, `service` o `agent`, desde la 1.1.0. **Míralo antes de tratar `sub` como una persona** |
| `aud` | Recursos registrados para los que vale |
| `client_id`, `scope`, `iat`, `exp` | Los del token. `iat`, cuándo se emitió, desde la 1.1.0 |
| `organization` | UUID de la organización elegida al entrar ([ADR-23](../06-decisiones.md#adr-23)). El ID Token y `userinfo` la dicen también |
| `roles` | Códigos de los roles del usuario **en la aplicación de `aud` y esa organización**. Se calculan al preguntar |
| `permissions` | Lo que dan esos roles, si la aplicación define permisos. Desde la 1.2.0 |
| `auth_time`, `acr` | Cuándo y cómo entró la persona. No aparecen en un servicio ni en un agente. Desde la 1.2.0 |

Nunca incluye correo, roles de otra aplicación ni roles de plataforma.

El ID Token dice cómo entró la persona, para que la aplicación decida ([test_second_factor.py](../../tests/test_second_factor.py)):

| Claim | Valor |
|---|---|
| `amr` | `pwd` si escribió su contraseña; `otp` y `mfa` si dio el segundo factor. `pop` y `mfa` si entró con una passkey. No aparece si entró solo con un proveedor externo o con un código por correo |
| `acr` | `"2"` con segundo factor o passkey; `"1"` sin él |
| `auth_time` | Cuándo. Para exigir que sea reciente, `max_age` o `prompt=login` |

`acr_values` en la petición no obliga a nada: la aplicación debe mirar el `acr` que recibe.

**Exigir más en una operación.** Una API puede pedir para borrar algo un acceso de hace menos de cinco minutos, o con segundo factor: mira `auth_time` y `acr` en la introspección y, si no llega, responde 401 con `error="insufficient_user_authentication"` y `max_age` ([RFC 9470](https://www.rfc-editor.org/rfc/rfc9470)). La aplicación vuelve a pedir la entrada con ese `max_age`. Renovar un token no cambia su `auth_time`.

**Varios servicios por petición.** Cada servicio valida el token que recibe y puede guardar la respuesta un máximo de 60 s y nunca más allá de `exp`, con el SHA-256 del token como clave. Ese es el retraso con que notará una suspensión. Las respuestas `active: false` no hace falta guardarlas. Los servicios de una misma aplicación comparten audiencia; si deben aislarse entre sí, son aplicaciones distintas.

### No reenvíes el token

El token de una persona vale para **la aplicación de su audiencia y nada más**. No lo envíes a otra aplicación, a un servidor MCP ajeno, a un proveedor de modelos ni a un modelo: quien lo recibe puede usarlo contra tu API como si fuera esa persona.

- **KronIAM lo impide solo en parte:** otra aplicación que pregunte por él recibe `active: false`. Pero quien lo recibe ya lo tiene, y los servicios de tu misma aplicación sí lo aceptan.
- **Hoy, para llamar a otra aplicación,** usa una [cuenta de servicio](servicios.md) registrada en ella, comprueba antes el permiso en tu servidor y envía solo la persona y la organización que devolvió la introspección. El destino confía entonces en tu servicio, no en la persona: dale el mínimo.
- **Si tu API pregunta por un token de otra,** KronIAM responde `active: false` y lo deja en su auditoría: es la señal de que alguien los reenvía.
- **No existe todavía** el canje por un token de otra audiencia ([roadmap](../13-roadmap.md#agentes)).

### Filtrar documentos y herramientas

Con lo que devuelve la introspección, tu servidor puede decidir qué documentos se buscan o qué herramientas se ofrecen:

| Para | Usa | Cuidado |
|---|---|---|
| Separar empresas | `organization` | Siempre, y antes que nada |
| Lo de una persona | `sub` | Nunca el correo |
| Lo de un perfil, o una herramienta | `permissions`, o `roles` | Solo dentro de esa `organization`. Una herramienta sin permiso ni rol declarado se deniega |

- Los principales de una consulta salen de esta respuesta, en el servidor. Nunca del navegador, del cuerpo de la petición ni del modelo.
- El filtro va **dentro de la consulta**, no sobre los resultados.
- KronIAM no conoce tus documentos: qué puede ver cada principal lo guarda tu aplicación. Los grupos no se comunican; un rol de aplicación concedido a un grupo sí llega en `roles`.

**Cómo se pide.** La aplicación pide `resource` con su identificador de recurso al autorizar o al canjear; solo admite el suyo. Se guarda con el servidor en minúsculas y sin el puerto por defecto, y así llega en `aud`; las aplicaciones registradas antes conservan el que tenían. Sin él, el token sirve para `userinfo` pero ninguna API lo acepta. Un token de renovación o desconocido responde `active: false`. Sin identificarse, o con un cliente sin secreto, la respuesta es 401.

**Latencia medida** el 2026-12-21: mediana de 15 ms por consulta en SQLite y en PostgreSQL 18, con el servidor de pruebas de Django en un portátil, sin red ni TLS; como mucho seis consultas a la base. Falta medirla de extremo a extremo.

## Sin una persona delante

`client_credentials` sirve para dos cosas:

- Un [servicio o un agente](servicios.md) llama a la API de la aplicación donde está registrado, con `resource` obligatorio. Desde la 1.1.0.
- Un cliente **API** lee el [directorio de miembros](organizaciones.md#directorio-de-miembros-para-una-aplicación) de una organización que se lo dio.

No hay todavía canje de tokens ni agentes que actúen en nombre de una persona. El resto de la API de KronIAM necesita la sesión de una persona: es la que usa [tu propio front](front.md).

## Errores que debes tratar

| Respuesta | Qué hacer |
|---|---|
| `access_denied` al volver | La persona no dio permiso o no puede usar tu aplicación. No lo reintentes solo |
| `invalid_request` con `prompt=create` | El registro abierto está apagado, o va con otro valor: repite sin él |
| `login_required`, `consent_required` | Pediste `prompt=none` y hace falta la persona: repite sin él |
| `invalid_grant` al canjear o renovar | Envía a la persona a iniciar sesión. Ocurre al caducar, al cambiar ella su contraseña, al retirar el permiso, al suspenderla o si su organización [exige más](organizaciones.md#exigir-más-para-entrar) |
| `invalid_target` | `resource` no es el de tu aplicación, o falta y es obligatorio |
| `401` o `active: false` en tu API | Responde 401; la aplicación renueva una vez y, si falla, vuelve a iniciar sesión |
| Página de KronIAM con un código de error | El cliente o el retorno no coinciden con lo registrado: por seguridad no se vuelve a la aplicación |

## Salir

Lleva a la persona a `end_session_endpoint`, por `GET` o por `POST`, con `id_token_hint` o `client_id` y un `post_logout_redirect_uri` registrado. Con el retorno solo, sin ninguno de los dos, responde 400. KronIAM pregunta antes de cerrar, salvo a una aplicación [propia](integrar.md#que-tus-usuarios-no-vean-kroniam) que envía el `id_token_hint` de esa misma persona. No avisa a las demás aplicaciones: cada una cierra su propia sesión.

## Qué no cambiará sin aviso

KronIAM usa versiones `MAYOR.MENOR.PARCHE`. Dentro de la misma versión mayor se mantienen:

- los parámetros, claims y errores de esta página y de la introspección;
- `/api/v1/`, según su [esquema](../api/openapi-v1.json);
- el manifiesto de `kroniam register-application`, el archivo de `kroniam config apply` y las variables `KRONIAM_*` documentadas.

Pueden añadirse claims, campos, alcances y valores nuevos: **ignora lo que no conozcas**. No son contrato el HTML de las páginas, las tablas de la base, el texto de los mensajes ni la forma de los tokens.

La excepción es la seguridad: un fallo puede obligar a romper algo en una versión menor. Se dirá en sus notas.

## Antes de ir a producción

1. KronIAM con TLS y dominio propio ([producción](produccion.md)). El issuer no debe cambiar después: las aplicaciones y las passkeys dependen de él.
2. Una versión estable de la imagen, fijada por número.
3. El secreto, fuera del código y del navegador.
4. Probado: entrar, negar el permiso, renovar, salir y suspender a la persona mientras usa la aplicación.
