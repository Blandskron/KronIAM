import hashlib
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from oauth2_provider.models import AccessToken, RefreshToken
from oauth2_provider.oauth2_validators import OAuth2Validator, validate_resource_as_url_prefix
from oauthlib.oauth2.rfc6749 import errors

from accounts.models import User
from applications import permissions, roles
from applications.models import Client
from applications.services import can_use_in
from applications.uris import canonical
from audit.services import ANONYMOUS, Outcome, record
from installation.services import public_url
from oidc.models import AuthorizationCode, TokenOrganization, access_of
from organizations.models import Organization

# ``acr``: cuántos factores se dieron al entrar.
ONE_FACTOR, TWO_FACTORS = "1", "2"


class Validator(OAuth2Validator):  # type: ignore[misc]
    """Lo que DOT no comprueba y KronIAM exige."""

    oidc_claim_scope: dict[str, str] = {  # noqa: RUF012 - así lo declara DOT
        "sub": "openid",
        "name": "profile",
        "email": "email",
        "email_verified": "email",
        "roles": "roles",
        "organization": "openid",
    }

    def get_additional_claims(self) -> dict[str, Callable[[Any], Any]]:
        return {
            "name": lambda request: request.user.display_name,
            "email": lambda request: request.user.email,
            "email_verified": lambda request: request.user.email_verified_at is not None or None,
            "roles": lambda request: roles_of(request.user, request.client, request.organization),
            "organization": lambda request: str(request.organization.pk),
        }

    def get_oidc_claims(self, token: Any, token_handler: Any, request: Any) -> dict[str, Any]:
        """``email_verified`` solo aparece cuando es cierto: hay aplicaciones que rechazan un
        ``false`` y no un correo del que no se dice nada."""
        claims: dict[str, Any] = super().get_oidc_claims(token, token_handler, request)
        return {name: value for name, value in claims.items() if value is not None}

    def get_userinfo_claims(self, request: Any) -> dict[str, Any]:
        """Con ``permissions``, que no va en el ID token: pueden ser muchos, y al salir el ID
        token vuelve en una dirección, que tiene un largo máximo."""
        claims: dict[str, Any] = super().get_userinfo_claims(request)
        if "roles" in claims:
            application = request.client.application
            claims["permissions"] = permissions.given_by(application, claims["roles"])
        return claims

    def _load_application(self, client_id: str, request: Any) -> Any:
        """PostgreSQL no admite el carácter nulo ni para buscar."""
        return None if "\0" in (client_id or "") else super()._load_application(client_id, request)

    def _extract_basic_auth(self, request: Any) -> str | None:
        """Lo que no es ASCII no es base64, y DOT falla en vez de rechazarlo."""
        found: str | None = super()._extract_basic_auth(request)
        return found if found and found.isascii() else None

    def _authenticate_basic_auth(self, request: Any) -> bool:
        return _with_either_secret(super()._authenticate_basic_auth, request)

    def _authenticate_request_body(self, request: Any) -> bool:
        return _with_either_secret(super()._authenticate_request_body, request)

    # El estado de la sesión lo mira ``oidc.views.authorize``, que sí la tiene.

    def validate_silent_login(self, request: Any) -> bool:
        return True

    def validate_silent_authorization(self, request: Any) -> bool:
        return True

    def get_default_redirect_uri(self, client_id: str, request: Any, *a: Any, **k: Any) -> None:
        """El retorno se escribe siempre, aunque solo haya uno registrado."""

    def _create_authorization_code(self, request: Any, code: Any, expires: Any = None) -> Any:
        grant = super()._create_authorization_code(request, code, expires)
        AuthorizationCode.objects.filter(pk=grant.pk).update(
            auth_time=request.auth_time, amr=" ".join(request.amr)
        )
        # La eligió la persona en ``oidc.views.authorize``, entre las que sirven.
        TokenOrganization.objects.create(
            code=grant,
            organization=request.organization,
            authenticated_at=request.auth_time,
            second_factor="mfa" in request.amr,
        )
        return grant

    def validate_code(self, client_id: str, code: str, client: Any, request: Any, *a: Any) -> bool:
        """También la persona debe seguir pudiendo entrar: pudo cambiar desde que lo pidió."""
        grant = AuthorizationCode.objects.filter(code=code, application=client).first()
        if grant is not None and grant.used_at is not None:
            # Alguien más lo tiene: lo que se emitió con él deja de valer (RFC 6749, 4.1.2).
            _record_replay(grant, grant.family, "code")
            RefreshToken.revoke_family(grant.family)
            return False
        valid = super().validate_code(client_id, code, client, request, *a)
        _remember(request, grant)
        if not (valid and _may_continue(request)):
            return False
        request.auth_time = grant.auth_time if grant else None
        request.amr = grant.amr.split() if grant else []
        return True

    def invalidate_authorization_code(self, client_id: str, code: str, request: Any) -> None:
        """Se marca en vez de borrarse, para reconocerlo si vuelve. La limpieza lo borra."""
        AuthorizationCode.objects.filter(code=code, application=request.client).update(
            used_at=timezone.now(), family=vars(request).get("family")
        )

    def validate_refresh_token(self, token: str, client: Any, request: Any, *a: Any) -> bool:
        # Antes de ``super``, que revoca la familia si ya se había usado.
        with transaction.atomic():
            known = (
                RefreshToken.objects.filter(token_checksum=_checksum(token))
                .order_by(F("revoked").desc(nulls_first=True))
                .first()
            )
            if known is not None and known.revoked is not None:
                _record_replay(known, known.token_family, "refresh")
            valid = super().validate_refresh_token(token, client, request, *a)
        if not valid:
            return False
        _remember(request, request.refresh_token_instance)
        return _may_continue(request)

    def validate_bearer_token(self, token: str, scopes: Any, request: Any) -> bool:
        if not super().validate_bearer_token(token, scopes, request):
            return False
        _remember(request, request.access_token)
        return _may_continue(request)

    def _check_and_set_request_resource(self, request: Any) -> None:
        """Solo el recurso de la propia aplicación (RFC 8707). Sin él, no tiene audiencia.

        Lo de una API vale siempre y solo para KronIAM, lo pida o no. Un servicio, un agente
        y quien entra en un servidor MCP tienen que pedirlo (ADR-27), también si es KronIAM
        (ADR-32).
        """
        client = request.client
        asked = [value for name, value in request.decoded_body or [] if name == "resource"]
        # DOT compara letra a letra: se le da ya como está registrado.
        request.resource = as_registered([value for value in asked if value.strip()], client)
        try:
            super()._check_and_set_request_resource(request)
        except ValueError:
            # Ni siquiera se puede leer como dirección.
            raise target_error(request=request) from None
        if not set(request.resource) <= audiences(client):
            raise target_error(request=request)
        if client.kind == Client.Kind.API:
            request.resource = sorted(audiences(client))
        elif not request.resource and must_ask_resource(client):
            raise target_error("resource is required.", request=request)

    def get_default_scopes(self, client_id: str, request: Any, *a: Any, **k: Any) -> Any:
        if request.grant_type == "client_credentials":
            return []
        return super().get_default_scopes(client_id, request, *a, **k)

    def validate_scopes(
        self, client_id: str, scopes: Any, client: Any, request: Any, *a: Any, **k: Any
    ) -> bool:
        """Sin una persona no hay alcances: lo que puede hacer en KronIAM lo da cada organización
        (T5-08, ADR-32), y en la API de su aplicación, sus roles."""
        if request.grant_type == "client_credentials":
            return not scopes
        return bool(super().validate_scopes(client_id, scopes, client, request, *a, **k))

    @transaction.atomic
    def save_bearer_token(self, token: Any, request: Any, *args: Any, **kwargs: Any) -> None:
        # De dos renovaciones a la vez, la segunda espera aquí y ve que ya se usó.
        used = vars(request).get("refresh_token_instance")
        if used and RefreshToken.objects.select_for_update().get(pk=used.pk).revoked:
            raise errors.InvalidGrantError(request=request)
        if request.client.is_machine:
            _still_the_same(request)
        super().save_bearer_token(token, request, *args, **kwargs)
        if request.grant_type == "authorization_code" and (value := token.get("refresh_token")):
            issued = RefreshToken.objects.filter(token_checksum=_checksum(value))
            request.family = issued.values_list("token_family", flat=True).first()
        if access := vars(request).get("access"):
            _link(token, access)

    def get_id_token_dictionary(self, token: Any, token_handler: Any, request: Any) -> Any:
        claims, expires = super().get_id_token_dictionary(token, token_handler, request)
        # DOT usa el último acceso de la persona, que pudo ser en otro navegador.
        claims["auth_time"] = int(request.auth_time.timestamp())
        if request.amr:
            claims["amr"] = request.amr
        claims["acr"] = TWO_FACTORS if "mfa" in request.amr else ONE_FACTOR
        return claims, expires


