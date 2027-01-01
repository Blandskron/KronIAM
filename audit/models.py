import uuid
from datetime import datetime
from typing import Any, ClassVar, NoReturn

from django.db import models

from core.logs import redact


class AppendOnlyError(RuntimeError):
    """Los eventos de auditoría solo se insertan, y se olvidan al vencer su plazo."""

    def __init__(self) -> None:
        super().__init__("Un evento de auditoría no se puede modificar ni borrar.")


class AuditEventQuerySet(models.QuerySet["AuditEvent"]):
    def _refuse(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AppendOnlyError

    # ``bulk_create`` también: evita ``save``, que limpia los metadatos, y puede actualizar.
    update = delete = bulk_create = bulk_update = update_or_create = _refuse
    aupdate = adelete = abulk_create = abulk_update = aupdate_or_create = _refuse

    def purge(self, before: datetime) -> int:
        """Única salida: olvida lo anterior a ``before`` al vencer su conservación.

        Quien llama lo audita en la misma transacción.
        """
        everything: models.QuerySet[AuditEvent] = models.QuerySet(self.model, using=self.db)
        return everything.filter(created_at__lt=before).delete()[0]


class AuditEvent(models.Model):
    """Hecho relevante para la seguridad. Se escribe con ``audit.services.record``.

    Guarda identificadores y no claves foráneas: el evento sobrevive a lo que
    describe, y no copia correos ni nombres.
    """

    class ActorType(models.TextChoices):
        USER = "user", "Usuario"
        # Con su propio token (ADR-32).
        SERVICE = "service", "Servicio"
        AGENT = "agent", "Agente"
        CLI = "cli", "Línea de comandos"
        SYSTEM = "system", "Sistema"
        ANONYMOUS = "anonymous", "Anónimo"

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Correcto"
        FAILURE = "failure", "Fallido"
        DENIED = "denied", "Denegado"

    # UUIDv7: ordenable por fecha.
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    created_at = models.DateTimeField("fecha", auto_now_add=True, db_index=True)
    action = models.CharField("acción", max_length=100)
    outcome = models.CharField("resultado", max_length=16, choices=Outcome)
    actor_type = models.CharField("tipo de actor", max_length=16, choices=ActorType)
    actor_id = models.UUIDField("actor", null=True, blank=True)
    # El ``client_id`` del servicio o del agente, y quién respondía de este entonces.
    actor_client = models.CharField("servicio o agente", max_length=100, blank=True)
    responsible_id = models.UUIDField("responsable", null=True, blank=True)
    subject_id = models.UUIDField("persona afectada", null=True, blank=True)
    target_type = models.CharField("tipo de objetivo", max_length=50, blank=True)
    target_id = models.CharField("objetivo", max_length=100, blank=True)
    organization_id = models.UUIDField("organización", null=True, blank=True)
    correlation_id = models.CharField("correlación", max_length=32, blank=True)
    metadata = models.JSONField("metadatos", default=dict, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=["success", "failure", "denied"]),
                name="audit_event_outcome_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(actor_type="user", actor_id__isnull=False)
                | models.Q(
                    actor_type__in=["service", "agent", "cli", "system", "anonymous"],
                    actor_id__isnull=True,
                ),
                name="audit_event_actor_valid",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(actor_type="service", responsible_id__isnull=True)
                        | models.Q(actor_type="agent", responsible_id__isnull=False)
                    )
                    & ~models.Q(actor_client="")
                )
                | (
                    ~models.Q(actor_type__in=["service", "agent"])
                    & models.Q(actor_client="", responsible_id__isnull=True)
                ),
                name="audit_event_machine_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.action} ({self.outcome})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding or args or kwargs.get("force_update"):
            raise AppendOnlyError
        self.metadata = redact(self.metadata)
        # Sin esto, un identificador existente provocaría una actualización.
        super().save(**(kwargs | {"force_insert": True}))

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AppendOnlyError
