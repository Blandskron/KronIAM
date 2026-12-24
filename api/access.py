"""Quién puede llamar a cada vista de la API: la misma sesión y decisión que en la consola."""

from typing import TYPE_CHECKING

from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from accounts.confirmation import console_is_idle
from accounts.models import User
from applications.models import Client
from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import APPLICATION, PUBLIC, SESSION
from installation.services import public_url
from oidc.services import service_caller
from oidc.validator import api_metadata_url

if TYPE_CHECKING:
    # DRF importa este módulo mientras carga sus vistas.
    from rest_framework.views import APIView


class SessionAuthentication(authentication.SessionAuthentication):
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
    def has_permission(self, request: Request, view: APIView) -> bool:
        access = getattr(view, "access", None)
        if access == PUBLIC:
            return True
        if access == APPLICATION:
            if not isinstance(request.auth, Client):
                raise NotAuthenticated
            return True
        if not isinstance(request.user, User):
            raise NotAuthenticated
        if access == SESSION:
            return True
        if not isinstance(access, Permission) or not is_allowed(request.user, access):
            return False
        # Como la consola: una sesión olvidada no sigue leyendo durante días.
        if console_is_idle(request._request):
            raise PermissionDenied(
                "La sesión lleva un rato sin usarse. Abre la consola y confirma tu contraseña.",
                code="confirmation_required",
            )
        return True
