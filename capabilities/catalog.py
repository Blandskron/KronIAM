"""Capacidades opcionales de esta versión. La que no está aquí no existe para nadie."""

from capabilities.definitions import Capability
from capabilities.email import EMAIL

CATALOG: dict[str, Capability] = {EMAIL.code: EMAIL}

# Las que declara ``email_access``, para preguntar por ellas desde cualquier módulo.
RECOVERY = "recovery"
SIGNUP = "signup"
LOGIN_CODE = "login-code"


def register(*capabilities: Capability) -> None:
    """Añade las de un módulo superior, desde el ``ready`` de su aplicación."""
    for capability in capabilities:
        CATALOG[capability.code] = capability
