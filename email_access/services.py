"""Recuperar, verificar, registrarse y entrar con lo que llega al correo.

Quien pide algo para una dirección recibe siempre la misma respuesta. Saber si hay cuenta,
crear el enlace y enviarlo ocurre después, en ``core.background``: tampoco lo dice el tiempo.
"""

import secrets
from dataclasses import dataclass
from datetime import timedelta
from functools import partial

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from accounts.models import LoginCode, SignupLink, User, VerificationLink
from accounts.reach import has_other_ways
from accounts.services import (
    AccessError,
    InvalidLinkError,
    client_address,
    enter,
    hash_secret,
    issue_password_link,
    logged_in,
    mark_email_verified,
    prove_email,
    spend_attempt,
)
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities import mail
from capabilities.catalog import RECOVERY
from capabilities.services import in_use
from core import background
from core.limits import Limit
from installation.services import public_url
from organizations.models import Membership, Organization

LINK_LIFETIME = timedelta(minutes=30)
CODE_LIFETIME = timedelta(minutes=10)
CODE_DIGITS = 8

# Mensajes a una misma dirección, exista o no la cuenta y sea para lo que sea.
ADDRESS_LIMIT = Limit("email_access.address", 5, timedelta(hours=1))
CLIENT_LIMIT = Limit("email_access.client", 30, timedelta(minutes=15))
# De toda la instancia: frena las altas masivas aunque vengan de muchas direcciones.
SIGNUP_LIMIT = Limit("email_access.signup", 200, timedelta(hours=1))
GUESS_LIMIT = Limit("email_access.guess", 5, CODE_LIFETIME)

# Lo que el navegador que pidió un código guarda en su sesión.
FLOW = "login_code"

IGNORE = "Si no lo has pedido tú, no hagas nada: nadie puede usarlo sin este mensaje.\n"


class InvalidCodeError(AccessError):
    message = "El código no es correcto o ha caducado."


@dataclass(frozen=True)
class Flow:
    id: str
    target: str


# Recuperar la contraseña


def request_recovery(request: HttpRequest, email: str) -> None:
    _spend(request, email)
    background.run(partial(_send_recovery, email))


def _send_recovery(email: str) -> None:
    usable = (User.Status.INVITED, User.Status.ACTIVE)
    user = User.objects.filter(email=email, status__in=usable).first()
    if user is None:
        return
    token, _ = issue_password_link(user, LINK_LIFETIME, ANONYMOUS, by_email=True)
    mail.send(
        email,
        "Fija otra contraseña",
        f"Abre este enlace para fijar otra contraseña. Sirve una vez, durante 30 minutos:\n\n"
        f"{public_url()}/recover/{token}/\n\n{IGNORE}",
    )


# Verificar el correo de la propia cuenta


def request_verification(request: HttpRequest) -> None:
    user = logged_in(request)
    if user.email_verified_at is None:
        _spend(request, user.email)
        background.run(partial(_send_verification, user))


def _send_verification(user: User) -> None:
    token = secrets.token_urlsafe(32)
    VerificationLink.objects.update_or_create(
        user=user,
        defaults={"token_hash": _verification(token), "expires_at": timezone.now() + LINK_LIFETIME},
    )
    mail.send(
        user.email,
        "Verifica tu correo",
        f"Abre este enlace para verificar tu correo. Sirve una vez, durante 30 minutos:\n\n"
        f"{public_url()}/account/email/{token}/\n\n{IGNORE}",
    )


def find_verification(request: HttpRequest, token: str) -> VerificationLink:
    """Solo sirve en la sesión de su cuenta: si no, alguien verificaría sin saberlo una ajena."""
    link = VerificationLink.objects.filter(
        token_hash=_verification(token), expires_at__gt=timezone.now(), user=logged_in(request)
    ).first()
    if link is None:
        raise InvalidLinkError
    return link


@transaction.atomic
def verify(request: HttpRequest, token: str) -> None:
    link = find_verification(request, token)
    user = logged_in(request)
    if not VerificationLink.objects.filter(token_hash=link.token_hash).delete()[0]:
        raise InvalidLinkError
    mark_email_verified(user, Actor.user(user.pk))


def _verification(token: str) -> str:
    return hash_secret("email_access.verification", token)


# Registrarse


def request_signup(request: HttpRequest, email: str) -> None:
    _spend(request, email)
    spend_signup()
    background.run(partial(_send_signup, email))


def _send_signup(email: str) -> None:
    if User.objects.filter(email=email).exists():
        text = f"Ya hay una cuenta con este correo. Entra en {public_url()}/login/\n"
        if in_use(RECOVERY):
            text += f"\nSi no recuerdas la contraseña: {public_url()}/recover/\n"
        mail.send(email, "Ya tienes una cuenta", f"{text}\nSi no lo has pedido tú, ignóralo.\n")
        return
    token = secrets.token_urlsafe(32)
    SignupLink.objects.update_or_create(
        email=email,
        defaults={"token_hash": _signup(token), "expires_at": timezone.now() + LINK_LIFETIME},
    )
    mail.send(
        email,
        "Termina de crear tu cuenta",
        f"Abre este enlace para crear tu cuenta. Sirve una vez, durante 30 minutos:\n\n"
        f"{public_url()}/signup/{token}/\n\n{IGNORE}",
    )


