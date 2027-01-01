"""Acceso con contraseña, cierre de sesión y enlaces para fijar otra contraseña."""

import secrets
import time
from datetime import datetime, timedelta
from functools import partial
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Any
from uuid import UUID

from django.contrib import auth
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from accounts import reach, second_factor

# Con alias: también se ofrecen desde aquí.
from accounts.attempts import AccessError as AccessError
from accounts.attempts import TooManyLoginsError as TooManyLoginsError
from accounts.attempts import logged_in as logged_in
from accounts.attempts import spend_attempt as spend_attempt
from accounts.models import EmailChangeLink, LoginCode, PasswordLink, RecoveryLink, User
from accounts.sessions import (
    AUTHENTICATED_AT,
    PASSKEY,
    SECOND_FACTOR,
    WITHOUT_PASSWORD,
    close_sessions,
    open_sessions,
)
from accounts.signals import access_reset
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities import mail
from capabilities.catalog import RECOVERY
from capabilities.services import in_use
from core import background, limits

WINDOW = timedelta(minutes=15)
ACCOUNT_LIMIT = limits.Limit("accounts.login.account", 10, WINDOW)
# Más alto: detrás de una misma dirección puede haber una oficina entera.
CLIENT_LIMIT = limits.Limit("accounts.login.client", 100, WINDOW)

# Quien ya dio la contraseña, o lo que la sustituye, y le falta el segundo factor.
PENDING = "pending_login"
PENDING_LIFETIME = timedelta(minutes=10)

# Hash del enlace que se dio a este navegador por escribir un código recibido por correo.
PROVEN_LINK = "proven_link"


class InvalidCredentialsError(AccessError):
    """El mismo mensaje si la cuenta no existe, está suspendida o falla la contraseña."""

    message = "El correo o la contraseña no son correctos."


class WrongPasswordError(AccessError):
    message = "La contraseña no es correcta."


class InvalidLinkError(AccessError):
    message = "El enlace no es válido o ha caducado."


class ExpiredLoginError(AccessError):
    message = "Ha pasado demasiado tiempo. Entra otra vez."


# Sesión


def log_in(request: HttpRequest, email: str, password: str) -> User:
    """Comprueba la contraseña y entra. ``email`` debe llegar normalizado."""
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
    enter(request, user)
    return user


def enter(request: HttpRequest, user: User, via: str = "") -> None:
    """Abre sesión, o la deja pendiente si la persona tiene segundo factor.

    Toda forma de entrar pasa por aquí. ``via`` dice cuál, si no fue la contraseña.
    """
    if via == PASSKEY or not second_factor.enabled(user):
        # Una passkey ya son dos: el dispositivo, y la huella o el PIN.
        _start_session(request, user, via)
        return
    request.session.cycle_key()
    request.session[PENDING] = {
        "user": str(user.pk),
        # Si mientras tanto cambia la contraseña, hay que empezar de nuevo.
        "state": user.get_session_auth_hash(),
        "via": via,
        "at": time.time(),
        "target": "/",
    }


def pending_login(request: HttpRequest) -> tuple[User, dict[str, Any]] | None:
    pending: dict[str, Any] | None = request.session.get(PENDING)
    if pending is None or time.time() - pending["at"] > PENDING_LIFETIME.total_seconds():
        return None
    user = User.objects.filter(pk=pending["user"], status=User.Status.ACTIVE).first()
    if user is None or not constant_time_compare(user.get_session_auth_hash(), pending["state"]):
        return None
    return user, pending


def finish_login(request: HttpRequest, code: str) -> tuple[str, str]:
    """Comprueba el segundo factor y abre la sesión. Devuelve a dónde se iba y qué código usó."""
    found = pending_login(request)
    if found is None:
        raise ExpiredLoginError
    user, pending = found
    kind = _check_second_factor(user, code, "session.started", ANONYMOUS)
    with transaction.atomic():
        request.session.pop(PENDING, None)
        _start_session(request, user, pending["via"], kind)
    return pending["target"], kind


def _check_second_factor(user: User, code: str, action: str, actor: Actor) -> str:
    try:
        return second_factor.check(user, code)
    except second_factor.WrongCodeError:
        with transaction.atomic():
            record(
                action,
                actor=actor,
                outcome=Outcome.FAILURE,
                subject_id=user.pk,
                metadata={"reason": "second_factor"},
            )
        raise


@transaction.atomic
def _start_session(request: HttpRequest, user: User, via: str, factor: str = "") -> None:
    """Con un identificador nuevo."""
    auth.login(request, user)
    passkey = via == PASSKEY
    _mark(
        request,
        without_password=bool(via) and not passkey,
        factor=bool(factor) or passkey,
        passkey=passkey,
    )
    metadata = {"via": via} if via else {}
    if factor:
        metadata["second_factor"] = factor
    record("session.started", actor=Actor.user(user.pk), subject_id=user.pk, metadata=metadata)


def _mark(request: HttpRequest, *, without_password: bool, factor: bool, passkey: bool) -> None:
    """Después de ``auth.login``, que los olvida."""
    if without_password:
        request.session[WITHOUT_PASSWORD] = True
    if factor:
        request.session[SECOND_FACTOR] = True
    if passkey:
        request.session[PASSKEY] = True


@transaction.atomic
def log_out(request: HttpRequest) -> None:
    """Borra la sesión en el servidor."""
    if isinstance(request.user, User):
        record("session.ended", actor=Actor.user(request.user.pk), subject_id=request.user.pk)
    auth.logout(request)


