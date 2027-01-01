"""Servicios y agentes que administran KronIAM con su token (ADR-32).

Son clientes de una aplicación, como los demás, pero su destino es KronIAM: sus tokens solo valen
para su API y no reciben los roles de esa aplicación. Nacen sin poder hacer nada. Cada
organización que usa la aplicación les da permisos en ella, y solo en ella.
"""

from collections.abc import Iterable

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import QuerySet

from accounts.models import User
from applications.models import ApplicationAccess, Client, ClientPermission
from applications.services import ClientKind, organizations_using, record_change
from audit.services import Actor, ActorType
from authorization.actors import Machine, Who
from authorization.catalog import Permission
from authorization.services import require
from organizations.models import Organization

Code = ClientPermission.Code
# Gestionar incluye ver: nadie cambia bien lo que no puede mirar.
_READING = {
    Code.MEMBERS_MANAGE: Code.MEMBERS_READ,
    Code.APPLICATIONS_MANAGE: Code.APPLICATIONS_READ,
}


class Administrator(Machine):
    """El dueño de un token para la API de KronIAM."""

    def __init__(self, client: Client) -> None:
        self.client = client

    @property
    def by(self) -> Actor:
        return Actor(
            ActorType.AGENT if self.client.kind == ClientKind.AGENT else ActorType.SERVICE,
            client=self.client.client_id,
            responsible=self.client.responsible_id,
        )

    def may(self, permission: Permission, organization: Organization) -> bool:
        if permission not in Code.values:
            return False
        current = Client.objects.filter(pk=self.client.pk, manages_kroniam=True).first()
        return (
            current is not None
            and current.is_usable(None)
            and self.knows(organization)
            and _rows(current, organization).filter(permission=permission).exists()
        )

    def knows(self, organization: Organization) -> bool:
        return self._around().filter(pk=organization.pk).exists()

    def organizations(self) -> QuerySet[Organization]:
        given = ClientPermission.objects.filter(client=self.client)
        return self._around().filter(pk__in=given.values("access__organization"))

    def _around(self) -> QuerySet[Organization]:
        using = organizations_using(self.client.application)
        return using.filter(status=Organization.Status.ACTIVE)


def given(machine: Administrator) -> list[tuple[Organization, list[str]]]:
    """Lo que puede ahora, por organización."""
    return [
        (organization, _codes(_rows(machine.client, organization)))
        for organization in machine.organizations().order_by("name", "pk")
    ]


def listing(actor: Who, organization: Organization) -> list[tuple[Client, list[str]]]:
    """Los de las aplicaciones que usa la organización, con lo que esta les da. Aunque sea nada."""
    return [
        (machine, _codes(_rows(machine, organization)))
        for machine in machines(actor, organization).select_related("responsible")
    ]


def machines(actor: Who, organization: Organization) -> QuerySet[Client]:
    require(actor, Permission.APPLICATIONS_READ, organization)
    used = ApplicationAccess.objects.in_organization(organization).values("application")
    return Client.objects.filter(manages_kroniam=True, application__in=used).order_by(
        "application__name", "name", "pk"
    )


@transaction.atomic
def set_permissions(
    actor: User, organization: Organization, client: Client, codes: Iterable[str]
) -> list[str]:
    """Deja estos permisos en la organización y ninguno más. Valen desde su siguiente petición.

    Hace falta poder conceder roles en ella, como para dárselos a una persona, y nadie da lo que
    no tiene.
    """
    require(actor, Permission.ROLES_ASSIGN, organization)
    accesses = ApplicationAccess.objects.in_organization(organization).select_for_update()
    access = accesses.filter(application=client.application_id).first()
    if access is None or not client.manages_kroniam:
        raise PermissionDenied
    left, changes = leave(access, client, codes, actor)
    for code in str(changes.get("added", "")).split():
        require(actor, Permission(code), organization)
    if changes:
        record_change(
            "client.permissions_changed",
            actor,
            client.application,
            organization,
            client=client,
            extra=changes,
        )
    return left


def leave(
    access: ApplicationAccess, client: Client, codes: Iterable[str], granted_by: User | None
) -> tuple[list[str], dict[str, str | bool]]:
    """Va en la transacción de quien llama, que lo anota. Dice cómo queda y qué cambió, si algo."""
    wanted = {Code(code) for code in codes}
    wanted |= {_READING[code] for code in wanted if code in _READING}
    rows = ClientPermission.objects.filter(access=access, client=client)
    before = set(rows.values_list("permission", flat=True))
    added, removed = sorted(wanted - before), sorted(before - wanted)
    rows.filter(permission__in=removed).delete()
    for code in added:
        ClientPermission.objects.create(
            access=access, client=client, permission=code, granted_by=granted_by
        )
    if not added and not removed:
        return _codes(rows), {}
    return _codes(rows), {"added": " ".join(added), "removed": " ".join(removed)}


def _rows(client: Client, organization: Organization) -> QuerySet[ClientPermission]:
    accesses = ApplicationAccess.objects.in_organization(organization)
    return ClientPermission.objects.filter(
        client=client, access__in=accesses.filter(application=client.application_id)
    )


def _codes(rows: QuerySet[ClientPermission]) -> list[str]:
    return sorted(rows.values_list("permission", flat=True))
