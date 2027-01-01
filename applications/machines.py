"""Servicios y agentes: quién responde de ellos, hasta cuándo y con qué roles (ADR-27).

Son clientes de una aplicación, sin cuenta ni sesión. Llaman a la API de esa aplicación con los
roles que ella define o, si se crearon para eso, a la de KronIAM (``applications.administration``).
"""

from datetime import datetime

from django.db import transaction

from accounts.models import User
from applications.models import ApplicationRole, Client, ClientRole
from applications.services import check_machine, forget_tokens, managed_client, record_change
from audit.services import SYSTEM, record
from authorization.catalog import Permission
from authorization.people import AlreadyAssignedError, NotAssignedError
from authorization.services import require
from organizations.models import Organization


@transaction.atomic
def set_terms(
    actor: User, client: Client, expires_at: datetime | None, responsible: User | None
) -> None:
    """Renueva la caducidad y, en un agente, reasigna el responsable. No lo activa."""
    current = managed_client(actor, client)
    current.expires_at, current.responsible = expires_at, responsible
    check_machine(current)
    current.save(update_fields=["expires_at", "responsible", "updated"])
    extra: dict[str, str | bool] = {"expires_at": expires_at.isoformat() if expires_at else ""}
    if responsible:
        extra["responsible"] = str(responsible.pk)
    record_change("client.terms_changed", actor, current.application, client=current, extra=extra)


def assigned(client: Client) -> list[ApplicationRole]:
    return [row.role for row in _rows(client)]


def role_codes(client: Client) -> list[str]:
    """Los que recibe la API al introspeccionar."""
    return [role.code for role in assigned(client)]


@transaction.atomic
def grant_role(actor: User, client: Client, role: ApplicationRole) -> None:
    current = _assignable(actor, client)
    if not current.has_roles or role.application_id != current.application_id:
        raise ValueError("El rol y el servicio deben ser de la misma aplicación.")
    _, created = ClientRole.objects.get_or_create(
        client=current, role=role, defaults={"granted_by": actor}
    )
    if not created:
        raise AlreadyAssignedError
    _record_role("client.role_granted", actor, current, role)


@transaction.atomic
def revoke_role(actor: User, client: Client, role: ApplicationRole) -> None:
    current = _assignable(actor, client)
    if not ClientRole.objects.filter(client=current, role=role).delete()[0]:
        raise NotAssignedError
    _record_role("client.role_revoked", actor, current, role)


@transaction.atomic
def suspend_agents(person: User, organization: Organization | None = None) -> None:
    """Desactiva los agentes de quien deja de estar activo, en la transacción de quien lo hace.

    No vuelven solos si la persona vuelve: hay que activarlos, con ella o con otra.
    """
    agents = Client.objects.filter(responsible=person, enabled=True)
    if organization is not None:
        agents = agents.filter(application__organization=organization)
    for agent in agents:
        agent.enabled = False
        agent.save(update_fields=["enabled", "updated"])
        forget_tokens(agent)
        record(
            "client.disabled",
            actor=SYSTEM,
            target=("application", agent.application_id),
            organization_id=agent.application.organization_id,
            metadata={"client_id": agent.client_id, "reason": "responsible"},
        )


def forget(person: User) -> None:
    """Baja definitiva: tampoco queda de qué agentes respondía."""
    Client.objects.filter(responsible=person).update(responsible=None)


def _assignable(actor: User, client: Client) -> Client:
    """Los roles los da quien los da a las personas, no quien solo gestiona la aplicación."""
    require(actor, Permission.ROLES_ASSIGN, client.application.organization)
    return Client.objects.get(pk=client.pk)


def _rows(client: Client) -> list[ClientRole]:
    rows = ClientRole.objects.filter(client=client).select_related("role")
    return list(rows.order_by("role__code"))


def _record_role(action: str, actor: User, client: Client, role: ApplicationRole) -> None:
    record_change(action, actor, client.application, client=client, extra={"role": role.code})
