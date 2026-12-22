import hashlib
import uuid
from typing import Any, ClassVar, Self

from django.conf import settings
from django.db import models
from oauth2_provider.models import AbstractGrant

from applications.models import Client
from organizations.models import Organization, OrganizationManager


class Digest(str):
    """Un resumen leído de la base. Lo que llega de fuera es ``str`` y nunca se toma por uno."""

    __slots__ = ()


class DigestField(models.CharField):
    """Guarda y busca por el SHA-256 de lo que recibe. Basta: el código es aleatorio."""

    def from_db_value(self, value: str | None, *args: Any) -> Digest | None:
        return None if value is None else Digest(value)

    def get_prep_value(self, value: Any) -> Any:
        if isinstance(value, Digest):
            return str(value)
        value = super().get_prep_value(value)
        return value and hashlib.sha256(value.encode()).hexdigest()


class AuthorizationCode(AbstractGrant):  # type: ignore[misc]
    """El «Grant» de DOT, que guardaría el código tal cual.

    Al canjearlo se marca, y la limpieza lo borra cuando caduca.
    """

    objects: ClassVar[models.Manager[Self]] = models.Manager()

    code = DigestField(max_length=64, unique=True)
    # Cuándo escribió la contraseña en la sesión que pidió el código.
    auth_time = models.DateTimeField(null=True)
    # Cómo entró en ella, con los nombres de RFC 8176 separados por espacios.
    amr = models.CharField(max_length=64, blank=True)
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
    # La última organización elegida, para no preguntar cada vez. Solo una preferencia:
    # se comprueba al usarla, y si ya no sirve se vuelve a preguntar.
    last_organization = models.UUIDField(null=True)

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


class TokenOrganization(models.Model):
    """La organización elegida al entrar, unida al código y a cada token que sale de él.

    Una fila por objeto: el código, el token de acceso o el de renovación. Al canjear o
    renovar se copia a los nuevos. Se borra con lo que señala.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    code = models.OneToOneField(
        AuthorizationCode, on_delete=models.CASCADE, null=True, related_name="kroniam_access"
    )
    access_token = models.OneToOneField(
        settings.OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL,
        on_delete=models.CASCADE,
        null=True,
        related_name="kroniam_access",
    )
    refresh_token = models.OneToOneField(
        settings.OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL,
        on_delete=models.CASCADE,
        null=True,
        related_name="kroniam_access",
    )

    # Cómo se entró, para comprobar en cada uso las políticas de la organización (T5-05).
    authenticated_at = models.DateTimeField(null=True)
    second_factor = models.BooleanField(default=False)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "organización del acceso"
        verbose_name_plural = "organizaciones de los accesos"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                name="token_organization_one_target",
                condition=(
                    models.Q(code__isnull=False, access_token=None, refresh_token=None)
                    | models.Q(code=None, access_token__isnull=False, refresh_token=None)
                    | models.Q(code=None, access_token=None, refresh_token__isnull=False)
                ),
            )
        ]

    def __str__(self) -> str:
        return f"{self.organization_id}"

    @property
    def admitted(self) -> bool:
        """Si la organización aún admite un acceso hecho como este."""
        return self.organization.admits(
            second_factor=self.second_factor, authenticated_at=self.authenticated_at
        )


def access_of(target: Any) -> TokenOrganization | None:
    """Por qué organización, y cómo, se obtuvo un código o un token, si se sabe."""
    return getattr(target, "kroniam_access", None) if target is not None else None
