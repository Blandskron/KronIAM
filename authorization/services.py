from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import User
from authorization.models import Role, RoleAssignment, Scope

PLATFORM_OWNER = "platform.owner"


def is_platform_owner(user: object) -> bool:
    """Propietario activo, con el rol vigente. ``is_superuser`` no basta."""
    return (
        isinstance(user, User)
        and user.is_active
        and _current_owners().filter(user_id=user.pk).exists()
    )


def has_active_owner() -> bool:
    return _current_owners().filter(user__status=User.Status.ACTIVE).exists()


def grant_platform_owner(user: User) -> None:
    """Concede el rol. Quien llama comprueba la autoridad y audita."""
    RoleAssignment.objects.update_or_create(
        user=user,
        role=Role.objects.get(code=PLATFORM_OWNER),
        organization=None,
        defaults={"expires_at": None},
    )


def _current_owners() -> QuerySet[RoleAssignment]:
    return RoleAssignment.objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        role__code=PLATFORM_OWNER,
        scope=Scope.PLATFORM,
    )
