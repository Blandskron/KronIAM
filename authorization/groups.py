"""Grupos con roles (T5-03).

Un grupo es de una organización y solo admite a sus miembros activos. Sus roles se leen al
decidir: salir del grupo, o del grupo de la organización, retira el permiso en ese momento.
Conceder un rol a un grupo tiene el mismo límite que concederlo a una persona, y meter o sacar a
alguien de un grupo que administra la organización, también: es dárselo o quitárselo.
"""

from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import QuerySet

from accounts.models import User
from audit.services import record
from authorization.actors import Who, by
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Group, GroupMember, GroupRole, Scope
from authorization.people import (
    AlreadyAssignedError,
    NotAssignedError,
    NotMemberError,
    PeopleError,
    can_delegate,
    keeping_owner,
    require_delegable,
)
from authorization.services import require, system_role
from organizations.models import Membership, Organization


class AlreadyInGroupError(PeopleError):
    message = "Ya está en el grupo."


def listing(actor: Who, organization: Organization) -> QuerySet[Group]:
    require(actor, Permission.MEMBERS_READ, organization)
    return Group.objects.in_organization(organization).order_by("name")


def find(actor: Who, organization: Organization, pk: UUID) -> Group | None:
    return listing(actor, organization).filter(pk=pk).first()


def members(actor: Who, group: Group) -> QuerySet[GroupMember]:
    require(actor, Permission.MEMBERS_READ, group.organization)
    found = GroupMember.objects.in_organization(group.organization).filter(group=group)
    return found.select_related("user").order_by("user__email")


def roles(actor: Who, group: Group) -> QuerySet[GroupRole]:
    require(actor, Permission.MEMBERS_READ, group.organization)
    found = GroupRole.objects.in_organization(group.organization).filter(group=group)
    return found.select_related("role").order_by("role__code")


@transaction.atomic
def create(actor: Who, organization: Organization, name: str) -> Group:
    require(actor, Permission.MEMBERS_MANAGE, organization)
    group = Group(organization=organization, name=name.strip())
    group.full_clean(validate_unique=False, validate_constraints=False)
    if Group.objects.in_organization(organization).filter(name__iexact=group.name).exists():
        raise ValidationError("Ya hay un grupo con ese nombre.")
    group.save(force_insert=True)
    _record("group.created", actor, group)
    return group


def delete(actor: User, group: Group) -> None:
    """Borra el grupo y lo que daba. Si dejaba a la organización sin propietario, no."""
    with transaction.atomic(), keeping_owner(group.organization):
        _require_membership(actor, group)
        _record("group.deleted", actor, group)
        group.delete()


def add_member(actor: Who, group: Group, person: User) -> None:
    organization = group.organization
    with transaction.atomic():
        _require_membership(actor, group)
        active = Membership.objects.in_organization(organization).filter(
            user=person, status=Membership.Status.ACTIVE
        )
        if not active.exists():
            raise NotMemberError
        try:
            with transaction.atomic():
                GroupMember.objects.create(group=group, user=person)
        except IntegrityError:
            raise AlreadyInGroupError from None
        _record("group.member_added", actor, group, person)


def remove_member(actor: Who, group: Group, person: User) -> None:
    organization = group.organization
    with transaction.atomic(), keeping_owner(organization):
        _require_membership(actor, group)
        found = GroupMember.objects.in_organization(organization).filter(group=group, user=person)
        if not found.delete()[0]:
            raise NotMemberError
        _record("group.member_removed", actor, group, person)


def grant(actor: User, group: Group, code: str) -> None:
    """Concede al grupo un rol de organización que ``actor`` podría conceder a una persona."""
    role = SYSTEM_ROLES.get(code)
    if role is None or role.scope != Scope.ORGANIZATION:
        raise ValueError("Solo roles de organización.")
    organization = group.organization
    with transaction.atomic():
        require(actor, Permission.ROLES_ASSIGN, organization)
        if not can_delegate(actor, role, organization):
            raise PermissionDenied
        try:
            with transaction.atomic():
                GroupRole.objects.create(group=group, role=system_role(code), granted_by=actor)
        except IntegrityError:
            raise AlreadyAssignedError from None
        _record("group.role_granted", actor, group, role=code)


def revoke(actor: User, group: Group, code: str) -> None:
    role = SYSTEM_ROLES.get(code)
    organization = group.organization
    with transaction.atomic(), keeping_owner(organization):
        require(actor, Permission.ROLES_ASSIGN, organization)
        if role and not can_delegate(actor, role, organization):
            raise PermissionDenied
        found = GroupRole.objects.in_organization(organization).filter(group=group, role__code=code)
        if not found.delete()[0]:
            raise NotAssignedError
        _record("group.role_revoked", actor, group, role=code)


def _require_membership(actor: Who, group: Group) -> None:
    """Que pueda decidir quién está, con lo que el grupo da en KronIAM.

    Los roles de aplicación no cuentan: qué da el grupo lo decide quien concede, y quién está,
    quien administra los miembros.
    """
    organization = group.organization
    require(actor, Permission.MEMBERS_MANAGE, organization)
    given = GroupRole.objects.in_organization(organization).filter(group=group)
    require_delegable(actor, given.values_list("role__code", flat=True), organization)


def _record(
    action: str, actor: Who, group: Group, person: User | None = None, *, role: str = ""
) -> None:
    record(
        action,
        actor=by(actor),
        subject_id=person.pk if person else None,
        target=("group", group.pk),
        organization_id=group.organization_id,
        metadata={"role": role} if role else None,
    )
