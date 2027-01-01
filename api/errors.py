"""Los errores de la API, todos con la misma forma: ``code`` y ``detail``."""

from collections.abc import Mapping
from typing import Any

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as InvalidError
from rest_framework.exceptions import APIException, ErrorDetail, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

from accounts import services as access
from accounts.attempts import AccessError, TooManyLoginsError
from accounts.models import User
from accounts.second_factor import WrongCodeError
from applications.roles import NotUsedError
from authorization import denials, groups, organizations, people
from authorization.actors import Machine
from authorization.people import BeyondRoleError, PeopleError
from email_access.services import InvalidCodeError
from invitations.services import OtherAccountError
from passkeys import services as passkeys
from social_access import services as social_access

# Lo que rechaza el dominio, con su código estable. Los mensajes son los suyos.
CODES: Mapping[type[Exception], tuple[int, str]] = {
    access.InvalidCredentialsError: (401, "invalid_credentials"),
    access.ExpiredLoginError: (401, "login_expired"),
    access.WrongPasswordError: (403, "wrong_password"),
    access.InvalidLinkError: (400, "invalid_link"),
    WrongCodeError: (403, "wrong_code"),
    InvalidCodeError: (401, "wrong_code"),
    OtherAccountError: (403, "other_account"),
    TooManyLoginsError: (429, "too_many_attempts"),
    passkeys.InvalidPasskeyError: (403, "invalid_passkey"),
    passkeys.TooManyPasskeysError: (409, "too_many_passkeys"),
    passkeys.LastWayInError: (409, "last_way_in"),
    social_access.LastWayInError: (409, "last_way_in"),
    # Estas dos no salen en una respuesta: llegan al volver del proveedor (``api.external``).
    social_access.NotLinkedError: (401, "not_linked"),
    social_access.AlreadyLinkedError: (409, "already_linked"),
    people.LastOwnerError: (409, "last_owner"),
    people.OwnAccountError: (409, "own_account"),
    people.StatusError: (409, "wrong_status"),
    people.BeyondRoleError: (403, "cannot_delegate"),
    people.NeedsPersonError: (403, "approval_required"),
    people.NoSecondFactorError: (409, "no_second_factor"),
    people.AlreadyAssignedError: (409, "already_assigned"),
    people.NotAssignedError: (409, "not_assigned"),
    people.LastOrganizationOwnerError: (409, "last_organization_owner"),
    people.NotMemberError: (409, "not_member"),
    organizations.DefaultOrganizationError: (409, "default_organization"),
    organizations.MembershipError: (409, "wrong_status"),
    organizations.AlreadyMemberError: (409, "already_member"),
    groups.AlreadyInGroupError: (409, "already_in_group"),
    NotUsedError: (409, "application_not_used"),
}


class Conflict(APIException):
    """Lo pedido es válido, pero no con lo que hay ahora. Cada caso es una subclase."""

    status_code = 409


class AlreadyAuthenticated(Conflict):
    default_code = "already_authenticated"
    default_detail = "Ya hay una sesión abierta. Sal antes."


class AlreadyEnabled(Conflict):
    default_code = "already_enabled"
    default_detail = "Ya tienes segundo factor."


class NoSecondFactor(Conflict):
    default_code = "no_second_factor"
    default_detail = "No tienes segundo factor."


def handle(error: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(error, BeyondRoleError | PermissionDenied):
        # Lo rechazó el servicio: la operación sí podía pedirla.
        _note(context)
    if isinstance(error, AccessError | PeopleError):
        user = context["request"].user
        return _rejected(error, signed_in=user is not None and user.is_authenticated)
    if isinstance(error, InvalidError):
        return _invalid(
            error.message_dict
            if hasattr(error, "error_dict")
            else {"non_field_errors": error.messages}
        )
    response = exception_handler(error, context)
    if response is None:
        return None
    if isinstance(error, ValidationError):
        return _invalid(response.data)
    detail = response.data["detail"]
    code = detail.code if isinstance(detail, ErrorDetail) else APIException.default_code
    response.data = {"code": code, "detail": detail}
    return response


def _note(context: dict[str, Any]) -> None:
    view, user = context["view"], context["request"].user
    if view.rule.permission and isinstance(user, User | Machine):
        organization = getattr(view, "organization", None)
        denials.note(user, view.rule.permission, organization, beyond_role=True)


def _rejected(error: AccessError | PeopleError, *, signed_in: bool) -> Response:
    status, code = CODES[type(error)]
    if status == 403 and not signed_in:
        # Aún no ha entrado: no es que no pueda, es que no ha demostrado quién es.
        status = 401
    response = Response({"code": code, "detail": str(error)}, status=status)
    if status == 401:
        response["WWW-Authenticate"] = "Session"
    if isinstance(error, TooManyLoginsError):
        response["Retry-After"] = str(error.retry_after)
    return response


def _invalid(fields: Mapping[str, Any]) -> Response:
    data = {
        "code": "invalid",
        "detail": "Hay datos que no valen.",
        "fields": {_text(name): _messages(found) for name, found in fields.items()},
    }
    return Response(data, status=400)


def _messages(found: Any) -> list[str]:
    """Siempre una lista. Si el campo lleva varios valores, cada mensaje dice de cuál es."""
    if isinstance(found, dict):
        return [
            f"Elemento {place + 1}: {message}"
            if isinstance(place, int)
            else f"{_text(place)}: {message}"
            for place, inner in found.items()
            for message in _messages(inner)
        ]
    if isinstance(found, list):
        return [message for inner in found for message in _messages(inner)]
    return [_text(found)]


def _text(value: Any) -> str:
    """Puede repetir lo recibido, y ``"\\ud800"`` es JSON válido, pero no se puede escribir."""
    return str(value).encode("utf-8", "backslashreplace").decode()
