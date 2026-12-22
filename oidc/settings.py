"""Ajustes de django-oauth-toolkit. ``config`` los lee antes de cargar las aplicaciones."""

from typing import Any

from core.config import ConfigurationError

SCOPES = {
    "openid": "Saber quién eres",
    "profile": "Ver tu nombre",
    "email": "Ver tu correo",
    "roles": "Saber tus roles en ella",
}

VALUES: dict[str, Any] = {
    "OIDC_ENABLED": True,
    "OAUTH2_SERVER_CLASS": "oidc.server.Server",
    "OAUTH2_VALIDATOR_CLASS": "oidc.validator.Validator",
    "CLIENT_SECRET_HASHER": "client_secret",
    # DOT solo mira si hay algo. La clave está en ``core.signing``: si algún camino suyo
    # intentara firmar con esto, fallaría.
    "OIDC_RSA_PRIVATE_KEY": "core.signing",
    "OIDC_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OAUTH2_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OAUTH2_GRANT_TYPES_SUPPORTED": ["authorization_code", "refresh_token", "client_credentials"],
    "SCOPES": SCOPES,
    "DEFAULT_SCOPES": ["openid"],
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 60,
    "ACCESS_TOKEN_EXPIRE_SECONDS": 10 * 60,
    "ID_TOKEN_EXPIRE_SECONDS": 5 * 60,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 30 * 24 * 60 * 60,
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "ROTATE_REFRESH_TOKEN": True,
    # Con audiencia, el token vale para la API de su aplicación y para ``userinfo``.
    "RESOURCE_SERVER_TOKEN_RESOURCE_VALIDATOR": "oidc.validator.userinfo_too",
    # ``http`` en la propia máquina lo decide ``Client.get_allowed_schemes``.
    "ALLOWED_REDIRECT_URI_SCHEMES": ["https"],
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    "COMPLIANT_BCP_RFC9700_PKCE_REQUIRED": True,
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    "COMPLIANT_BCP_RFC9700_REFRESH_TOKEN": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_SCHEME": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_MATCHING": True,
}


class ProviderSettings(dict[str, Any]):
    """Añade el emisor, que puede estar en la base: se busca al usarlo.

    Sin él DOT lo deduciría de la petición, así que falta uno es un error. DOT lo recuerda
    hasta reiniciar, y cambiarlo ya lo exige.
    """

    def __getitem__(self, name: str) -> Any:
        if name != "OIDC_ISS_ENDPOINT":
            return super().__getitem__(name)
        from installation.services import public_url

        if issuer := public_url():
            return issuer
        raise ConfigurationError(["Sin URL pública no hay emisor. Define KRONIAM_PUBLIC_URL."])
