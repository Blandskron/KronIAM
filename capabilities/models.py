import uuid
from typing import ClassVar

from django.db import models


class CapabilityRevision(models.Model):
    """Datos guardados de una vez para una capacidad. No cambian: otro guardado, otra revisión."""

    # UUIDv7: ordenable por fecha.
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    code = models.CharField("capacidad", max_length=50)
    values = models.JSONField("datos", default=dict)
    # Cada uno cifrado con la clave maestra y ligado a su capacidad y su campo.
    secrets = models.JSONField("secretos", default=dict, editable=False)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    # Quien la guardó. Sin clave foránea, como la auditoría.
    created_by = models.UUIDField("autor", null=True)
    # Resultado de la última prueba.
    checked_at = models.DateTimeField("comprobada", null=True)
    worked_at = models.DateTimeField("funcionó", null=True)
    failure = models.CharField("fallo", max_length=50, blank=True)
    failing_since = models.DateTimeField("falla desde", null=True)
    # Huella de los datos con los que pasó la prueba, con lo que fijaba el despliegue.
    tested = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        verbose_name = "revisión de capacidad"
        verbose_name_plural = "revisiones de capacidades"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["code", "id"], name="capability_revision_history")
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.id}"


class CapabilityState(models.Model):
    """Una capacidad que alguien añadió. Su estado se calcula en ``capabilities.services``."""

    class Switch(models.TextChoices):
        NEVER = "never", "Sin activar"
        ON = "on", "Activada"
        OFF = "off", "Desactivada"

    code = models.CharField("capacidad", max_length=50, primary_key=True)
    switch = models.CharField("interruptor", max_length=8, choices=Switch, default=Switch.NEVER)
    # Lo último guardado y lo que se usa. Difieren mientras un cambio no se pruebe y active.
    latest = models.ForeignKey(CapabilityRevision, on_delete=models.RESTRICT, related_name="+")
    active = models.ForeignKey(
        CapabilityRevision, on_delete=models.RESTRICT, related_name="+", null=True
    )
    changed_at = models.DateTimeField("cambiada", auto_now=True)

    class Meta:
        verbose_name = "capacidad"
        verbose_name_plural = "capacidades"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(switch="on", active__isnull=False)
                | models.Q(switch__in=["never", "off"], active__isnull=True),
                name="capability_state_active_valid",
            )
        ]

    def __str__(self) -> str:
        return self.code
