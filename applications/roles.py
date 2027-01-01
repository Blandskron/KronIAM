"""Roles que cada aplicación define para sí misma y se conceden por organización.

KronIAM los guarda y los dice a la aplicación; no los usa para decidir nada propio, así que
concederlos no da poder dentro de KronIAM. Hace falta ``kroniam:roles:assign`` en la
organización donde se conceden, que además debe usar la aplicación.
"""

from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from accounts.models import User
from applications.models import (
    Application,
    ApplicationAccess,
    ApplicationRole,
    ApplicationRoleAssignment,
    ApplicationRoleGroupAssignment,
)
from applications.services import managed, record_change, require_reach
from audit.services import Actor, record
from authorization.actors import Who
from authorization.catalog import Permission
from authorization.models import Group, GroupMember
from authorization.people import AlreadyAssignedError, NotAssignedError, NotMemberError, PeopleError
from authorization.services import require
from organizations.models import Membership, Organization


class NotUsedError(PeopleError):
    message = "La organización no usa esta aplicación."


def listing(actor: Who, application: Application) -> list[ApplicationRole]:
    require(actor, Permission.APPLICATIONS_READ, application.organization)
    return list(ApplicationRole.objects.filter(application=application).order_by("code"))


def offered(
    actor: Who, application: Application, organization: Organization
) -> QuerySet[ApplicationRole]:
    """Los que se pueden conceder en la organización: la aplicación es suya o la usa."""
    require_reach(actor, application, organization)
    return ApplicationRole.objects.filter(application=application).order_by("code")


def assignments(
    actor: Who, application: Application, organization: Organization
) -> QuerySet[ApplicationRoleAssignment]:
    """Las concedidas en la organización, también las caducadas."""
    require(actor, Permission.APPLICATIONS_READ, organization)
    rows = ApplicationRoleAssignment.objects.in_organization(organization)
    found = rows.filter(role__application=application).select_related("role", "user")
    return found.order_by("user__email", "role__code")


@transaction.atomic
def define(actor: Who, application: Application, code: str, name: str) -> ApplicationRole:
    """Lo hace quien administra la aplicación, en su organización dueña."""
    current = managed(actor, application)
    role = ApplicationRole(application=current, code=code, name=name)
    role.full_clean()
    role.save(force_insert=True)
    record_change("application_role.created", actor, current, role=code)
    return role


@transaction.atomic
def delete(actor: User, role: ApplicationRole) -> None:
    """Lo retira a todas las personas, grupos, servicios y agentes, en cada organización."""
    current = managed(actor, role.application)
    remove(role)
    record_change("application_role.deleted", actor, current, role=role.code)


def remove(role: ApplicationRole) -> int:
    """Va en la transacción de quien llama, que lo anota. Dice cuántas personas lo tenían."""
    assignments = ApplicationRoleAssignment.objects.across_organizations().filter(role=role)
    count: int = assignments.delete()[0]
    role.delete()
    return count


@transaction.atomic
def grant(
    actor: User,
    role: ApplicationRole,
    person: User,
    organization: Organization,
    expires_at: datetime | None = None,
) -> ApplicationRoleAssignment:
    require(actor, Permission.ROLES_ASSIGN, organization)
    if expires_at is not None and expires_at <= timezone.now():
        raise ValidationError({"expires_at": ["Tiene que ser una fecha futura."]})
    application = role.application
    if not ApplicationAccess.objects.in_organization(organization).filter(application=application):
        raise NotUsedError
    member = Membership.objects.in_organization(organization).filter(
        user=person,
        user__status__in=[User.Status.INVITED, User.Status.ACTIVE, User.Status.SUSPENDED],
    )
    if not member.filter(status=Membership.Status.ACTIVE).exists():
        raise NotMemberError
    granted = ApplicationRoleAssignment.objects.in_organization(organization).filter(
        role=role, user=person
    )
    if granted.filter(Q(expires_at=None) | Q(expires_at__gt=timezone.now())).exists():
        raise AlreadyAssignedError
    # Una caducada se sustituye: la base solo admite una fila por rol, persona y organización.
    granted.delete()
    try:
        with transaction.atomic():
            assignment = ApplicationRoleAssignment.objects.create(
                role=role,
                user=person,
                organization=organization,
                granted_by=actor,
                expires_at=expires_at,
            )
    except IntegrityError:
        # Dos a la vez.
        raise AlreadyAssignedError from None
    _record("application_role.granted", actor, assignment)
    return assignment


