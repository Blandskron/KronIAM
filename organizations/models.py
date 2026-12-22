import uuid
from datetime import datetime, timedelta
from typing import Any, ClassVar, Self

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Organization(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Activa"
        SUSPENDED = "suspended", "Suspendida"

    class LoginAge(models.IntegerChoices):
        """Horas desde que se entró. Todas por debajo de lo que dura una sesión."""

        WORKDAY = 8, "8 horas"
        DAY = 24, "1 día"
        WEEK = 168, "7 días"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField("nombre", max_length=150)
    slug = models.SlugField("identificador", max_length=63, unique=True)
    status = models.CharField("estado", max_length=16, choices=Status, default=Status.ACTIVE)
    # La crea ``installation.services``, no una migración.
    is_default = models.BooleanField("por defecto", default=False, editable=False)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    # Políticas (T5-05). Se suman a las de la instancia: sin ellas rigen solo las suyas.
    requires_second_factor = models.BooleanField("exige segundo factor", default=False)
    max_login_age = models.PositiveSmallIntegerField(
        "horas desde el acceso", choices=LoginAge, null=True, blank=True
    )

    class Meta:
        verbose_name = "organización"
        verbose_name_plural = "organizaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["is_default"],
                condition=models.Q(is_default=True),
                name="organization_single_default",
            ),
            models.CheckConstraint(
                condition=models.Q(slug=Lower("slug")), name="organization_slug_lowercase"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["active", "suspended"]),
                name="organization_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(max_login_age=None) | models.Q(max_login_age__in=[8, 24, 168]),
                name="organization_max_login_age_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def login_expired(self, authenticated_at: datetime | None) -> bool:
        """Se entró hace más de lo que admite. Sin saber cuándo, también."""
        if self.max_login_age is None:
            return False
        limit = timedelta(hours=self.max_login_age)
        return authenticated_at is None or timezone.now() - authenticated_at > limit

    def admits(self, *, second_factor: bool, authenticated_at: datetime | None) -> bool:
        """Si un acceso hecho así cumple sus políticas de ahora."""
        if self.requires_second_factor and not second_factor:
            return False
        return not self.login_expired(authenticated_at)


class UnscopedQueryError(RuntimeError):
    """Consulta de datos de una organización sin decir de cuál."""

    def __init__(self) -> None:
        super().__init__(
            "Usa in_organization(...) o, si cruzarlas es correcto, across_organizations()."
        )


class OrganizationManager[M: models.Model](models.Manager[M]):
    """Gestor de todo modelo con ``organization``: ninguna consulta sin declarar su alcance.

    ``all``, ``filter`` y los accesos inversos como ``user.memberships`` fallan siempre, no
    solo en pruebas. La suite enumera los archivos que usan ``across_organizations``.
    """

    def get_queryset(self) -> models.QuerySet[M]:
        raise UnscopedQueryError

    def in_organization(self, organization: Organization) -> models.QuerySet[M]:
        # ``None`` seleccionaría las filas sin organización, que son de la plataforma.
        if not isinstance(organization, Organization):
            raise UnscopedQueryError
        return super().get_queryset().filter(organization=organization)

    def across_organizations(self) -> models.QuerySet[M]:
        return super().get_queryset()

    def create(self, **fields: Any) -> M:
        return super().get_queryset().create(**fields)


class Membership(models.Model):
    class Status(models.TextChoices):
        INVITED = "invited", "Invitada"
        ACTIVE = "active", "Activa"
        SUSPENDED = "suspended", "Suspendida"
        REVOKED = "revoked", "Revocada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="memberships"
    )
    status = models.CharField("estado", max_length=16, choices=Status, default=Status.INVITED)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "membresía"
        verbose_name_plural = "membresías"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user", "organization"], name="membership_unique_user_organization"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["invited", "active", "suspended", "revoked"]),
                name="membership_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} en {self.organization_id}"


class Invitation(models.Model):
    """Invitación pendiente, una por correo y organización. Solo guarda el hash del enlace."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    email = models.EmailField("correo")
    token_hash = models.CharField(max_length=64, unique=True)
    # Salió por correo y nadie más vio el enlace: usarlo demuestra que se recibe.
    by_email = models.BooleanField("enviada por correo")
    created_at = models.DateTimeField("creada", auto_now_add=True)
    expires_at = models.DateTimeField("caduca")

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "invitación"
        verbose_name_plural = "invitaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["organization", "email"], name="invitation_unique_organization_email"
            ),
        ]

    def __str__(self) -> str:
        return f"Invitación a {self.organization_id}"
