import hashlib
import uuid
from typing import Any, ClassVar, Self

from django.conf import settings
from django.db import models
from oauth2_provider.models import AbstractGrant

from applications.models import Client


class DigestField(models.CharField):
    """Guarda y busca por el SHA-256 de lo que recibe. Basta: el código es aleatorio."""

    def get_prep_value(self, value: Any) -> Any:
        value = super().get_prep_value(value)
        return value and hashlib.sha256(value.encode()).hexdigest()


class AuthorizationCode(AbstractGrant):  # type: ignore[misc]
    """El «Grant» de DOT, que guardaría el código tal cual.

    Se crea y después solo se actualiza con ``update``: guardarlo calcularía el resumen del
    resumen. Al canjearlo se marca, y la limpieza lo borra cuando caduca.
    """

    objects: ClassVar[models.Manager[Self]] = models.Manager()

    code = DigestField(max_length=64, unique=True)
    # Cuándo escribió la contraseña en la sesión que pidió el código.
    auth_time = models.DateTimeField(null=True)
    # Canjeado: si vuelve, se revoca la familia de renovaciones que emitió.
    used_at = models.DateTimeField(null=True)
    family = models.UUIDField(null=True)

    class Meta:
        verbose_name = "código de autorización"
        verbose_name_plural = "códigos de autorización"


class Consent(models.Model):
    """Lo que una persona deja ver a un cliente. Retirarlo borra la fila."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="consents"
    )
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="consents")
    # Alcances aceptados, en orden y separados por espacios.
    scope = models.TextField("alcances")
    granted_at = models.DateTimeField("concedido", auto_now=True)

    class Meta:
        verbose_name = "consentimiento"
        verbose_name_plural = "consentimientos"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["user", "client"], name="consent_unique_user_client"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} a {self.client_id}"

    @property
    def scopes(self) -> set[str]:
        return set(self.scope.split())
