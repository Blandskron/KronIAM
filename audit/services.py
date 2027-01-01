import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db import transaction

from audit.models import AuditEvent
from core.logs import request_id

ActorType = AuditEvent.ActorType
Outcome = AuditEvent.Outcome

_ACTION = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")


@dataclass(frozen=True)
class Actor:
    """Quién ejecuta una operación. Todo servicio con efecto recibe uno explícito."""

    type: ActorType
    id: UUID | None = None
    # De un servicio o un agente: su ``client_id`` y quién responde de él.
    client: str = ""
    responsible: UUID | None = None

    @classmethod
    def user(cls, user_id: UUID) -> Actor:
        return cls(ActorType.USER, user_id)


CLI = Actor(ActorType.CLI)
SYSTEM = Actor(ActorType.SYSTEM)
ANONYMOUS = Actor(ActorType.ANONYMOUS)


def record(
    action: str,
    *,
    actor: Actor,
    outcome: Outcome = Outcome.SUCCESS,
    subject_id: UUID | None = None,
    target: tuple[str, object] | None = None,
    organization_id: UUID | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Registra un hecho dentro de la transacción de la operación que describe.

    ``action`` tiene la forma ``recurso.acción``. Los metadatos con nombre sensible se
    ocultan; tampoco deben llevar correos ni nombres, solo identificadores.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("La auditoría debe escribirse en la transacción de la operación.")
    if not _ACTION.fullmatch(action):
        raise ValueError(f"Acción de auditoría no válida: {action!r}")
    target_type, target_id = target or ("", "")
    event = AuditEvent(
        action=action,
        outcome=outcome,
        actor_type=actor.type,
        actor_id=actor.id,
        actor_client=actor.client,
        responsible_id=actor.responsible,
        subject_id=subject_id,
        target_type=target_type,
        target_id=str(target_id),
        organization_id=organization_id,
        correlation_id=request_id.get() or "",
        metadata=dict(metadata or {}),
    )
    event.save()
    return event