def find_signup(token: str) -> SignupLink:
    link = SignupLink.objects.filter(
        token_hash=_signup(token), expires_at__gt=timezone.now()
    ).first()
    if link is None:
        raise InvalidLinkError
    return link


def sign_up(token: str, display_name: str, password: str) -> User:
    """Crea la cuenta, con el correo verificado y sin ningún rol. No inicia sesión."""
    link = find_signup(token)
    try:
        with transaction.atomic():
            # El borrado decide quién usa el enlace si llegan dos peticiones a la vez.
            if not SignupLink.objects.filter(token_hash=link.token_hash).delete()[0]:
                raise InvalidLinkError
            return create_account(link.email, password, display_name, via="signup")
    except IntegrityError:
        raise InvalidLinkError from None


def create_account(email: str, password: str | None, display_name: str, via: str) -> User:
    """La cuenta de quien se registra, con el correo demostrado y sin roles.

    Va en la transacción de quien llama. Falla si otro la creó mientras tanto.
    """
    try:
        user = User.objects.create_user(
            email,
            password,
            display_name=display_name,
            status=User.Status.ACTIVE,
            email_verified_at=timezone.now(),
        )
    except IntegrityError, ValidationError:
        raise InvalidLinkError from None
    Membership.objects.create(
        user=user,
        organization=Organization.objects.get(is_default=True),
        status=Membership.Status.ACTIVE,
    )
    record("user.created", actor=ANONYMOUS, subject_id=user.pk, metadata={"via": via})
    return user


def spend_signup() -> None:
    spend_attempt(SIGNUP_LIMIT, "")


def _signup(token: str) -> str:
    return hash_secret("email_access.signup", token)


# Entrar con un código


def request_code(request: HttpRequest, email: str, target: str) -> None:
    _spend(request, email)
    flow = secrets.token_urlsafe(32)
    request.session[FLOW] = {"id": flow, "target": target}
    background.run(partial(_send_code, email, flow))


def _send_code(email: str, flow: str) -> None:
    user = User.objects.filter(email=email, status=User.Status.ACTIVE).first()
    if user is None:
        return
    code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}}"
    with transaction.atomic():
        LoginCode.objects.create(
            flow_hash=_flow(flow),
            user=user,
            code_hash=_code(flow, code),
            expires_at=timezone.now() + CODE_LIFETIME,
        )
        record("session.code_sent", actor=ANONYMOUS, subject_id=user.pk)
    mail.send(
        email,
        "Tu código para entrar",
        f"Escribe este código en la página donde lo pediste. Vale 10 minutos:\n\n"
        f"{code[:4]} {code[4:]}\n\n"
        "No se lo des a nadie, aunque diga ser del equipo de soporte.\n"
        "Si no lo has pedido tú, no hagas nada.\n",
    )


def pending_code(request: HttpRequest) -> Flow | None:
    found = request.session.get(FLOW)
    return Flow(found["id"], found["target"]) if found else None


def log_in_with_code(request: HttpRequest, flow: Flow, code: str) -> str:
    """Gasta el código y entra. Solo vale en el navegador que lo pidió.

    Si el correo no estaba verificado y la cuenta ya tenía otra forma de entrar, pudo
    prepararla otra persona: no entra, y devuelve el enlace para fijar otra contraseña.
    """
    spend_attempt(CLIENT_LIMIT, client_address(request))
    spend_attempt(GUESS_LIMIT, flow.id)
    digits = "".join(code.split())
    sent = LoginCode.objects.filter(flow_hash=_flow(flow.id)).select_related("user").first()
    with transaction.atomic():
        used, _ = LoginCode.objects.filter(
            flow_hash=_flow(flow.id),
            code_hash=_code(flow.id, digits),
            expires_at__gt=timezone.now(),
            user__status=User.Status.ACTIVE,
        ).delete()
        if used and sent:
            request.session.pop(FLOW, None)
            if sent.user.email_verified_at is None and has_other_ways(sent.user):
                return prove_email(request, sent.user)
            enter(request, sent.user, via="email_code")
            mark_email_verified(sent.user, Actor.user(sent.user.pk))
            return ""
        subject = sent.user_id if sent else None
        record(
            "session.started",
            actor=ANONYMOUS,
            outcome=Outcome.FAILURE,
            subject_id=subject,
            metadata={"via": "email_code"},
        )
    raise InvalidCodeError


def _flow(flow: str) -> str:
    return hash_secret("email_access.flow", flow)


def _code(flow: str, code: str) -> str:
    # Con la clave de la instancia y el navegador: la base sola no permite probar códigos.
    return hash_secret("email_access.code", f"{flow}:{code}")


def _spend(request: HttpRequest, email: str) -> None:
    spend_attempt(CLIENT_LIMIT, client_address(request))
    spend_attempt(ADDRESS_LIMIT, email)
