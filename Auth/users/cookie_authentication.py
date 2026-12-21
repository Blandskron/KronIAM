"""Autenticación de Auth con la cookie HttpOnly de acceso.

El login por cookie (`/api/users/session/login/`) deja el access token en
`bd_access_token`, que el navegador no puede leer. Esta clase permite que Auth
reconozca esa cookie cuando la petición no trae `Authorization`, de modo que
`/api/users/me/` y `/api/users/session/logout/` funcionen en modo cookie.

- Si la petición trae `Authorization`, la clase no interviene y el flujo Bearer
  sigue igual (lo resuelve `JWTAuthentication`).
- Una cookie vencida, revocada o mal formada no corta la petición: se trata
  como anónima y la vista decide (401 si exige autenticación). Así una cookie
  vieja no bloquea el login ni la renovación.
- En métodos no seguros se exige CSRF con la misma verificación que usa
  `SessionAuthentication`: la cabecera `X-CSRFToken` debe corresponder a la
  cookie `csrftoken` y el `Origin`, si viene, debe ser de confianza.
"""

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken

from .cookie_names import ACCESS_COOKIE_NAME


class CookieJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        if self.get_header(request) is not None:
            return None

        raw_token = request.COOKIES.get(ACCESS_COOKIE_NAME)
        if not raw_token:
            return None

        try:
            validated_token = self.get_validated_token(raw_token.encode("utf-8"))
            user = self.get_user(validated_token)
        except (InvalidToken, AuthenticationFailed):
            return None

        SessionAuthentication().enforce_csrf(request)
        return user, validated_token


class CookieJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "users.cookie_authentication.CookieJWTAuthentication"
    name = "accessCookieAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "cookie",
            "name": ACCESS_COOKIE_NAME,
            "description": (
                "Access token HttpOnly emitido por /api/users/session/login/. "
                "Los métodos no seguros exigen la cabecera X-CSRFToken."
            ),
        }
