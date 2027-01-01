"""Los extremos de OAuth 2.0 y OpenID Connect, para el esquema.

No son vistas de DRF y su forma la fijan sus RFC, así que se describen a mano.
``tests/test_openapi.py`` compara cada descripción con lo que responde el extremo.
"""

from collections.abc import Mapping
from typing import Any

from oidc.settings import SCOPES

TAG = "OAuth 2.0 y OpenID Connect"
FORM = "application/x-www-form-urlencoded"


def _ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{name}"}


def _json(description: str, name: str) -> dict[str, Any]:
    content = {"application/json": {"schema": _ref(name)}}
    return {"description": description, "content": content}


def _text(description: str, **more: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **more}


def _list(description: str) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _query(name: str, description: str, *, required: bool = False, **more: Any) -> dict[str, Any]:
    schema = {"type": "string", **more}
    return {
        **{"in": "query", "name": name, "required": required},
        **{"description": description, "schema": schema},
    }


def _form(name: str, examples: Mapping[str, Mapping[str, str]]) -> dict[str, Any]:
    shown = {title: {"value": dict(value)} for title, value in examples.items()}
    return {"required": True, "content": {FORM: {"schema": _ref(name), "examples": shown}}}


def _operation(name: str, summary: str, description: str, **more: Any) -> dict[str, Any]:
    return {
        "operationId": name,
        "summary": summary,
        "description": description,
        "tags": [TAG],
        **more,
    }


PAGE = {"text/html": {"schema": {"type": "string"}}}
MOVED = {"Location": {"schema": {"type": "string", "format": "uri"}}}
# Con el secreto en HTTP Basic, o sin él si es un frontend.
ANY_CLIENT: list[dict[str, list[str]]] = [{"client": []}, {}]

