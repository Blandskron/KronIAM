import os

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Crea o sincroniza el superusuario inicial solo si existen variables de entorno explícitas."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="Actualiza la contraseña de un superusuario existente usando la variable de entorno.",
        )

    def handle(self, *args, **options):
        username = (os.getenv("DJANGO_SUPERUSER_USERNAME") or os.getenv("KRONLEARN_ADMIN_USER") or "").strip()
        email = (os.getenv("DJANGO_SUPERUSER_EMAIL") or os.getenv("KRONLEARN_ADMIN_EMAIL") or "").strip()
        password = (os.getenv("DJANGO_SUPERUSER_PASSWORD") or os.getenv("KRONLEARN_ADMIN_PASSWORD") or "").strip()

        if not (username and email and password):
            self.stdout.write(
                "ensure_superuser omitido: configure DJANGO_SUPERUSER_USERNAME, "
                "DJANGO_SUPERUSER_EMAIL y DJANGO_SUPERUSER_PASSWORD para inicializar un superusuario."
            )
            return

        user, created = User.objects.get_or_create(username=username, defaults={"email": email})
        user.email = email
        user.is_superuser = True
        user.is_staff = True
        user.is_active = True
        if created or options.get("reset_password"):
            user.set_password(password)
        user.save()

        admin_group, _ = Group.objects.get_or_create(name="admin")
        user.groups.add(admin_group)

        action = "creado" if created else "sincronizado"
        self.stdout.write(self.style.SUCCESS(f"Superusuario {action}: {username} (grupo: admin)"))
