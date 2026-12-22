"""Lo que comparten las formas de entrar: sus errores, sus límites y quién tiene la sesión."""

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from accounts.models import User
from core import limits


class AccessError(Exception):
    message = ""

    def __init__(self) -> None:
        super().__init__(self.message)


class TooManyLoginsError(AccessError):
    message = "Demasiados intentos. Espera unos minutos y vuelve a probar."

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


def spend_attempt(limit: limits.Limit, subject: str) -> None:
    decision = limits.attempt(limit, subject)
    if not decision.allowed:
        raise TooManyLoginsError(decision.retry_after)


def logged_in(request: HttpRequest) -> User:
    if not isinstance(request.user, User):
        raise PermissionDenied
    # Leída de la base: ``request.user`` es un objeto perezoso.
    return User.objects.get(pk=request.user.pk)
