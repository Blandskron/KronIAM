"""JWT authentication bound to server-side session state.

Simple JWT only validates signature, expiry and token type. Access tokens issued
by this service carry ``session_id``; this authenticator also rejects them once
the session is revoked/expired/compromised (logout, logout-all, password change,
refresh reuse) or when a fast revocation marker exists in Redis, so this service
enforces the same revocation guarantees as operational and agent.
"""

from django.conf import settings
from django.utils import timezone
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.exceptions import InvalidToken, TokenBackendError, TokenBackendExpiredToken
from django.utils.translation import gettext_lazy as _
import jwt
from jwt import ExpiredSignatureError, InvalidAlgorithmError, InvalidTokenError

from apps.sessions.models import UserSession
from apps.sessions.revocation import is_token_revoked


class SessionBoundJWTAuthentication(JWTAuthentication):
    def get_validated_token(self, raw_token):
        validated = super().get_validated_token(raw_token)
        session_id = validated.get("session_id")
        if session_id is not None:
            try:
                session_pk = int(session_id)
            except (TypeError, ValueError):
                raise InvalidToken({"detail": "Token session is invalid.", "code": "token_not_valid"}) from None
            active = UserSession.objects.filter(
                pk=session_pk,
                user_id=validated.get("user_id"),
                status=UserSession.Status.ACTIVE,
                expires_at__gt=timezone.now(),
            ).exists()
            if not active:
                raise InvalidToken({"detail": "Token session is no longer active.", "code": "token_not_valid"})
        if is_token_revoked(validated.payload):
            raise InvalidToken({"detail": "Token has been revoked.", "code": "token_not_valid"})
        return validated


class TransitionalTokenBackend(TokenBackend):
    """Emits the configured issuer/audience but also accepts the pre-rename ones.

    Encoding is untouched (single ``iss``/``aud``); decoding accepts
    ``JWT_LEGACY_ISSUERS`` / ``JWT_LEGACY_AUDIENCES`` so refresh tokens minted
    before the rename stay valid until they expire.
    """

    def decode(self, token, verify=True):
        issuers = _accepted(self.issuer, getattr(settings, "JWT_LEGACY_ISSUERS", []))
        audiences = _accepted(self.audience, getattr(settings, "JWT_LEGACY_AUDIENCES", []))
        try:
            return jwt.decode(
                token,
                self.get_verifying_key(token),
                algorithms=[self.algorithm],
                audience=audiences,
                issuer=issuers,
                leeway=self.get_leeway(),
                options={"verify_aud": audiences is not None, "verify_signature": verify},
            )
        except InvalidAlgorithmError as exc:
            raise TokenBackendError(_("Invalid algorithm specified")) from exc
        except ExpiredSignatureError as exc:
            raise TokenBackendExpiredToken(_("Token is expired")) from exc
        except InvalidTokenError as exc:
            raise TokenBackendError(_("Token is invalid")) from exc


def _accepted(current, legacy):
    if current is None:
        return None
    values = [current] if isinstance(current, str) else list(current)
    values.extend(value for value in legacy if value and value not in values)
    return values if len(values) > 1 else values[0]


def install_transitional_token_backend():
    from rest_framework_simplejwt import state
    from rest_framework_simplejwt.settings import api_settings

    state.token_backend = TransitionalTokenBackend(
        api_settings.ALGORITHM,
        api_settings.SIGNING_KEY,
        api_settings.VERIFYING_KEY,
        api_settings.AUDIENCE,
        api_settings.ISSUER,
        api_settings.JWK_URL,
        api_settings.LEEWAY,
        api_settings.JSON_ENCODER,
    )
