"""Esquema OpenAPI de la API: lo leen Swagger UI, ReDoc y quien genere un cliente."""

from functools import cache
from typing import Any

from django.conf import settings
from drf_spectacular.generators import SchemaGenerator

from api import oauth

INTRODUCTION = """\
KronIAM guarda las cuentas, comprueba quién entra y dice qué puede cada quien. Todo lo que hacen \
sus páginas se puede hacer con esta API, desde tu propio front.

# Tres formas de usarlo

| Forma | Qué ve la persona | Qué usas |
|---|---|---|
| Con sus páginas | La de acceso de KronIAM | `/oauth/authorize` y `/oauth/token` |
| Con tu front | Solo lo tuyo | `/api/v1/`, servido en tu mismo origen |
| Servicios y agentes | Nada | `/oauth/token` con `client_credentials` |

Se pueden combinar. En la segunda, KronIAM puede estar en una red privada: el servidor web de tu \
front le pasa `/api/v1/` y, si entras con Google u otro proveedor, `/login/with/`. En la tercera, \
el token sirve para la API de tu aplicación o para administrar KronIAM con esta.

# Entrar desde tu front

1. `GET /api/v1/auth/` dice si hay sesión, qué formas de entrar hay y da el `csrf_token`.
2. `POST /api/v1/auth/login/` con el correo y la contraseña. Mira `status` en la respuesta: puede \
faltar el segundo factor.
3. Desde ahí, el navegador lleva la sesión en una cookie que tu código no ve. `GET /api/v1/me/` \
dice quién es y qué puede.
4. `POST /api/v1/auth/logout/` sale.

# Sesión y CSRF

Toda petición que no sea `GET` lleva la cabecera `X-CSRFToken`. El token viene en `csrf_token` y \
cambia al entrar, al salir y al confirmar la contraseña: usa siempre el último. No hay CORS: el \
front y la API comparten origen.

# Confirmar la contraseña

Lo sensible pide haberla escrito hace poco, y administrar, no llevar mucho rato sin hacerlo. La \
respuesta es 403 `confirmation_required`: llama a `POST /api/v1/auth/confirm/` y repite.

# Errores

Siempre `{"code", "detail"}`, y `fields` si `code` es `invalid`. Programa con `code`, que no \
cambia; `detail` es para la persona. Un 404 puede querer decir que no tienes permiso para saber \
que existe. OAuth 2.0 usa los suyos: `error` y `error_description`.

Una operación con cuerpo puede dar además `unsupported_media_type` (415) si no es \
`application/json` y `too_large` (413) si pasa de 64 KB. Si falla KronIAM, `error` (500), y queda \
en sus registros con el `X-Request-ID` de la respuesta. Todas las rutas terminan en `/`.

# Listas

Las largas van por páginas: `next` trae la dirección de la siguiente, o `null`. Se pide otro \
tamaño con `page_size`, hasta 200. Las cortas llegan enteras, también en `results`.

# Administrar con un servicio o un agente

Hace lo mismo que tu front en las operaciones que admiten `machine`, con su propia identidad:

1. Regístralo con `addClient` y `manages_kroniam`. Empieza sin permisos: se los da cada \
organización con `setMachinePermissions`.
2. Pide su token en `/oauth/token` con `client_credentials` y el `resource` de esta API, que es la \
dirección pública con `/api/v1/` detrás.
3. Mándalo en `Authorization: Bearer …`. `GET /api/v1/machine/` dice en qué organizaciones puede \
hacer algo, y qué.

No lleva cookies ni `X-CSRFToken`. Un 403 `approval_required` es algo que le está permitido y \
tiene que confirmar una persona; `person_required`, algo que nunca se hace con un token. La \
auditoría guarda que fue él y quién respondía de él.

# Para agentes y herramientas

Cada operación dice en `x-kroniam` qué hace, para decidir antes de llamarla:

- `effect`: `read`, `database-write`, `external-write` (sale un correo) o `destructive`.
- `risk`: `low`, `medium`, `high` o `critical`.
- `confirmation`: `never`, `policy` (decide quien opera el agente) o `required` (lo aprueba una \
persona).
- `idempotent`: si repetirla deja lo mismo.
- `access`, `permission` y `scope`: qué hace falta para llamarla.

Es información: el permiso lo comprueba siempre KronIAM.
"""

