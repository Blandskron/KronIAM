"""Entrar, salir, registrarse y recuperar la cuenta desde un front propio.

Son los mismos servicios que usan las páginas de KronIAM, con sus límites y su auditoría. La
sesión es la misma cookie ``HttpOnly``: el front nunca ve un secreto que pueda perder.
"""

import json
from typing import Any

from django.contrib import auth
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as InvalidError
from django.http import HttpRequest
from django.middleware.csrf import get_token
from drf_spectacular.utils import OpenApiResponse
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from accounts import second_factor, services
from accounts.confirmation import Missing
from accounts.middleware import lacks_second_factor
from accounts.models import User
from accounts.reach import available_providers
from accounts.second_factor import WrongCodeError
from accounts.services import (
    ExpiredLoginError,
    InvalidCredentialsError,
    InvalidLinkError,
    TooManyLoginsError,
    WrongPasswordError,
)
from api.access import ask
from api.base import ApiView, require_capability
from api.errors import AlreadyAuthenticated
from api.external import RETURN, DestinationSerializer, ProviderUnavailable, ReturnBody, begin
from api.fields import Email, Password, Strict
from api.operations import operation
from api.organizations import OrganizationNameSerializer
from api.rules import Effect, Risk
from capabilities.catalog import INVITATIONS, LOGIN_CODE, PASSKEYS, RECOVERY, SIGNUP
from capabilities.services import in_use
from core.access import PUBLIC, SESSION
from email_access import services as email_access
from email_access.services import InvalidCodeError
from invitations import services as invitations
from invitations.services import OtherAccountError
from passkeys import services as passkeys
from passkeys.services import InvalidPasskeyError

TAG = "Acceso"
STATUSES = {
    "anonymous": "nadie ha entrado",
    "second_factor_required": "la contraseña vale; falta `POST /api/v1/auth/second-factor/`",
    "new_password_required": (
        "demostró su correo por primera vez; falta `POST /api/v1/auth/password/` con "
        "`password_token`"
    ),
    "second_factor_setup_required": (
        "ha entrado, pero la instalación exige un segundo factor y aún no lo tiene; falta "
        "`POST /api/v1/me/second-factor/setup/`"
    ),
    "authenticated": "ha entrado",
}
SENT = OpenApiResponse(
    description="Aceptado. Responde lo mismo haya o no una cuenta con ese correo."
)


class MethodsSerializer(serializers.Serializer[Any]):
    password = serializers.BooleanField()
    passkey = serializers.BooleanField()
    login_code = serializers.BooleanField(help_text="Un código de un solo uso por correo.")
    signup = serializers.BooleanField(help_text="Si cualquiera puede registrarse.")
    recovery = serializers.BooleanField(help_text="Si se puede pedir otra contraseña por correo.")


class ProviderSerializer(serializers.Serializer[Any]):
    code = serializers.SlugField(help_text="Para `beginProviderLogin`.")
    name = serializers.CharField()


class AccessSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(
        choices=list(STATUSES),
        help_text="\n".join(f"- `{code}`: {text}." for code, text in STATUSES.items()),
    )
    csrf_token = serializers.CharField(
        help_text="Envíalo en `X-CSRFToken` en cada cambio. Es otro después de entrar."
    )
    password_token = serializers.CharField(
        allow_null=True, help_text="Solo con `new_password_required`."
    )
    methods = MethodsSerializer()
    providers = ProviderSerializer(many=True)


def state(request: HttpRequest, password_token: str = "") -> Response:
    """Cómo está el acceso de este navegador. Lo devuelve todo lo que lo cambia."""
    if password_token:
        status = "new_password_required"
    elif request.user.is_authenticated:
        status = "second_factor_setup_required" if lacks_second_factor(request) else "authenticated"
    else:
        status = "second_factor_required" if services.pending_login(request) else "anonymous"
    data = {
        "status": status,
        "csrf_token": get_token(request),
        "password_token": password_token or None,
        "methods": {
            "password": True,
            "passkey": in_use(PASSKEYS),
            "login_code": in_use(LOGIN_CODE),
            "signup": in_use(SIGNUP),
            "recovery": in_use(RECOVERY),
        },
        "providers": [{"code": code, "name": name} for code, name in available_providers()],
    }
    return Response(AccessSerializer(data).data)


