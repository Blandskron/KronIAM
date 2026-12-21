"""Acceso con contraseña, cierre de sesión y enlaces para fijar otra contraseña."""

import secrets
from datetime import datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network

from django.contrib import auth
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import PasswordLink, User
from audit.services import ANONYMOUS, Actor, Outcome, record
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


class InvalidLinkError(AccessError):
    message = "El enlace no es válido o ha caducado."


# Sesión


def log_in(request: HttpRequest, email: str, password: str) -> User:
    """Comprueba la contraseña y abre sesión. ``email`` debe llegar normalizado."""
    for limit, subject in ((CLIENT_LIMIT, _client(request)), (ACCOUNT_LIMIT, email)):
        decision = limits.attempt(limit, subject)
        if not decision.allowed:
            raise TooManyLoginsError(decision.retry_after)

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
def start_session(request: HttpRequest, user: User) -> None:
    """Abre sesión con un identificador nuevo."""
    auth.login(request, user)
    record("session.started", actor=Actor.user(user.pk), subject_id=user.pk)


@transaction.atomic
def log_out(request: HttpRequest) -> None:
    """Borra la sesión en el servidor."""
    if isinstance(request.user, User):
        record("session.ended", actor=Actor.user(request.user.pk), subject_id=request.user.pk)
    auth.logout(request)


def close_sessions(user: User) -> None:
    """Borra todas las sesiones de la persona. Va en la transacción de quien llama."""
    # Django solo guarda el usuario dentro de cada sesión: hay que abrirlas una a una.
    found = [
        session.pk
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
        if session.get_decoded().get(auth.SESSION_KEY) == str(user.pk)
    ]
    Session.objects.filter(pk__in=found).delete()


def _client(request: HttpRequest) -> str:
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
def issue_password_link(user: User, lifetime: timedelta, actor: Actor) -> tuple[str, datetime]:
    """Devuelve el secreto de un enlace de un solo uso, que sustituye al anterior."""
    token = secrets.token_urlsafe(32)
    expires_at = timezone.now() + lifetime
    PasswordLink.objects.update_or_create(
        user=user, defaults={"token_hash": _hash(token), "expires_at": expires_at}
    )
    record("password.link_issued", actor=actor, subject_id=user.pk)
    return token, expires_at


def find_password_link(token: str) -> PasswordLink:
    link = (
        PasswordLink.objects.select_related("user")
        .filter(
            token_hash=_hash(token),
            expires_at__gt=timezone.now(),
            user__status__in=(User.Status.INVITED, User.Status.ACTIVE),
        )
        .first()
    )
    if link is None:
        raise InvalidLinkError
    return link


def set_password_with_link(token: str, password: str) -> User:
    """Fija la contraseña y gasta el enlace. No inicia sesión.

    Al cambiar la contraseña, Django deja de aceptar las sesiones anteriores.
    """
    link = find_password_link(token)
    validate_password(password, link.user)
    with transaction.atomic(durable=True):
        # El borrado decide quién usa el enlace si llegan dos peticiones a la vez.
        used, _ = PasswordLink.objects.filter(
            token_hash=link.token_hash, expires_at__gt=timezone.now()
        ).delete()
        if not used:
            raise InvalidLinkError
        user = link.user
        user.set_password(password)
        user.save(update_fields=["password"])
        limits.reset(ACCOUNT_LIMIT, user.email)
        record("password.changed", actor=ANONYMOUS, subject_id=user.pk, metadata={"via": "link"})
        if User.objects.filter(pk=user.pk, status=User.Status.INVITED).update(
            status=User.Status.ACTIVE
        ):
            user.status = User.Status.ACTIVE
            record("user.activated", actor=ANONYMOUS, subject_id=user.pk)
    return user


def _hash(token: str) -> str:
    return salted_hmac("accounts.password_link", token, algorithm="sha256").hexdigest()
