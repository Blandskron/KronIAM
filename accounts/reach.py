"""Con qué puede entrar una persona, para no dejar fuera a quien administra (T4-11)."""

from allauth.socialaccount.models import SocialAccount

from accounts.models import User
from capabilities.services import in_use


def can_enter(user: User) -> bool:
    """Tiene contraseña, o un proveedor externo vinculado y activo.

    El segundo factor no cuenta: no depende de nadie, y desde el servidor se puede retirar.
    El correo tampoco: puede fallar justo cuando hace falta.
    """
    return user.has_usable_password() or any(in_use(code) for code in providers(user))


def providers(user: User) -> list[str]:
    """Códigos de los proveedores vinculados, que son los de su capacidad."""
    return list(SocialAccount.objects.filter(user=user).values_list("provider", flat=True))