PATHS: dict[str, Any] = {
    "/.well-known/openid-configuration": {
        "get": _operation(
            "getProviderMetadata",
            "Descubrimiento: dónde está cada extremo",
            "Lo único que hay que configurar en una biblioteca de OpenID Connect es el emisor, "
            "que es la dirección pública. Lo mismo está en "
            "`/.well-known/oauth-authorization-server` (RFC 8414). Sin dirección pública, 404.",
            security=[{}],
            responses={"200": _json("Los metadatos del emisor.", "ProviderMetadata")},
        )
    },
    "/.well-known/oauth-protected-resource/api/v1/": {
        "get": _operation(
            "getApiMetadata",
            "Descubrimiento: quién emite los tokens de esta API",
            "RFC 9728. La dirección va en `WWW-Authenticate` cuando falta un token.",
            security=[{}],
            responses={"200": _json("Los metadatos de la API.", "ProtectedResource")},
        )
    },
    "/oauth/jwks.json": {
        "get": _operation(
            "getSigningKeys",
            "Claves públicas de firma",
            "Con ellas se comprueba un ID token. Guárdalas en caché y vuelve a pedirlas si "
            "aparece un `kid` desconocido: así una rotación no corta a nadie.",
            security=[{}],
            responses={"200": _json("Las claves vigentes.", "SigningKeys")},
        )
    },
    "/oauth/authorize": {
        "get": _operation(
            "authorize",
            "Entrar en una aplicación",
            "El navegador llega aquí con una redirección, nunca con `fetch`. Si hace falta, "
            "pide entrar, elegir organización y dar permiso, y vuelve a `redirect_uri` con "
            "`code`, `state` e `iss`, o con `error`. PKCE es obligatorio.",
            security=[{}],
            parameters=[
                _query("response_type", "Siempre `code`.", required=True, enum=["code"]),
                _query("client_id", "El de la aplicación.", required=True),
                _query(
                    "redirect_uri",
                    "Una de las registradas, letra por letra.",
                    required=True,
                    format="uri",
                ),
                _query(
                    "code_challenge",
                    "SHA-256 del verificador, en base64url sin relleno.",
                    required=True,
                    pattern="^[A-Za-z0-9_-]{43}$",
                ),
                _query("code_challenge_method", "Siempre `S256`.", required=True, enum=["S256"]),
                _query(
                    "scope",
                    "Separados por espacios: "
                    + ", ".join(f"`{scope}`" for scope in SCOPES)
                    + ". Sin él, `openid`.",
                ),
                _query("state", "Vuelve igual. Compruébalo: evita que otro inicie el acceso."),
                _query("nonce", "Vuelve en el ID token. Compruébalo.", maxLength=255),
                _query(
                    "resource",
                    "La API para la que será el token (RFC 8707). Es la de la aplicación.",
                    format="uri",
                ),
                _query(
                    "prompt",
                    "`none` responde sin mostrar nada, `login` pide otra vez la contraseña, "
                    "`consent` el permiso, `select_account` la cuenta y `create`, con el "
                    "registro abierto, crear una.",
                ),
                _query("max_age", "Segundos desde que entró. Si pasaron más, lo pide otra vez."),
            ],
            responses={
                "200": {"description": "La página de permiso.", "content": PAGE},
                "302": {
                    "description": "A entrar, o de vuelta a `redirect_uri`.",
                    "headers": MOVED,
                },
                "400": {
                    "description": "La aplicación o el retorno no son de fiar: no se vuelve.",
                    "content": PAGE,
                },
            },
        )
    },
    "/oauth/token": {
        "post": _operation(
            "getToken",
            "Pedir un token",
            "Tres formas, según `grant_type`:\n\n"
            "- `authorization_code`: canjea el código que volvió a la aplicación.\n"
            "- `refresh_token`: renueva. Cada una sirve una vez y la respuesta trae otra.\n"
            "- `client_credentials`: un servicio, un agente o una API, sin ninguna persona.\n\n"
            "El token es opaco y vale diez minutos. Lo que puede quien lo trae se pregunta en "
            "`introspectToken` o, si administra KronIAM, en `getMachine`.",
            security=ANY_CLIENT,
            requestBody=_form(
                "TokenRequest",
                {
                    "Canjear el código": {
                        "grant_type": "authorization_code",
                        "code": "el-que-llegó",
                        "redirect_uri": "https://tienda.example.org/callback",
                        "code_verifier": "el-que-guardaste-al-empezar",
                    },
                    "Renovar": {
                        "grant_type": "refresh_token",
                        "refresh_token": "el-último-recibido",
                    },
                    "Servicio o agente": {
                        "grant_type": "client_credentials",
                        "resource": "https://api.tienda.example.org/",
                    },
                    "Servicio o agente que administra KronIAM": {
                        "grant_type": "client_credentials",
                        "resource": "https://id.example.org/api/v1/",
                    },
                },
            ),
            responses={
                "200": _json("El token.", "TokenResponse"),
                "400": _json(
                    "`invalid_grant` si el código o la renovación ya no valen; "
                    "`invalid_target` si falta `resource` o no es el que le toca al cliente.",
                    "OAuthError",
                ),
                "401": _json("`invalid_client`: no se identificó bien.", "OAuthError"),
            },
        )
    },
    "/oauth/userinfo": {
        "get": _operation(
            "getUserInfo",
            "Quién es la persona de un token",
            "Los datos dependen de los alcances concedidos. Los roles y los permisos se leen "
            "ahora, no son los de cuando entró.",
            security=[{"token": []}],
            responses={
                "200": _json("Sus datos.", "UserInfo"),
                "401": _json("`invalid_token`: no vale, o ya no.", "OAuthError"),
            },
        )
    },
    "/oauth/introspect": {
        "post": _operation(
            "introspectToken",
            "Comprobar un token que llega a tu API",
            "Lo llama el servidor de tu API en cada petición, con las credenciales de su cliente "
            "`api` o `web` (RFC 7662). Dice quién es, por qué organización entró y qué roles y "
            "permisos tiene **ahora**. Solo responde por los tokens de su propia aplicación; de "
            "cualquier otro dice `active: false` y nada más.",
            security=[{"client": []}],
            requestBody=_form("IntrospectionRequest", {"Comprobar": {"token": "el-recibido"}}),
            responses={
                "200": _json("Mira siempre `active` antes que nada.", "Introspection"),
                "401": _json("`invalid_client`: no se identificó bien.", "OAuthError"),
            },
        )
    },
    "/oauth/revoke": {
        "post": _operation(
            "revokeToken",
            "Anular un token",
            "RFC 7009. Anular la renovación anula también lo que salió de ella. Un token "
            "desconocido responde igual.",
            security=ANY_CLIENT,
            requestBody=_form("RevocationRequest", {"Anular": {"token": "el-que-ya-no-usas"}}),
            responses={
                "200": {"description": "Ya no vale."},
                "401": _json("`invalid_client`: no se identificó bien.", "OAuthError"),
            },
        )
    },
    "/oauth/logout": {
        "get": _operation(
            "endSession",
            "Salir también de KronIAM",
            "El navegador llega aquí con una redirección cuando la persona sale de la "
            "aplicación. Una aplicación propia que trae `id_token_hint` no pregunta.",
            security=[{}],
            parameters=[
                _query("id_token_hint", "El ID token de la persona, aunque haya caducado."),
                _query("client_id", "Hace falta si no va `id_token_hint`."),
                _query(
                    "post_logout_redirect_uri",
                    "A dónde volver: una de las registradas para salir.",
                    format="uri",
                ),
                _query("state", "Vuelve igual."),
            ],
            responses={
                "200": {"description": "Pregunta si quiere salir.", "content": PAGE},
                "302": {"description": "De vuelta a la aplicación.", "headers": MOVED},
                "400": {"description": "El retorno no está registrado.", "content": PAGE},
            },
        )
    },
}

