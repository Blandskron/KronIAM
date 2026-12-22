import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


def link_existing(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Lo emitido antes de elegir organización recibe la que se usaba entonces.

    La de por defecto si sirve, y si no la más antigua (la regla anterior a T5-07). Sin
    ninguna que sirva, no se une y deja de valer, como ya pasaba.
    """
    Organization = apps.get_model("organizations", "Organization")
    TokenOrganization = apps.get_model("oidc", "TokenOrganization")
    found = {}

    def organization(user_id, client):  # type: ignore[no-untyped-def]
        key = (user_id, client.application_id)
        if key not in found:
            found[key] = (
                Organization.objects.filter(
                    status="active",
                    application_accesses__application_id=client.application_id,
                    memberships__user_id=user_id,
                    memberships__status="active",
                )
                .order_by("-is_default", "created_at")
                .first()
            )
        return found[key]

    targets = (
        ("code", apps.get_model("oidc", "AuthorizationCode").objects.filter(used_at=None)),
        (
            "access_token",
            apps.get_model(*settings.OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL.split(".")).objects.exclude(
                user=None
            ),
        ),
        (
            "refresh_token",
            apps.get_model(*settings.OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL.split(".")).objects.filter(
                revoked=None
            ),
        ),
    )
    for field, rows in targets:
        for row in rows.select_related("application").iterator():
            if chosen := organization(row.user_id, row.application):  # type: ignore[no-untyped-call]
                TokenOrganization.objects.create(**{field: row, "organization": chosen})


class Migration(migrations.Migration):
    dependencies = [
        ("oidc", "0002_used_codes"),
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL),
        migrations.swappable_dependency(settings.OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="consent",
            name="last_organization",
            field=models.UUIDField(null=True),
        ),
        migrations.CreateModel(
            name="TokenOrganization",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "access_token",
                    models.OneToOneField(
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="kroniam_access",
                        to=settings.OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL,
                    ),
                ),
                (
                    "code",
                    models.OneToOneField(
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="kroniam_access",
                        to=settings.OAUTH2_PROVIDER_GRANT_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="organizations.organization",
                    ),
                ),
                (
                    "refresh_token",
                    models.OneToOneField(
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="kroniam_access",
                        to=settings.OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "organización del acceso",
                "verbose_name_plural": "organizaciones de los accesos",
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("access_token", None),
                                ("code__isnull", False),
                                ("refresh_token", None),
                            ),
                            models.Q(
                                ("access_token__isnull", False),
                                ("code", None),
                                ("refresh_token", None),
                            ),
                            models.Q(
                                ("access_token", None),
                                ("code", None),
                                ("refresh_token__isnull", False),
                            ),
                            _connector="OR",
                        ),
                        name="token_organization_one_target",
                    )
                ],
            },
        ),
        migrations.RunPython(link_existing, migrations.RunPython.noop),
    ]
