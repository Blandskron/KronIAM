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


class SigningKey(models.Model):
    """Clave de firma. La maneja ``core.signing``."""

    # Huella RFC 7638 de la clave pública.
    kid = models.CharField(primary_key=True, max_length=43, editable=False)
    # JWK cifrado con la clave maestra.
    private_key = models.TextField(editable=False)
    signs_from = models.DateTimeField("firma desde")
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "clave de firma"
        verbose_name_plural = "claves de firma"

    def __str__(self) -> str:
        return self.kid
