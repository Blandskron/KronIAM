import uuid
from typing import Any, ClassVar, Self

from django.conf import settings
from django.db import models

from organizations.models import Organization, OrganizationManager


class Scope(models.TextChoices):
    """El ámbito de aplicación llega con las aplicaciones (E3)."""

    PLATFORM = "platform", "Plataforma"
    ORGANIZATION = "organization", "Organización"


class Role(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField("código", max_length=100, unique=True)
    name = models.CharField("nombre", max_length=150)
    scope = models.CharField("ámbito", max_length=16, choices=Scope)
    is_system = models.BooleanField("del sistema", default=False, editable=False)
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        verbose_name = "rol"
        verbose_name_plural = "roles"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(scope__in=["platform", "organization"]), name="role_scope_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.code


class RoleAssignment(models.Model):
    """Rol concedido a un usuario, en toda la plataforma o en una organización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="role_assignments"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="assignments")
    # Copia de ``role.scope``: permite que la base exija la organización que toca.
    scope = models.CharField("ámbito", max_length=16, choices=Scope, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    # Vacío solo en la concesión que hace la propia inicialización.
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="granted_role_assignments",
    )
    expires_at = models.DateTimeField("caduca", null=True, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "asignación de rol"
        verbose_name_plural = "asignaciones de rol"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(scope="platform", organization__isnull=True)
                | models.Q(scope="organization", organization__isnull=False),
                name="role_assignment_scope_matches_organization",
            ),
            # Dos restricciones porque NULL no cuenta como repetido.
            models.UniqueConstraint(
                fields=["user", "role"],
                condition=models.Q(organization__isnull=True),
                name="role_assignment_unique_platform",
            ),
            models.UniqueConstraint(
                fields=["user", "role", "organization"],
                condition=models.Q(organization__isnull=False),
                name="role_assignment_unique_organization",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.role_id} para {self.user_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.scope = self.role.scope
        super().save(*args, **kwargs)
