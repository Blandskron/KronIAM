"""Quién puede llamar a cada operación: la misma sesión y la misma decisión que en la consola."""

from typing import TYPE_CHECKING

from django.http import HttpRequest
from rest_framework import authentication
from rest_framework.exceptions import (
    AuthenticationFailed,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
)
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request

from accounts.confirmation import Missing, console_is_idle, missing, missing_password
from accounts.models import User
from api.rules import Recent, Rule
from applications.models import Application, Client
from applications.services import application_may, organizations_using
from authorization import denials, organizations, policies
from authorization.services import is_allowed
from core.access import PUBLIC, SESSION, via_internal
from installation.services import public_url
from oidc.services import service_caller
from oidc.validator import api_metadata_url
from organizations.models import Organization

if TYPE_CHECKING:
    # DRF importa este módulo mientras carga sus vistas.
    from rest_framework.views import APIView

NEEDED = {
    Missing.PASSWORD: (
        "confirmation_required",
        "Hace rato que escribiste tu contraseña. Confírmala para seguir.",
    ),
    Missing.NEW_PASSWORD: (
        "password_required",
        "Tu cuenta no tiene contraseña que confirmar. Fija una antes de seguir.",
    ),
    Missing.LOGIN: (
        "login_required",
        "Ha pasado demasiado tiempo desde que entraste. Sal y entra otra vez.",
    ),
}


class SessionAuthentication(authentication.SessionAuthentication):
    def authenticate(self, request: Request) -> tuple[User, None] | None:
        # La dirección interna es solo para servidores, que traen su propio token.
        return None if via_internal(request._request) else super().authenticate(request)

    def enforce_csrf(self, request: Request) -> None:
        try:
            super().enforce_csrf(request)
        except PermissionDenied:
            raise PermissionDenied(
                "Falta la cabecera X-CSRFToken o no vale. Pide otro token en /api/v1/auth/.",
                code="csrf_failed",
            ) from None

    def authenticate_header(self, request: Request) -> str:
        # Con ella DRF responde 401 y no 403 a quien no ha entrado.
        return "Session"


class ApplicationAuthentication(authentication.BaseAuthentication):
    """Un token de credenciales de cliente de una API, para KronIAM. Nunca una sesión."""

    def authenticate(self, request: Request) -> tuple[None, Client] | None:
        scheme, _, value = request.META.get("HTTP_AUTHORIZATION", "").partition(" ")
        if scheme.lower() != "bearer" or not value.strip():
            return None
        client = service_caller(value.strip())
        if client is None:
            raise AuthenticationFailed("El token no es válido.", code="invalid_token")
        return None, client

    def authenticate_header(self, request: Request) -> str:
        """Con la dirección de los metadatos, un cliente sabe a quién pedir el token."""
        found = f', resource_metadata="{api_metadata_url()}"' if public_url() else ""
        return f'Bearer realm="kroniam"{found}'


class HasDeclaredAccess(BasePermission):
    """Comprueba el ``Rule`` de la operación, en el orden de ``permission_required``."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        rule: Rule = view.rule  # type: ignore[attr-defined]
        if rule.access == PUBLIC:
            # DRF solo lo mira con la sesión abierta. Sin esto, otra página podría abrir en
            # este navegador la sesión de otra persona.
            if request.method not in SAFE_METHODS:
                SessionAuthentication().enforce_csrf(request)
            return True
        organization = _organization(view) if rule.within else None
        if isinstance(request.auth, Client) and rule.applications:
            return _application_can(request.auth.application, rule, organization)
        if not isinstance(request.user, User):
            raise NotAuthenticated
        if rule.permission:
            _require_permission(request._request, request.user, rule, organization)
        elif rule.access != SESSION:
            return False
        if rule.recent:
            ask(missing(request._request, or_login=rule.recent == Recent.LOGIN))
        return True


def _organization(view: APIView) -> Organization | None:
    found = Organization.objects.filter(pk=view.kwargs["organization_id"]).first()
    view.organization = found  # type: ignore[attr-defined]
    return found


def _application_can(
    application: Application, rule: Rule, organization: Organization | None
) -> bool:
    if organization is None:
        raise NotFound
    if application_may(application, rule.access, organization):
        return True
    if rule.permission:
        denials.note(application.pk, rule.permission, organization)
    if not organizations_using(application).filter(pk=organization.pk).exists():
        raise NotFound
    raise PermissionDenied("La organización no le dio a la aplicación este permiso.")


def _require_permission(
    request: HttpRequest, user: User, rule: Rule, organization: Organization | None
) -> None:
    if rule.within and (
        organization is None or not organizations.visible(user).filter(pk=organization.pk).exists()
    ):
        # No dice que existe a quien no la administra.
        if organization and rule.permission:
            denials.note(user, rule.permission, organization)
        raise NotFound
    if rule.permission is None:
        raise PermissionDenied
    if not is_allowed(user, rule.permission, organization):
        denials.note(user, rule.permission, organization)
        raise PermissionDenied
    if organization:
        require_policies(request, organization)
    # Como en la consola: una sesión olvidada no sigue leyendo durante días.
    if console_is_idle(request):
        ask(missing_password(request))


def require_policies(request: HttpRequest, organization: Organization) -> None:
    """Lo que la organización pide de más a esta sesión."""
    if policies.lacks_second_factor(request, organization):
        raise PermissionDenied(
            "La organización pide un segundo factor, y con esta sesión no lo diste.",
            code="second_factor_required",
        )
    if policies.login_expired(request, organization):
        ask(missing_password(request))


def ask(needed: Missing) -> None:
    if needed is not Missing.NOTHING:
        code, detail = NEEDED[needed]
        raise PermissionDenied(detail, code=code)
