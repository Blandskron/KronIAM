# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""Emisión y rotación estandarizada de JWT RS256 con claims de identidad y RBAC."""

from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()


def attach_identity_claims(token, user) -> None:
    """Inyecta claims canónicos de KronLearn en el token (propagados al access token)."""
    groups = sorted(user.groups.values_list("name", flat=True))
    token["sub"] = str(user.id)
    token["user_id"] = user.id
    token["username"] = user.username
    token["email"] = user.email
    token["groups"] = groups
    token["iss"] = getattr(settings, "JWT_ISSUER", "kronlearn-auth-service")


class KronLearnRefreshToken(RefreshToken):
    """RefreshToken con claims RS256 requeridos por los microservicios KronLearn."""

    @classmethod
    def for_user(cls, user):
        token = super().for_user(user)
        attach_identity_claims(token, user)
        return token


class KronLearnTokenRefreshSerializer(TokenRefreshSerializer):
    """Rota refresh tokens verificando usuario activo y refrescando claims RBAC."""

    token_class = KronLearnRefreshToken

    def validate(self, attrs):
        refresh = self.token_class(attrs["refresh"])
        user_id = refresh.get(api_settings.USER_ID_CLAIM)
        user = User.objects.filter(pk=user_id, is_active=True).first()
        if user is None:
            raise AuthenticationFailed(
                "Usuario inactivo o inexistente",
                code="user_inactive",
            )

        attach_identity_claims(refresh, user)
        access = refresh.access_token
        attach_identity_claims(access, user)
        data = {"access": str(access)}

        if api_settings.ROTATE_REFRESH_TOKENS:
            if api_settings.BLACKLIST_AFTER_ROTATION:
                try:
                    refresh.blacklist()
                except AttributeError:
                    pass

            refresh.set_jti()
            refresh.set_exp()
            refresh.set_iat()
            if hasattr(refresh, "outstand"):
                refresh.outstand()
            data["refresh"] = str(refresh)

        return data
