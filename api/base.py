from collections.abc import Iterable
from typing import Any, ClassVar
from uuid import UUID

from django.http import HttpRequest
from rest_framework.exceptions import NotAuthenticated, NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.middleware import allowed_without_second_factor
from accounts.models import User
from api.fields import Query, Strict
from api.pagination import Cursor, Newest, Oldest
from api.parsers import NoBody
from api.rules import Rule
from authorization import people
from authorization.actors import Machine, Who
from capabilities.services import in_use
from core.access import PUBLIC, declare, internal
from organizations.models import Organization

METHODS = ("get", "post", "put", "patch", "delete")


class ApiView(APIView):
    """Una ruta. Cada método lleva ``operation``, que dice quién puede y qué hace.

    Uno sin declarar no llega a existir: la ruta falla al cargarse.
    """

    http_method_names: ClassVar[list[str]] = [*METHODS, "head"]  # type: ignore[misc]
    # La de la ruta, con ``within``. La deja ``HasDeclaredAccess``.
    organization: Organization
    # Sirve para configurar el segundo factor a quien se le exige y aún no lo tiene.
    without_second_factor: ClassVar[bool] = False

    @classmethod
    def rules(cls) -> dict[str, Rule]:
        return {name: getattr(cls, name).rule for name in METHODS if hasattr(cls, name)}

    @classmethod
    def as_view(cls, **initkwargs: Any) -> Any:
        rules = cls.rules()
        accesses = {rule.access for rule in rules.values()}
        if PUBLIC in accesses and len(accesses) > 1:
            # Los intermediarios miran la ruta, no el método: una pública se salta lo que
            # exigen a las demás.
            raise TypeError(f"{cls.__name__} mezcla operaciones públicas con las que no lo son.")
        view = declare(super().as_view(**initkwargs), next(iter(rules.values())).access)
        view.rules = rules  # type: ignore[attr-defined]
        if any(rule.by_token for rule in rules.values()):
            # Lo que va entre servidores, también por la dirección interna (ADR-16).
            view = internal(view)
        return allowed_without_second_factor(view) if cls.without_second_factor else view

    def initialize_request(self, request: HttpRequest, *args: Any, **kwargs: Any) -> Request:
        found = super().initialize_request(request, *args, **kwargs)
        if not getattr(getattr(self, (request.method or "").lower(), None), "body", None):
            found.parsers = [NoBody()]
        return found

    @property
    def rule(self) -> Rule:
        """La del método pedido o, si no existe, la primera: así no lo dice a quien no puede."""
        rules, method = self.rules(), (self.request.method or "").lower()
        return rules.get("get" if method == "head" else method) or next(iter(rules.values()))

    @property
    def http(self) -> HttpRequest:
        """La de Django, que es la que reciben los servicios."""
        return self.request._request

    # Quién llama ya lo garantiza ``HasDeclaredAccess``.

    @property
    def actor(self) -> User:
        if not isinstance(self.request.user, User):
            raise NotAuthenticated
        return self.request.user

    @property
    def who(self) -> Who:
        """Una persona, o un servicio o un agente si la operación vale con su token."""
        if not isinstance(self.request.user, User | Machine):
            raise NotAuthenticated
        return self.request.user

    def sent(self) -> dict[str, Any]:
        """El cuerpo, con la forma que declara la operación."""
        shape: type[Strict] = getattr(self, (self.request.method or "").lower()).body
        found = shape(data=self.request.data)
        found.is_valid(raise_exception=True)
        return dict(found.validated_data)

    def criteria(self, shape: type[Query]) -> dict[str, Any]:
        found = shape(data=self.request.query_params.dict())
        found.is_valid(raise_exception=True)
        return dict(found.validated_data)

    def person(self, person_id: UUID) -> User:
        found = people.people(self.actor).filter(pk=person_id).first()
        if found is None:
            raise NotFound
        return found

    def named(self, organization_id: UUID) -> Organization:
        """La de la ruta, cuando el permiso es de toda la plataforma y no se pide en ella."""
        found = Organization.objects.filter(pk=organization_id).first()
        if found is None:
            raise NotFound
        return found


class ListView(ApiView):
    """Su ``GET`` responde por páginas."""

    pagination_class: ClassVar[type[Cursor]] = Oldest

    def page(self, rows: Any, serializer: Any) -> Response:
        paginator = self.pagination_class()
        found = paginator.paginate_queryset(rows, self.request, self)
        return paginator.get_paginated_response(serializer(found, many=True).data)


class NewestView(ListView):
    pagination_class = Newest


def listed(rows: Iterable[Any], serializer: Any) -> Response:
    """Una lista corta, entera. También en ``results``, como las que van por páginas."""
    return Response({"results": serializer(rows, many=True).data})


def require_capability(code: str) -> None:
    """Desactivada, la operación no existe."""
    if not in_use(code):
        raise NotFound
