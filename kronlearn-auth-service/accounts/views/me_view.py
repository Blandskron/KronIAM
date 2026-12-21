# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Vista de usuario actual (`/me`).

Expone un endpoint `GET /me/` que retorna la información del usuario autenticado
según el contexto de la sesión o el token JWT proporcionado.

Detalles:
    - Requiere autenticación (`IsAuthenticated`).
    - Utiliza `UserSerializer` para exponer los campos definidos (id, username, email, etc.).
"""

import uuid

from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import permissions
from drf_spectacular.utils import extend_schema
from ..cookies import clear_auth_cookies
from ..serializers import UserSerializer
from ..serializers.account_lifecycle_serializer import UpdateProfileSerializer


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        responses={200: UserSerializer},
        summary="Obtener usuario actual",
        description="Devuelve los datos del usuario autenticado actual.",
    )
    def get(self, request):
        """
        Retorna los datos del usuario autenticado.

        Respuesta:
            - 200: información serializada del usuario actual.
        """
        return Response(UserSerializer(request.user).data)

    @extend_schema(
        request=UpdateProfileSerializer,
        responses={200: UserSerializer},
        summary="Actualizar datos básicos del usuario actual",
        description="Permite actualizar nombre, apellido y correo electrónico del usuario autenticado.",
    )
    def patch(self, request):
        serializer = UpdateProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserSerializer(request.user).data)

    @extend_schema(
        summary="Eliminar/anonimizar cuenta del usuario actual (Derecho de Supresión)",
        description="Anonimiza y desactiva la cuenta autenticada conforme a GDPR Art. 17 y Ley 21.719.",
    )
    def delete(self, request):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

        user = request.user
        with transaction.atomic():
            outstanding = list(OutstandingToken.objects.filter(user=user))
            if outstanding:
                BlacklistedToken.objects.bulk_create(
                    [BlacklistedToken(token=token) for token in outstanding],
                    ignore_conflicts=True,
                )

            user.groups.clear()
            user.user_permissions.clear()
            user.username = f"deleted_{user.id}_{uuid.uuid4().hex[:8]}"
            user.email = ""
            user.first_name = ""
            user.last_name = ""
            user.is_active = False
            user.is_staff = False
            user.is_superuser = False
            user.set_unusable_password()
            user.save()

        response = Response({"status": "erased", "user_id": user.id})
        clear_auth_cookies(response)
        return response


class MeExportView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        summary="Exportar datos de identidad del usuario actual (Portabilidad)",
        description="Devuelve los datos personales de identidad del usuario autenticado en formato JSON.",
    )
    def get(self, request):
        user = request.user
        return Response(
            {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_active": user.is_active,
                "date_joined": user.date_joined.isoformat() if user.date_joined else None,
                "last_login": user.last_login.isoformat() if user.last_login else None,
                "groups": list(user.groups.values_list("name", flat=True)),
            }
        )
