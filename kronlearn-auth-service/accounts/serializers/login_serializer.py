# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Serializer de inicio de sesión (Login).

Valida las credenciales básicas de acceso del usuario:
    - username: identificador del usuario (campo requerido).
    - password: contraseña asociada (solo escritura, nunca se devuelve).

Este serializer NO maneja la lógica de autenticación en sí,
solo asegura que los datos de entrada tengan el formato correcto
antes de ser procesados por la vista/controlador correspondiente.
"""

from rest_framework import serializers


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)
