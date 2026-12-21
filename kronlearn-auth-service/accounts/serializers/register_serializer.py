# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Serializer de registro de usuarios.

Este serializer permite crear un nuevo usuario en el sistema y asignarle
automáticamente el rol base `user` mediante el modelo `Group` de Django.

Campos expuestos:
    - username: identificador único del usuario.
    - password: contraseña (solo escritura, nunca expuesta en respuesta).
    - email: correo electrónico asociado al usuario.

Notas de seguridad:
    - La contraseña se marca como `write_only` para evitar filtrados en respuestas.
    - Se utiliza `create_user()` en lugar de `create()` para garantizar que la
      contraseña quede encriptada correctamente.
    - Los roles se gestionan mediante `django.contrib.auth.models.Group`.
"""

from rest_framework import serializers
from django.contrib.auth.models import User, Group
from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)
    email = serializers.EmailField(required=True, allow_blank=False)

    class Meta:
        model = User
        fields = ["username", "password", "email"]

    def validate_email(self, value):
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("Ya existe una cuenta registrada con este correo.")
        return normalized

    def validate_password(self, value):
        raw_username = self.initial_data.get("username", "") if isinstance(self.initial_data, dict) else ""
        raw_email = self.initial_data.get("email", "") if isinstance(self.initial_data, dict) else ""
        temp_user = User(
            username=raw_username if isinstance(raw_username, str) else "",
            email=raw_email if isinstance(raw_email, str) else "",
        )
        try:
            django_validate_password(value, user=temp_user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value

    @transaction.atomic
    def create(self, validated_data):
        """
        Crea un nuevo usuario con los datos validados
        y lo asigna automáticamente al grupo 'user' de forma atómica.
        """
        user = User.objects.create_user(
            username=validated_data["username"],
            password=validated_data["password"],
            email=validated_data.get("email", ""),
        )

        group, _ = Group.objects.get_or_create(name="user")
        user.groups.add(group)

        return user
