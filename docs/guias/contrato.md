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
| `amr`, `acr`, `auth_time` | `openid` | [Cómo y cuándo entró](../12-interfaces-y-documentacion.md#contrato-de-introspección) |

**Un rol vale solo en la `organization` que lo acompaña.** Lo concede quien administra esa organización, no el propietario de KronIAM. No des con él acceso a otras organizaciones ni permisos sobre toda tu aplicación, aunque se llame `superadmin`: cualquier organización podría concedérselo a los suyos. Los privilegios globales guárdalos en tu aplicación, por `sub`.

Los tokens de acceso son **opacos**: no los descifres. Una API los comprueba con la [introspección](../12-interfaces-y-documentacion.md#contrato-de-introspección), y su token se pide con `resource`.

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

Lleva a la persona a `end_session_endpoint`, por `GET` o por `POST`, con `id_token_hint` o `client_id` y un `post_logout_redirect_uri` registrado. Con el retorno solo, sin ninguno de los dos, responde 400. KronIAM pregunta antes de cerrar. No avisa a las demás aplicaciones: cada una cierra su propia sesión.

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
