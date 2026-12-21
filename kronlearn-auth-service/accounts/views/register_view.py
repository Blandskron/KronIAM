# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Vista de registro de usuarios (`/register`).

Expone un endpoint `POST /register/` que permite crear un nuevo usuario
de forma pública (sin autenticación requerida) y lo asigna automáticamente
al grupo `user`.

Detalles:
    - Acceso público (`AllowAny`).
    - Valida los datos de entrada mediante `RegisterSerializer`.
    - Asigna el grupo "user" automáticamente.
    - Devuelve la representación del usuario recién creado con `UserSerializer`.
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import os

import requests
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from drf_spectacular.utils import extend_schema, OpenApiResponse
from ..serializers import RegisterSerializer, UserSerializer

logger = logging.getLogger(__name__)
_WELCOME_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="auth-welcome")


def _resolve_internal_api_key() -> str:
    internal_keys = [k.strip() for k in os.getenv("INTERNAL_API_KEYS", "").split(",") if k.strip()]
    if internal_keys:
        return internal_keys[0]
    return os.getenv("IA_AUTH_TOKEN", "").strip()


class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "register"

    @extend_schema(
        request=RegisterSerializer,
        responses={201: OpenApiResponse(description="Usuario creado correctamente")},
        summary="Registrar nuevo usuario",
        description=(
            "Registra un nuevo usuario y lo asigna automáticamente al grupo 'user'. "
            "No requiere autenticación previa."
        ),
    )
    def post(self, request):
        """
        Procesa el registro de un nuevo usuario.
        """
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()

            notifications_url = os.getenv("NOTIFICATIONS_URL", "http://notifications:8005")
            api_key = _resolve_internal_api_key()
            trace_id = request.META.get("HTTP_X_TRACE_ID", "")
            headers = {}
            if api_key:
                headers["X-API-KEY"] = api_key
            if trace_id:
                headers["X-Trace-ID"] = trace_id

            payload = {
                "user_ref": str(user.id),
                "type": "system",
                "payload": {
                    "username": user.username,
                    "message": f"¡Bienvenido/a a KronLearn, {user.username}!",
                },
            }

            def _send_welcome():
                try:
                    requests.post(
                        f"{notifications_url}/api/v1/notifications/send",
                        json=payload,
                        headers=headers,
                        timeout=3,
                    )
                except Exception as exc:
                    logger.warning("Error al enviar notificación de bienvenida: %s", exc)

            _WELCOME_EXECUTOR.submit(_send_welcome)

            return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
