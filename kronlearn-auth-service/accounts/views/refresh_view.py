# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
RefreshView: emite un nuevo access token a partir del refresh token de la cookie HttpOnly.
Endpoint: POST /auth/refresh/
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.views import TokenRefreshView

from ..cookies import clear_auth_cookies, read_refresh_cookie, set_auth_cookies
from ..tokens import KronLearnTokenRefreshSerializer


class RefreshView(TokenRefreshView):
    """
    Lee el refresh token solo de la cookie HttpOnly (el cuerpo se ignora), rota el token,
    actualiza los claims RBAC y responde únicamente con el access token.
    """

    serializer_class = KronLearnTokenRefreshSerializer
    throttle_scope = "refresh"

    def post(self, request, *args, **kwargs):
        refresh = read_refresh_cookie(request)
        if not refresh:
            return Response(
                {"detail": "No hay sesión activa", "code": "refresh_missing"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = self.get_serializer(data={"refresh": refresh})
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError:
            # Expirado, malformado o revocado (rotación/logout): se borra la cookie para no reintentar.
            response = Response(
                {"detail": "Sesión expirada o revocada", "code": "token_not_valid"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            clear_auth_cookies(response)
            return response

        validated = serializer.validated_data
        access = validated["access"]
        response = Response({"access": access, "access_token": access}, status=status.HTTP_200_OK)
        set_auth_cookies(response, refresh_token=validated.get("refresh"))
        return response
