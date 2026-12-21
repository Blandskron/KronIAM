"""Public email recovery. Only the browser receives the token, in the URL fragment."""

from time import time
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .login_protection import _consume, audit_auth_event
from .serializers import PasswordField, validate_account_password


def is_smtp_configured():
    origin = settings.PASSWORD_RESET_ORIGIN
    if not settings.EMAIL_HOST or origin not in settings.CORS_ALLOWED_ORIGINS:
        return False
    url = urlsplit(origin)
    return url.scheme == "https" or (
        not settings.SECURE_SSL_REDIRECT and url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"}
    )


class ResetEmailSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class ResetConfirmSerializer(serializers.Serializer):
    uid = serializers.IntegerField(min_value=1, max_value=2147483647)
    token = serializers.CharField(max_length=128)
    new_password = PasswordField(write_only=True, trim_whitespace=False, max_length=128)


class ResetMessageSerializer(serializers.Serializer):
    code = serializers.CharField(required=False)
    detail = serializers.CharField()


def _limit(request, scope, address=None):
    now = int(time())
    origin = request.META.get("REMOTE_ADDR") or "unknown"
    if not _consume(scope, origin, now // 60, 10):
        raise Throttled(wait=60 - now % 60)
    if address and not _consume("reset-address", address.casefold(), now // 900, 3):
        raise Throttled(wait=900 - now % 900)


@method_decorator(never_cache, name="dispatch")
class PasswordResetRequestView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"], request=ResetEmailSerializer,
        responses={202: ResetMessageSerializer, 400: OpenApiResponse(description="Correo inválido"),
                   429: OpenApiResponse(description="Demasiadas solicitudes"), 503: ResetMessageSerializer},
    )
    def post(self, request):
        serializer = ResetEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not is_smtp_configured():
            return Response({
                "code": "RESET_UNAVAILABLE" if settings.EMAIL_HOST else "SMTP_NOT_CONFIGURED",
                "detail": "Solicita ayuda al administrador de tu espacio.",
            }, status=503)
        address = serializer.validated_data["email"]
        _limit(request, "reset-request", address)
        accounts = list(User.objects.filter(email__iexact=address, is_active=True)[:2])
        if len(accounts) == 1 and accounts[0].has_usable_password():
            account = accounts[0]
            fragment = urlencode({"uid": account.pk, "token": default_token_generator.make_token(account)})
            link = f"{settings.PASSWORD_RESET_ORIGIN}/login#{fragment}"
            try:
                sent = send_mail(
                    "Recupera tu acceso a KronDocs",
                    f"Para cambiar tu contraseña abre este enlace en los próximos 30 minutos:\n\n{link}\n\n"
                    "Si no solicitaste el cambio, ignora este mensaje.",
                    settings.DEFAULT_FROM_EMAIL, [account.email],
                )
            except OSError:
                sent = 0
            audit_auth_event("password_reset_delivery", delivered=bool(sent))
        return Response({"detail": "Si la cuenta admite recuperación, recibirás un enlace. "
                                   "Revisa también el correo no deseado."}, status=202)


@method_decorator(never_cache, name="dispatch")
class PasswordResetConfirmView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"], request=ResetConfirmSerializer,
        responses={200: ResetMessageSerializer, 400: OpenApiResponse(description="Enlace o contraseña inválidos"),
                   429: OpenApiResponse(description="Demasiadas solicitudes")},
    )
    def post(self, request):
        _limit(request, "reset-confirm")
        serializer = ResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=data["uid"], is_active=True).first()
            if not user or not user.has_usable_password() or not default_token_generator.check_token(user, data["token"]):
                return Response({"code": "INVALID_LINK", "detail": "El enlace no es válido o ha caducado."}, status=400)
            try:
                validate_account_password(data["new_password"], {}, user, field_name="new_password")
            except serializers.ValidationError as exc:
                return Response({"detail": str(exc.detail["new_password"][0])}, status=400)
            user.set_password(data["new_password"])
            user.save(update_fields=["password"])
        audit_auth_event("password_reset_confirmed", actor_id=user.pk)
        return Response({"detail": "Contraseña actualizada. Inicia sesión con la nueva contraseña."})
