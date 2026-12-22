"""Acceso con contraseña, cierre de sesión y enlaces para fijar otra contraseña."""

import secrets
from datetime import datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network
from uuid import UUID

from django.contrib import auth
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import LoginCode, PasswordLink, RecoveryLink, User
from accounts.sessions import WITHOUT_PASSWORD, close_sessions, open_sessions
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities.catalog import RECOVERY
from capabilities.services import in_use
from core import limits

WINDOW = timedelta(minutes=15)
ACCOUNT_LIMIT = limits.Limit("accounts.login.account", 10, WINDOW)
# Más alto: detrás de una misma dirección puede haber una oficina entera.
CLIENT_LIMIT = limits.Limit("accounts.login.client", 100, WINDOW)


class AccessError(Exception):
    message = ""

    def __init__(self) -> None:
        super().__init__(self.message)


class InvalidCredentialsError(AccessError):
    """El mismo mensaje si la cuenta no existe, está suspendida o falla la contraseña."""

    message = "El correo o la contraseña no son correctos."


class TooManyLoginsError(AccessError):
    message = "Demasiados intentos. Espera unos minutos y vuelve a probar."

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


class WrongPasswordError(AccessError):
    message = "La contraseña no es correcta."


class InvalidLinkError(AccessError):
    message = "El enlace no es válido o ha caducado."


# Sesión


def log_in(request: HttpRequest, email: str, password: str) -> User:
    """Comprueba la contraseña y abre sesión. ``email`` debe llegar normalizado."""
    spend_attempt(CLIENT_LIMIT, client_address(request))
    spend_attempt(ACCOUNT_LIMIT, email)
    # ``ModelBackend`` calcula un hash también si la cuenta no existe.
    user = auth.authenticate(request, username=email, password=password)
    if not isinstance(user, User):
        with transaction.atomic():
            target = User.objects.filter(email=email).values_list("pk", flat=True).first()
            record("session.started", actor=ANONYMOUS, outcome=Outcome.FAILURE, subject_id=target)
        raise InvalidCredentialsError
    limits.reset(ACCOUNT_LIMIT, email)
    start_session(request, user)
    return user


@transaction.atomic
def start_session(request: HttpRequest, user: User, via: str = "") -> None:
    """Abre sesión con un identificador nuevo. ``via`` dice cómo, si no fue con contraseña."""
    auth.login(request, user)
    if via:
        request.session[WITHOUT_PASSWORD] = True
    metadata = {"via": via} if via else {}
    record("session.started", actor=Actor.user(user.pk), subject_id=user.pk, metadata=metadata)


@transaction.atomic
def log_out(request: HttpRequest) -> None:
    """Borra la sesión en el servidor."""
    if isinstance(request.user, User):
        record("session.ended", actor=Actor.user(request.user.pk), subject_id=request.user.pk)
    auth.logout(request)


def logged_in(request: HttpRequest) -> User:
    if not isinstance(request.user, User):
        raise PermissionDenied
    # Leída de la base: ``request.user`` es un objeto perezoso.
    return User.objects.get(pk=request.user.pk)


def confirm_password(request: HttpRequest, password: str) -> None:
    """Quien tiene la sesión demuestra otra vez quién es. Cambia el identificador."""
    user = _check_own_password(request, password, "session.confirmed")
    with transaction.atomic():
        # Django no lo cambia si vuelve a entrar la misma persona.
        request.session.cycle_key()
        auth.login(request, user)
        record("session.confirmed", actor=Actor.user(user.pk), subject_id=user.pk)


def change_password(request: HttpRequest, current: str, new: str) -> None:
    """Cambia la contraseña propia y cierra las demás sesiones."""
    user = _check_own_password(request, current, "password.changed")
    validate_password(new, user)
    with transaction.atomic():
        user.set_password(new)
        user.save(update_fields=["password"])
        forget_links(user)
        close_sessions(user)
        auth.login(request, user)
        by = Actor.user(user.pk)
        record("password.changed", actor=by, subject_id=user.pk, metadata={"via": "account"})


@transaction.atomic
def change_name(user: User, display_name: str) -> None:
    if display_name != user.display_name:
        user.display_name = display_name
        user.save(update_fields=["display_name"])
        record("user.updated", actor=Actor.user(user.pk), subject_id=user.pk)


@transaction.atomic
def revoke_sessions(request: HttpRequest, session_id: UUID | None = None) -> None:
    """Cierra una sesión propia, o todas, pero nunca la que se está usando."""
    user = logged_in(request)
    others = open_sessions(user).exclude(session_id=request.session.session_key)
    if session_id:
        others = others.filter(pk=session_id)
    if closed := close_sessions(user, others):
        by = Actor.user(user.pk)
        record("session.revoked", actor=by, subject_id=user.pk, metadata={"count": closed})


