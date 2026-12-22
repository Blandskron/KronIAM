"""Entrar, vincular y desvincular. A la persona la identifica el ``sub`` de Google.

Un correo que coincide nunca vincula ni deja entrar: quien controle ese correo en Google no
tiene por qué ser el dueño de la cuenta (docs/08-seguridad.md).
"""

from allauth.socialaccount.models import SocialAccount
from django.db import transaction
from django.http import HttpRequest

from accounts.attempts import AccessError, logged_in
from accounts.models import User
from accounts.services import InvalidLinkError, enter
from audit.services import ANONYMOUS, Actor, Outcome, record
from capabilities.catalog import GOOGLE, SIGNUP
from capabilities.services import in_use
from email_access.services import create_account, spend_signup
from social_access.google import Identity


class NotLinkedError(AccessError):
    """El mismo mensaje si el correo ya tiene cuenta, si no, o si está suspendida."""

    message = (
        "Esa cuenta de Google no está vinculada a ninguna de aquí. Si ya tienes cuenta, entra "
        "como siempre y vincúlala en «Tu cuenta»."
    )


class AlreadyLinkedError(AccessError):
    message = "Esa cuenta de Google ya está vinculada, o tú ya tienes otra."


def linked(user: User) -> SocialAccount | None:
    row: SocialAccount | None = SocialAccount.objects.filter(user=user, provider=GOOGLE).first()
    return row


def log_in(request: HttpRequest, identity: Identity) -> None:
    row = SocialAccount.objects.filter(provider=GOOGLE, uid=identity.sub).first()
    user = User.objects.get(pk=row.user_id) if row else _sign_up(identity)
    if user is None or not user.is_active:
        with transaction.atomic():
            record(
                "session.started",
                actor=ANONYMOUS,
                outcome=Outcome.FAILURE,
                subject_id=user.pk if user else None,
                metadata={"via": GOOGLE},
            )
        raise NotLinkedError
    enter(request, user, via=GOOGLE)


def _sign_up(identity: Identity) -> User | None:
    """Con el registro abierto, una cuenta nueva sin contraseña ni roles.

    Solo si Google responde del correo; si no, hay que demostrarlo con el registro normal.
    """
    if not (in_use(SIGNUP) and identity.trusted):
        return None
    if User.objects.filter(email=identity.email).exists():
        return None
    spend_signup()
    try:
        with transaction.atomic():
            user = create_account(identity.email, None, identity.name, via=GOOGLE)
            _link(user, identity)
    except InvalidLinkError:
        # Alguien creó la cuenta mientras tanto.
        return None
    return user


@transaction.atomic
def link(request: HttpRequest, identity: Identity) -> None:
    user = logged_in(request)
    # En fila: dos vueltas a la vez no vinculan dos.
    User.objects.select_for_update().get(pk=user.pk)
    taken = SocialAccount.objects.filter(provider=GOOGLE)
    if taken.filter(uid=identity.sub).exists() or taken.filter(user=user).exists():
        raise AlreadyLinkedError
    _link(user, identity)
    record("external.linked", actor=Actor.user(user.pk), subject_id=user.pk, target=_TARGET)


@transaction.atomic
def unlink(request: HttpRequest) -> bool:
    """La vista exige la contraseña: quien no la tiene no puede quedarse sin forma de entrar."""
    user = logged_in(request)
    if not SocialAccount.objects.filter(user=user, provider=GOOGLE).delete()[0]:
        return False
    record("external.unlinked", actor=Actor.user(user.pk), subject_id=user.pk, target=_TARGET)
    return True


_TARGET = ("provider", GOOGLE)


def _link(user: User, identity: Identity) -> None:
    # De lo que cuenta Google solo se guarda el correo, para que reconozca cuál vinculó.
    SocialAccount.objects.create(
        user=user, provider=GOOGLE, uid=identity.sub, extra_data={"email": identity.email}
    )