def _with_either_secret(check: Callable[[Any], bool], request: Any) -> bool:
    """También vale el secreto anterior de un cliente, dentro del plazo que se le dio."""
    if check(request):
        return True
    client = request.client
    if not isinstance(client, Client) or not client.previous_secret_works:
        return False
    # DOT compara con el del cliente que lleva la petición, que no se guarda.
    current, client.client_secret = client.client_secret, client.previous_secret
    try:
        return check(request)
    finally:
        client.client_secret = current


def audiences(client: Client) -> set[str]:
    """La API de su aplicación, o la de KronIAM si es una API o un servicio o agente que lo
    administra. Nunca las dos: un token copiado abre una sola cosa."""
    if client.kind == Client.Kind.API or client.manages_kroniam:
        return {api_audience()}
    resource = client.application.resource
    return {resource} if resource else set()


def as_registered(asked: list[str], client: Client) -> list[str]:
    """Los recursos pedidos, escritos como en el registro si son el mismo."""
    known = {canonical(value): value for value in audiences(client)}
    return [known.get(canonical(value), value) for value in asked]


def must_ask_resource(client: Client) -> bool:
    return client.is_machine or (client.signs_in and client.application.requires_resource)


def api_audience() -> str:
    """La audiencia de la API de KronIAM. Es siempre la pública, también por la interna."""
    return f"{public_url()}/api/v1/"


