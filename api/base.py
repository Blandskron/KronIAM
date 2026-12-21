from typing import Any, ClassVar

from rest_framework.exceptions import NotAuthenticated
from rest_framework.views import APIView

from accounts.models import User
from core.access import declare


class ApiView(APIView):
    """Vista de solo lectura. ``access`` es ``SESSION`` o un permiso, y es obligatorio."""

    access: ClassVar[str]
    # Mientras no haya tokens, los cambios se hacen en la consola, que pide la contraseña.
    http_method_names = ["get", "head"]  # noqa: RUF012

    @classmethod
    def as_view(cls, **initkwargs: Any) -> Any:
        return declare(super().as_view(**initkwargs), cls.access)

    @property
    def actor(self) -> User:
        # ``HasDeclaredAccess`` ya lo garantiza.
        if not isinstance(self.request.user, User):
            raise NotAuthenticated
        return self.request.user
