"""Passkeys: crear, entrar y retirar. El protocolo es de ``fido2`` y el modelo, de allauth.

Siempre con verificación de la persona (huella, cara o PIN), así que valen por dos factores.
"""

import json
import time
from collections.abc import Mapping
from datetime import timedelta
from functools import partial
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from allauth.mfa.models import Authenticator
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from fido2.server import Fido2Server, reject_cross_origin
from fido2.webauthn import (
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity,
    RegistrationResponse,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from accounts.attempts import AccessError, logged_in, spend_attempt
from accounts.models import User
from accounts.reach import can_enter
from accounts.services import client_address, enter
from accounts.sessions import PASSKEY
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities import mail
from core import background, limits
from installation.services import public_url

LIFETIME = timedelta(minutes=5)
CLIENT_LIMIT = limits.Limit("passkeys.client", 30, timedelta(minutes=15))
MAXIMUM = 10
# Los retos pendientes, uno por uso, en la sesión del navegador que los pidió.
CREATING, ENTERING = "passkey_creating", "passkey_entering"


class InvalidPasskeyError(AccessError):
    message = "No se ha podido comprobar la passkey. Vuelve a probar."


class TooManyPasskeysError(AccessError):
    message = f"Puedes tener hasta {MAXIMUM}. Retira antes alguna."


class LastWayInError(AccessError):
    message = "Es tu única forma de entrar. Fija antes una contraseña o crea otra."


def domain() -> str | None:
    """El dominio al que quedan ligadas, o ``None`` si los navegadores no lo admiten."""
    host = urlsplit(public_url() or "").hostname
    if not host:
        return None
    try:
        ip_address(host)
    except ValueError:
        return host
    return None


def owned(user: User) -> list[Authenticator]:
    found = Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN)
    return list(found.order_by("created_at"))


# Crear


