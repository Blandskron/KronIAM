# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Señales de inicialización de seguridad.

Este módulo asegura que, tras ejecutar `migrate`, se configuren automáticamente:
    - Los grupos de usuarios por defecto (admin, user u otros definidos por env).
    - Un superusuario inicial, si las variables de entorno correspondientes
      están definidas.

Variables de entorno utilizadas:
    - DEFAULT_GROUPS: lista separada por comas con los nombres de grupos
      a crear si no existen (ej: "admin,user").
    - DJANGO_SUPERUSER_USERNAME: nombre de usuario del superusuario inicial.
    - DJANGO_SUPERUSER_PASSWORD: contraseña del superusuario.
    - DJANGO_SUPERUSER_EMAIL: email asociado.

Notas de seguridad:
    - Las credenciales de superusuario deben gestionarse de forma segura
      (ej: variables de entorno en contenedores, no hardcodeadas).
    - Si se despliega en producción, las credenciales iniciales deben
      rotarse inmediatamente después del primer arranque.
"""

from django.db.models.signals import post_migrate
from django.contrib.auth.models import Group, User
from django.dispatch import receiver
import os


@receiver(post_migrate)
def create_default_groups_and_superuser(sender, **kwargs):
    """
    Crea grupos predeterminados y un superusuario inicial tras aplicar migraciones.

    Flujo:
        1. Crea los grupos definidos en DEFAULT_GROUPS si no existen.
        2. Verifica si existen las variables de entorno de superusuario.
        3. Crea el superusuario si no está presente en la base de datos.
    """
    default_groups = os.getenv("DEFAULT_GROUPS", "admin,user").split(",")
    for group_name in default_groups:
        group_name = group_name.strip()
        if group_name:
            Group.objects.get_or_create(name=group_name)

    username = os.getenv("DJANGO_SUPERUSER_USERNAME", "").strip()
    password = os.getenv("DJANGO_SUPERUSER_PASSWORD", "").strip()
    email = os.getenv("DJANGO_SUPERUSER_EMAIL", "").strip()

    if username and password and email:
        if not User.objects.filter(username=username).exists():
            superuser = User.objects.create_superuser(
                username=username,
                password=password,
                email=email,
            )
            admin_group, _ = Group.objects.get_or_create(name="admin")
            superuser.groups.add(admin_group)
