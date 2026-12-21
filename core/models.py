from django.db import models


class AttemptCounter(models.Model):
    """Intentos en la ventana actual. Lo gestiona ``core.limits``."""

    # HMAC del límite y de a quién se aplica: no revela correos ni direcciones IP.
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "contador de intentos"
        verbose_name_plural = "contadores de intentos"

    def __str__(self) -> str:
        return self.key
