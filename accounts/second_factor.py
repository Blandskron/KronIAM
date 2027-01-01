"""Segundo factor: una aplicación de códigos (TOTP) y diez códigos de recuperación.

Los cálculos y los modelos son de allauth (ADR-06). Aquí se decide cuándo se pide, cuántos
intentos hay y que ningún código valga dos veces, tampoco en dos procesos a la vez.
"""

import base64
from datetime import timedelta
from functools import partial

from allauth.core.internal.cryptokit import compare_user_code
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import (
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
    yield_hotp_counters_from_time,
)
from django.db import transaction
from django.http import HttpRequest

from accounts.allauth import SecondFactorAdapter
from accounts.attempts import AccessError, logged_in, spend_attempt
from accounts.models import TotpUse, User
from accounts.sessions import PASSKEY, SECOND_FACTOR, close_sessions, open_sessions
from accounts.signals import access_reset
from audit.services import Actor, record
from capabilities import mail
from core import background, limits

# Con tres códigos válidos a la vez, 5 cada 15 minutos hacen inviable probarlos.
LIMIT = limits.Limit("accounts.second_factor", 5, timedelta(minutes=15))
# Mientras se configura, el secreto va cifrado en la sesión: hasta acertar no se guarda.
ENROLLING = "second_factor_secret"

Type = Authenticator.Type

_UNEXPECTED = "Si no lo esperabas, cambia la contraseña y avisa a quien administra el acceso.\n"
ENABLED = f"Tu cuenta pide desde ahora un segundo factor para entrar.\n\n{_UNEXPECTED}"
REMOVED = (
    "Tu cuenta ya no pide un segundo factor para entrar. Si te lo ha retirado quien administra "
    f"el acceso, tus passkeys tampoco sirven ya.\n\n{_UNEXPECTED}"
)


class WrongCodeError(AccessError):
    message = "El código no es correcto o ya se ha usado."


def enabled(user: User) -> bool:
    return bool(Authenticator.objects.filter(user=user, type=Type.TOTP).exists())


def codes_left(user: User) -> int:
    row = Authenticator.objects.filter(user=user, type=Type.RECOVERY_CODES).first()
    return len(RecoveryCodes(row).get_unused_codes()) if row else 0


# Comprobar


def check(user: User, code: str) -> str:
    """Gasta un código y dice de qué clase era. No puede ir dentro de una transacción."""
    spend_attempt(LIMIT, str(user.pk))
    kind = ""
    with transaction.atomic():
        if _use_totp(user, code):
            kind = "totp"
        elif _use_recovery_code(user, code):
            kind = "recovery_code"
    if not kind:
        raise WrongCodeError
    limits.reset(LIMIT, str(user.pk))
    return kind


def _use_totp(user: User, code: str) -> bool:
    row = Authenticator.objects.filter(user=user, type=Type.TOTP).first()
    if row is None:
        return False
    counter = _match(SecondFactorAdapter().decrypt(row.data["secret"]), code)
    if counter is None:
        return False
    # allauth lo anota en una caché de cada proceso. En la base decide una sola sentencia, y
    # tampoco vale uno anterior al último usado.
    return bool(TotpUse.objects.filter(user=user, counter__lt=counter).update(counter=counter))


def _match(secret: str, code: str) -> int | None:
    for counter in yield_hotp_counters_from_time():
        if compare_user_code(actual=code, expected=format_hotp_value(hotp_value(secret, counter))):
            return int(counter)
    return None


def _use_recovery_code(user: User, code: str) -> bool:
    row = Authenticator.objects.filter(user=user, type=Type.RECOVERY_CODES).first()
    return row is not None and bool(RecoveryCodes(row).validate_code(code))


# Configurar el propio


def begin(request: HttpRequest) -> tuple[str, str]:
    """El secreto que hay que guardar en la aplicación, y su código QR para una imagen."""
    adapter = SecondFactorAdapter()
    if ENROLLING not in request.session:
        request.session[ENROLLING] = adapter.encrypt(generate_totp_secret())
    secret = adapter.decrypt(request.session[ENROLLING])
    svg = adapter.build_totp_svg(adapter.build_totp_url(logged_in(request), secret))
    return secret, f"data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"


def enroll(request: HttpRequest, code: str) -> list[str]:
    """Lo activa si el código es bueno, y devuelve los de recuperación. Cierra las demás."""
    user = logged_in(request)
    spend_attempt(LIMIT, str(user.pk))
    sealed = request.session.get(ENROLLING)
    secret = SecondFactorAdapter().decrypt(sealed) if sealed else ""
    counter = _match(secret, code) if secret else None
    if counter is None:
        raise WrongCodeError
    with transaction.atomic():
        # En fila: dos pestañas a la vez no activan dos secretos.
        User.objects.select_for_update().get(pk=user.pk)
        _forget(user)
        TOTP.activate(user, secret)
        TotpUse.objects.create(user=user, counter=counter)
        codes = _new_codes(user)
        others = open_sessions(user).exclude(session_id=request.session.session_key)
        close_sessions(user, others)
        del request.session[ENROLLING]
        request.session[SECOND_FACTOR] = True
        record("second_factor.enabled", actor=Actor.user(user.pk), subject_id=user.pk)
        _warn(user, "Segundo factor activado", ENABLED)
    limits.reset(LIMIT, str(user.pk))
    return codes


@transaction.atomic
def renew_codes(request: HttpRequest) -> list[str]:
    """Otros diez códigos. Los anteriores dejan de valer."""
    user = logged_in(request)
    if not enabled(user):
        return []
    codes = _new_codes(user)
    record("second_factor.codes_renewed", actor=Actor.user(user.pk), subject_id=user.pk)
    return codes


@transaction.atomic
def disable(request: HttpRequest) -> None:
    """Lo retira su dueño, que acaba de demostrar que lo tiene."""
    user = logged_in(request)
    if _forget(user):
        if not request.session.get(PASSKEY):
            request.session.pop(SECOND_FACTOR, None)
        record("second_factor.removed", actor=Actor.user(user.pk), subject_id=user.pk)
        _warn(user, "Segundo factor retirado", REMOVED)


# Retirar el de otra persona


@transaction.atomic
def withdraw(user: User, actor: Actor) -> bool:
    """Quien lo perdió vuelve a entrar sin él, y sin sus passkeys.

    Todo lo abierto se cierra: pudo ser un robo.
    """
    if not protected(user):
        return False
    clear(user)
    close_sessions(user)
    access_reset.send(User, user=user)
    record("second_factor.removed", actor=actor, subject_id=user.pk)
    _warn(user, "Segundo factor retirado", REMOVED)
    return True


def protected(user: User) -> bool:
    """Tiene segundo factor o alguna passkey."""
    return bool(Authenticator.objects.filter(user=user).exists())


def clear(user: User) -> bool:
    """Borra todo rastro, también las passkeys. Devuelve si había algo."""
    _forget(user)
    return bool(Authenticator.objects.filter(user=user).delete()[0])


def _forget(user: User) -> bool:
    """Solo la aplicación y sus códigos de recuperación."""
    TotpUse.objects.filter(user=user).delete()
    found = Authenticator.objects.filter(user=user, type__in=(Type.TOTP, Type.RECOVERY_CODES))
    return bool(found.delete()[0])


def _new_codes(user: User) -> list[str]:
    Authenticator.objects.filter(user=user, type=Type.RECOVERY_CODES).delete()
    return list(RecoveryCodes.activate(user).generate_codes())


def _warn(user: User, subject: str, text: str) -> None:
    send = partial(mail.send, user.email, subject, text)
    transaction.on_commit(lambda: background.run(send))
