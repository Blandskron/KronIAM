"""Los ajustes de KronIAM con DOT configurado como pide el diseño."""

from kroniam_test_settings import *  # noqa: F403

from dot.keys import new_key

ISSUER = "https://id.example.org"

INSTALLED_APPS = [*INSTALLED_APPS, "dot", "oauth2_provider"]  # noqa: F405
ROOT_URLCONF = "dot.urls"
OAUTH2_PROVIDER_APPLICATION_MODEL = "dot.Client"


class Lazy(dict):
    """Resuelve al usarlos los valores que no se conocen al cargar los ajustes."""

    def __getitem__(self, name):
        value = super().__getitem__(name)
        return value() if name in {"OIDC_ISS_ENDPOINT", "OIDC_RSA_PRIVATE_KEY"} else value


_key = new_key()
OAUTH2_PROVIDER = Lazy(
    OIDC_ENABLED=True,
    # Solo en la prueba, que cambia los ajustes entre casos.
    ALWAYS_RELOAD_OAUTHLIB_CORE=True,
    # En KronIAM: la URL pública, que puede estar en la base, y una clave del volumen.
    OIDC_ISS_ENDPOINT=lambda: ISSUER,
    OIDC_RSA_PRIVATE_KEY=lambda: _key,
    OIDC_RESPONSE_TYPES_SUPPORTED=["code"],
    OAUTH2_RESPONSE_TYPES_SUPPORTED=["code"],
    OAUTH2_GRANT_TYPES_SUPPORTED=["authorization_code", "refresh_token", "client_credentials"],
    SCOPES={"openid": "Identidad", "email": "Correo", "offline_access": "Seguir conectado"},
    DEFAULT_SCOPES=["openid"],
    AUTHORIZATION_CODE_EXPIRE_SECONDS=60,
    ACCESS_TOKEN_EXPIRE_SECONDS=600,
    ID_TOKEN_EXPIRE_SECONDS=300,
    REFRESH_TOKEN_EXPIRE_SECONDS=30 * 24 * 3600,
    REFRESH_TOKEN_REUSE_PROTECTION=True,
    # ``http`` solo para la propia máquina: lo decide ``Client.get_allowed_schemes``.
    ALLOWED_REDIRECT_URI_SCHEMES=["https"],
    COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT=True,
    COMPLIANT_BCP_RFC9700_PASSWORD_GRANT=True,
    COMPLIANT_BCP_RFC9700_PKCE_METHOD=True,
    COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT=True,
    COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS=True,
    COMPLIANT_BCP_RFC9700_TOKEN_STORAGE=True,
    COMPLIANT_BCP_RFC9700_REFRESH_TOKEN=True,
    COMPLIANT_BCP_RFC9700_REDIRECT_URI_SCHEME=True,
    COMPLIANT_BCP_RFC9700_REDIRECT_URI_MATCHING=True,
    COMPLIANT_BCP_RFC9700_PKCE_REQUIRED=True,
)
