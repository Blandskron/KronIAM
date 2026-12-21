# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Vista de inicio de sesión (Login).

Expone un endpoint `POST /login/` que permite autenticar a un usuario
mediante credenciales (username y password). Si la autenticación es exitosa,
se devuelve el access token y la información básica del usuario; el refresh token
solo viaja en una cookie HttpOnly.

Detalles:
    - Permite acceso anónimo (`AllowAny`) para que usuarios no autenticados puedan iniciar sesión.
    - Utiliza `django.contrib.auth.authenticate()` para validar credenciales.
    - Genera tokens JWT mediante `rest_framework_simplejwt.tokens.RefreshToken`.
    - El refresh token solo se entrega en la cookie `HttpOnly` (un XSS no puede leerlo).
"""

from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from drf_spectacular.utils import extend_schema, OpenApiResponse
from ..cookies import set_auth_cookies
from ..serializers import LoginSerializer, UserSerializer
from ..tokens import KronLearnRefreshToken


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "login"

    @extend_schema(
        request=LoginSerializer,
        responses={200: OpenApiResponse(description="Inicio de sesión exitoso")},
        summary="Iniciar sesión",
    )
    def post(self, request):
        """
        Procesa el inicio de sesión:
        1. Valida credenciales con `LoginSerializer`.
        2. Autentica usuario con `authenticate()`.
        3. Genera tokens JWT RS256 con claims de identidad y grupos (`groups`).
        4. Devuelve información del usuario + access token y configura la cookie HttpOnly de refresh.
        """
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        if user is not None:
            update_last_login(None, user)
            refresh = KronLearnRefreshToken.for_user(user)
            access = str(refresh.access_token)

            response = Response(
                {
                    "user": UserSerializer(user).data,
                    "access_token": access,
                },
                status=status.HTTP_200_OK,
            )

            set_auth_cookies(response, refresh_token=str(refresh))
            return response

        return Response(
            {"detail": "Credenciales inválidas"}, status=status.HTTP_401_UNAUTHORIZED
        )
