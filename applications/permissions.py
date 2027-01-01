"""Permisos que cada aplicación define para sí misma, como ``facturas:leer`` (ADR-31).

Se dan dentro de sus roles, nunca sueltos: qué puede cada quien se lee en un solo sitio. La
aplicación los recibe con los roles y decide con ellos; KronIAM no los usa para nada propio.
"""

from collections.abc import Iterable

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet

from accounts.models import User
from applications.models import Application, ApplicationRole, DefinedPermission
from applications.services import managed, record_change, require_reach
from authorization.actors import Who
from organizations.models import Organization


def offered(
    actor: Who, application: Application, organization: Organization
) -> QuerySet[DefinedPermission]:
    """Los de una aplicación que es de la organización o que ella usa."""
    require_reach(actor, application, organization)
    return DefinedPermission.objects.filter(application=application).order_by("code")


@transaction.atomic
def define(actor: Who, application: Application, code: str, name: str) -> DefinedPermission:
    current = managed(actor, application)
    permission = DefinedPermission(application=current, code=code, name=name)
    permission.full_clean()
    permission.save(force_insert=True)
    record_change("defined_permission.created", actor, current, permission=code)
    return permission


@transaction.atomic
def delete(actor: User, application: Application, code: str) -> bool:
    """Lo retira también de los roles que lo daban."""
    current = managed(actor, application)
    if not DefinedPermission.objects.filter(application=current, code=code).delete()[0]:
        return False
    record_change("defined_permission.deleted", actor, current, permission=code)
    return True


@transaction.atomic
def assign(actor: Who, role: ApplicationRole, codes: Iterable[str]) -> list[str]:
    """Deja en el rol estos permisos y ninguno más. Cambia lo que puede quien ya lo tiene."""
    application, wanted = managed(actor, role.application), set(codes)
    found = {
        permission.code: permission
        for permission in DefinedPermission.objects.filter(application=application)
        if permission.code in wanted
    }
    if unknown := sorted(wanted - set(found)):
        raise ValidationError(
            {"permissions": [f"La aplicación no define {code}." for code in unknown]}
        )
    before = set(role.permissions.values_list("code", flat=True))
    if before != wanted:
        role.permissions.set(found.values())
        extra: dict[str, str | bool] = {
            "added": " ".join(sorted(wanted - before)),
            "removed": " ".join(sorted(before - wanted)),
        }
        record_change(
            "application_role.permissions_changed", actor, application, role=role.code, extra=extra
        )
    return sorted(wanted)


@transaction.atomic
def change(actor: User, role: ApplicationRole, code: str, give: bool) -> None:
    """Añade o quita uno, sin tocar los demás."""
    # Con el turno de la aplicación: dos cambios a la vez no se pisan.
    managed(actor, role.application)
    current = set(role.permissions.values_list("code", flat=True))
    assign(actor, role, current | {code} if give else current - {code})


def given_by(application: Application, roles: Iterable[str]) -> list[str]:
    """Los que dan esos roles juntos, en orden y sin repetir. No comprueba quién los tiene."""
    found = DefinedPermission.objects.filter(
        application=application, roles__application=application, roles__code__in=list(roles)
    )
    return sorted(set(found.values_list("code", flat=True)))
