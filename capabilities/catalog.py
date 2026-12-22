"""Capacidades opcionales de esta versión. La que no está aquí no existe para nadie."""

from capabilities.definitions import Capability
from capabilities.email import EMAIL

CATALOG: dict[str, Capability] = {EMAIL.code: EMAIL}

# Las que declaran otros módulos, para preguntar por ellas desde cualquiera.
RECOVERY = "recovery"
SIGNUP = "signup"
LOGIN_CODE = "login-code"
SECOND_FACTOR = "second-factor"
GOOGLE = "google"
MICROSOFT = "microsoft"
GITHUB = "github"
OIDC = "oidc"
PASSKEYS = "passkeys"
INVITATIONS = "invitations"
# Los que solo dicen quién es la persona, en el orden de los botones.
PROVIDERS = (GOOGLE, MICROSOFT, GITHUB, OIDC)


def register(*capabilities: Capability) -> None:
    """Añade las de un módulo superior, desde el ``ready`` de su aplicación."""
    for capability in capabilities:
        CATALOG[capability.code] = capability
