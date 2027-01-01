"""La auditoría: qué pasó, quién lo hizo y a quién afecta."""

from typing import Any, ClassVar
from uuid import UUID

from django.http import Http404
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from api.base import ApiView, NewestView
from api.fields import Query
from api.operations import operation
from audit.models import AuditEvent
from authorization.auditing import events
from authorization.catalog import Permission

TAG = "Auditoría"


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    metadata = serializers.DictField(help_text="Detalles, según el hecho.")

    class Meta:
        model = AuditEvent
        fields = (
            *("id", "created_at", "action", "outcome", "actor_type", "actor_id"),
            *("actor_client", "responsible_id", "subject_id"),
            *("target_type", "target_id", "organization_id", "correlation_id", "metadata"),
        )
        read_only_fields = fields
        extra_kwargs: ClassVar[dict[str, Any]] = {
            "actor_id": {"help_text": "La persona que lo hizo."},
            "actor_client": {
                "help_text": "El `client_id` del servicio o del agente que lo hizo, o vacío."
            },
            "responsible_id": {"help_text": "La persona que respondía de ese agente."},
        }


class AuditQuery(Query):
    actor_id = serializers.UUIDField(required=False, help_text="La persona que lo hizo.")
    actor_client = serializers.CharField(
        required=False, max_length=100, help_text="El servicio o el agente que lo hizo."
    )
    responsible_id = serializers.UUIDField(
        required=False, help_text="Lo que hicieron los agentes de los que responde una persona."
    )
    subject_id = serializers.UUIDField(required=False, help_text="A quién afecta.")
    action = serializers.CharField(
        required=False, max_length=100, help_text="Acción exacta, como `role.granted`."
    )
    outcome = serializers.ChoiceField(required=False, choices=AuditEvent.Outcome.choices)
    since = serializers.DateTimeField(required=False, help_text="Desde este instante, incluido.")
    until = serializers.DateTimeField(required=False, help_text="Hasta este instante, incluido.")


class AuditView(NewestView):
    @operation(
        "listAuditEvents",
        "Auditoría, del hecho más reciente al más antiguo",
        tag=TAG,
        access=Permission.AUDIT_READ,
        query=AuditQuery,
        answer=AuditEventSerializer(many=True),
        description="Las personas aparecen por identificador: el hecho sobrevive a su baja.",
    )
    def get(self, request: Request) -> Response:
        found: Any = events(self.actor, **self.criteria(AuditQuery))
        return self.page(found, AuditEventSerializer)


class AuditEventView(ApiView):
    @operation(
        "getAuditEvent",
        "Un hecho de la auditoría",
        tag=TAG,
        access=Permission.AUDIT_READ,
        answer=AuditEventSerializer,
        description="Con todos sus detalles.",
        found=True,
    )
    def get(self, request: Request, event_id: UUID) -> Response:
        event = events(self.actor).filter(pk=event_id).first()
        if event is None:
            raise Http404
        return Response(AuditEventSerializer(event).data)
