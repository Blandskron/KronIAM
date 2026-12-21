from typing import ClassVar

from django.db import models


class InstallationState(models.Model):
    """Fila única. Si no existe, la instancia está sin inicializar."""

    class State(models.TextChoices):
        UNINITIALIZED = "uninitialized", "Sin inicializar"
        INITIALIZED = "initialized", "Inicializada"

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    state = models.CharField(max_length=16, choices=State, default=State.UNINITIALIZED)
    instance_id = models.UUIDField(null=True)
    initialized_at = models.DateTimeField(null=True)
    initialized_version = models.CharField(max_length=50, blank=True)
    # La confirmada en el asistente. KRONIAM_PUBLIC_URL tiene prioridad.
    public_url = models.CharField(max_length=255, blank=True)
    code_hash = models.CharField(max_length=64, blank=True)
    code_expires_at = models.DateTimeField(null=True)
    # Último código montado que se leyó: reiniciar no renueva su plazo.
    mounted_code_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        verbose_name = "estado de instalación"
        verbose_name_plural = "estado de instalación"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=models.Q(id=1), name="installation_state_single_row"),
            models.CheckConstraint(
                condition=models.Q(state="uninitialized")
                | models.Q(
                    state="initialized",
                    instance_id__isnull=False,
                    initialized_at__isnull=False,
                    code_hash="",
                ),
                name="installation_state_consistent",
            ),
        ]

    def __str__(self) -> str:
        return self.state
