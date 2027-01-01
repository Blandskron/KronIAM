"""Invitar a una organización y aceptar (T5-02).

La invitación es para un correo. Quien ya tiene cuenta la acepta desde ella; quien no, crea la
suya con ese correo y ningún otro. Nunca lleva roles: se conceden después, a quien ya entró.

El enlace sale por correo o se enseña a quien invita, nunca las dos cosas: así, llegar con uno
enviado demuestra que se recibe ese correo, y con uno copiado no.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from accounts.models import User
from accounts.services import AccessError, InvalidLinkError, hash_secret, spend_attempt
from audit.services import ANONYMOUS, Actor, record
from authorization.actors import Machine, Who, by
from authorization.catalog import Permission
from authorization.organizations import AlreadyMemberError
from authorization.people import NeedsPersonError
from authorization.services import require
from capabilities import mail
from capabilities.email import EMAIL
from capabilities.services import in_use
from core import background
from core.limits import Limit
from email_access.services import ADDRESS_LIMIT
from installation.services import public_url
from organizations.models import Invitation, Membership, Organization

LIFETIME = timedelta(days=7)
# Quien administra una organización no convierte la instancia en un emisor de correo masivo.
ORGANIZATION_LIMIT = Limit("invitations.organization", 50, timedelta(hours=1))


class OtherAccountError(AccessError):
    message = "Esta invitación es para otra cuenta."


@dataclass(frozen=True)
class Sent:
    # Vacío si salió por correo: entonces nadie más lo ve.
    token: str
    expires_at: datetime


# Quien administra


def pending(actor: Who, organization: Organization) -> QuerySet[Invitation]:
    require(actor, Permission.MEMBERS_MANAGE, organization)
    return (
        Invitation.objects.in_organization(organization)
        .filter(expires_at__gt=timezone.now())
        .order_by("email")
    )


def invite(actor: Who, organization: Organization, email: str) -> Sent:
    """Invita, o repite la invitación: la anterior deja de valer.

    No dice si ese correo tiene cuenta. ``email`` debe llegar normalizado. Sin correo, el enlace
    lo ve quien invita, y por eso un servicio o un agente entonces no puede.
    """
    require(actor, Permission.MEMBERS_MANAGE, organization)
    by_email = in_use(EMAIL.code)
    if isinstance(actor, Machine) and not by_email:
        raise NeedsPersonError
    spend_attempt(ORGANIZATION_LIMIT, str(organization.pk))
    if by_email:
        spend_attempt(ADDRESS_LIMIT, email)
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    with transaction.atomic():
        # En fila con suspender la organización y con aceptar.
        current = Organization.objects.select_for_update().get(pk=organization.pk)
        if current.status != Organization.Status.ACTIVE:
            raise ValidationError("La organización está suspendida.")
        members = Membership.objects.in_organization(organization).filter(user__email=email)
        if members.exclude(status=Membership.Status.REVOKED).exists():
            raise AlreadyMemberError
        Invitation.objects.in_organization(organization).filter(email=email).delete()
        Invitation.objects.create(
            organization=organization,
            email=email,
            token_hash=_hash(token),
            by_email=by_email,
            expires_at=now + LIFETIME,
        )
        _record("invitation.created", by(actor), organization, by_email=by_email)
    if by_email:
        background.run(partial(_send, email, organization.name, token))
    return Sent("" if by_email else token, now + LIFETIME)


@transaction.atomic
def cancel(actor: Who, organization: Organization, invitation_id: UUID) -> bool:
    require(actor, Permission.MEMBERS_MANAGE, organization)
    found = Invitation.objects.in_organization(organization).filter(pk=invitation_id)
    if not found.delete()[0]:
        return False
    _record("invitation.cancelled", by(actor), organization)
    return True


def _send(email: str, organization: str, token: str) -> None:
    mail.send(
        email,
        "Te invitan a una organización",
        f"Te invitan a entrar en la organización «{' '.join(organization.split())}».\n\n"
        f"Abre este enlace para decidirlo. Sirve una vez, durante 7 días:\n\n"
        f"{public_url()}/invitation/{token}/\n\n"
        "Si no lo esperabas, no hagas nada.\n",
    )


# Quien recibe


def find(token: str) -> Invitation:
    """La invitación que aún se puede aceptar."""
    found = (
        Invitation.objects.across_organizations()
        .select_related("organization")
        .filter(
            token_hash=_hash(token),
            expires_at__gt=timezone.now(),
            organization__status=Organization.Status.ACTIVE,
        )
        .first()
    )
    if found is None:
        raise InvalidLinkError
    return found


def has_account(invitation: Invitation) -> bool:
    return User.objects.filter(email=invitation.email).exists()


@transaction.atomic
def accept(user: User, token: str) -> Organization:
    """Entra con la cuenta que tiene el correo invitado, y solo con ella."""
    invitation = _spend(token)
    if invitation.email != user.email:
        raise OtherAccountError
    _join(user, invitation, Actor.user(user.pk))
    return invitation.organization


def sign_up(token: str, display_name: str, password: str) -> Organization:
    """Crea la cuenta del correo invitado, sin roles y solo en esa organización. No entra."""
    try:
        with transaction.atomic():
            invitation = _spend(token)
            user = User.objects.create_user(
                invitation.email,
                password,
                display_name=display_name,
                status=User.Status.ACTIVE,
                email_verified_at=timezone.now() if invitation.by_email else None,
            )
            record(
                "user.created",
                actor=ANONYMOUS,
                subject_id=user.pk,
                metadata={"via": "invitation"},
            )
            _join(user, invitation, ANONYMOUS)
    except IntegrityError, ValidationError:
        # La cuenta se creó mientras tanto: al volver a abrir el enlace, pide entrar en ella.
        raise InvalidLinkError from None
    return invitation.organization


def _spend(token: str) -> Invitation:
    """La gasta en la transacción de quien llama: si esta falla, sigue valiendo."""
    invitation = find(token)
    organization = Organization.objects.select_for_update().get(pk=invitation.organization_id)
    if organization.status != Organization.Status.ACTIVE:
        raise InvalidLinkError
    # El borrado decide quién usa el enlace si llegan dos peticiones a la vez.
    mine = Invitation.objects.in_organization(organization).filter(
        token_hash=invitation.token_hash, expires_at__gt=timezone.now()
    )
    if not mine.delete()[0]:
        raise InvalidLinkError
    return invitation


def _join(user: User, invitation: Invitation, by: Actor) -> None:
    organization = invitation.organization
    membership = (
        Membership.objects.in_organization(organization).select_for_update().filter(user=user)
    ).first()
    if membership is None:
        Membership.objects.create(
            user=user, organization=organization, status=Membership.Status.ACTIVE
        )
    elif membership.status == Membership.Status.REVOKED:
        membership.status = Membership.Status.ACTIVE
        membership.save(update_fields=["status"])
    else:
        # Una membresía suspendida no se reactiva con una invitación.
        raise InvalidLinkError
    _record("invitation.accepted", by, organization, user=user)


def forget_all() -> None:
    """Al desactivar la capacidad."""
    Invitation.objects.across_organizations().delete()


def _hash(token: str) -> str:
    return hash_secret("invitations", token)


def _record(
    action: str,
    by: Actor,
    organization: Organization,
    *,
    user: User | None = None,
    by_email: bool | None = None,
) -> None:
    # Sin el correo invitado: puede ser de alguien que nunca acepte.
    metadata = {} if by_email is None else {"via": "email" if by_email else "link"}
    record(
        action,
        actor=by,
        subject_id=user.pk if user else None,
        target=("organization", organization.pk),
        organization_id=organization.pk,
        metadata=metadata,
    )
