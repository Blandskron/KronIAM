"""Authentication endpoints and a small OAuth2/PKCE client demonstration."""

import base64
import hashlib
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import User
from .serializers import LoginSerializer, RegisterSerializer, UserSerializer
from .tokens import CustomRefreshToken


def generate_code_verifier():
    """Return an RFC 7636-compatible high-entropy PKCE verifier."""
    return secrets.token_urlsafe(64)[:128]


def generate_code_challenge(code_verifier):
    """Transform a PKCE verifier using SHA-256 and base64url encoding."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _redirect_uri(request):
    return settings.OAUTH_REDIRECT_URI or request.build_absolute_uri(
        reverse("users:oauth_callback")
    )


@require_GET
def oauth_start(request):
    """Start the authorization-code flow and persist PKCE state in the session."""
    if not settings.OAUTH_CLIENT_ID:
        return JsonResponse(
            {"error": "Configura OAUTH_CLIENT_ID antes de iniciar el flujo OAuth2."},
            status=503,
        )

    verifier = generate_code_verifier()
    state = secrets.token_urlsafe(32)
    request.session["oauth_code_verifier"] = verifier
    request.session["oauth_state"] = state

    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.OAUTH_CLIENT_ID,
            "redirect_uri": _redirect_uri(request),
            "code_challenge": generate_code_challenge(verifier),
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    return redirect(f"{reverse('oauth2_provider:authorize')}?{query}")


@require_GET
def oauth_callback(request):
    """Validate OAuth state and exchange the authorization code for tokens."""
    if request.GET.get("error"):
        return JsonResponse(
            {
                "error": request.GET["error"],
                "description": request.GET.get("error_description", ""),
            },
            status=400,
        )

    authorization_code = request.GET.get("code")
    expected_state = request.session.get("oauth_state")
    returned_state = request.GET.get("state")
    verifier = request.session.get("oauth_code_verifier")

    if not authorization_code:
        return JsonResponse(
            {"error": "No se recibió el código de autorización."}, status=400
        )
    if not expected_state or not secrets.compare_digest(returned_state or "", expected_state):
        return JsonResponse({"error": "El parámetro state no es válido."}, status=400)
    if not verifier:
        return JsonResponse(
            {"error": "No se encontró el verificador PKCE en la sesión."}, status=400
        )
    if not settings.OAUTH_CLIENT_ID:
        return JsonResponse({"error": "El cliente OAuth2 no está configurado."}, status=503)

    token_data = {
        "grant_type": "authorization_code",
        "code": authorization_code,
        "redirect_uri": _redirect_uri(request),
        "client_id": settings.OAUTH_CLIENT_ID,
        "code_verifier": verifier,
    }
    if settings.OAUTH_CLIENT_SECRET:
        token_data["client_secret"] = settings.OAUTH_CLIENT_SECRET

    try:
        response = requests.post(
            request.build_absolute_uri(reverse("oauth2_provider:token")),
            data=token_data,
            timeout=10,
        )
    except requests.RequestException:
        return JsonResponse(
            {"error": "No fue posible contactar al servidor OAuth2."}, status=502
        )

    if response.ok:
        try:
            tokens = response.json()
        except requests.JSONDecodeError:
            return JsonResponse(
                {"error": "El servidor OAuth2 devolvió una respuesta inválida."},
                status=502,
            )
        request.session.pop("oauth_code_verifier", None)
        request.session.pop("oauth_state", None)
        return JsonResponse(tokens)
    return JsonResponse(
        {"error": "El servidor OAuth2 rechazó el intercambio."}, status=400
    )


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    permission_classes = [AllowAny]
    serializer_class = RegisterSerializer


class LoginView(generics.GenericAPIView):
    permission_classes = [AllowAny]
    serializer_class = LoginSerializer

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]
        user = User.objects.filter(email__iexact=email).first()

        if user and user.check_password(password) and user.is_active:
            refresh = CustomRefreshToken.for_user(user)
            return Response({"access": str(refresh.access_token), "refresh": str(refresh)})
        return Response(
            {"error": "Credenciales inválidas"},
            status=status.HTTP_401_UNAUTHORIZED,
        )


class ProfileView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user
