# Contrato para aplicaciones

Lo que una aplicación de terceros puede dar por seguro, en cualquier lenguaje. Para empezar con código, [integrar](integrar.md).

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
| `amr`, `acr`, `auth_time` | `openid` | [Cómo y cuándo entró](#introspección) |

**Un rol vale solo en la `organization` que lo acompaña.** Lo concede quien administra esa organización, no el propietario de KronIAM. No des con él acceso a otras organizaciones ni permisos sobre toda tu aplicación, aunque se llame `superadmin`: cualquier organización podría concedérselo a los suyos. Los privilegios globales guárdalos en tu aplicación, por `sub`.

Los tokens de acceso son **opacos**: no los descifres. Una API los comprueba con la [introspección](#introspección), y su token se pide con `resource`.

## Introspección

Cómo comprueba una API el token que recibe. En [services.py](../../oidc/services.py), probado en [test_tokens.py](../../tests/test_tokens.py) y [test_organizations.py](../../tests/test_organizations.py).

Quien pregunta se identifica con el identificador y el secreto de un cliente confidencial de la aplicación destinataria. Petición `POST` con `token`, según RFC 7662.

| Campo | Contenido |
|---|---|
| `active` | `false`, sin nada más, si el token caducó, se revocó, es de otra audiencia o de un servicio, o su usuario, cliente u organización no están activos, o la persona ya no puede usar la aplicación por esa organización |
| `iss` | La URL pública |
| `sub` | UUID del usuario |
| `aud` | Recursos registrados para los que vale |
| `client_id`, `scope`, `exp` | Los del token |
| `organization` | UUID de la organización elegida al entrar ([ADR-23](../06-decisiones.md#adr-23)). El ID Token y `userinfo` la dicen también |
| `roles` | Códigos de los roles del usuario **en la aplicación de `aud` y esa organización**. Se calculan al preguntar |

Nunca incluye correo, roles de otra aplicación ni roles de plataforma.

Con el alcance `email`, el ID Token y `userinfo` añaden `email_verified: true` cuando la persona demostró que recibe ese correo. Si no, el claim no aparece: no debe leerse como verificado.

El ID Token dice cómo entró la persona, para que la aplicación decida ([test_second_factor.py](../../tests/test_second_factor.py)):

| Claim | Valor |
|---|---|
| `amr` | `pwd` si escribió su contraseña; `otp` y `mfa` si dio el segundo factor. `pop` y `mfa` si entró con una passkey. No aparece si entró solo con un proveedor externo o con un código por correo |
| `acr` | `"2"` con segundo factor o passkey; `"1"` sin él |
| `auth_time` | Cuándo. Para exigir que sea reciente, `max_age` o `prompt=login` |

`acr_values` en la petición no obliga a nada: la aplicación debe mirar el `acr` que recibe.

**Varios servicios por petición.** Cada servicio valida el token que recibe y puede guardar la respuesta un máximo de 60 s y nunca más allá de `exp`, con el SHA-256 del token como clave. Ese es el retraso con que notará una suspensión. Las respuestas `active: false` no hace falta guardarlas. Los servicios de una misma aplicación comparten audiencia; si deben aislarse entre sí, son aplicaciones distintas.

**Cómo se pide.** La aplicación pide `resource` con su identificador de recurso al autorizar o al canjear; solo admite el suyo. Sin él, el token sirve para `userinfo` pero ninguna API lo acepta. Un token de renovación o desconocido responde `active: false`. Sin identificarse, o con un cliente sin secreto, la respuesta es 401.

**Latencia medida** el 2026-12-21: mediana de 15 ms por consulta en SQLite y en PostgreSQL 18, con el servidor de pruebas de Django en un portátil, sin red ni TLS; como mucho seis consultas a la base. Falta medirla de extremo a extremo.

## Sin una persona delante

`client_credentials` sirve hoy para una sola cosa: que un cliente **API** lea el [directorio de miembros](organizaciones.md#directorio-de-miembros-para-una-aplicación) de una organización que se lo dio. No hay todavía cuentas de servicio para otras APIs, intercambio de tokens ni identidades de agente. El resto de la API de KronIAM necesita la sesión de una persona.

## Errores que debes tratar

| Respuesta | Qué hacer |
|---|---|
| `access_denied` al volver | La persona no dio permiso o no puede usar tu aplicación. No lo reintentes solo |
| `login_required`, `consent_required` | Pediste `prompt=none` y hace falta la persona: repite sin él |
| `invalid_grant` al canjear o renovar | Envía a la persona a iniciar sesión. Ocurre al caducar, al retirar el permiso, al suspenderla o si su organización [exige más](organizaciones.md#exigir-más-para-entrar) |
| `invalid_target` | `resource` no es el de tu aplicación |
| `401` o `active: false` en tu API | Responde 401; la aplicación renueva una vez y, si falla, vuelve a iniciar sesión |
| Página de KronIAM con un código de error | El cliente o el retorno no coinciden con lo registrado: por seguridad no se vuelve a la aplicación |

## Salir

Lleva a la persona a `end_session_endpoint`, por `GET` o por `POST`, con `id_token_hint` o `client_id` y un `post_logout_redirect_uri` registrado. Con el retorno solo, sin ninguno de los dos, responde 400. KronIAM pregunta antes de cerrar, salvo a una aplicación [propia](integrar.md#que-tus-usuarios-no-vean-kroniam) que envía el `id_token_hint` de esa misma persona. No avisa a las demás aplicaciones: cada una cierra su propia sesión.

## Qué no cambiará sin aviso

Desde la 1.0, y **no antes**: en las versiones `0.x` y `.devN` el contrato puede cambiar.

KronIAM usa versiones `MAYOR.MENOR.PARCHE`. Dentro de la misma versión mayor se mantienen:

- los parámetros, claims y errores de esta página y de la introspección;
- `/api/v1/`, según su [esquema](../api/openapi-v1.json);
- el manifiesto de `kroniam register-application` y las variables `KRONIAM_*` documentadas.

Pueden añadirse claims, campos, alcances y valores nuevos: **ignora lo que no conozcas**. No son contrato el HTML de las páginas, las tablas de la base, el texto de los mensajes ni la forma de los tokens.

La excepción es la seguridad: un fallo puede obligar a romper algo en una versión menor. Se dirá en sus notas.

## Antes de ir a producción

1. KronIAM con TLS y dominio propio ([producción](produccion.md)). El issuer no debe cambiar después: las aplicaciones y las passkeys dependen de él.
2. Una versión estable de la imagen, fijada por número.
3. El secreto, fuera del código y del navegador.
4. Probado: entrar, negar el permiso, renovar, salir y suspender a la persona mientras usa la aplicación.
