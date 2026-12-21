"""Vistas del flujo de autenticación con Google OpenID Connect."""

import logging

from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST


logger = logging.getLogger(__name__)
User = get_user_model()
oauth = OAuth()
oauth.register(
    name="google",
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


def login_page(request):
    """Muestra el acceso o redirige al usuario que ya inició sesión."""
    if request.user.is_authenticated:
        return redirect("autentication:dashboard")
    return render(request, "login.html")


@login_required
def dashboard_page(request):
    """Página privada que demuestra el uso de ``login_required``."""
    return render(request, "dashboard.html")


@require_POST
def logout_view(request):
    """Cierra la sesión mediante POST para evitar cierres involuntarios por enlaces."""
    django_logout(request)
    messages.success(request, "Tu sesión se cerró correctamente.")
    return redirect("autentication:login")


def login_with_google(request):
    """Inicia el flujo OAuth y delega la autenticación en Google."""
    google_config = settings.AUTHLIB_OAUTH_CLIENTS["google"]
    if not google_config["client_id"] or not google_config["client_secret"]:
        messages.error(
            request,
            "Google OAuth no está configurado. Revisa GOOGLE_CLIENT_ID y "
            "GOOGLE_CLIENT_SECRET.",
        )
        return redirect("autentication:login")

    redirect_uri = request.build_absolute_uri(
        reverse("autentication:google_auth_callback")
    )
    return oauth.google.authorize_redirect(request, redirect_uri)


def google_auth_callback(request):
    """Valida la respuesta de Google y crea la sesión local de Django."""
    try:
        token = oauth.google.authorize_access_token(request)
    except Exception:  # Authlib y la red pueden producir distintas excepciones.
        logger.exception("No fue posible completar la autenticación con Google")
        messages.error(request, "No fue posible iniciar sesión con Google. Intenta nuevamente.")
        return redirect("autentication:login")

    user_info = token.get("userinfo") or {}
    email = user_info.get("email")
    email_is_verified = user_info.get("email_verified") is True
    if not email or not email_is_verified:
        logger.warning("Google no devolvió un correo verificado en userinfo")
        messages.error(request, "Google no devolvió un correo verificado para crear tu cuenta.")
        return redirect("autentication:login")

    user, created = User.objects.get_or_create(
        username=email,
        defaults={
            "email": email,
            "first_name": user_info.get("given_name", ""),
            "last_name": user_info.get("family_name", ""),
        },
    )
    if created:
        logger.info("Se creó un usuario local desde Google OAuth")

    django_login(request, user)
    messages.success(request, "Inicio de sesión completado.")
    return redirect("autentication:dashboard")
