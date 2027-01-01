"""La cuenta de quien ha entrado: la misma que KronIAM enseña en ``/account/``."""

import json
from typing import Any
from uuid import UUID

from django.contrib import auth
from django.http import Http404
from drf_spectacular.utils import OpenApiResponse
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from account_portal.personal_data import export
from accounts import second_factor, services
from accounts.second_factor import WrongCodeError
from accounts.services import InvalidLinkError, TooManyLoginsError, WrongPasswordError
from accounts.sessions import device, open_sessions
from api.access import require_policies
from api.base import ApiView, listed, require_capability
from api.entering import (
    AccessSerializer,
    CodeBody,
    CredentialBody,
    OptionsSerializer,
    TokenBody,
    checked,
    state,
)
from api.errors import AlreadyEnabled, NoSecondFactor
from api.external import RETURN, DestinationSerializer, ProviderUnavailable, ReturnBody, begin
from api.fields import Email, Password, Query, Strict
from api.operations import operation
from api.organizations import OrganizationNameSerializer
from api.rules import Effect, Recent, Risk
from applications import permissions, roles
from applications.services import access_organizations, called
from authorization import people
from authorization.catalog import Permission
from authorization.people import LastOwnerError
from authorization.services import is_allowed
from capabilities.catalog import PASSKEYS, PROVIDERS
from capabilities.email import EMAIL
from core.access import SESSION
from email_access import services as email_access
from oidc.services import grants, revoke_consent
from organizations.models import Membership, Organization
from passkeys import services as passkeys
from passkeys.services import InvalidPasskeyError, LastWayInError, TooManyPasskeysError
from social_access import services as social_access
from social_access.services import LastWayInError as LastProviderError

TAG = "Mi cuenta"


class MeSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(help_text="Es el `sub` de sus tokens. No cambia nunca.")
    email = serializers.EmailField()
    display_name = serializers.CharField(help_text="Vacío si no se ha indicado.")
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=[p.value for p in Permission]),
        help_text=(
            "Permisos sobre toda la instancia. Los de cada organización, en "
            "`getOrganization`; los de una aplicación, en `getMyAccess`."
        ),
    )
    email_verified = serializers.BooleanField()
    has_password = serializers.BooleanField(
        help_text="`false` si solo entra con una passkey, un proveedor o un código."
    )
    second_factor = serializers.BooleanField()
    recovery_codes_left = serializers.IntegerField(help_text="Los que quedan sin usar.")
    organizations = OrganizationNameSerializer(
        many=True, help_text="Las activas de las que es miembro activo, de más a menos antigua."
    )


class NameBody(Strict):
    display_name = serializers.CharField(max_length=150, allow_blank=True)


def _me(view: ApiView) -> Response:
    user = view.actor
    mine = Organization.objects.filter(
        status=Organization.Status.ACTIVE,
        memberships__user=user,
        memberships__status=Membership.Status.ACTIVE,
    )
    data = {
        "id": user.pk,
        "email": user.email,
        "display_name": user.display_name,
        "permissions": [permission for permission in Permission if is_allowed(user, permission)],
        "email_verified": user.email_verified_at is not None,
        "has_password": user.has_usable_password(),
        "second_factor": second_factor.enabled(user),
        "recovery_codes_left": second_factor.codes_left(user),
        "organizations": mine.order_by("-is_default", "created_at"),
    }
    return Response(MeSerializer(data).data)


