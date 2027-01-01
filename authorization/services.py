from collections.abc import Iterator
from contextlib import contextmanager

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from accounts.models import User
from accounts.reach import can_enter
from authorization.actors import Machine, Who
from authorization.catalog import PLATFORM_OWNER, SYSTEM_ROLES, Permission, roles_with
from authorization.models import GroupMember, GroupRole, Role, RoleAssignment, Scope
from organizations.models import Membership, Organization


def is_allowed(
    user: object, permission: Permission, organization: Organization | None = None
) -> bool:
    """Única decisión de acceso: sin una asignación vigente que lo conceda, es no.

    Sin ``organization`` pregunta por toda la plataforma, y solo cuentan sus roles. Con ella
    cuentan además los de esa organización, propios o de sus grupos, si está activa y la
    persona es miembro activo. Todo se lee de la base: un objeto antiguo en memoria no
    conserva el acceso, y salir de un grupo retira lo que daba en ese momento.

    Un servicio o un agente no tiene roles: puede lo que le dio cada organización, y nada en la
    plataforma.
    """
    if isinstance(user, Machine):
        return organization is not None and user.may(permission, organization)
    if not isinstance(user, User):
        return False
    platform = Q(scope=Scope.PLATFORM, role__code__in=roles_with(permission, Scope.PLATFORM))
    if organization is None:
        return _in_force().filter(platform, user_id=user.pk).exists()
    active_member = Exists(
        Membership.objects.in_organization(organization).filter(
            user=user, status=Membership.Status.ACTIVE
        )
    )
    codes = roles_with(permission, Scope.ORGANIZATION)
    in_organization = Q(
        active_member,
        scope=Scope.ORGANIZATION,
        role__code__in=codes,
        organization=organization,
        organization__status=Organization.Status.ACTIVE,
    )
    if _in_force().filter(platform | in_organization, user_id=user.pk).exists():
        return True
    in_group = GroupRole.objects.in_organization(organization).filter(
        Exists(
            GroupMember.objects.in_organization(organization).filter(
                group=OuterRef("group"), user=user
            )
        ),
        role__code__in=codes,
        organization__status=Organization.Status.ACTIVE,
    )
    return User.objects.filter(
        active_member, Exists(in_group), pk=user.pk, status=User.Status.ACTIVE
    ).exists()


def require(actor: Who, permission: Permission, organization: Organization | None = None) -> None:
    if not is_allowed(actor, permission, organization):
        raise PermissionDenied


def is_platform_owner(user: object) -> bool:
    """Propietario activo, con el rol vigente. ``is_superuser`` no basta."""
    return isinstance(user, User) and _owners().filter(user_id=user.pk).exists()


def has_active_owner() -> bool:
    return _owners().exists()


def has_reachable_owner() -> bool:
    """Si algún propietario activo puede entrar con lo que hay en uso."""
    owners = User.objects.filter(pk__in=_owners().values("user"))
    return any(can_enter(owner) for owner in owners)


def refuse_lockout() -> str:
    """``before_off`` de toda forma de entrar: se pregunta ya sin ella, en su transacción."""
    wait_turn()
    if has_reachable_owner():
        return ""
    return "Ningún propietario podría entrar. Fija antes una contraseña para uno."


def wait_turn() -> None:
    """Pone en fila los cambios que pueden dejar a alguien sin acceso."""
    Role.objects.select_for_update().get(code=PLATFORM_OWNER)


@contextmanager
def keeping_reachable_owner(error: type[Exception]) -> Iterator[None]:
    """Dentro de una transacción: no deja sin acceso al último propietario que lo tenía.

    Con el turno de ``wait_turn``: sin él, dos a la vez podrían quitar cada uno el
    acceso que el otro da por bueno.
    """
    wait_turn()
    had = has_reachable_owner()
    yield
    if not has_active_owner() or (had and not has_reachable_owner()):
        raise error


def grant_platform_owner(user: User) -> None:
    """Concede el rol. Quien llama comprueba la autoridad y audita."""
    RoleAssignment.objects.across_organizations().update_or_create(
        user=user,
        role=system_role(PLATFORM_OWNER),
        organization=None,
        defaults={"expires_at": None},
    )


def system_role(code: str) -> Role:
    """Fila de un rol del catálogo. Se crea al usarla: una versión nueva no migra datos."""
    role = SYSTEM_ROLES[code]
    row, _ = Role.objects.get_or_create(
        code=role.code, defaults={"name": role.name, "scope": role.scope, "is_system": True}
    )
    return row


def _in_force() -> QuerySet[RoleAssignment]:
    """Asignaciones sin caducar de personas activas, en cualquier ámbito."""
    return RoleAssignment.objects.across_organizations().filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        user__status=User.Status.ACTIVE,
    )


def _owners() -> QuerySet[RoleAssignment]:
    return _in_force().filter(role__code=PLATFORM_OWNER, scope=Scope.PLATFORM)
