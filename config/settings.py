"""Ajustes de Django derivados de la configuración validada."""

import os
from importlib.util import find_spec
from pathlib import Path

from core import keys
from core.config import load
from core.logs import logging_config
from oidc.settings import VALUES as OAUTH2_PROVIDER_VALUES
from oidc.settings import ProviderSettings

KRONIAM = load(os.environ)

# Sin claves, SECRET_KEY queda sin definir a propósito: lo que la necesite falla en
# lugar de usar un valor conocido. Las crea ``kroniam migrate``.
KRONIAM_KEYS = keys.load(KRONIAM)
if KRONIAM_KEYS is not None:
    SECRET_KEY = KRONIAM_KEYS.secret
    SECRET_KEY_FALLBACKS = list(KRONIAM_KEYS.secret_fallbacks)

DEBUG = False
ALLOWED_HOSTS = list(KRONIAM.allowed_hosts)

# Solo llega de un proxy declarado: ProxyHeadersMiddleware borra las demás.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "audit",
    "capabilities",
    "accounts",
    # Solo sus modelos y piezas: las páginas son de KronIAM (ADR-06). ``account`` lo exigen
    # los otros dos y su tabla queda vacía.
    "allauth.account",
    "allauth.mfa",
    "allauth.socialaccount",
    "organizations",
    "authorization",
    "applications",
    "oidc",
    # Solo sus modelos y migraciones: las páginas y los extremos son de ``oidc``.
    "oauth2_provider",
    "account_portal",
    "api",
    # Solo los estáticos de Swagger UI y ReDoc.
    "drf_spectacular_sidecar",
    "installation",
    "email_access",
    "social_access",
    "passkeys",
    "importing",
    "invitations",
    "console",
    # Detrás de console, que sustituye alguna plantilla. Sin autodescubrimiento.
    "django.contrib.admin.apps.SimpleAdminConfig",
]

MIDDLEWARE = [
    "core.middleware.ProxyHeadersMiddleware",
    "core.middleware.RequestLogMiddleware",
    "core.middleware.HostMiddleware",
    "core.middleware.InternalAddressMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Antes de la sesión: sin inicializar no hay nada que consultar.
    "installation.middleware.InstallationMiddleware",
    "core.middleware.SessionMiddleware",
    "core.middleware.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.SecondFactorMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.theme.context",
                "oidc.branding.context",
                "console.context.console",
            ],
            # Las piezas de interfaz, en toda plantilla sin cargarlas.
            "builtins": ["core.templatetags.ui"],
        },
    }
]

STATIC_URL = "/static/"
# Sirve los estáticos de los paquetes instalados, sin un paso de recopilación.
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = False

# HTTPS lo decide la URL configurada, no la petición. ``__Host-`` impide que otro
# subdominio escriba la cookie, y solo existe con Secure.
_https = (KRONIAM.public_url or "").startswith("https://")
_prefix = "__Host-" if _https else ""
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = _https
SESSION_COOKIE_NAME = f"{_prefix}kroniam_session"
CSRF_COOKIE_NAME = f"{_prefix}kroniam_csrf"
THEME_COOKIE_NAME = f"{_prefix}kroniam_theme"
ENTRY_COOKIE_NAME = f"{_prefix}kroniam_entry"
CSRF_COOKIE_HTTPONLY = True
# Un año sin volver a HTTP, solo en este host. En la propia máquina no: el navegador lo guarda
# por nombre, sin mirar el puerto, y dejaría de abrir lo demás que haya en ``localhost``.
SECURE_HSTS_SECONDS = 365 * 24 * 60 * 60 if _https and "localhost" not in ALLOWED_HOSTS else 0
CSRF_TRUSTED_ORIGINS = [KRONIAM.public_url] if KRONIAM.public_url else []
X_FRAME_OPTIONS = "DENY"

# 14 días sin actividad: cada petición renueva el plazo. La consola pide otra vez la
# contraseña mucho antes (``accounts.confirmation``).
SESSION_COOKIE_AGE = 14 * 24 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True
LOGIN_URL = "login"
MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"

DATABASES = {"default": KRONIAM.database}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

# Argon2id con los parámetros de Django, por encima del mínimo de OWASP. Sin
# alternativas: no hay contraseñas antiguas que leer. El segundo es solo de los secretos
# de cliente; las contraseñas se guardan siempre con el primero.
PASSWORD_HASHERS = [
    "accounts.hashers.BoundedArgon2Hasher",
    "applications.hashers.ClientSecretHasher",
]

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*"]
MFA_ADAPTER = "accounts.allauth.SecondFactorAdapter"
# Un paso antes y después: el reloj del teléfono puede ir algo desviado.
MFA_TOTP_TOLERANCE = 1
# Un correo que coincide nunca vincula ni deja entrar.
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_ADAPTER = "social_access.adapter.SocialAccessAdapter"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 15},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "display_name")},
    },
]

# Una vez migrada la base, estos dos nombres no se pueden cambiar.
OAUTH2_PROVIDER_APPLICATION_MODEL = "applications.Client"
OAUTH2_PROVIDER_GRANT_MODEL = "oidc.AuthorizationCode"
# Los de DOT, sin cambiar: los nombra para que otro modelo pueda apuntarles.
OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL = "oauth2_provider.AccessToken"  # noqa: S105 - un modelo
OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL = "oauth2_provider.RefreshToken"  # noqa: S105 - un modelo
OAUTH2_PROVIDER = ProviderSettings(OAUTH2_PROVIDER_VALUES)

LOGGING = logging_config(KRONIAM.log_level)

LANGUAGE_CODE = "es"
# Los mensajes de DRF, sin instalar su aplicación: publicaría los estáticos de su explorador.
# Los de Django van delante: si ambos traducen lo mismo, vale el suyo.
LOCALE_PATHS = [
    Path(folder, "locale")
    for package in ("django.conf", "rest_framework")
    if (spec := find_spec(package))
    for folder in spec.submodule_search_locations or ()
]
TIME_ZONE = "UTC"
USE_TZ = True

# Lo que no se diga aquí, se niega: sin permiso declarado no responde ninguna vista.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["api.access.CallerAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["api.access.HasDeclaredAccess"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["api.parsers.SmallJsonParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "api.errors.handle",
}
SPECTACULAR_SETTINGS = {
    # Los textos y lo de OAuth 2.0 los añade ``api.schema``.
    "TITLE": "API de KronIAM",
    # La del contrato, no la de KronIAM.
    "VERSION": "1.2.0",
    "OAS_VERSION": "3.1.0",
    "SCHEMA_PATH_PREFIX": "/api/v1",
    # En el orden de ``api.urls``, que es el de uso.
    "SORT_OPERATIONS": False,
    # El de personas conserva el nombre que ya tenía en el esquema publicado.
    "ENUM_NAME_OVERRIDES": {
        "StatusEnum": "accounts.models.User.Status",
        "MemberStatusEnum": ["active", "invited", "suspended"],
        "OrganizationStatusEnum": "organizations.models.Organization.Status",
        "ApplicationStatusEnum": "applications.models.Application.Status",
        "AccessStatusEnum": "api.entering.STATUSES",
        "KindEnum": "applications.models.Client.Kind",
        "MachineKindEnum": "api.clients.MACHINE_KINDS",
        "PermissionsEnum": "api.fields.PERMISSIONS",
        "MachinePermissionEnum": "applications.models.ClientPermission.Code",
    },
}