def confirm_password(request: HttpRequest, password: str, code: str = "") -> None:
    """Quien tiene la sesión demuestra otra vez quién es, con todo lo que se pide al entrar.

    Cambia el identificador.
    """
    user = _check_own_password(request, password, "session.confirmed")
    factor = second_factor.enabled(user)
    if factor:
        _check_second_factor(user, code, "session.confirmed", Actor.user(user.pk))
    passkey = request.session.get(PASSKEY, False)
    with transaction.atomic():
        # Django no lo cambia si vuelve a entrar la misma persona.
        request.session.cycle_key()
        auth.login(request, user)
        _mark(request, without_password=False, factor=factor or passkey, passkey=passkey)
        record("session.confirmed", actor=Actor.user(user.pk), subject_id=user.pk)


def change_password(request: HttpRequest, current: str, new: str) -> None:
    """Cambia la contraseña propia. Cierra las demás sesiones y revoca lo dado a aplicaciones.

    Quien la cambia por si se la robaron no debe acordarse de cortar también lo demás.
    """
    user = _check_own_password(request, current, "password.changed")
    validate_password(new, user)
    kept = request.session.get(SECOND_FACTOR, False), request.session.get(AUTHENTICATED_AT, 0)
    passkey = request.session.get(PASSKEY, False)
    with transaction.atomic():
        user.set_password(new)
        user.save(update_fields=["password"])
        forget_links(user)
        close_sessions(user)
        access_reset.send(User, user=user)
        auth.login(request, user)
        _mark(request, without_password=False, factor=kept[0], passkey=passkey)
        if kept[0]:
            # No se ha vuelto a dar el segundo factor: la hora sigue siendo la de entonces.
            request.session[AUTHENTICATED_AT] = kept[1]
        by = Actor.user(user.pk)
        record("password.changed", actor=by, subject_id=user.pk, metadata={"via": "account"})
        _warn(user)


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


def prove_email(request: HttpRequest, user: User) -> str:
    """Enlace para quien demuestra tener un correo sin verificar. Solo sirve en su navegador.

    La cuenta pudo crearla otro con ese correo: hasta fijar otra contraseña no se entra.
    """
    token, _ = issue_password_link(user, PENDING_LIFETIME, ANONYMOUS, by_email=True)
    request.session[PROVEN_LINK] = hash_secret("accounts.password_link", token)
    return token


def find_password_link(token: str, proven: str = "") -> PasswordLink | RecoveryLink:
    """``proven`` es el ``PROVEN_LINK`` de la sesión de quien lo abre."""
    token_hash = hash_secret("accounts.password_link", token)
    usable = {
        "token_hash": token_hash,
        "expires_at__gt": timezone.now(),
        "user__status__in": (User.Status.INVITED, User.Status.ACTIVE),
    }
    link: PasswordLink | RecoveryLink | None = (
        PasswordLink.objects.select_related("user").filter(**usable).first()
    )
    # Al desactivar la recuperación dejan de valer también los ya enviados.
    if link is None and (in_use(RECOVERY) or proven == token_hash):
        link = RecoveryLink.objects.select_related("user").filter(**usable).first()
    if link is None:
        raise InvalidLinkError
    return link


def set_password_with_link(token: str, password: str, proven: str = "") -> User:
    """Fija la contraseña y gasta el enlace. No inicia sesión.

    Al cambiar la contraseña, Django deja de aceptar las sesiones anteriores.
    """
    link = find_password_link(token, proven)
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
        # Quien recupera su cuenta corta también lo que otro consiguiera con ella.
        access_reset.send(User, user=user)
        limits.reset(ACCOUNT_LIMIT, user.email)
        via = "email" if by_email else "link"
        record("password.changed", actor=ANONYMOUS, subject_id=user.pk, metadata={"via": via})
        if User.objects.filter(pk=user.pk, status=User.Status.INVITED).update(
            status=User.Status.ACTIVE
        ):
            user.status = User.Status.ACTIVE
            record("user.activated", actor=ANONYMOUS, subject_id=user.pk)
        else:
            _warn(user)
        if by_email:
            if user.email_verified_at is None:
                # Pudo prepararlas quien creó la cuenta con un correo ajeno.
                reach.forget_other_ways(user)
            mark_email_verified(user, ANONYMOUS)
    return user


def _warn(user: User) -> None:
    """A su correo, lo haya hecho quien lo haya hecho: si no fue su dueño, es cómo se entera."""
    text = (
        "La contraseña de tu cuenta acaba de cambiar. Se han cerrado tus otras sesiones, y las "
        "aplicaciones te pedirán entrar otra vez.\n\n"
        "Si no has sido tú, recupérala cuanto antes y avisa a quien administra el acceso.\n"
    )
    send = partial(mail.send, user.email, "Tu contraseña ha cambiado", text)
    transaction.on_commit(lambda: background.run(send))


def forget_links(user: User) -> None:
    """Con otra contraseña, o con otro correo, lo que se entregó antes deja de valer."""
    for model in (PasswordLink, RecoveryLink, EmailChangeLink, LoginCode):
        model.objects.filter(user=user).delete()


def mark_email_verified(user: User, actor: Actor) -> None:
    """Va en la transacción de quien llama. Solo cuenta la primera vez."""
    now = timezone.now()
    if User.objects.filter(pk=user.pk, email_verified_at=None).update(email_verified_at=now):
        user.email_verified_at = now
        record("email.verified", actor=actor, subject_id=user.pk)


def hash_secret(purpose: str, secret: str) -> str:
    return salted_hmac(purpose, secret, algorithm="sha256").hexdigest()
