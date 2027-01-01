"""Organizaciones y sus miembros (T5-01, T5-04).

Crear y suspender es de la plataforma. Los miembros los gestiona quien tiene
``MEMBERS_MANAGE`` en la organización: su propietario, su administrador, o un servicio o un
agente a quien se lo dio. Ninguno alcanza la plataforma ni otra organización. Una organización
que tiene propietario no se queda sin él.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet

from accounts.models import User
from accounts.services import issue_password_link
from audit.services import record
from authorization.actors import Machine, Who, by
from authorization.catalog import Permission
from authorization.models import GroupMember, Role, RoleAssignment
from authorization.people import (
    LINK_LIFETIME,
    NeedsPersonError,
    OwnAccountError,
    PeopleError,
    keeping_owner,
    organization_roles,
    require_delegable,
)
from authorization.services import is_allowed, require
from organizations.models import Invitation, Membership, Organization

Status = Organization.Status


class DefaultOrganizationError(PeopleError):
    message = "La organización por defecto no se suspende."


class MembershipError(PeopleError):
    message = "La membresía ya no está en un estado que lo permita."


class AlreadyMemberError(PeopleError):
    message = "Ya es miembro de la organización."


# Consulta


def visible(actor: Who) -> QuerySet[Organization]:
    """Las que ``actor`` puede administrar: todas con la plataforma, si no las suyas."""
    every = Organization.objects.order_by("-is_default", "name")
    if isinstance(actor, Machine):
        return every.filter(pk__in=actor.organizations().values("pk"))
    if is_allowed(actor, Permission.ORGANIZATIONS_READ):
        return every
    mine = Membership.objects.across_organizations().filter(
        user=actor, status=Membership.Status.ACTIVE
    )
    candidates = every.filter(pk__in=mine.values("organization_id"))
    return every.filter(
        pk__in=[o.pk for o in candidates if is_allowed(actor, Permission.MEMBERS_READ, o)]
    )


def members(actor: Who, organization: Organization) -> QuerySet[Membership]:
    require(actor, Permission.MEMBERS_READ, organization)
    return (
        Membership.objects.in_organization(organization)
        .exclude(status=Membership.Status.REVOKED)
        .select_related("user")
        .order_by("user__email")
    )


def roles(actor: Who, organization: Organization) -> QuerySet[RoleAssignment]:
    """Los roles de organización concedidos a personas, no a grupos."""
    require(actor, Permission.MEMBERS_READ, organization)
    return (
        RoleAssignment.objects.in_organization(organization)
        .select_related("role", "user")
        .order_by("user__email", "role__code")
    )


# Organizaciones


@transaction.atomic
def create(actor: User, name: str, slug: str) -> Organization:
    require(actor, Permission.ORGANIZATIONS_MANAGE)
    organization = Organization(name=name.strip(), slug=slug.strip().lower())
    organization.full_clean()
    organization.save(force_insert=True)
    _record("organization.created", actor, organization)
    return organization


@transaction.atomic
def set_status(actor: User, organization: Organization, active: bool) -> None:
    """Suspender corta en el acto los roles, las aplicaciones y los tokens que da."""
    require(actor, Permission.ORGANIZATIONS_MANAGE)
    current = Organization.objects.select_for_update().get(pk=organization.pk)
    if current.is_default and not active:
        raise DefaultOrganizationError
    wanted = Status.ACTIVE if active else Status.SUSPENDED
    if current.status == wanted:
        return
    current.status = wanted
    current.save(update_fields=["status"])
    if active:
        _record("organization.reactivated", actor, current)
    else:
        _record("organization.suspended", actor, current)


@transaction.atomic
def set_policies(
    actor: User, organization: Organization, second_factor: bool, max_login_age: int | None
) -> None:
    """Lo que exige de más a quien la administra o entra por ella en una aplicación (T5-05).

    Se comprueba al usarlo, así que alcanza en el acto a las sesiones y los tokens abiertos.
    """
    require(actor, Permission.POLICIES_MANAGE, organization)
    current = Organization.objects.select_for_update().get(pk=organization.pk)
    if (current.requires_second_factor, current.max_login_age) == (second_factor, max_login_age):
        return
    current.requires_second_factor = second_factor
    current.max_login_age = max_login_age
    current.full_clean()
    current.save(update_fields=["requires_second_factor", "max_login_age"])
    metadata = {"second_factor": second_factor, "max_login_age": max_login_age}
    _record("organization.policies_changed", actor, current, metadata=metadata)


# Miembros


def add_member(
    actor: Who, organization: Organization, email: str, display_name: str = ""
) -> tuple[User, str | None, datetime | None]:
    """Añade a una persona. Si no existe, la da de alta y devuelve su enlace de contraseña.

    A quien ya existe no se le muestra nada de su cuenta: solo entra en la organización. Un
    servicio o un agente no da de alta: el enlace pasaría por él.
    """
    with transaction.atomic():
        require(actor, Permission.MEMBERS_MANAGE, organization)
        user = User.objects.filter(email__iexact=email.strip()).first()
        created = user is None
        if user is None:
            if isinstance(actor, Machine):
                raise NeedsPersonError
            user = User.objects.create_user(email, display_name=display_name)
            record("user.created", actor=by(actor), subject_id=user.pk)
        elif user.status == User.Status.DELETED:
            raise ValidationError("Esa cuenta se dio de baja.")
        membership = Membership.objects.in_organization(organization).filter(user=user).first()
        if membership and membership.status != Membership.Status.REVOKED:
            raise AlreadyMemberError
        if membership:
            membership.status = Membership.Status.ACTIVE
            membership.save(update_fields=["status"])
        else:
            Membership.objects.create(
                user=user, organization=organization, status=Membership.Status.ACTIVE
            )
        _forget_invitation(organization, user)
        _record("membership.added", actor, organization, user)
        if not created:
            return user, None, None
        token, expires_at = issue_password_link(user, LINK_LIFETIME, by(actor))
        return user, token, expires_at


def set_member_status(actor: Who, organization: Organization, person: User, active: bool) -> None:
    """Suspender la membresía retira en el acto lo que la organización le daba."""
    wanted = Membership.Status.ACTIVE if active else Membership.Status.SUSPENDED
    allowed_from = Membership.Status.SUSPENDED if active else Membership.Status.ACTIVE
    with _members_changing(actor, organization, person) as membership:
        if membership.status != allowed_from:
            raise MembershipError
        membership.status = wanted
        membership.save(update_fields=["status"])
        if active:
            _record("membership.reactivated", actor, organization, person)
        else:
            _record("membership.suspended", actor, organization, person)


def remove_member(actor: User, organization: Organization, person: User) -> None:
    """Saca a la persona: pierde sus roles y grupos de la organización. Su cuenta sigue."""
    with _members_changing(actor, organization, person) as membership:
        if membership.status == Membership.Status.REVOKED:
            raise MembershipError
        membership.status = Membership.Status.REVOKED
        membership.save(update_fields=["status"])
        RoleAssignment.objects.in_organization(organization).filter(user=person).delete()
        GroupMember.objects.in_organization(organization).filter(user=person).delete()
        # Una invitación olvidada le dejaría volver.
        _forget_invitation(organization, person)
        _record("membership.removed", actor, organization, person)


# Comunes


def _forget_invitation(organization: Organization, person: User) -> None:
    Invitation.objects.in_organization(organization).filter(email=person.email).delete()


@contextmanager
def _members_changing(actor: Who, organization: Organization, person: User) -> Iterator[Membership]:
    with transaction.atomic():
        # En fila con los cambios de roles, como en ``people``.
        Role.objects.select_for_update().filter(code="platform.owner").first()
        require(actor, Permission.MEMBERS_MANAGE, organization)
        if actor == person:
            raise OwnAccountError
        membership = (
            Membership.objects.in_organization(organization)
            .select_for_update()
            .filter(user=person)
            .first()
        )
        if membership is None:
            raise MembershipError
        # Suspender, sacar o reactivar a quien administra es quitarle o devolverle el rol.
        require_delegable(actor, organization_roles(person, organization), organization)
        with keeping_owner(organization):
            yield membership


def _record(
    action: str,
    actor: Who,
    organization: Organization,
    subject: User | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    record(
        action,
        actor=by(actor),
        subject_id=subject.pk if subject else None,
        target=("organization", organization.pk),
        organization_id=organization.pk,
        metadata=metadata or {},
    )