TAGS = {
    "Acceso": "Entrar, registrarse, recuperar la cuenta, aceptar una invitación y salir.",
    "Mi cuenta": (
        "Lo que una persona hace con la suya: datos, contraseña, sesiones, segundo factor, "
        "passkeys y permisos dados a aplicaciones."
    ),
    "Organizaciones": "Los espacios separados de una instancia. Siempre hay una, la inicial.",
    "Miembros": "Quién está en una organización, quién la administra y a quién se invitó.",
    "Grupos": "Personas a las que se dan los mismos roles de una vez.",
    "Personas": (
        "Todas las de la instancia, sin importar su organización. Pide un rol de plataforma."
    ),
    "Aplicaciones": "Las que usan KronIAM y qué organizaciones pueden entrar en cada una.",
    "Roles y permisos": (
        "Los que defines para tu aplicación. Un permiso es algo que se puede hacer, como "
        "`facturas:leer`; un rol junta varios, y se concede a personas o a grupos."
    ),
    "Clientes, servicios y agentes": (
        "Con qué se identifica cada parte de una aplicación. Un servicio y un agente tienen "
        "identidad y roles propios, sin una persona detrás."
    ),
    oauth.TAG: (
        "Los extremos estándar. Úsalos con una biblioteca, no a mano. El emisor es la dirección "
        "pública de KronIAM."
    ),
    "Auditoría": "Qué pasó, quién lo hizo y a quién afecta.",
    "Capacidades": (
        "Lo opcional, que nace apagado: correo, registro abierto, passkeys, Google y otros "
        "proveedores. Se guarda, se prueba y se activa."
    ),
    "Instancia": "Su estado y lo que es igual para todos.",
}
# ReDoc agrupa con ella su menú; los demás la ignoran.
GROUPS = [
    {"name": "Personas", "tags": ["Acceso", "Mi cuenta"]},
    {
        "name": "Administración",
        "tags": [
            *("Organizaciones", "Miembros", "Grupos", "Personas"),
            *("Capacidades", "Auditoría", "Instancia"),
        ],
    },
    {
        "name": "Aplicaciones y agentes",
        "tags": ["Aplicaciones", "Roles y permisos", "Clientes, servicios y agentes", oauth.TAG],
    },
]


def _security() -> dict[str, Any]:
    return {
        "session": {
            "type": "apiKey",
            "in": "cookie",
            "name": settings.SESSION_COOKIE_NAME,
            "description": "La sesión que abre `logIn`. La lleva el navegador.",
        },
        "csrf": {
            "type": "apiKey",
            "in": "header",
            "name": "X-CSRFToken",
            "description": "El `csrf_token` de la última respuesta. Lo da `getAccess`.",
        },
        "application": {
            "type": "oauth2",
            "description": (
                "Token de credenciales de cliente de un cliente API registrado, con la "
                "audiencia de KronIAM. Lo que puede leer lo da cada organización."
            ),
            "flows": {"clientCredentials": {"tokenUrl": "/oauth/token", "scopes": {}}},
        },
        "machine": {
            "type": "oauth2",
            "description": (
                "Token de credenciales de cliente de un servicio o un agente registrado con "
                "`manages_kroniam`, pedido con el `resource` de esta API. Lo que puede lo da "
                "cada organización."
            ),
            "flows": {"clientCredentials": {"tokenUrl": "/oauth/token", "scopes": {}}},
        },
        "client": {
            "type": "http",
            "scheme": "basic",
            "description": "El `client_id` y el `client_secret` de un cliente.",
        },
        "token": {
            "type": "http",
            "scheme": "bearer",
            "description": "El token de acceso de una persona, de `getToken`.",
        },
    }


@cache
def openapi() -> dict[str, Any]:
    """El mismo para todas las personas."""
    generator = SchemaGenerator()  # type: ignore[no-untyped-call]
    schema: dict[str, Any] = generator.get_schema(  # type: ignore[no-untyped-call]
        request=None, public=True
    )
    schema["info"]["description"] = INTRODUCTION
    schema["paths"] |= oauth.PATHS
    schema["components"]["schemas"] |= oauth.SCHEMAS
    schema["components"]["securitySchemes"] = _security()
    schema["tags"] = [{"name": name, "description": text} for name, text in TAGS.items()]
    schema["x-tagGroups"] = GROUPS
    return schema
