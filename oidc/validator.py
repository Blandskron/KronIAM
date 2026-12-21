from collections.abc import Callable
from typing import Any

from oauth2_provider.oauth2_validators import OAuth2Validator
from oauthlib.oauth2.rfc6749 import errors

from accounts.models import User
from applications.services import can_enter
from oidc.models import AuthorizationCode


class Validator(OAuth2Validator):  # type: ignore[misc]
    """Lo que DOT no comprueba y KronIAM exige."""

    oidc_claim_scope: dict[str, str] = {  # noqa: RUF012 - así lo declara DOT
        "sub": "openid",
        "name": "profile",
        "email": "email",
    }

    def get_additional_claims(self) -> dict[str, Callable[[Any], str]]:
        return {
            "name": lambda request: request.user.display_name,
            "email": lambda request: request.user.email,
        }

    def _load_application(self, client_id: str, request: Any) -> Any:
        """PostgreSQL no admite el carácter nulo ni para buscar."""
        return None if "\0" in (client_id or "") else super()._load_application(client_id, request)

    # El estado de la sesión lo mira ``oidc.views.authorize``, que sí la tiene.

    def validate_silent_login(self, request: Any) -> bool:
        return True

    def validate_silent_authorization(self, request: Any) -> bool:
        return True

    def get_default_redirect_uri(self, client_id: str, request: Any, *a: Any, **k: Any) -> None:
        """El retorno se escribe siempre, aunque solo haya uno registrado."""

    def _create_authorization_code(self, request: Any, code: Any, expires: Any = None) -> Any:
        grant = super()._create_authorization_code(request, code, expires)
        AuthorizationCode.objects.filter(pk=grant.pk).update(auth_time=request.auth_time)
        return grant

    def validate_code(self, client_id: str, code: str, client: Any, request: Any, *a: Any) -> bool:
        """También la persona debe seguir pudiendo entrar: pudo cambiar desde que lo pidió."""
        valid = super().validate_code(client_id, code, client, request, *a)
        if not (valid and _may_continue(request)):
            return False
        grant = AuthorizationCode.objects.get(code=code, application=client)
        request.auth_time = grant.auth_time
        return True

    def validate_bearer_token(self, token: str, scopes: Any, request: Any) -> bool:
        return super().validate_bearer_token(token, scopes, request) and _may_continue(request)

    def save_bearer_token(self, token: Any, request: Any, *args: Any, **kwargs: Any) -> None:
        if request.resource:
            raise target_error(request=request)
        super().save_bearer_token(token, request, *args, **kwargs)

    def get_id_token_dictionary(self, token: Any, token_handler: Any, request: Any) -> Any:
        claims, expires = super().get_id_token_dictionary(token, token_handler, request)
        # DOT usa el último acceso de la persona, que pudo ser en otro navegador.
        claims["auth_time"] = int(request.auth_time.timestamp())
        return claims, expires


def target_error(**kwargs: Any) -> errors.OAuth2Error:
    """Hasta que existan las audiencias (T3-05), un token solo sirve para ``userinfo``."""
    return errors.CustomOAuth2Error("invalid_target", "No resource is available yet.", **kwargs)


def _may_continue(request: Any) -> bool:
    user = request.user
    return isinstance(user, User) and can_enter(user, request.client.application)
