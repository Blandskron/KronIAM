# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Serializer de representación de usuarios.

Expone los atributos más relevantes del modelo `User` para ser consumidos
en respuestas de la API. Incluye información de pertenencia a grupos.

Campos expuestos:
    - id: identificador único del usuario.
    - username: nombre de usuario único.
    - email: dirección de correo electrónico.
    - is_active: estado del usuario (activo/inactivo).
    - groups: grupos a los que pertenece, representados por su `__str__`.
"""

from rest_framework import serializers
from django.contrib.auth.models import User


class UserSerializer(serializers.ModelSerializer):
    groups = serializers.StringRelatedField(many=True)

    class Meta:
        model = User
        fields = ["id", "username", "email", "is_active", "groups"]
