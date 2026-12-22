"""Entrar, vincular y desvincular con un proveedor externo.

A la persona la identifica su clave en el proveedor. Un correo que coincide nunca vincula ni
deja entrar: quien controle ese correo allí no tiene por qué ser el dueño de la cuenta
(docs/08-seguridad.md).
"""

from dataclasses import dataclass

from allauth.socialaccount.models import SocialAccount
from django.db import transaction
from django.http import HttpRequest

from accounts.attempts import AccessError, logged_in
from accounts.models import User
from accounts.reach import can_enter, provider_name
from accounts.services import InvalidLinkError, enter
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities.catalog import PROVIDERS as CODES
from capabilities.catalog import SIGNUP
from capabilities.services import in_use
from email_access.services import create_account, spend_signup
from social_access.providers import PROVIDERS, Identity


class NotLinkedError(AccessError):
    """El mismo mensaje si el correo ya tiene cuenta, si no, o si está suspendida."""

    message = (
        "Esa cuenta no está vinculada a ninguna de aquí. Si ya tienes una, entra como siempre "
        "y vincúlala en «Tu cuenta»."
    )


class AlreadyLinkedError(AccessError):
    message = "Esa cuenta ya está vinculada, o tú ya tienes otra del mismo proveedor."


class LastWayInError(AccessError):
    message = "Es tu única forma de entrar. Fija antes una contraseña."


@dataclass(frozen=True)
class Linkable:
    code: str
    name: str
    available: bool
    linked: bool
    label: str


def linkable(user: User) -> list[Linkable]:
    """Los proveedores que se pueden usar, y los ya vinculados aunque no se puedan."""
    rows = {row.provider: row for row in SocialAccount.objects.filter(user=user)}
    return [
        Linkable(
            code,
            provider_name(code),
            in_use(code),
            code in rows,
            rows[code].extra_data.get("label", "") if code in rows else "",
        )
        for code in CODES
        if code in rows or in_use(code)
    ]


def log_in(request: HttpRequest, code: str, identity: Identity) -> None:
    uid = PROVIDERS[code].uid(identity)
    row = SocialAccount.objects.filter(provider=code, uid=uid).first()
    user = User.objects.get(pk=row.user_id) if row else _sign_up(code, identity)
    if user is None or not user.is_active:
        with transaction.atomic():
            record(
                "session.started",
                actor=ANONYMOUS,
                outcome=Outcome.FAILURE,
                subject_id=user.pk if user else None,
                metadata={"via": code},
            )
        raise NotLinkedError
    enter(request, user, via=code)


def _sign_up(code: str, identity: Identity) -> User | None:
    """Con el registro abierto, una cuenta nueva sin contraseña ni roles.

    Solo si el proveedor responde del correo; si no, hay que demostrarlo con el registro normal.
    """
    if not (in_use(SIGNUP) and identity.trusted):
        return None
    if User.objects.filter(email=identity.email).exists():
        return None
    spend_signup()
    try:
        with transaction.atomic():
            user = create_account(identity.email, None, identity.name, via=code)
            _link(user, code, identity)
    except InvalidLinkError:
        # Alguien creó la cuenta mientras tanto.
        return None
    return user


@transaction.atomic
def link(request: HttpRequest, code: str, identity: Identity) -> None:
    user = logged_in(request)
    # En fila: dos vueltas a la vez no vinculan dos.
    User.objects.select_for_update().get(pk=user.pk)
    taken = SocialAccount.objects.filter(provider=code)
    uid = PROVIDERS[code].uid(identity)
    if taken.filter(uid=uid).exists() or taken.filter(user=user).exists():
        raise AlreadyLinkedError
    _link(user, code, identity)
    record(
        "external.linked",
        actor=Actor.user(user.pk),
        subject_id=user.pk,
        target=("provider", code),
    )


@transaction.atomic
def unlink(request: HttpRequest, code: str) -> bool:
    user = logged_in(request)
    # En fila: quitar dos a la vez no deja a nadie sin ninguna.
    User.objects.select_for_update().get(pk=user.pk)
    if not SocialAccount.objects.filter(user=user, provider=code).delete()[0]:
        return False
    if not can_enter(user):
        raise LastWayInError
    record(
        "external.unlinked",
        actor=Actor.user(user.pk),
        subject_id=user.pk,
        target=("provider", code),
    )
    return True


def _link(user: User, code: str, identity: Identity) -> None:
    # De lo que cuenta el proveedor solo se guarda con qué reconocer la cuenta vinculada.
    SocialAccount.objects.create(
        user=user,
        provider=code,
        uid=PROVIDERS[code].uid(identity),
        extra_data={"label": identity.label},
    )
