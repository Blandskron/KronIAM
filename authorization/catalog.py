"""Permisos de KronIAM y roles del sistema.

Se declaran en código: nadie los edita en la base, y actualizar la versión los actualiza.
Los permisos y roles de las aplicaciones llegan con ellas (E3).
"""

from dataclasses import dataclass
from enum import StrEnum

from authorization.models import Scope


class Permission(StrEnum):
    """Código estable ``aplicación:recurso:acción``."""

    SYSTEM_READ = "kroniam:system:read"
    SYSTEM_MANAGE = "kroniam:system:manage"
    AUDIT_READ = "kroniam:audit:read"
    USERS_READ = "kroniam:users:read"
    USERS_MANAGE = "kroniam:users:manage"
    MEMBERS_READ = "kroniam:members:read"
    MEMBERS_MANAGE = "kroniam:members:manage"
    ROLES_ASSIGN = "kroniam:roles:assign"
    POLICIES_MANAGE = "kroniam:policies:manage"
    APPLICATIONS_READ = "kroniam:applications:read"
    APPLICATIONS_MANAGE = "kroniam:applications:manage"
    ORGANIZATIONS_READ = "kroniam:organizations:read"
    ORGANIZATIONS_MANAGE = "kroniam:organizations:manage"


@dataclass(frozen=True)
class SystemRole:
    code: str
    name: str
    scope: Scope
    permissions: frozenset[Permission]


PLATFORM_OWNER = "platform.owner"

_READ = {
    Permission.SYSTEM_READ,
    Permission.AUDIT_READ,
    Permission.USERS_READ,
    Permission.MEMBERS_READ,
    Permission.APPLICATIONS_READ,
    Permission.ORGANIZATIONS_READ,
}
_ADMIN = {
    Permission.MEMBERS_READ,
    Permission.MEMBERS_MANAGE,
    Permission.APPLICATIONS_READ,
    Permission.APPLICATIONS_MANAGE,
}

SYSTEM_ROLES = {
    role.code: role
    for role in (
        SystemRole(PLATFORM_OWNER, "Propietario", Scope.PLATFORM, frozenset(Permission)),
        SystemRole("platform.auditor", "Auditor", Scope.PLATFORM, frozenset(_READ)),
        SystemRole(
            "org.owner",
            "Propietario de la organización",
            Scope.ORGANIZATION,
            frozenset(_ADMIN | {Permission.ROLES_ASSIGN, Permission.POLICIES_MANAGE}),
        ),
        SystemRole(
            "org.admin",
            "Administrador de la organización",
            Scope.ORGANIZATION,
            frozenset(_ADMIN),
        ),
    )
}


def roles_with(permission: Permission, scope: Scope) -> list[str]:
    """Códigos de los roles de ``scope`` que incluyen el permiso."""
    return [
        role.code
        for role in SYSTEM_ROLES.values()
        if role.scope == scope and permission in role.permissions
    ]