@transaction.atomic
def revoke(actor: User, assignment: ApplicationRoleAssignment) -> None:
    """Retirarlo tiene el mismo límite que concederlo."""
    organization = assignment.organization
    require(actor, Permission.ROLES_ASSIGN, organization)
    rows = ApplicationRoleAssignment.objects.in_organization(organization)
    if not rows.filter(pk=assignment.pk).delete()[0]:
        raise NotAssignedError
    _record("application_role.revoked", actor, assignment)


def group_grants(
    actor: Who, application: Application, organization: Organization
) -> list[ApplicationRoleGroupAssignment]:
    require(actor, Permission.APPLICATIONS_READ, organization)
    rows = ApplicationRoleGroupAssignment.objects.in_organization(organization)
    found = rows.filter(role__application=application).select_related("role", "group")
    return list(found.order_by("group__name", "role__code"))


def of_group(actor: Who, group: Group) -> list[ApplicationRoleGroupAssignment]:
    """Los de todas las aplicaciones. Es parte del grupo: dice qué recibe quien entra en él."""
    require(actor, Permission.MEMBERS_READ, group.organization)
    rows = ApplicationRoleGroupAssignment.objects.in_organization(group.organization)
    found = rows.filter(group=group).select_related("role__application")
    return list(found.order_by("role__application__name", "role__code"))


@transaction.atomic
def grant_to_group(actor: User, role: ApplicationRole, group: Group) -> None:
    """Cada miembro del grupo lo tiene mientras siga en él."""
    organization = group.organization
    require(actor, Permission.ROLES_ASSIGN, organization)
    if not ApplicationAccess.objects.in_organization(organization).filter(
        application=role.application
    ):
        raise NotUsedError
    try:
        with transaction.atomic():
            ApplicationRoleGroupAssignment.objects.create(role=role, group=group, granted_by=actor)
    except IntegrityError:
        raise AlreadyAssignedError from None
    record(
        "application_role.group_granted",
        actor=Actor.user(actor.pk),
        target=("group", group.pk),
        organization_id=organization.pk,
        metadata={"application": role.application.code, "role": role.code},
    )


@transaction.atomic
def revoke_from_group(actor: User, role: ApplicationRole, group: Group) -> None:
    organization = group.organization
    require(actor, Permission.ROLES_ASSIGN, organization)
    rows = ApplicationRoleGroupAssignment.objects.in_organization(organization)
    if not rows.filter(role=role, group=group).delete()[0]:
        raise NotAssignedError
    record(
        "application_role.group_revoked",
        actor=Actor.user(actor.pk),
        target=("group", group.pk),
        organization_id=organization.pk,
        metadata={"application": role.application.code, "role": role.code},
    )


def codes(user: User, application: Application, organization: Organization) -> list[str]:
    """Los roles vigentes de la persona en la aplicación y la organización, en orden.

    Ninguno si la persona, la aplicación o la organización no están activas, si la
    organización ya no la usa o si la persona ya no es miembro activo. Cuentan los suyos y los
    de sus grupos. Todo se lee de la base, en una consulta.
    """
    active_member = Membership.objects.in_organization(organization).filter(
        user=user, status=Membership.Status.ACTIVE
    )
    uses = ApplicationAccess.objects.in_organization(organization).filter(application=application)
    in_force = ApplicationRoleAssignment.objects.in_organization(organization).filter(
        Q(expires_at=None) | Q(expires_at__gt=timezone.now()),
        Exists(active_member),
        Exists(uses),
        user=user,
        user__status=User.Status.ACTIVE,
        role__application=application,
        role__application__status=Application.Status.ACTIVE,
        organization__status=Organization.Status.ACTIVE,
    )
    in_group = ApplicationRoleGroupAssignment.objects.in_organization(organization).filter(
        Exists(
            GroupMember.objects.in_organization(organization).filter(
                group=OuterRef("group"), user=user
            )
        ),
        Exists(active_member),
        Exists(uses),
        Exists(User.objects.filter(pk=user.pk, status=User.Status.ACTIVE)),
        role__application=application,
        role__application__status=Application.Status.ACTIVE,
        organization__status=Organization.Status.ACTIVE,
    )
    found = in_force.values_list("role__code", flat=True).union(
        in_group.values_list("role__code", flat=True)
    )
    return sorted(found)


def forget(user: User) -> None:
    """Baja definitiva de la persona, en la transacción de quien la da."""
    ApplicationRoleAssignment.objects.across_organizations().filter(user=user).delete()


def _record(action: str, actor: User, assignment: ApplicationRoleAssignment) -> None:
    record(
        action,
        actor=Actor.user(actor.pk),
        subject_id=assignment.user_id,
        target=("application", assignment.role.application_id),
        organization_id=assignment.organization_id,
        metadata={"role": assignment.role.code},
    )
