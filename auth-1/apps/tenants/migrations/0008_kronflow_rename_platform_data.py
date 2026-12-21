"""Rename platform workspace identifiers created before the KronFlow rename.

Only applies when the deployment uses the new default platform slug, so operators
who pinned ``IAM_PLATFORM_TENANT_SLUG`` explicitly keep their data untouched.
Reversible: the reverse migration restores the legacy identifiers.
"""

from django.conf import settings
from django.db import migrations

LEGACY_SLUG = "flowkron-platform"
NEW_SLUG = "kronflow-platform"
LEGACY_PROVIDER = "flowkron-local"
NEW_PROVIDER = "kronflow-local"


def _rename(apps, old_slug, new_slug, old_provider, new_provider):
    if getattr(settings, "IAM_PLATFORM_TENANT_SLUG", NEW_SLUG) != NEW_SLUG:
        return
    Tenant = apps.get_model("tenants", "Tenant")
    if not Tenant.objects.filter(slug=new_slug).exists():
        Tenant.objects.filter(slug=old_slug).update(slug=new_slug)
    Tenant.objects.filter(subscription_provider=old_provider).update(subscription_provider=new_provider)


def forwards(apps, schema_editor):
    _rename(apps, LEGACY_SLUG, NEW_SLUG, LEGACY_PROVIDER, NEW_PROVIDER)


def backwards(apps, schema_editor):
    _rename(apps, NEW_SLUG, LEGACY_SLUG, NEW_PROVIDER, LEGACY_PROVIDER)


class Migration(migrations.Migration):
    dependencies = [
        ("tenants", "0007_tenant_pending_purge"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