class EnteringView(ApiView):
    def require_nobody(self) -> None:
        """Entrar encima de otra sesión dejaría dudas de quién quedó dentro."""
        if self.request.user.is_authenticated:
            raise AlreadyAuthenticated


def checked(password: str, user: User, field: str = "password") -> str:
    """La contraseña, si cumple las reglas para esa persona."""
    try:
        validate_password(password, user)
    except InvalidError as error:
        raise serializers.ValidationError({field: error.messages}) from None
    return password


# Entrar


class AccessView(ApiView):
    @operation(
        "getAccess",
        "Estado del acceso y token CSRF",
        tag=TAG,
        access=PUBLIC,
        answer=AccessSerializer,
        description=(
            "Lo primero que llama un front. Dice si hay sesión, qué falta para completarla, "
            "qué formas de entrar están activas y el token que llevan los demás envíos."
        ),
    )
    def get(self, request: Request) -> Response:
        return state(self.http)


class LoginBody(Strict):
    email = Email()
    password = Password()


class LoginView(EnteringView):
    @operation(
        "logIn",
        "Entrar con correo y contraseña",
        tag=TAG,
        access=PUBLIC,
        body=LoginBody,
        answer=AccessSerializer,
        description=(
            "Abre la sesión en una cookie `HttpOnly`. Con `second_factor_required` todavía no "
            "hay sesión: falta el código. No dice si el correo tiene cuenta."
        ),
        examples={"Entrar": {"email": "ana@example.org", "password": "caballo grapa correcto"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(InvalidCredentialsError, TooManyLoginsError, AlreadyAuthenticated),
    )
    def post(self, request: Request) -> Response:
        self.require_nobody()
        data = self.sent()
        services.log_in(self.http, data["email"], data["password"])
        return state(self.http)


class CodeBody(Strict):
    code = serializers.CharField(max_length=20, help_text="Con los espacios que sean.")


class SecondFactorView(EnteringView):
    @operation(
        "giveSecondFactor",
        "Dar el segundo factor al entrar",
        tag=TAG,
        access=PUBLIC,
        body=CodeBody,
        answer=AccessSerializer,
        description=(
            "El código de la aplicación o uno de recuperación. Hay diez minutos desde la "
            "contraseña; después, `login_expired` y se empieza de nuevo."
        ),
        examples={"Código": {"code": "123 456"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(WrongCodeError, ExpiredLoginError, TooManyLoginsError, AlreadyAuthenticated),
    )
    def post(self, request: Request) -> Response:
        self.require_nobody()
        services.finish_login(self.http, self.sent()["code"])
        return state(self.http)


class OptionsSerializer(serializers.Serializer[Any]):
    options = serializers.JSONField(
        help_text=(
            "`publicKey` de WebAuthn en JSON. En el navegador, "
            "`PublicKeyCredential.parseRequestOptionsFromJSON` o "
            "`parseCreationOptionsFromJSON`."
        )
    )


class CredentialBody(Strict):
    credential = serializers.JSONField(help_text="Lo que devuelve `credential.toJSON()`.")

    def validate_credential(self, value: Any) -> str:
        if not isinstance(value, dict):
            raise serializers.ValidationError("Tiene que ser un objeto.")
        return json.dumps(value)


class PasskeyOptionsView(EnteringView):
    @operation(
        "beginPasskeyLogin",
        "Pedir el reto para entrar con una passkey",
        tag=TAG,
        access=PUBLIC,
        answer=OptionsSerializer,
        description="El reto vale cinco minutos, una vez y en este navegador.",
        effect=Effect.WRITE,
        idempotent=False,
        found=True,
        errors=(AlreadyAuthenticated,),
    )
    def post(self, request: Request) -> Response:
        require_capability(PASSKEYS)
        self.require_nobody()
        return Response({"options": json.loads(passkeys.begin_entering(self.http))})


class PasskeyLoginView(EnteringView):
    @operation(
        "logInWithPasskey",
        "Entrar con una passkey",
        tag=TAG,
        access=PUBLIC,
        body=CredentialBody,
        answer=AccessSerializer,
        description="Vale por los dos factores. El dominio es el de la dirección pública.",
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(InvalidPasskeyError, TooManyLoginsError, AlreadyAuthenticated),
    )
    def post(self, request: Request) -> Response:
        require_capability(PASSKEYS)
        self.require_nobody()
        passkeys.log_in(self.http, self.sent()["credential"])
        return state(self.http)


class ProviderLoginView(EnteringView):
    @operation(
        "beginProviderLogin",
        "Entrar con Google u otro proveedor",
        tag=TAG,
        access=PUBLIC,
        body=ReturnBody,
        answer=DestinationSerializer,
        description=f"Los que hay están en `providers` de `getAccess`. {RETURN}",
        examples={"Volver a la portada": {"return_to": "/"}},
        effect=Effect.WRITE,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError, AlreadyAuthenticated, ProviderUnavailable),
    )
    def post(self, request: Request, provider: str) -> Response:
        self.require_nobody()
        return Response(begin(self, provider, "login"))


class EmailBody(Strict):
    email = Email()


class LoginCodeView(EnteringView):
    @operation(
        "requestLoginCode",
        "Pedir un código por correo",
        tag=TAG,
        access=PUBLIC,
        body=EmailBody,
        answer=SENT,
        status=202,
        description="Ocho cifras que valen diez minutos, una vez y en este navegador.",
        examples={"Pedir": {"email": "ana@example.org"}},
        effect=Effect.EXTERNAL,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError, AlreadyAuthenticated),
    )
    def post(self, request: Request) -> Response:
        require_capability(LOGIN_CODE)
        self.require_nobody()
        email_access.request_code(self.http, self.sent()["email"], "/")
        return Response(status=202)


class LoginCodeFinishView(EnteringView):
    @operation(
        "logInWithCode",
        "Entrar con el código recibido",
        tag=TAG,
        access=PUBLIC,
        body=CodeBody,
        answer=AccessSerializer,
        description=(
            "La primera vez que alguien demuestra un correo cuya cuenta ya tenía contraseña, no "
            "entra: `new_password_required` trae el `password_token` con el que fijar otra."
        ),
        examples={"Código": {"code": "1234 5678"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(InvalidCodeError, TooManyLoginsError, AlreadyAuthenticated),
    )
    def post(self, request: Request) -> Response:
        require_capability(LOGIN_CODE)
        self.require_nobody()
        flow, data = email_access.pending_code(self.http), self.sent()
        if flow is None:
            raise InvalidCodeError
        return state(self.http, email_access.log_in_with_code(self.http, flow, data["code"]))


# Salir y confirmar


class LogoutView(ApiView):
    @operation(
        "logOut",
        "Salir",
        tag=TAG,
        access=PUBLIC,
        answer=AccessSerializer,
        description=(
            "Cierra la sesión en el servidor. Sin sesión no hace nada. Cada aplicación que "
            "entró con OpenID Connect cierra la suya."
        ),
        effect=Effect.WRITE,
    )
    def post(self, request: Request) -> Response:
        services.log_out(self.http)
        return state(self.http)


class ConfirmBody(Strict):
    password = Password()
    code = serializers.CharField(
        required=False, max_length=20, help_text="Obligatorio si la persona tiene segundo factor."
    )


class ConfirmView(ApiView):
    # Configurarlo puede pedir antes la contraseña.
    without_second_factor = True

    @operation(
        "confirmPassword",
        "Confirmar la contraseña con la sesión abierta",
        tag=TAG,
        access=SESSION,
        body=ConfirmBody,
        answer=AccessSerializer,
        description=(
            "Tras un `confirmation_required`: llama aquí y repite la petición. Vale diez minutos "
            "para lo sensible y treinta para administrar. El token CSRF cambia."
        ),
        examples={"Confirmar": {"password": "caballo grapa correcto"}},
        effect=Effect.WRITE,
        idempotent=False,
        errors=(WrongPasswordError, WrongCodeError, TooManyLoginsError),
    )
    def post(self, request: Request) -> Response:
        data, user = self.sent(), self.actor
        if not user.has_usable_password():
            ask(Missing.NEW_PASSWORD)
        if second_factor.enabled(user) and not data.get("code"):
            raise serializers.ValidationError({"code": ["Hace falta tu segundo factor."]})
        services.confirm_password(self.http, data["password"], data.get("code", ""))
        return state(self.http)


# Registrarse


class SignupView(ApiView):
    @operation(
        "requestSignup",
        "Registrarse: pedir el enlace",
        tag=TAG,
        access=PUBLIC,
        body=EmailBody,
        answer=SENT,
        status=202,
        description=(
            "Primer paso del registro abierto. Llega un correo con "
            "`<dirección pública>/signup/<token>/`, que vale media hora: esa ruta es de tu front, "
            "o de KronIAM si no la atiendes. A quien ya tiene cuenta se le dice solo en el correo."
        ),
        examples={"Pedir": {"email": "eva@example.org"}},
        effect=Effect.EXTERNAL,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(SIGNUP)
        email_access.request_signup(self.http, self.sent()["email"])
        return Response(status=202)


class NewAccountBody(Strict):
    token = serializers.CharField(max_length=200, help_text="El de la dirección del enlace.")
    password = Password(help_text="Quince caracteres como mínimo.")
    display_name = serializers.CharField(max_length=150, required=False, allow_blank=True)


class NewAccountSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(help_text="Es el `sub` de sus tokens.")
    email = serializers.EmailField()


class SignupFinishView(ApiView):
    @operation(
        "finishSignup",
        "Registrarse: crear la cuenta",
        tag=TAG,
        access=PUBLIC,
        body=NewAccountBody,
        answer=NewAccountSerializer,
        status=201,
        description=(
            "Crea la cuenta con el correo ya verificado y sin ningún rol, en la organización "
            "inicial. No entra: llama después a `logIn`."
        ),
        examples={
            "Crear": {
                "token": "el-del-enlace",
                "password": "una frase larga y propia",
                "display_name": "Eva",
            }
        },
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(SIGNUP)
        data = self.sent()
        name = data.get("display_name", "")
        link = email_access.find_signup(data["token"])
        checked(data["password"], User(email=link.email, display_name=name))
        user = email_access.sign_up(data["token"], name, data["password"])
        return Response(NewAccountSerializer(user).data, status=201)


# Recuperar


class RecoveryView(ApiView):
    @operation(
        "requestRecovery",
        "Recuperar la contraseña: pedir el enlace",
        tag=TAG,
        access=PUBLIC,
        body=EmailBody,
        answer=SENT,
        status=202,
        description=(
            "Llega un correo con `<dirección pública>/recover/<token>/`, que vale media hora. "
            "Termina con `setPasswordWithLink`."
        ),
        examples={"Pedir": {"email": "ana@example.org"}},
        effect=Effect.EXTERNAL,
        idempotent=False,
        found=True,
        errors=(TooManyLoginsError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(RECOVERY)
        email_access.request_recovery(self.http, self.sent()["email"])
        return Response(status=202)


class LinkPasswordBody(Strict):
    token = serializers.CharField(max_length=200, help_text="El de la dirección del enlace.")
    password = Password(help_text="Quince caracteres como mínimo.")


class LinkPasswordView(ApiView):
    @operation(
        "setPasswordWithLink",
        "Fijar la contraseña con un enlace",
        tag=TAG,
        access=PUBLIC,
        body=LinkPasswordBody,
        answer=AccessSerializer,
        description=(
            "Sirve el enlace de recuperación, el que da quien administra al crear la cuenta y el "
            "`password_token` de `logInWithCode`. Cierra las sesiones, retira lo dado a las "
            "aplicaciones y avisa por correo. No entra: llama después a `logIn`."
        ),
        examples={"Fijar": {"token": "el-del-enlace", "password": "una frase larga y propia"}},
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        data = self.sent()
        proven = self.http.session.get(services.PROVEN_LINK, "")
        link = services.find_password_link(data["token"], proven)
        checked(data["password"], link.user)
        services.set_password_with_link(data["token"], data["password"], proven)
        if self.http.user == link.user:
            # El cambio invalida esta sesión.
            auth.logout(self.http)
        return state(self.http)


# Invitaciones


class TokenBody(Strict):
    token = serializers.CharField(max_length=200, help_text="El de la dirección del enlace.")


class ReceivedInvitationSerializer(serializers.Serializer[Any]):
    organization = OrganizationNameSerializer()
    email = serializers.EmailField(help_text="Solo sirve a la cuenta con este correo.")
    has_account = serializers.BooleanField(
        help_text="Si la tiene, entra y la acepta. Si no, la crea con la invitación."
    )
    expires_at = serializers.DateTimeField()


class InvitationView(ApiView):
    @operation(
        "getInvitation",
        "Ver una invitación recibida",
        tag=TAG,
        access=PUBLIC,
        body=TokenBody,
        answer=ReceivedInvitationSerializer,
        description=(
            "La de `<dirección pública>/invitation/<token>/`. Va por `POST` para que el token no "
            "acabe en los registros de ningún servidor. No la gasta."
        ),
        effect=Effect.READ,
        found=True,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(INVITATIONS)
        invitation = invitations.find(self.sent()["token"])
        data = {
            "organization": invitation.organization,
            "email": invitation.email,
            "has_account": invitations.has_account(invitation),
            "expires_at": invitation.expires_at,
        }
        return Response(ReceivedInvitationSerializer(data).data)


class InvitationAcceptView(ApiView):
    @operation(
        "acceptInvitation",
        "Aceptar una invitación con la cuenta abierta",
        tag=TAG,
        access=SESSION,
        body=TokenBody,
        answer=OrganizationNameSerializer,
        effect=Effect.WRITE,
        idempotent=False,
        found=True,
        errors=(InvalidLinkError, OtherAccountError),
    )
    def post(self, request: Request) -> Response:
        require_capability(INVITATIONS)
        organization = invitations.accept(self.actor, self.sent()["token"])
        return Response(OrganizationNameSerializer(organization).data)


class InvitationSignupView(ApiView):
    @operation(
        "signUpWithInvitation",
        "Crear la cuenta de una invitación",
        tag=TAG,
        access=PUBLIC,
        body=NewAccountBody,
        answer=OrganizationNameSerializer,
        status=201,
        description=(
            "Crea la cuenta del correo invitado, sin roles y solo en esa organización. Sirve "
            "aunque el registro abierto esté apagado. No entra: llama después a `logIn`."
        ),
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(InvalidLinkError,),
    )
    def post(self, request: Request) -> Response:
        require_capability(INVITATIONS)
        data = self.sent()
        name = data.get("display_name", "")
        invitation = invitations.find(data["token"])
        checked(data["password"], User(email=invitation.email, display_name=name))
        organization = invitations.sign_up(data["token"], name, data["password"])
        return Response(OrganizationNameSerializer(organization).data, status=201)
