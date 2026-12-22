"""Con qué puede entrar una persona, para no dejar fuera a quien administra (T4-11)."""

from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount

from accounts.models import User
from capabilities.catalog import CATALOG, OIDC, PASSKEYS, PROVIDERS
from capabilities.services import current, in_use


def can_enter(user: User) -> bool:
    """Tiene contraseña, o una passkey o un proveedor vinculado, y activos.

    El segundo factor no cuenta: no depende de nadie, y desde el servidor se puede retirar.
    El correo tampoco: puede fallar justo cuando hace falta.
    """
    return (
        user.has_usable_password()
        or any(in_use(code) for code in providers(user))
        or (in_use(PASSKEYS) and passkeys(user) > 0)
    )


def providers(user: User) -> list[str]:
    """Códigos de los proveedores vinculados, que son los de su capacidad."""
    return list(SocialAccount.objects.filter(user=user).values_list("provider", flat=True))


def passkeys(user: User) -> int:
    return int(Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN).count())


def provider_name(code: str) -> str:
    """El que ve la persona. El de OpenID Connect lo elige quien lo configura."""
    if code == OIDC and (found := current(code)):
        return found[1]["label"]
    return CATALOG[code].name


def available_providers() -> list[tuple[str, str]]:
    """Código y nombre de los que sirven ahora para entrar."""
    return [(code, provider_name(code)) for code in PROVIDERS if in_use(code)]