def _check_own_password(request: HttpRequest, password: str, action: str) -> User:
    """Con el límite del acceso: una sesión robada no sirve para adivinar la contraseña."""
    user = logged_in(request)
    spend_attempt(ACCOUNT_LIMIT, user.email)
    if not user.check_password(password):
        with transaction.atomic():
            by = Actor.user(user.pk)
            record(action, actor=by, outcome=Outcome.FAILURE, subject_id=user.pk)
        raise WrongPasswordError
    limits.reset(ACCOUNT_LIMIT, user.email)
    return user


def spend_attempt(limit: limits.Limit, subject: str) -> None:
    decision = limits.attempt(limit, subject)
    if not decision.allowed:
        raise TooManyLoginsError(decision.retry_after)


def client_address(request: HttpRequest) -> str:
    """Dirección del cliente. En IPv6 cuenta la red /64, que es de un solo abonado."""
    address: str = request.META.get("REMOTE_ADDR", "")
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped is None:
            return str(ip_network((ip.packed, 64), strict=False))
        ip = ip.ipv4_mapped
    return str(ip)


# Enlace para fijar la contraseña. A quien está invitado le activa la cuenta.


@transaction.atomic
def issue_password_link(
    user: User, lifetime: timedelta, actor: Actor, *, by_email: bool = False
) -> tuple[str, datetime]:
    """Devuelve el secreto de un enlace de un solo uso, que sustituye al anterior de su clase."""
    model = RecoveryLink if by_email else PasswordLink
    token = secrets.token_urlsafe(32)
    expires_at = timezone.now() + lifetime
    model.objects.update_or_create(
        user=user,
        defaults={
            "token_hash": hash_secret("accounts.password_link", token),
            "expires_at": expires_at,
        },
    )
    metadata = {"via": "email"} if by_email else {}
    record("password.link_issued", actor=actor, subject_id=user.pk, metadata=metadata)
    return token, expires_at


def find_password_link(token: str) -> PasswordLink | RecoveryLink:
    usable = {
        "token_hash": hash_secret("accounts.password_link", token),
        "expires_at__gt": timezone.now(),
        "user__status__in": (User.Status.INVITED, User.Status.ACTIVE),
    }
    link: PasswordLink | RecoveryLink | None = (
        PasswordLink.objects.select_related("user").filter(**usable).first()
    )
    # Al desactivar la recuperación dejan de valer también los ya enviados.
    if link is None and in_use(RECOVERY):
        link = RecoveryLink.objects.select_related("user").filter(**usable).first()
    if link is None:
        raise InvalidLinkError
    return link


def set_password_with_link(token: str, password: str) -> User:
    """Fija la contraseña y gasta el enlace. No inicia sesión.

    Al cambiar la contraseña, Django deja de aceptar las sesiones anteriores.
    """
    link = find_password_link(token)
    by_email = isinstance(link, RecoveryLink)
    validate_password(password, link.user)
    with transaction.atomic(durable=True):
        # El borrado decide quién usa el enlace si llegan dos peticiones a la vez.
        used, _ = (
            type(link)
            .objects.filter(token_hash=link.token_hash, expires_at__gt=timezone.now())
            .delete()
        )
        if not used:
            raise InvalidLinkError
        user = link.user
        user.set_password(password)
        user.save(update_fields=["password"])
        forget_links(user)
        limits.reset(ACCOUNT_LIMIT, user.email)
        via = "email" if by_email else "link"
        record("password.changed", actor=ANONYMOUS, subject_id=user.pk, metadata={"via": via})
        if User.objects.filter(pk=user.pk, status=User.Status.INVITED).update(
            status=User.Status.ACTIVE
        ):
            user.status = User.Status.ACTIVE
            record("user.activated", actor=ANONYMOUS, subject_id=user.pk)
        if by_email:
            mark_email_verified(user, ANONYMOUS)
    return user


def forget_links(user: User) -> None:
    """Con otra contraseña, lo que se entregó antes para entrar deja de valer."""
    for model in (PasswordLink, RecoveryLink, LoginCode):
        model.objects.filter(user=user).delete()


def mark_email_verified(user: User, actor: Actor) -> None:
    """Va en la transacción de quien llama. Solo cuenta la primera vez."""
    now = timezone.now()
    if User.objects.filter(pk=user.pk, email_verified_at=None).update(email_verified_at=now):
        user.email_verified_at = now
        record("email.verified", actor=actor, subject_id=user.pk)


def hash_secret(purpose: str, secret: str) -> str:
    return salted_hmac(purpose, secret, algorithm="sha256").hexdigest()