def api_metadata_url() -> str:
    """Dónde dice esa API quién emite sus tokens (RFC 9728, 3.1)."""
    return f"{public_url()}/.well-known/oauth-protected-resource/api/v1/"


def roles_of(user: User, client: Client, organization: Organization) -> list[str]:
    """Los de la aplicación del cliente, en la organización elegida al entrar."""
    return roles.codes(user, client.application, organization)


def _remember(request: Any, target: Any) -> None:
    """Deja en la petición el acceso del que sale, y su organización."""
    request.access = access_of(target)
    request.organization = request.access.organization if request.access else None


def _link(token: dict[str, Any], source: TokenOrganization) -> None:
    """Los tokens recién emitidos heredan el acceso del código o de la renovación."""

    def inherit(access: Any = None, refresh: Any = None) -> None:
        TokenOrganization.objects.create(
            organization=source.organization,
            authenticated_at=source.authenticated_at,
            second_factor=source.second_factor,
            access_token=access,
            refresh_token=refresh,
        )

    access = AccessToken.objects.filter(token_checksum=_checksum(token["access_token"])).first()
    if access is not None:
        inherit(access=access)
    if value := token.get("refresh_token"):
        refresh = RefreshToken.objects.filter(token_checksum=_checksum(value)).first()
        if refresh is not None:
            inherit(refresh=refresh)


def userinfo_too(request_uri: str, audience: Iterable[str]) -> bool:
    """Un token para la API de una aplicación sirve también en ``userinfo``.

    Su audiencia solo puede ser la de la propia aplicación, que ya recibió esos datos al
    entrar: ``userinfo`` no le dice nada nuevo.
    """
    path = urlsplit(request_uri).path
    return path == "/oauth/userinfo" or validate_resource_as_url_prefix(request_uri, audience)


def target_error(
    description: str = "Only the resource of the application is allowed.", **kwargs: Any
) -> errors.OAuth2Error:
    return errors.CustomOAuth2Error("invalid_target", description, **kwargs)


def _still_the_same(request: Any) -> None:
    """Quien cambia el secreto o lo desactiva borra lo emitido: nada puede salir después.

    Con el turno del cliente: si el cambio va delante, aquí ya se ve; si va detrás, borra
    también este token.
    """
    current = Client.objects.select_for_update(of=("self",)).get(pk=request.client.pk)
    known: set[str] = request.client.secret_hashes
    if not known <= current.secret_hashes or not current.is_usable(request):
        raise errors.InvalidClientError(request=request)


def _record_replay(used: Any, family: Any, kind: str) -> None:
    """Anota que volvió algo de un solo uso mientras lo que salió de él aún valía.

    Es la señal de que alguien lo copió. Solo la primera vez: después la familia ya está
    revocada, así que repetirlo no llena la auditoría.
    """
    if not (family and RefreshToken.objects.filter(token_family=family, revoked=None).exists()):
        return
    application = used.application.application
    record(
        "token.replayed",
        actor=ANONYMOUS,
        outcome=Outcome.DENIED,
        subject_id=used.user_id,
        target=("application", application.pk),
        organization_id=application.organization_id,
        metadata={"client_id": used.application.client_id, "kind": kind},
    )


def _checksum(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _may_continue(request: Any) -> bool:
    """La persona sigue pudiendo usar la aplicación por la organización elegida al entrar, y
    su acceso cumple las políticas de ahora.

    Lo emitido sin organización elegida, antes de T5-07, deja de valer.
    """
    user, access = request.user, vars(request).get("access")
    return (
        isinstance(user, User)
        and access is not None
        and access.admitted
        and can_use_in(user, request.client.application, access.organization)
    )
