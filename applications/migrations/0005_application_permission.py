import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("applications", "0004_group_roles"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ApplicationPermission",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "permission",
                    models.CharField(
                        choices=[("kroniam:members:read", "Leer el directorio de miembros")],
                        max_length=64,
                        verbose_name="permiso",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="concedido")),
                (
                    "access",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="permissions",
                        to="applications.applicationaccess",
                    ),
                ),
                (
                    "granted_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "permiso de una aplicación",
                "verbose_name_plural": "permisos de aplicaciones",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("access", "permission"), name="application_permission_unique"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("permission__in", ["kroniam:members:read"])),
                        name="application_permission_known",
                    ),
                ],
            },
        ),
    ]