class MeView(ApiView):
    @operation(
        "getMe",
        "Tu cuenta y tus permisos",
        tag=TAG,
        access=SESSION,
        answer=MeSerializer,
        description=(
            "Basta con haber entrado. Los permisos son los que cuentan ahora mismo. El servidor "
            "de tu aplicación puede saber quién le llama pidiendo esto con la cookie que recibe."
        ),
    )
    def get(self, request: Request) -> Response:
        return _me(self)

    @operation(
        "updateMe",
        "Cambiar tu nombre",
        tag=TAG,
        access=SESSION,
        body=NameBody,
        answer=MeSerializer,
        effect=Effect.WRITE,
    )
    def patch(self, request: Request) -> Response:
        services.change_name(self.actor, self.sent()["display_name"].strip())
        return _me(self)

    @operation(
        "deleteMe",
        "Borrar tu cuenta",
        tag=TAG,
        access=SESSION,
        description=(
            "Definitivo: borra los datos personales y cierra todo. Queda el identificador en la "
            "auditoría. No puede hacerlo el último propietario de la instancia."
        ),
        recent=Recent.LOGIN,
        effect=Effect.DESTRUCTIVE,
        risk=Risk.HIGH,
        errors=(LastOwnerError,),
    )
    def delete(self, request: Request) -> Response:
        people.delete_own(self.actor)
        auth.logout(self.http)
        return Response(status=204)


# Lo que puede en una aplicación


class AccessQuery(Query):
    application = serializers.CharField(max_length=63, help_text="Su código, como `tienda`.")
    organization_id = serializers.UUIDField(
        required=False, help_text="Sin ella, la primera por la que la persona la usa."
    )


class MyAccessSerializer(serializers.Serializer[Any]):
    sub = serializers.UUIDField(help_text="Quién es. El mismo que da OpenID Connect.")
    application = serializers.CharField()
    organization = OrganizationNameSerializer()
    roles = serializers.ListField(child=serializers.CharField())
    permissions = serializers.ListField(
        child=serializers.CharField(), help_text="Los que dan esos roles, como `facturas:leer`."
    )


class MyAccessView(ApiView):
    @operation(
        "getMyAccess",
        "Tus roles y permisos en una aplicación",
        tag=TAG,
        access=SESSION,
        query=AccessQuery,
        answer=MyAccessSerializer,
        description=(
            "Para una aplicación que usa la sesión de KronIAM en vez de OpenID Connect: su "
            "servidor lo pide con la cookie que recibe. Cuentan los roles propios y los de los "
            "grupos, leídos ahora. Si la persona no puede usarla, 404. Aplica las políticas de "
            "la organización, como al entrar con OpenID Connect."
        ),
        found=True,
    )
    def get(self, request: Request) -> Response:
        asked = self.criteria(AccessQuery)
        application = called(asked["application"])
        choices = access_organizations(self.actor, application) if application else None
        if choices is not None and "organization_id" in asked:
            choices = choices.filter(pk=asked["organization_id"])
        organization = choices.first() if choices is not None else None
        if application is None or organization is None:
            raise Http404
        require_policies(self.http, organization)
        codes = roles.codes(self.actor, application, organization)
        data = {
            "sub": self.actor.pk,
            "application": application.code,
            "organization": organization,
            "roles": codes,
            "permissions": permissions.given_by(application, codes),
        }
        return Response(MyAccessSerializer(data).data)


# Contraseña y sesiones


class PasswordBody(Strict):
    current_password = Password()
    new_password = Password(help_text="Quince caracteres como mínimo.")


class PasswordView(ApiView):
    @operation(
        "changePassword",
        "Cambiar tu contraseña",
        tag=TAG,
        access=SESSION,
        body=PasswordBody,
        answer=AccessSerializer,
        description=(
            "Cierra las demás sesiones, retira lo dado a las aplicaciones y avisa por correo. "
            "Esta sigue abierta, con otro token CSRF."
        ),
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        errors=(WrongPasswordError, TooManyLoginsError),
    )
    def put(self, request: Request) -> Response:
        data = self.sent()
        checked(data["new_password"], self.actor, "new_password")
        services.change_password(self.http, data["current_password"], data["new_password"])
        return state(self.http)


class SessionSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    current = serializers.BooleanField(help_text="Si es la que hace esta petición.")
    device = serializers.CharField(help_text="Orientativo: lo dice el navegador.")
    address = serializers.CharField(allow_null=True)
    authenticated_at = serializers.DateTimeField()
    last_seen_at = serializers.DateTimeField()


