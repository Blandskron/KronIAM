"""Lo que falta a DOT para el diseño, hecho sin bifurcarlo: heredando sus clases."""

import re
from urllib.parse import quote

from django.db import transaction
from django.http import JsonResponse
from oauth2_provider import views
from oauth2_provider.exceptions import OAuthToolkitError
from oauth2_provider.models import get_refresh_token_model
from oauth2_provider.oauth2_backends import OAuthLibCore
from oauth2_provider.oauth2_validators import OAuth2Validator
from oauth2_provider.settings import oauth2_settings
from oauthlib.common import Request
from oauthlib.oauth2.rfc6749 import errors

from dot.models import Client


def target_error(**kwargs):
    return errors.CustomOAuth2Error("invalid_target", "Recurso no registrado.", **kwargs)


class Validator(OAuth2Validator):
    oidc_claim_scope = {"sub": "openid", "email": "email"}  # noqa: RUF012

    def get_additional_claims(self):
        return {"email": lambda request: request.user.email}

    def validate_code(self, client_id, code, client, request, *args, **kwargs):
        valid = super().validate_code(client_id, code, client, request, *args, **kwargs)
        return valid and request.user.is_active

    def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
        valid = super().validate_refresh_token(refresh_token, client, request, *args, **kwargs)
        return valid and request.user.is_active

    def validate_bearer_token(self, token, scopes, request):
        valid = super().validate_bearer_token(token, scopes, request)
        return valid and (request.user is None or request.user.is_active)

    @transaction.atomic
    def save_bearer_token(self, token, request, *args, **kwargs):
        if used := vars(request).get("refresh_token_instance"):
            # Quien llega segundo espera aquí y ve que la renovación ya se usó.
            if get_refresh_token_model().objects.select_for_update().get(pk=used.pk).revoked:
                raise errors.InvalidGrantError(request=request)
        elif request.grant_type == "client_credentials":
            wanted = [value for key, value in request.decoded_body if key == "resource"]
            if not wanted or not set(wanted) <= set(request.client.resources):
                raise target_error(request=request)
        super().save_bearer_token(token, request, *args, **kwargs)


class AuthorizationView(views.AuthorizationView):
    def create_authorization_response(self, request, scopes, credentials, allow):
        """Por aquí pasan el permiso concedido y el omitido: el recurso queda siempre fijado."""
        registered = Client.objects.get(client_id=credentials["client_id"]).resources
        wanted = credentials.get("resource")
        if allow and (not wanted or not set(wanted) <= set(registered)):
            error = target_error(state=credentials.get("state"))
            raise OAuthToolkitError(error=error, redirect_uri=credentials["redirect_uri"])
        return super().create_authorization_response(request, scopes, credentials, allow)

    def redirect(self, redirect_to, application):
        """RFC 9207 pide ``iss`` también en las respuestas de error."""
        if not re.search("[?&#]iss=", redirect_to):
            redirect_to += f"&iss={quote(oauth2_settings.OIDC_ISS_ENDPOINT, safe='')}"
        return super().redirect(redirect_to, application)


class TokenView(views.TokenView):
    def post(self, request, *args, **kwargs):
        """Los errores que surgen al guardar salen de DOT como HTML."""
        response = super().post(request, *args, **kwargs)
        response["Content-Type"] = "application/json"
        response["Cache-Control"] = "no-store"
        return response


class Core(OAuthLibCore):
    def authenticate_client(self, request):
        """Guarda quién pregunta: la vista de DOT solo sabe que alguien se identificó."""
        oauth_request = Request(*self._extract_params(request))
        valid = self.server.request_validator.authenticate_client(oauth_request)
        request.caller = oauth_request.client if valid else None
        return valid


class IntrospectView(views.IntrospectTokenView):
    """Un cliente solo ve los tokens dirigidos a sus recursos, con ``sub`` y sin el correo."""

    oauthlib_backend_class = Core
    http_method_names = ["post"]  # noqa: RUF012

    def post(self, request, *args, **kwargs):
        caller = getattr(request, "caller", None)
        value = request.POST.get("token", "")
        token = self.get_validator_class()()._load_access_token(value)
        if not (
            caller
            and token
            and token.is_valid()
            and token.application.is_usable(request)
            and (token.user is None or token.user.is_active)
            and set(token.resource) & set(caller.resources)
        ):
            return JsonResponse({"active": False})
        return JsonResponse(
            {
                "active": True,
                "iss": oauth2_settings.OIDC_ISS_ENDPOINT,
                "sub": str(token.user_id or token.application.client_id),
                "aud": token.resource,
                "client_id": token.application.client_id,
                "scope": token.scope,
                "exp": int(token.expires.timestamp()),
            }
        )
