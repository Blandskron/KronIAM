# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""Vistas de cambio y recuperación de contraseña (ciclo de vida de cuenta)."""

from concurrent.futures import ThreadPoolExecutor
import logging
import os

import requests
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from ..cookies import set_auth_cookies
from ..serializers.account_lifecycle_serializer import (
    ChangePasswordSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
)
from ..tokens import KronLearnRefreshToken

logger = logging.getLogger(__name__)
_RESET_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="auth-reset")


def _resolve_internal_api_key() -> str:
    internal_keys = [k.strip() for k in os.getenv("INTERNAL_API_KEYS", "").split(",") if k.strip()]
    if internal_keys:
        return internal_keys[0]
    return os.getenv("IA_AUTH_TOKEN", "").strip()


def _blacklist_all_user_tokens(user: User) -> None:
    outstanding = list(OutstandingToken.objects.filter(user=user))
    if outstanding:
        BlacklistedToken.objects.bulk_create(
            [BlacklistedToken(token=t) for t in outstanding],
            ignore_conflicts=True,
        )


class ChangePasswordView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        request=ChangePasswordSerializer,
        responses={200: OpenApiResponse(description="Contraseña actualizada y sesiones previas revocadas")},
        summary="Cambiar contraseña del usuario autenticado",
    )
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"user": request.user})
        serializer.is_valid(raise_exception=True)

        user = request.user
        if not user.check_password(serializer.validated_data["current_password"]):
            return Response(
                {"detail": "La contraseña actual es incorrecta."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.save(update_fields=["password"])
            _blacklist_all_user_tokens(user)

        refresh = KronLearnRefreshToken.for_user(user)
        access = str(refresh.access_token)
        response = Response(
            {
                "detail": "Contraseña actualizada correctamente.",
                "access_token": access,
            },
            status=status.HTTP_200_OK,
        )
        set_auth_cookies(response, refresh_token=str(refresh))
        return response


class PasswordResetRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetRequestSerializer,
        responses={200: OpenApiResponse(description="Solicitud recibida (respuesta genérica anti-enumeración)")},
        summary="Solicitar restablecimiento de contraseña",
    )
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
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
                "type": "password_reset",
                "payload": {
                    "uid": uid,
                    "token": token,
                    "message": "Solicitud de restablecimiento de contraseña recibida.",
                },
            }

            def _notify_reset():
                try:
                    requests.post(
                        f"{notifications_url}/api/v1/notifications/send",
                        json=payload,
                        headers=headers,
                        timeout=3,
                    )
                except Exception as exc:
                    logger.warning("No se pudo enviar notificación de reset: %s", exc)

            _RESET_EXECUTOR.submit(_notify_reset)

        return Response(
            {"detail": "Si el correo existe, recibirás instrucciones para restablecer tu contraseña."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetConfirmSerializer,
        responses={
            200: OpenApiResponse(description="Contraseña restablecida correctamente"),
            400: OpenApiResponse(description="Token o contraseña inválidos"),
        },
        summary="Confirmar restablecimiento de contraseña",
    )
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            uid = force_str(urlsafe_base64_decode(serializer.validated_data["uid"]))
            user = User.objects.get(pk=uid, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response(
                {"detail": "El enlace de restablecimiento es inválido o ha expirado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not default_token_generator.check_token(user, serializer.validated_data["token"]):
            return Response(
                {"detail": "El enlace de restablecimiento es inválido o ha expirado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        new_password = serializer.validated_data["new_password"]
        try:
            django_validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            return Response({"new_password": list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            user.set_password(new_password)
            user.save(update_fields=["password"])
            _blacklist_all_user_tokens(user)

        return Response(
            {"detail": "Contraseña restablecida correctamente."},
            status=status.HTTP_200_OK,
        )
