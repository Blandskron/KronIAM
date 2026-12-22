from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from accounts.models import User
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
    """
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


def require(actor: User, permission: Permission, organization: Organization | None = None) -> None:
    if not is_allowed(actor, permission, organization):
        raise PermissionDenied


def is_platform_owner(user: object) -> bool:
    """Propietario activo, con el rol vigente. ``is_superuser`` no basta."""
    return isinstance(user, User) and _owners().filter(user_id=user.pk).exists()


def has_active_owner() -> bool:
    return _owners().exists()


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
