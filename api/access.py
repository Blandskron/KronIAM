"""Quién puede llamar a cada vista de la API: la misma sesión y decisión que en la consola."""

from typing import TYPE_CHECKING

from rest_framework import authentication
from rest_framework.exceptions import NotAuthenticated, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from accounts.confirmation import console_is_idle
from accounts.models import User
from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import SESSION

if TYPE_CHECKING:
    # DRF importa este módulo mientras carga sus vistas.
    from rest_framework.views import APIView


class SessionAuthentication(authentication.SessionAuthentication):
    def authenticate_header(self, request: Request) -> str:
        # Con ella DRF responde 401 y no 403 a quien no ha entrado.
        return "Session"


class HasDeclaredAccess(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        access = getattr(view, "access", None)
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
