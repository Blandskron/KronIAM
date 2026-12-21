from collections.abc import Mapping

from django.conf import settings
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import Throttled
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .audit_logs import record_audit_log
from .cookie_names import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from .login_protection import audit_auth_event, login_retry_after
from .serializers import CurrentClaimsRefreshSerializer, MyTokenObtainPairSerializer


def _cookie_flags() -> dict:
    return {
        "httponly": True,
        "secure": bool(getattr(settings, "SESSION_COOKIE_SECURE", False)),
        "samesite": "Lax",
        "path": "/",
    }


def cookie_login_response(request, tokens):
    response = Response({
        "authenticated": True,
        "csrf_token": get_token(request),
        "user": tokens.get("user", {}),
    })
    flags = _cookie_flags()
    response.set_cookie(ACCESS_COOKIE_NAME, tokens["access"], max_age=600, **flags)
    response.set_cookie(REFRESH_COOKIE_NAME, tokens["refresh"], max_age=86400, **flags)
    return response


class CookieLoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)


class CookieSessionResponseSerializer(serializers.Serializer):
    authenticated = serializers.BooleanField()
    csrf_token = serializers.CharField()
    user = serializers.DictField(required=False)


@method_decorator(never_cache, name="dispatch")
class CookieSessionLoginView(APIView):
    # No dependen del usuario actual: la cookie de acceso (vieja o sin CSRF) no debe bloquearlas.
    # JWTAuthentication se conserva para que los errores sigan respondiendo 401 con WWW-Authenticate.
    authentication_classes = [JWTAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Sesión Cookie HttpOnly"],
        request=CookieLoginSerializer,
        responses={
            200: CookieSessionResponseSerializer,
            400: OpenApiResponse(description="Datos inválidos"),
            401: OpenApiResponse(description="Credenciales incorrectas"),
            429: OpenApiResponse(description="Demasiados intentos"),
        },
    )
    def post(self, request):
        data = request.data if isinstance(request.data, Mapping) else {}
        username = data.get("username")
        retry_after = login_retry_after(request, username)
        if retry_after:
            audit_auth_event("login_throttled", channel="cookie")
            raise Throttled(wait=retry_after)

        serializer = MyTokenObtainPairSerializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            audit_auth_event("login_failed", channel="cookie")
            raise

        tokens = serializer.validated_data
        user_obj = getattr(serializer, "user", None)
        audit_auth_event("login_succeeded", channel="cookie", actor_id=getattr(user_obj, "pk", None))
        if user_obj is not None:
            record_audit_log(
                action="auth.cookie_login",
                resource_type="user",
                resource_id=str(user_obj.pk),
                actor_user_id=user_obj.pk,
                tenant_id=(tokens.get("user") or {}).get("active_tenant_id"),
                ip_address=request.META.get("REMOTE_ADDR"),
                user_agent=request.META.get("HTTP_USER_AGENT"),
                metadata={"channel": "cookie"},
            )
        return cookie_login_response(request, tokens)


@method_decorator(never_cache, name="dispatch")
class CookieSessionRefreshView(APIView):
    # No dependen del usuario actual: la cookie de acceso (vieja o sin CSRF) no debe bloquearlas.
    # JWTAuthentication se conserva para que los errores sigan respondiendo 401 con WWW-Authenticate.
    authentication_classes = [JWTAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Sesión Cookie HttpOnly"],
        request=None,
        responses={200: CookieSessionResponseSerializer, 401: OpenApiResponse(description="Sesión inválida")},
    )
    def post(self, request):
        refresh_token = request.COOKIES.get(REFRESH_COOKIE_NAME)
        if not refresh_token:
            return Response({"detail": "Sesión cookie no encontrada."}, status=status.HTTP_401_UNAUTHORIZED)
        serializer = CurrentClaimsRefreshSerializer(data={"refresh": refresh_token})
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError:
            return Response({"detail": "La sesión ya no es válida."}, status=401)
        tokens = serializer.validated_data
        csrf_token = get_token(request)
        response = Response({"authenticated": True, "csrf_token": csrf_token}, status=status.HTTP_200_OK)
        flags = _cookie_flags()
        response.set_cookie(ACCESS_COOKIE_NAME, tokens["access"], max_age=600, **flags)
        if "refresh" in tokens:
            response.set_cookie(REFRESH_COOKIE_NAME, tokens["refresh"], max_age=86400, **flags)
        return response


@method_decorator(never_cache, name="dispatch")
class CookieSessionLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Sesión Cookie HttpOnly"],
        request=None,
        responses={
            200: CookieSessionResponseSerializer,
            401: OpenApiResponse(description="Sesión inválida"),
            403: OpenApiResponse(description="CSRF inválido"),
        },
    )
    def post(self, request):
        refresh_token = request.COOKIES.get(REFRESH_COOKIE_NAME)
        if refresh_token:
            try:
                RefreshToken(refresh_token).blacklist()
            except TokenError:
                pass
        response = Response({"authenticated": False, "csrf_token": ""}, status=status.HTTP_200_OK)
        response.delete_cookie(ACCESS_COOKIE_NAME, path="/", samesite="Lax")
        response.delete_cookie(REFRESH_COOKIE_NAME, path="/", samesite="Lax")
        return response

