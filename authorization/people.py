"""Alta, suspensión y baja de personas, y sus roles.

Cada operación recibe quién la pide, comprueba su autoridad y deja su evento de auditoría.
Está aquí y no en ``accounts`` porque decide con roles y membresías.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID

from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts import second_factor
from accounts.models import User, VerificationLink
from accounts.reach import passkeys, providers
from accounts.services import forget_links, issue_password_link
from accounts.sessions import close_sessions
from audit.services import Actor, record
from authorization.actors import Who
from authorization.catalog import SYSTEM_ROLES, Permission, SystemRole
from authorization.models import GroupMember, GroupRole, RoleAssignment, Scope
from authorization.services import is_allowed, keeping_reachable_owner, require, system_role
from organizations.models import Invitation, Membership, Organization

ORGANIZATION_OWNER = "org.owner"
# Lo entrega una persona a otra, así que dura más que el de «kroniam recover».
LINK_LIFETIME = timedelta(hours=48)

Status = User.Status


class PeopleError(Exception):
    """Operación rechazada. El mensaje es para quien la pide."""

    message = ""

    def __init__(self) -> None:
        super().__init__(self.message)


class LastOwnerError(PeopleError):
    message = "Es el último propietario activo que puede entrar. Nombra antes a otro."


class OwnAccountError(PeopleError):
    message = "No puedes hacerlo con tu propia cuenta."


class StatusError(PeopleError):
    message = "La cuenta ya no está en un estado que lo permita."


class BeyondRoleError(PeopleError):
    message = "Daría o quitaría un rol que tú no puedes conceder. Pídeselo a un propietario."


class NeedsPersonError(PeopleError):
    message = (
        "Daría un enlace para entrar con otra cuenta, y eso solo se le da a una persona. Con el "
        "correo activo, invítala."
    )


class NoSecondFactorError(PeopleError):
    message = "Ya no tiene segundo factor ni passkeys."


class AlreadyAssignedError(PeopleError):
    message = "Ya tiene ese rol."


class NotAssignedError(PeopleError):
    message = "Ya no tiene ese rol."


class LastOrganizationOwnerError(PeopleError):
    message = "Es el último propietario activo de la organización. Nombra antes a otro."


class NotMemberError(PeopleError):
    message = "No es miembro activo de la organización."


# Consulta


def people(actor: User, search: str = "") -> QuerySet[User]:
    """Personas de la instancia, sin las dadas de baja."""
    require(actor, Permission.USERS_READ)
    found = User.objects.exclude(status=Status.DELETED).order_by("email")
    if search:
        found = found.filter(Q(email__icontains=search) | Q(display_name__icontains=search))
    return found


def assignments(actor: User, person: User) -> QuerySet[RoleAssignment]:
    """Roles concedidos a la persona en la plataforma y en todas sus organizaciones."""
    require(actor, Permission.USERS_READ)
    return (
        RoleAssignment.objects.across_organizations()
        .filter(user=person)
        .select_related("role", "organization")
        .order_by("role__code")
    )


def assignable_roles(actor: User, organization: Organization) -> list[SystemRole]:
    """Roles que ``actor`` puede conceder en la plataforma o en ``organization``."""
    return [
        role
        for role in SYSTEM_ROLES.values()
        if can_delegate(actor, role, organization if role.scope == Scope.ORGANIZATION else None)
    ]


# Ciclo de vida


def create(actor: User, email: str, display_name: str = "") -> tuple[User, str, datetime]:
    """Da de alta a una persona invitada, sin roles, y emite el enlace para su contraseña."""
    with _changing(actor, Permission.USERS_MANAGE):
        user = User.objects.create_user(email, display_name=display_name)
        Membership.objects.create(
            user=user,
            organization=Organization.objects.get(is_default=True),
            status=Membership.Status.ACTIVE,
        )
        by = Actor.user(actor.pk)
        record("user.created", actor=by, subject_id=user.pk)
        token, expires_at = issue_password_link(user, LINK_LIFETIME, by)
    return user, token, expires_at


def issue_link(actor: User, person: User) -> tuple[str, datetime]:
    """Enlace nuevo para fijar la contraseña. Invalida el anterior."""
    with _changing(actor, Permission.USERS_MANAGE):
        user = _current(person, Status.INVITED, Status.ACTIVE)
        return issue_password_link(user, LINK_LIFETIME, Actor.user(actor.pk))


def revoke_sessions(actor: User, person: User) -> None:
    """Cierra todas las sesiones de otra persona, que puede volver a entrar."""
    with _changing(actor, Permission.USERS_MANAGE):
        _refuse_own_account(actor, person)
        if closed := close_sessions(person):
            by = Actor.user(actor.pk)
            record("session.revoked", actor=by, subject_id=person.pk, metadata={"count": closed})


def remove_second_factor(actor: User, person: User) -> None:
    """Para quien perdió el teléfono y sus códigos. Cierra todo lo que tenía abierto."""
    with _changing(actor, Permission.USERS_MANAGE):
        user = _current(person, Status.INVITED, Status.ACTIVE, Status.SUSPENDED)
        _refuse_own_account(actor, user)
        if not second_factor.withdraw(user, Actor.user(actor.pk)):
            raise NoSecondFactorError


def suspend(actor: User, person: User) -> None:
    """Corta el acceso y cierra sus sesiones. Conserva los roles, por si vuelve."""
    with _changing(actor, Permission.USERS_MANAGE):
        user = _current(person, Status.INVITED, Status.ACTIVE)
        _refuse_own_account(actor, user)
        user.status = Status.SUSPENDED
        user.save(update_fields=["status"])
        _close_access(user)
        record("user.suspended", actor=Actor.user(actor.pk), subject_id=user.pk)


def reactivate(actor: User, person: User) -> None:
    with _changing(actor, Permission.USERS_MANAGE):
        user = _current(person, Status.SUSPENDED)
        # Quien nunca pudo entrar sigue pendiente de fijar su contraseña.
        user.status = (
            Status.ACTIVE
            if user.has_usable_password() or providers(user) or passkeys(user)
            else Status.INVITED
        )
        user.save(update_fields=["status"])
        record("user.reactivated", actor=Actor.user(actor.pk), subject_id=user.pk)


def delete(actor: User, person: User) -> None:
    """Baja definitiva: borra los datos personales y conserva el identificador y los hechos."""
    with _changing(actor, Permission.USERS_MANAGE):
        user = _current(person, Status.INVITED, Status.ACTIVE, Status.SUSPENDED)
        _refuse_own_account(actor, user)
        _anonymize(user)
        record("user.deleted", actor=Actor.user(actor.pk), subject_id=user.pk)


def delete_own(person: User) -> None:
    """La baja que pide la propia persona. No la puede dar el último propietario."""
    with transaction.atomic(), keeping_reachable_owner(LastOwnerError):
        user = _current(person, Status.ACTIVE)
        _anonymize(user)
        by = Actor.user(user.pk)
        record("user.deleted", actor=by, subject_id=user.pk, metadata={"via": "account"})


def _anonymize(user: User) -> None:
    Invitation.objects.across_organizations().filter(email=user.email).delete()
    user.status = Status.DELETED
    # «.invalid» está reservado: nunca será el correo de nadie, y el suyo queda libre.
    user.email = f"{user.pk}@deleted.invalid"
    user.display_name = ""
    user.email_verified_at = None
    user.last_login = None
    user.is_superuser = False
    user.set_unusable_password()
    # Al guardarlo, ``oidc`` y ``applications`` retiran lo suyo.
    user.save()
    _close_access(user)
    second_factor.clear(user)
    SocialAccount.objects.filter(user=user).delete()
    RoleAssignment.objects.across_organizations().filter(user=user).delete()
    GroupMember.objects.across_organizations().filter(user=user).delete()
    Membership.objects.across_organizations().filter(user=user).update(
        status=Membership.Status.REVOKED
    )


# Roles


def assign_role(
    actor: User, person: User, code: str, organization: Organization | None = None
) -> None:
    """Concede un rol del catálogo. Nadie concede un permiso que no tiene en ese ámbito."""
    role = SYSTEM_ROLES[code]
    if (role.scope == Scope.ORGANIZATION) != (organization is not None):
        raise ValueError("Solo los roles de organización llevan organización.")
    with _changing(actor, Permission.ROLES_ASSIGN, organization):
        if not can_delegate(actor, role, organization):
            raise PermissionDenied
        user = _current(person, Status.INVITED, Status.ACTIVE, Status.SUSPENDED)
        if organization and not (
            Membership.objects.in_organization(organization)
            .filter(user=user, status=Membership.Status.ACTIVE)
            .exists()
        ):
            raise NotMemberError
        granted = RoleAssignment.objects.across_organizations().filter(
            user=user, role__code=code, organization=organization
        )
        if granted.filter(Q(expires_at=None) | Q(expires_at__gt=timezone.now())).exists():
            raise AlreadyAssignedError
        # Uno caducado se sustituye: la base solo admite una fila por rol y ámbito.
        granted.delete()
        RoleAssignment.objects.create(
            user=user, role=system_role(code), organization=organization, granted_by=actor
        )
        _record_role("role.granted", actor, user.pk, code, organization)


def revoke_role(actor: User, person: User, assignment_id: UUID) -> None:
    """Retira un rol. Tiene el mismo límite que concederlo."""
    assignment = (
        RoleAssignment.objects.across_organizations()
        .select_related("role", "organization")
        .filter(pk=assignment_id, user=person)
        .first()
    )
    if assignment is None:
        raise NotAssignedError
    code, organization = assignment.role.code, assignment.organization
    with _changing(actor, Permission.ROLES_ASSIGN, organization), keeping_owner(organization):
        role = SYSTEM_ROLES.get(code)
        if role and not can_delegate(actor, role, organization):
            raise PermissionDenied
        deleted, _ = RoleAssignment.objects.across_organizations().filter(pk=assignment.pk).delete()
        if not deleted:
            raise NotAssignedError
        _record_role("role.revoked", actor, person.pk, code, organization)


# Propietario de una organización


@contextmanager
def keeping_owner(organization: Organization | None) -> Iterator[None]:
    """Dentro de una transacción: una organización con propietario no se queda sin él."""
    if organization is None:
        yield
        return
    Organization.objects.select_for_update().get(pk=organization.pk)
    had = has_owner(organization)
    yield
    if had and not has_owner(organization):
        raise LastOrganizationOwnerError


def has_owner(organization: Organization) -> bool:
    """Si alguien activo es propietario de la organización, directamente o por un grupo."""
    active = Membership.objects.in_organization(organization).filter(
        status=Membership.Status.ACTIVE, user__status=User.Status.ACTIVE
    )
    direct = RoleAssignment.objects.in_organization(organization).filter(
        Q(expires_at=None) | Q(expires_at__gt=timezone.now()),
        role__code=ORGANIZATION_OWNER,
        user__in=active.values("user"),
    )
    by_group = GroupMember.objects.in_organization(organization).filter(
        user__in=active.values("user"),
        group__in=GroupRole.objects.in_organization(organization)
        .filter(role__code=ORGANIZATION_OWNER)
        .values("group"),
    )
    return direct.exists() or by_group.exists()


# Reglas comunes


@contextmanager
def _changing(
    actor: User, permission: Permission, organization: Organization | None = None
) -> Iterator[None]:
    """Transacción de un cambio, en fila con las demás.

    Sin el turno, dos propietarios podrían retirarse el rol a la vez y ambos ver que queda el
    otro. La autoridad se comprueba con él: quien esperaba pudo perderla mientras tanto.
    """
    with transaction.atomic(), keeping_reachable_owner(LastOwnerError):
        require(actor, permission, organization)
        yield


def can_delegate(actor: Who, role: SystemRole, organization: Organization | None) -> bool:
    needed = role.permissions | {Permission.ROLES_ASSIGN}
    return all(is_allowed(actor, permission, organization) for permission in needed)


def require_delegable(actor: Who, codes: Iterable[str], organization: Organization) -> None:
    """Nadie da ni quita dando un rodeo un rol que no podría conceder.

    El rodeo es un grupo que lo da, o suspender o sacar a quien lo tiene.
    """
    roles = [SYSTEM_ROLES[code] for code in codes if code in SYSTEM_ROLES]
    if not all(can_delegate(actor, role, organization) for role in roles):
        raise BeyondRoleError


def organization_roles(person: User, organization: Organization) -> set[str]:
    """Los suyos y los de sus grupos, valgan ahora o al volver su membresía."""
    mine = GroupMember.objects.in_organization(organization).filter(user=person).values("group")
    given = (
        RoleAssignment.objects.in_organization(organization).filter(user=person),
        GroupRole.objects.in_organization(organization).filter(group__in=mine),
    )
    return {code for rows in given for code in rows.values_list("role__code", flat=True)}


def _current(person: User, *statuses: User.Status) -> User:
    """La persona según la base, si está en uno de los estados indicados."""
    user = User.objects.filter(pk=person.pk, status__in=statuses).first()
    if user is None:
        raise StatusError
    return user


def _refuse_own_account(actor: User, user: User) -> None:
    if actor.pk == user.pk:
        raise OwnAccountError


def _close_access(user: User) -> None:
    forget_links(user)
    VerificationLink.objects.filter(user=user).delete()
    close_sessions(user)


def _record_role(
    action: str, actor: User, subject_id: UUID, code: str, organization: Organization | None
) -> None:
    record(
        action,
        actor=Actor.user(actor.pk),
        subject_id=subject_id,
        target=("role", code),
        organization_id=organization.pk if organization else None,
    )
