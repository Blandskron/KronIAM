from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0004_auditlog"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="GoogleIdentity",
            fields=[
                ("user", models.OneToOneField(
                    to=settings.AUTH_USER_MODEL, primary_key=True, serialize=False, on_delete=models.CASCADE,
                )),
                ("subject", models.CharField(max_length=255, unique=True)),
            ],
        ),
    ]