class SessionsView(ApiView):
    @operation(
        "listMySessions",
        "Tus sesiones abiertas",
        tag=TAG,
        access=SESSION,
        answer=SessionSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        current = self.http.session.session_key
        rows = [
            {
                "id": row.pk,
                "current": row.session_id == current,
                "device": device(row.user_agent),
                "address": row.address,
                "authenticated_at": row.authenticated_at,
                "last_seen_at": row.last_seen_at,  # type: ignore[attr-defined]
            }
            for row in open_sessions(self.actor)
        ]
        return listed(rows, SessionSerializer)

    @operation(
        "closeMyOtherSessions",
        "Cerrar tus demás sesiones",
        tag=TAG,
        access=SESSION,
        effect=Effect.WRITE,
    )
    def delete(self, request: Request) -> Response:
        services.revoke_sessions(self.http)
        return Response(status=204)


class SessionView(ApiView):
    @operation(
        "closeMySession",
        "Cerrar una de tus sesiones",
        tag=TAG,
        access=SESSION,
        description="No cierra la que hace la petición: para eso está `logOut`.",
        effect=Effect.WRITE,
    )
    def delete(self, request: Request, session_id: UUID) -> Response:
        services.revoke_sessions(self.http, session_id)
        return Response(status=204)


# Segundo factor


class SecondFactorSecretSerializer(serializers.Serializer[Any]):
    secret = serializers.CharField(help_text="Para escribirlo a mano en la aplicación de códigos.")
    image = serializers.CharField(help_text="El código QR, como dirección `data:` de un SVG.")


class RecoveryCodesSerializer(serializers.Serializer[Any]):
    recovery_codes = serializers.ListField(
        child=serializers.CharField(),
        help_text="Diez, de un solo uso. Solo salen aquí: la persona tiene que guardarlos.",
    )


class SecondFactorSetupView(ApiView):
    without_second_factor = True

    @operation(
        "beginSecondFactor",
        "Configurar el segundo factor: pedir el secreto",
        tag=TAG,
        access=SESSION,
        answer=SecondFactorSecretSerializer,
        description=(
            "No lo activa: falta `enableSecondFactor` con un código. Repetirlo antes devuelve el "
            "mismo."
        ),
        recent=Recent.LOGIN,
        effect=Effect.WRITE,
        errors=(AlreadyEnabled,),
    )
    def post(self, request: Request) -> Response:
        if second_factor.enabled(self.actor):
            raise AlreadyEnabled
        secret, image = second_factor.begin(self.http)
        return Response({"secret": secret, "image": image})


class SecondFactorEnableView(ApiView):
    without_second_factor = True

    @operation(
        "enableSecondFactor",
        "Configurar el segundo factor: activarlo",
        tag=TAG,
        access=SESSION,
        body=CodeBody,
        answer=RecoveryCodesSerializer,
        description="Cierra las demás sesiones y avisa por correo.",
        recent=Recent.LOGIN,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(WrongCodeError, TooManyLoginsError, AlreadyEnabled),
    )
    def post(self, request: Request) -> Response:
        if second_factor.enabled(self.actor):
            raise AlreadyEnabled
        return Response({"recovery_codes": second_factor.enroll(self.http, self.sent()["code"])})


class RecoveryCodesView(ApiView):
    @operation(
        "renewRecoveryCodes",
        "Pedir otros códigos de recuperación",
        tag=TAG,
        access=SESSION,
        answer=RecoveryCodesSerializer,
        description="Los anteriores dejan de valer.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(NoSecondFactor,),
    )
    def post(self, request: Request) -> Response:
        codes = second_factor.renew_codes(self.http)
        if not codes:
            raise NoSecondFactor
        return Response({"recovery_codes": codes})


class MySecondFactorView(ApiView):
    @operation(
        "disableSecondFactor",
        "Retirar tu segundo factor",
        tag=TAG,
        access=SESSION,
        description="Avisa por correo. Repetirlo no hace nada.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def delete(self, request: Request) -> Response:
        second_factor.disable(self.http)
        return Response(status=204)


# Correo


class NewEmailBody(Strict):
    email = Email()


REQUESTED = OpenApiResponse(description="Aceptado. Lo que falta llega por correo.")


class EmailVerificationView(ApiView):
    @operation(
        "requestEmailVerification",
        "Verificar tu correo: pedir el enlace",
        tag=TAG,
        access=SESSION,
        answer=REQUESTED,
        status=202,
        description=(
            "Llega `<dirección pública>/account/email/<token>/`, que vale media hora. Si ya está "
            "verificado no envía nada."
        ),
        effect=Effect.EXTERNAL,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(EMAIL.code)
        email_access.request_verification(self.http)
        return Response(status=202)


class EmailVerificationFinishView(ApiView):
    @operation(
        "verifyEmail",
        "Verificar tu correo: usar el enlace",
        tag=TAG,
        access=SESSION,
        body=TokenBody,
        effect=Effect.WRITE,
        idempotent=False,
        found=True,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(EMAIL.code)
        email_access.verify(self.http, self.sent()["token"])
        return Response(status=204)


class EmailChangeView(ApiView):
    @operation(
        "requestEmailChange",
        "Cambiar tu correo: pedir el enlace",
        tag=TAG,
        access=SESSION,
        body=NewEmailBody,
        answer=REQUESTED,
        status=202,
        description=(
            "Llega a la dirección nueva `<dirección pública>/account/email/change/<token>/`, que "
            "vale media hora. No dice si esa dirección ya tiene cuenta."
        ),
        recent=Recent.LOGIN,
        effect=Effect.EXTERNAL,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(EMAIL.code)
        email_access.request_change(self.http, self.sent()["email"])
        return Response(status=202)


class EmailChangeFinishView(ApiView):
    @operation(
        "changeEmail",
        "Cambiar tu correo: usar el enlace",
        tag=TAG,
        access=SESSION,
        body=TokenBody,
        description="Cierra las demás sesiones y avisa a la dirección anterior. El `sub` sigue.",
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(EMAIL.code)
        email_access.change_email(self.http, self.sent()["token"])
        return Response(status=204)


# Passkeys


class PasskeySerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()
    created_at = serializers.DateTimeField()
    last_used_at = serializers.DateTimeField(allow_null=True)


class NewPasskeyBody(CredentialBody):
    name = serializers.CharField(max_length=60, help_text="Para reconocerla, como «Portátil».")


class PasskeysView(ApiView):
    @operation(
        "listMyPasskeys",
        "Tus passkeys",
        tag=TAG,
        access=SESSION,
        answer=PasskeySerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = [
            {
                "id": row.pk,
                "name": row.data.get("name", ""),
                "created_at": row.created_at,
                "last_used_at": row.last_used_at,
            }
            for row in passkeys.owned(self.actor)
        ]
        return listed(rows, PasskeySerializer)

    @operation(
        "addPasskey",
        "Crear una passkey: guardarla",
        tag=TAG,
        access=SESSION,
        body=NewPasskeyBody,
        description="Avisa por correo. Hasta diez.",
        recent=Recent.LOGIN,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(InvalidPasskeyError, TooManyPasskeysError),
    )
    def post(self, request: Request) -> Response:
        require_capability(PASSKEYS)
        data = self.sent()
        passkeys.finish_creating(self.http, data["credential"], data["name"])
        return Response(status=204)


class NewPasskeyOptionsView(ApiView):
    @operation(
        "beginPasskey",
        "Crear una passkey: pedir el reto",
        tag=TAG,
        access=SESSION,
        answer=OptionsSerializer,
        description="El reto vale cinco minutos, una vez y en este navegador.",
        recent=Recent.LOGIN,
        effect=Effect.WRITE,
        idempotent=False,
        found=True,
    )
    def post(self, request: Request) -> Response:
        require_capability(PASSKEYS)
        return Response({"options": json.loads(passkeys.begin_creating(self.http))})


class PasskeyView(ApiView):
    @operation(
        "removePasskey",
        "Retirar una passkey",
        tag=TAG,
        access=SESSION,
        description="Si es tu única forma de entrar, no.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(LastWayInError,),
    )
    def delete(self, request: Request, passkey: int) -> Response:
        passkeys.remove(self.http, passkey)
        return Response(status=204)


# Aplicaciones y proveedores


class ConsentSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    application = serializers.CharField()
    client = serializers.CharField(help_text="Cuál de sus clientes, si tiene varios.")
    scopes = serializers.ListField(child=serializers.CharField())
    descriptions = serializers.ListField(
        child=serializers.CharField(), help_text="Lo mismo, para personas."
    )
    granted_at = serializers.DateTimeField()


class ConsentsView(ApiView):
    @operation(
        "listMyConsents",
        "Aplicaciones a las que diste permiso",
        tag=TAG,
        access=SESSION,
        answer=ConsentSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = [
            {
                "id": found.consent.pk,
                "application": found.consent.client.application.name,
                "client": found.consent.client.name,
                "scopes": sorted(found.consent.scopes),
                "descriptions": found.descriptions,
                "granted_at": found.consent.granted_at,
            }
            for found in grants(self.actor)
        ]
        return listed(rows, ConsentSerializer)


class ConsentView(ApiView):
    @operation(
        "revokeMyConsent",
        "Retirar el permiso a una aplicación",
        tag=TAG,
        access=SESSION,
        description="Lo que tenía deja de valer, y tendrá que volver a pedirlo.",
        effect=Effect.WRITE,
    )
    def delete(self, request: Request, consent_id: UUID) -> Response:
        revoke_consent(self.actor, consent_id)
        return Response(status=204)


class LinkedProviderSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    name = serializers.CharField()
    available = serializers.BooleanField(help_text="Si se puede usar ahora para entrar.")
    linked = serializers.BooleanField()
    label = serializers.CharField(  # type: ignore[assignment]
        help_text="La cuenta externa vinculada, si dijo cuál es."
    )


class ProvidersView(ApiView):
    @operation(
        "listMyProviders",
        "Cuentas externas vinculadas",
        tag=TAG,
        access=SESSION,
        answer=LinkedProviderSerializer(many=True),
        description="Los proveedores que se pueden usar y los ya vinculados.",
    )
    def get(self, request: Request) -> Response:
        rows = [
            {
                "code": found.code,
                "name": found.name,
                "available": found.available,
                "linked": found.linked,
                "label": found.label,
            }
            for found in social_access.linkable(self.actor)
        ]
        return listed(rows, LinkedProviderSerializer)


class ProviderView(ApiView):
    @operation(
        "linkProvider",
        "Vincular una cuenta externa",
        tag=TAG,
        access=SESSION,
        body=ReturnBody,
        answer=DestinationSerializer,
        description=f"Desde entonces se puede entrar con ella. {RETURN}",
        examples={"Volver a la cuenta": {"return_to": "/cuenta"}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError, ProviderUnavailable),
    )
    def post(self, request: Request, provider: str) -> Response:
        return Response(begin(self, provider, "link"))

    @operation(
        "unlinkProvider",
        "Desvincular una cuenta externa",
        tag=TAG,
        access=SESSION,
        description="Si es tu única forma de entrar, no.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        found=True,
        errors=(LastProviderError,),
    )
    def delete(self, request: Request, provider: str) -> Response:
        if provider not in PROVIDERS:
            raise Http404
        social_access.unlink(self.http, provider)
        return Response(status=204)


# Datos


class DataView(ApiView):
    @operation(
        "exportMyData",
        "Llevarte tus datos",
        tag=TAG,
        access=SESSION,
        answer=OpenApiResponse(
            {"type": "object", "additionalProperties": True},
            description="Todo lo que KronIAM guarda de ti, sin secretos. Es el mismo archivo "
            "que se descarga en la cuenta; `format` dice la versión de su forma.",
        ),
        recent=Recent.LOGIN,
    )
    def get(self, request: Request) -> Response:
        return Response(export(self.actor))