def begin_creating(request: HttpRequest) -> str:
    """Lo que se le pide al navegador, en JSON."""
    user = logged_in(request)
    options, state = _server().register_begin(
        PublicKeyCredentialUserEntity(
            # Lo guarda el dispositivo: un identificador, no un dato personal.
            id=user.pk.bytes,
            name=user.email,
            display_name=user.display_name or user.email,
        ),
        credentials=[_credential(row) for row in owned(user)],
        resident_key_requirement=ResidentKeyRequirement.REQUIRED,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return _ask(request, CREATING, options, state)


def finish_creating(request: HttpRequest, answer: str, name: str) -> None:
    user = logged_in(request)
    state, response = _take(request, CREATING), _parse(answer)
    try:
        data = _server().register_complete(state, RegistrationResponse.from_dict(response))
    except ValueError, TypeError, KeyError:
        raise InvalidPasskeyError from None
    credential = data.credential_data
    if credential is None:
        raise InvalidPasskeyError
    with transaction.atomic():
        # En fila: dos pestañas a la vez no pasan del máximo.
        User.objects.select_for_update().get(pk=user.pk)
        if len(owned(user)) >= MAXIMUM:
            raise TooManyPasskeysError
        Authenticator.objects.create(
            user=user,
            type=Authenticator.Type.WEBAUTHN,
            # ``name`` y ``credential`` son los de allauth.
            data={
                "name": name,
                "credential": response,
                "domain": domain(),
                "counter": data.counter,
            },
        )
        record("passkey.added", actor=Actor.user(user.pk), subject_id=user.pk)
        _warn(user, name)


# Entrar


def begin_entering(request: HttpRequest) -> str:
    """Sin decir de quién: el dispositivo ofrece las suyas."""
    options, state = _server().authenticate_begin(
        user_verification=UserVerificationRequirement.REQUIRED
    )
    return _ask(request, ENTERING, options, state)


def log_in(request: HttpRequest, answer: str) -> None:
    spend_attempt(CLIENT_LIMIT, client_address(request))
    state = _take(request, ENTERING)
    user = None
    try:
        response = AuthenticationResponse.from_dict(_parse(answer))
        user = _owner(response)
        _use(user, state, response)
    except (ValueError, TypeError, KeyError, InvalidPasskeyError) as error:
        with transaction.atomic():
            record(
                "session.started",
                actor=ANONYMOUS,
                outcome=Outcome.FAILURE,
                subject_id=user.pk if user else None,
                metadata={"via": PASSKEY},
            )
        raise InvalidPasskeyError from error
    enter(request, user, via=PASSKEY)


def _owner(response: AuthenticationResponse) -> User:
    handle = response.response.user_handle
    if handle is None or len(handle) != 16:
        raise InvalidPasskeyError
    user = User.objects.filter(pk=UUID(bytes=handle), status=User.Status.ACTIVE).first()
    if user is None:
        raise InvalidPasskeyError
    return user


@transaction.atomic
def _use(user: User, state: Mapping[str, Any], response: AuthenticationResponse) -> None:
    rows = {
        _credential(row).credential_id: row
        for row in Authenticator.objects.select_for_update().filter(
            user=user, type=Authenticator.Type.WEBAUTHN
        )
    }
    used = _server().authenticate_complete(
        state, [_credential(row) for row in rows.values()], response
    )
    row = rows[used.credential_id]
    counter, last = response.response.authenticator_data.counter, row.data.get("counter", 0)
    # Las que se sincronizan dejan el contador a cero. En las demás, uno que no avanza dice que
    # hay una copia.
    if (counter or last) and counter <= last:
        raise InvalidPasskeyError
    row.data["counter"] = counter
    row.last_used_at = timezone.now()
    row.save(update_fields=["data", "last_used_at"])


# Retirar


@transaction.atomic
def remove(request: HttpRequest, passkey: int) -> bool:
    user = logged_in(request)
    # En fila: quitar dos a la vez no deja a nadie sin ninguna.
    User.objects.select_for_update().get(pk=user.pk)
    found = Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN, pk=passkey)
    if not found.delete()[0]:
        return False
    if not can_enter(user):
        raise LastWayInError
    record("passkey.removed", actor=Actor.user(user.pk), subject_id=user.pk)
    return True


def _server() -> Fido2Server:
    host, origin = domain(), public_url()
    if host is None:
        raise InvalidPasskeyError
    return Fido2Server(
        PublicKeyCredentialRpEntity(id=host, name="KronIAM"),
        # Solo la dirección pública exacta: ni otro puerto ni un subdominio.
        verify_origin=lambda found: found == origin,
        verify_top_origin=reject_cross_origin,
        timeout=int(LIFETIME.total_seconds() * 1000),
    )


def _credential(row: Authenticator) -> AttestedCredentialData:
    data: AttestedCredentialData = row.wrap().authenticator_data.credential_data
    return data


def _ask(request: HttpRequest, key: str, options: Any, state: Any) -> str:
    request.session[key] = {"at": time.time(), "state": state}
    return json.dumps(dict(options)["publicKey"])


def _take(request: HttpRequest, key: str) -> Mapping[str, Any]:
    kept = request.session.pop(key, None)
    if kept is None or time.time() - kept["at"] > LIFETIME.total_seconds():
        raise InvalidPasskeyError
    state: Mapping[str, Any] = kept["state"]
    return state


def _parse(answer: str) -> dict[str, Any]:
    try:
        found = json.loads(answer)
    except ValueError:
        raise InvalidPasskeyError from None
    if not isinstance(found, dict):
        raise InvalidPasskeyError
    return found


def _warn(user: User, name: str) -> None:
    text = (
        f"Se ha añadido una passkey a tu cuenta: {name}. Con ella se entra sin contraseña.\n\n"
        "Si no has sido tú, retírala en tu cuenta y cambia la contraseña.\n"
    )
    send = partial(mail.send, user.email, "Passkey nueva en tu cuenta", text)
    transaction.on_commit(lambda: background.run(send))
