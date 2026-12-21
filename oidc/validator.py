import hashlib
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone
from oauth2_provider.models import RefreshToken
from oauth2_provider.oauth2_validators import OAuth2Validator, validate_resource_as_url_prefix
from oauthlib.oauth2.rfc6749 import errors

from accounts.models import User
from applications import roles
from applications.models import Client
from applications.services import access_organization, can_enter
from oidc.models import AuthorizationCode


class Validator(OAuth2Validator):  # type: ignore[misc]
    """Lo que DOT no comprueba y KronIAM exige."""

    oidc_claim_scope: dict[str, str] = {  # noqa: RUF012 - así lo declara DOT
        "sub": "openid",
        "name": "profile",
        "email": "email",
        "roles": "roles",
    }

    def get_additional_claims(self) -> dict[str, Callable[[Any], Any]]:
        return {
            "name": lambda request: request.user.display_name,
            "email": lambda request: request.user.email,
            "roles": lambda request: roles_of(request.user, request.client),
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
        grant = AuthorizationCode.objects.filter(code=code, application=client).first()
        if grant is not None and grant.used_at is not None:
            # Alguien más lo tiene: lo que se emitió con él deja de valer (RFC 6749, 4.1.2).
            RefreshToken.revoke_family(grant.family)
            return False
        valid = super().validate_code(client_id, code, client, request, *a)
        if not (valid and _may_continue(request)):
            return False
        request.auth_time = grant.auth_time if grant else None
        return True

    def invalidate_authorization_code(self, client_id: str, code: str, request: Any) -> None:
        """Se marca en vez de borrarse, para reconocerlo si vuelve. La limpieza lo borra."""
        AuthorizationCode.objects.filter(code=code, application=request.client).update(
            used_at=timezone.now(), family=vars(request).get("family")
        )

    def validate_refresh_token(self, token: str, client: Any, request: Any, *a: Any) -> bool:
        return super().validate_refresh_token(token, client, request, *a) and _may_continue(request)

    def validate_bearer_token(self, token: str, scopes: Any, request: Any) -> bool:
        return super().validate_bearer_token(token, scopes, request) and _may_continue(request)

    def _check_and_set_request_resource(self, request: Any) -> None:
        """Solo el recurso de la propia aplicación (RFC 8707). Sin él, no tiene audiencia."""
        super()._check_and_set_request_resource(request)
        if not set(request.resource) <= audiences(request.client):
            raise target_error(request=request)

    @transaction.atomic
    def save_bearer_token(self, token: Any, request: Any, *args: Any, **kwargs: Any) -> None:
        # De dos renovaciones a la vez, la segunda espera aquí y ve que ya se usó.
        used = vars(request).get("refresh_token_instance")
        if used and RefreshToken.objects.select_for_update().get(pk=used.pk).revoked:
            raise errors.InvalidGrantError(request=request)
        super().save_bearer_token(token, request, *args, **kwargs)
        if request.grant_type == "authorization_code" and (value := token.get("refresh_token")):
            issued = RefreshToken.objects.filter(token_checksum=_checksum(value))
            request.family = issued.values_list("token_family", flat=True).first()

    def get_id_token_dictionary(self, token: Any, token_handler: Any, request: Any) -> Any:
        claims, expires = super().get_id_token_dictionary(token, token_handler, request)
        # DOT usa el último acceso de la persona, que pudo ser en otro navegador.
        claims["auth_time"] = int(request.auth_time.timestamp())
        return claims, expires


def audiences(client: Client) -> set[str]:
    resource = client.application.resource
    return {resource} if resource else set()


def roles_of(user: User, client: Client) -> list[str]:
    """Los de la aplicación del cliente, en la organización por la que entra."""
    application = client.application
    organization = access_organization(user, application)
    return roles.codes(user, application, organization) if organization else []


def userinfo_too(request_uri: str, audience: Iterable[str]) -> bool:
    """Un token para la API de una aplicación sirve también en ``userinfo``.

    Su audiencia solo puede ser la de la propia aplicación, que ya recibió esos datos al
    entrar: ``userinfo`` no le dice nada nuevo.
    """
    path = urlsplit(request_uri).path
    return path == "/oauth/userinfo" or validate_resource_as_url_prefix(request_uri, audience)


def target_error(**kwargs: Any) -> errors.OAuth2Error:
    return errors.CustomOAuth2Error(
        "invalid_target", "Only the resource of the application is allowed.", **kwargs
    )


def _checksum(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _may_continue(request: Any) -> bool:
    user = request.user
    return isinstance(user, User) and can_enter(user, request.client.application)
