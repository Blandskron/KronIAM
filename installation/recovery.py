"""Recuperación desde el servidor. Ninguna orden reabre una instancia inicializada."""

from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts import second_factor
from accounts.emails import normalize_email
from accounts.models import User
from accounts.services import issue_password_link
from accounts.sessions import close_sessions
from audit.services import CLI, record
from authorization.services import grant_platform_owner, has_active_owner, is_platform_owner
from core import instance
from core.config import ConfigurationError
from installation.models import InstallationState
from installation.services import BlockedError, InstallationError, Status, status

LINK_LIFETIME = timedelta(minutes=15)


class NotInitializedError(InstallationError):
    message = "La instancia no está inicializada: usa 'kroniam create-owner'."


class NotOwnerError(InstallationError):
    message = "No hay ningún propietario activo con ese correo."


class NoSuchUserError(InstallationError):
    message = "No hay ningún usuario activo con ese correo."


class OwnerExistsError(InstallationError):
    message = "Ya hay un propietario activo. Usa 'kroniam recover owner' para recuperar su acceso."


class NotBlockedError(InstallationError):
    message = "La instalación no está bloqueada: no hay nada que reiniciar."


class ForeignDatabaseError(InstallationError):
    message = (
        "Esta base ya está inicializada y es de otra instancia. "
        "Restaura el volumen que le corresponde."
    )


class ConfirmationError(InstallationError):
    message = "La confirmación no coincide. No se ha cambiado nada."


def owner_link(email: str) -> tuple[str, datetime]:
    """Enlace para que un propietario existente fije su contraseña."""
    _require_initialized()
    user = _active_user(email)
    if user is None or not is_platform_owner(user):
        raise NotOwnerError
    return issue_password_link(user, LINK_LIFETIME, CLI)


@transaction.atomic
def restore_local(email: str) -> tuple[str, datetime]:
    """Para un propietario que no puede entrar: sin segundo factor y con otra contraseña."""
    _require_initialized()
    user = _active_user(email)
    if user is None or not is_platform_owner(user):
        raise NotOwnerError
    second_factor.withdraw(user, CLI)
    close_sessions(user)
    return issue_password_link(user, LINK_LIFETIME, CLI)


@transaction.atomic
def grant_owner(email: str) -> User:
    """Da el rol a un usuario existente, solo si no queda ningún propietario activo."""
    _require_initialized()
    # Bloquea la fila para que dos órdenes simultáneas no creen dos propietarios.
    InstallationState.objects.select_for_update().get()
    if has_active_owner():
        raise OwnerExistsError
    user = _active_user(email)
    if user is None:
        raise NoSuchUserError
    grant_platform_owner(user)
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    record("platform_owner.granted", actor=CLI, subject_id=user.pk)
    return user


def blocked_instance_id() -> str:
    """Identificador que hay que escribir para confirmar el reinicio."""
    if status() is not Status.BLOCKED:
        raise NotBlockedError
    if InstallationState.objects.filter(state=InstallationState.State.INITIALIZED).exists():
        raise ForeignDatabaseError
    identity = instance.read(settings.KRONIAM)
    if identity is None:
        raise ConfigurationError(["Falta instance.json."])
    return str(identity.instance_id)


@transaction.atomic
def reset_installation(confirmation: str) -> None:
    """Olvida la instancia anterior del volumen para instalar de nuevo sobre la base vacía."""
    previous = blocked_instance_id()
    if confirmation.strip().lower() != previous:
        raise ConfirmationError
    InstallationState.objects.update(code_hash="", code_expires_at=None, mounted_code_hash="")
    record("installation.reset", actor=CLI, target=("instance", previous))
    # Al final: si no se puede escribir, la transacción tampoco se confirma.
    instance.reset(settings.KRONIAM)


def _require_initialized() -> None:
    match status():
        case Status.UNINITIALIZED:
            raise NotInitializedError
        case Status.BLOCKED:
            raise BlockedError


def _active_user(email: str) -> User | None:
    try:
        normalized = normalize_email(email)
    except ValidationError:
        return None
    return User.objects.filter(email=normalized, status=User.Status.ACTIVE).first()
