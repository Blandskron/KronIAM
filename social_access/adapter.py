from functools import partial

import requests
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings

from core import outbound

# Direcciones fijas en el código. Todo lo demás lo elige quien configura.
KNOWN = (
    *("oauth2.googleapis.com", "login.microsoftonline.com"),
    *("github.com", "api.github.com"),
)


class SocialAccessAdapter(DefaultSocialAccountAdapter):  # type: ignore[misc]
    """Con qué salen las peticiones que hacen las piezas de allauth."""

    def get_requests_session(self) -> requests.Session:
        session = outbound.session(settings.KRONIAM.private_providers, KNOWN)
        session.request = partial(session.request, timeout=outbound.TIMEOUT)  # type: ignore[method-assign]
        return session