_URLS = (
    *("issuer", "authorization_endpoint", "end_session_endpoint", "token_endpoint"),
    *("userinfo_endpoint", "jwks_uri", "revocation_endpoint", "introspection_endpoint"),
)
_LISTS = (
    *("response_types_supported", "response_modes_supported", "grant_types_supported"),
    *("code_challenge_methods_supported", "token_endpoint_auth_methods_supported"),
    *("revocation_endpoint_auth_methods_supported", "subject_types_supported"),
    *("introspection_endpoint_auth_methods_supported", "scopes_supported", "claims_supported"),
    *("id_token_signing_alg_values_supported", "prompt_values_supported"),
    "acr_values_supported",
)
_FLAGS = (
    *("authorization_response_iss_parameter_supported", "request_parameter_supported"),
    *("request_uri_parameter_supported", "claims_parameter_supported"),
)

SCHEMAS: dict[str, Any] = {
    "ProviderMetadata": {
        "type": "object",
        "required": [*_URLS, *_LISTS, *_FLAGS],
        "properties": {
            **{name: {"type": "string", "format": "uri"} for name in _URLS},
            **{name: {"type": "array", "items": {"type": "string"}} for name in _LISTS},
            **{name: {"type": "boolean"} for name in _FLAGS},
        },
    },
    "ProtectedResource": {
        "type": "object",
        "required": [
            *("resource", "resource_name", "authorization_servers"),
            *("bearer_methods_supported", "resource_documentation"),
        ],
        "properties": {
            "resource": _text("La audiencia que deben llevar los tokens.", format="uri"),
            "resource_name": _text("Para personas."),
            "authorization_servers": _list("Los emisores admitidos."),
            "bearer_methods_supported": _list("Cómo se envía el token."),
            "resource_documentation": _text("Esta documentación.", format="uri"),
        },
    },
    "SigningKeys": {
        "type": "object",
        "required": ["keys"],
        "properties": {
            "keys": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["kty", "kid", "use", "alg", "n", "e"],
                    "properties": {
                        name: {"type": "string"} for name in ("kty", "kid", "use", "alg", "n", "e")
                    },
                },
            }
        },
    },
    "TokenRequest": {
        "type": "object",
        "required": ["grant_type"],
        "properties": {
            "grant_type": {
                "type": "string",
                "enum": ["authorization_code", "refresh_token", "client_credentials"],
            },
            "code": _text("Con `authorization_code`. Vale un minuto y una vez."),
            "redirect_uri": _text("Con `authorization_code`. La misma que al empezar."),
            "code_verifier": _text("Con `authorization_code`. El verificador de PKCE."),
            "refresh_token": _text("Con `refresh_token`. La última recibida."),
            "resource": _text(
                "La API para la que es el token. Obligatorio para un servicio o un agente: la de "
                "su aplicación o, si administra KronIAM, esta."
            ),
            "client_id": _text("Solo si el cliente no va en `Authorization`, como un frontend."),
            "client_secret": _text("Mejor en `Authorization`, con HTTP Basic.", format="password"),
        },
    },
    "TokenResponse": {
        "type": "object",
        "required": ["access_token", "token_type", "expires_in"],
        "properties": {
            "access_token": _text("Opaco: no lleva datos que leer."),
            "token_type": {"type": "string", "enum": ["Bearer"]},
            "expires_in": {"type": "integer", "description": "En segundos."},
            "scope": _text("Los alcances concedidos, separados por espacios."),
            "refresh_token": _text("Solo si entró una persona. Guárdala en el servidor."),
            "id_token": _text("JWT que demuestra quién entró. Solo al canjear el código."),
        },
    },
    "OAuthError": {
        "type": "object",
        "required": ["error"],
        "properties": {
            "error": _text("Código estable, de su RFC."),
            "error_description": _text("Explicación en inglés. Puede cambiar."),
        },
    },
    "UserInfo": {
        "type": "object",
        "required": ["sub", "organization"],
        "properties": {
            "sub": _text("La persona. No cambia nunca: guárdalo en vez del correo."),
            "organization": _text("La elegida al entrar.", format="uuid"),
            "name": _text("Con el alcance `profile`."),
            "email": _text("Con el alcance `email`.", format="email"),
            "email_verified": {
                "type": "boolean",
                "description": "Con el alcance `email`, y solo si es cierto.",
            },
            "roles": _list("Con el alcance `roles`: los suyos en la aplicación."),
            "permissions": _list("Con el alcance `roles`: lo que dan esos roles."),
        },
    },
    "IntrospectionRequest": {
        "type": "object",
        "required": ["token"],
        "properties": {"token": _text("El recibido en `Authorization`.")},
    },
    "RevocationRequest": {
        "type": "object",
        "required": ["token"],
        "properties": {
            "token": _text("El de acceso o el de renovación."),
            "client_id": _text("Solo un frontend, que no tiene secreto."),
        },
    },
    "Introspection": {
        "type": "object",
        "required": ["active"],
        "properties": {
            "active": {
                "type": "boolean",
                "description": "Con `false` no hay nada más: rechaza la petición.",
            },
            "iss": _text("KronIAM.", format="uri"),
            "sub": _text("La persona, o el `client_id` de un servicio o un agente."),
            "subject_type": {
                "type": "string",
                "enum": ["person", "service", "agent"],
                "description": "Quién llama: así un agente nunca pasa por una persona.",
            },
            "aud": _list("La API para la que es."),
            "client_id": _text("El cliente que lo pidió."),
            "scope": _text("Los alcances, separados por espacios. Vacío sin una persona."),
            "iat": {"type": "integer", "description": "Cuándo se emitió, en segundos."},
            "exp": {"type": "integer", "description": "Cuándo caduca, en segundos."},
            "organization": _text("Por la que actúa.", format="uuid"),
            "roles": _list("Los suyos ahora en la aplicación."),
            "permissions": _list("Lo que dan esos roles, como `facturas:leer`."),
            "auth_time": {
                "type": "integer",
                "description": "Cuándo entró la persona, en segundos. Renovar no lo cambia.",
            },
            "acr": {
                "type": "string",
                "enum": ["1", "2"],
                "description": "`2` si la persona entró con segundo factor o con una passkey.",
            },
        },
    },
}
