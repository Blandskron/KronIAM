import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class Organization(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Activa"
        SUSPENDED = "suspended", "Suspendida"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField("nombre", max_length=150)
    slug = models.SlugField("identificador", max_length=63, unique=True)
    status = models.CharField("estado", max_length=16, choices=Status, default=Status.ACTIVE)
    # La crea ``installation.services``, no una migración.
    is_default = models.BooleanField("por defecto", default=False, editable=False)
    created_at = models.DateTimeField("creada", auto_now_add=True)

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
        ]

    def __str__(self) -> str:
        return self.name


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
