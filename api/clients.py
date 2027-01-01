"""Clientes de una aplicación: webs, frontends, API, servicios y agentes."""

from contextlib import suppress
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.models import User
from api.applications import ApplicationBase
from api.base import listed
from api.fields import Strict
from api.operations import operation
from api.rules import Effect, Recent, Risk
from applications import machines
from applications import services as registry
from applications.models import Application, Client
from applications.services import SECRET_OVERLAP, ClientKind
from authorization import organizations
from authorization.catalog import Permission
from authorization.people import AlreadyAssignedError, NotAssignedError

TAG = "Clientes, servicios y agentes"
HOURS = int(SECRET_OVERLAP.total_seconds() // 3600)
KINDS = (
    "`web` (con servidor), `frontend` (solo navegador o móvil), `api` (comprueba tokens), "
    "`service` y `agent` (llaman a la API de la aplicación con su propia identidad)."
)
MACHINE_KINDS = [
    (kind.value, kind.label)
    for kind in ClientKind
    if kind in (ClientKind.SERVICE, ClientKind.AGENT)
]


class ResponsibleSerializer(serializers.Serializer[Any]):
    sub = serializers.UUIDField(source="id")
    name = serializers.CharField(source="display_name")
    email = serializers.EmailField()


class ClientSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField(help_text="El de estas rutas.")
    client_id = serializers.CharField(
        help_text="El que usa la aplicación en OAuth 2.0. No es secreto."
    )
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=ClientKind.choices, help_text=KINDS)
    enabled = serializers.BooleanField()
    redirect_uris = serializers.SerializerMethodField(help_text="A dónde vuelve tras entrar.")
    post_logout_redirect_uris = serializers.SerializerMethodField(
        help_text="A dónde vuelve tras salir."
    )
    expires_at = serializers.DateTimeField(
        allow_null=True, help_text="Solo de un servicio o un agente."
    )
    responsible = ResponsibleSerializer(
        allow_null=True, help_text="Quién responde de un agente. Si deja de estar, se desactiva."
    )
    manages_kroniam = serializers.BooleanField(
        help_text="Si es un servicio o un agente para esta API, y no para la de la aplicación."
    )
    roles = serializers.SerializerMethodField(
        help_text=(
            "Los de la aplicación que tiene un servicio o un agente. Ninguno si administra "
            "KronIAM: lo que puede entonces está en `listMachines`."
        )
    )
    previous_secret_until = serializers.DateTimeField(
        allow_null=True, help_text="Hasta cuándo vale también el secreto anterior."
    )
    created_at = serializers.DateTimeField(source="created")

    def get_redirect_uris(self, client: Client) -> list[str]:
        return list(client.redirect_uris.split())

    def get_post_logout_redirect_uris(self, client: Client) -> list[str]:
        return list(client.post_logout_redirect_uris.split())

    def get_roles(self, client: Client) -> list[str]:
        return machines.role_codes(client)


NO_ROLES = {
    False: "Solo un servicio o un agente tiene roles propios.",
    True: "Administra KronIAM: no llama a la API de la aplicación, que es donde valen sus roles.",
}
SECRET_HELP = "Solo sale aquí: se guarda su hash. `null` en un frontend."  # noqa: S105


class NewClientSerializer(serializers.Serializer[Any]):
    client = ClientSerializer()
    client_secret = serializers.CharField(allow_null=True, help_text=SECRET_HELP)


class ClientSecretSerializer(serializers.Serializer[Any]):
    client_secret = serializers.CharField(help_text="Solo sale aquí: se guarda su hash.")
    previous_until = serializers.DateTimeField(
        allow_null=True, help_text="Hasta cuándo vale el anterior. `null` si ya no vale."
    )


def _addresses(help_text: str) -> serializers.ListField:
    return serializers.ListField(
        child=serializers.CharField(max_length=2000),
        required=False,
        max_length=50,
        help_text=help_text,
    )


class ClientBody(Strict):
    name = serializers.CharField(max_length=255)
    kind = serializers.ChoiceField(choices=ClientKind.choices, help_text=KINDS)
    redirect_uris = _addresses(
        "Obligatorias en `web` y `frontend`. Completas y con `https`, salvo en `localhost`."
    )
    post_logout_redirect_uris = _addresses("Opcionales.")
    expires_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="Obligatoria en un agente, un año como mucho. Opcional en un servicio.",
    )
    responsible_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        help_text="Obligatorio en un agente: un miembro activo de la organización.",
    )
    manages_kroniam = serializers.BooleanField(
        required=False,
        help_text=(
            "Solo en un servicio o un agente, y no cambia después: sus tokens son para esta API y "
            "no para la de la aplicación. No puede nada hasta `setMachinePermissions`."
        ),
    )


class ClientChanges(Strict):
    redirect_uris = _addresses("La lista entera.")
    post_logout_redirect_uris = _addresses("La lista entera.")
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    responsible_id = serializers.UUIDField(required=False, allow_null=True)


class SecretBody(Strict):
    keep_hours = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=HOURS,
        help_text=(
            f"Cuánto sigue valiendo el anterior, {HOURS} como mucho. Sin decirlo, deja de valer "
            "en el acto, y también los tokens que se obtuvieron con él."
        ),
    )


class ClientBase(ApplicationBase):
    def client(self, application: Application, client_id: int) -> Client:
        found = registry.clients(self.who, application).filter(pk=client_id).first()
        if found is None:
            raise Http404
        return found

    def responsible(self, person_id: UUID | None) -> User | None:
        """Solo un miembro: así no dice quién más tiene cuenta."""
        if person_id is None:
            return None
        rows = organizations.members(self.actor, self.organization)
        found = rows.filter(user_id=person_id).first()
        if found is None:
            raise serializers.ValidationError(
                {"responsible_id": ["No es miembro de la organización."]}
            )
        return found.user

    def current(self, client: Client) -> dict[str, Any]:
        return dict(ClientSerializer(Client.objects.get(pk=client.pk)).data)


class ClientsView(ClientBase):
    @operation(
        "listClients",
        "Clientes de una aplicación",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=ClientSerializer(many=True),
        description="Solo de una aplicación de esta organización.",
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application = self.owned(application_id)
        rows = registry.clients(self.who, application).select_related("responsible")
        return listed(rows, ClientSerializer)

    @operation(
        "addClient",
        "Crear un cliente, un servicio o un agente",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=ClientBody,
        answer=NewClientSerializer,
        status=201,
        description=(
            "Devuelve su secreto, que no se vuelve a ver. Un servicio y un agente piden tokens "
            "en `/oauth/token` con `client_credentials` y el `resource` de la aplicación, que "
            "tiene que tener uno. Un agente no actúa en nombre de nadie: puede lo que digan los "
            "roles que le des con `grantClientRole`.\n\n"
            "Con `manages_kroniam`, el `resource` es `<dirección pública>/api/v1/` y lo que puede "
            "lo dice cada organización con `setMachinePermissions`."
        ),
        examples={
            "Web": {
                "name": "Web",
                "kind": "web",
                "redirect_uris": ["https://tienda.example.org/callback"],
            },
            "Agente": {
                "name": "Asistente de facturas",
                "kind": "agent",
                "expires_at": "2027-06-30T23:59:59Z",
                "responsible_id": "5e2b6b39-0a53-4b52-a7a5-0d4b0b1f0a01",
            },
            "Agente que administra KronIAM": {
                "name": "Altas y grupos",
                "kind": "agent",
                "expires_at": "2027-06-30T23:59:59Z",
                "responsible_id": "5e2b6b39-0a53-4b52-a7a5-0d4b0b1f0a01",
                "manages_kroniam": True,
            },
        },
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
    )
    def post(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application, data = self.owned(application_id), self.sent()
        client, secret = registry.add_client(
            self.actor,
            application,
            data["name"],
            ClientKind(data["kind"]),
            data.get("redirect_uris", []),
            data.get("post_logout_redirect_uris", []),
            expires_at=data.get("expires_at"),
            responsible=self.responsible(data.get("responsible_id")),
            manages_kroniam=data.get("manages_kroniam", False),
        )
        found = {"client": self.current(client), "client_secret": secret or None}
        return Response(found, status=201)


class ClientView(ClientBase):
    @operation(
        "getClient",
        "Un cliente",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=ClientSerializer,
    )
    def get(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        return Response(self.current(self.client(self.owned(application_id), client_id)))

    @operation(
        "updateClient",
        "Cambiar los retornos, la caducidad o el responsable",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=ClientChanges,
        answer=ClientSerializer,
        description="Solo cambia lo que envías. Renovar un agente que caducó no lo activa.",
        examples={"Renovar un agente": {"expires_at": "2027-12-31T23:59:59Z"}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def patch(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        client, data = self.client(self.owned(application_id), client_id), self.sent()
        with transaction.atomic():
            if {"redirect_uris", "post_logout_redirect_uris"} & set(data):
                registry.set_redirects(
                    self.actor,
                    client,
                    data.get("redirect_uris", client.redirect_uris.split()),
                    data.get("post_logout_redirect_uris"),
                )
            if {"expires_at", "responsible_id"} & set(data):
                machines.set_terms(
                    self.actor,
                    client,
                    data.get("expires_at", client.expires_at),
                    self.responsible(data["responsible_id"])
                    if "responsible_id" in data
                    else client.responsible,
                )
        return Response(self.current(client))


class ClientEnableView(ClientBase):
    @operation(
        "enableClient",
        "Activar un cliente",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        answer=ClientSerializer,
        description="Un agente necesita además una fecha futura y un responsable activo.",
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(serializers.ValidationError,),
    )
    def post(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        client = self.client(self.owned(application_id), client_id)
        registry.set_client_enabled(self.who, client, enabled=True)
        return Response(self.current(client))


class ClientDisableView(ClientBase):
    @operation(
        "disableClient",
        "Desactivar un cliente",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        answer=ClientSerializer,
        description=(
            "En el acto: nadie entra con él y los tokens de un servicio o un agente dejan de "
            "valer, sin volver si se activa. No pide la contraseña: es lo primero en un incidente."
        ),
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def post(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        client = self.client(self.owned(application_id), client_id)
        registry.set_client_enabled(self.who, client, enabled=False)
        return Response(self.current(client))


class ClientSecretView(ClientBase):
    @operation(
        "renewClientSecret",
        "Renovar el secreto",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=SecretBody,
        answer=ClientSecretSerializer,
        description="Un frontend no tiene. Con `keep_hours`, los dos valen mientras lo cambias.",
        examples={"Sin parar la aplicación": {"keep_hours": 24}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
    )
    def post(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        client, data = self.client(self.owned(application_id), client_id), self.sent()
        if client.kind == ClientKind.FRONTEND:
            raise serializers.ValidationError({"kind": ["Un frontend no tiene secreto."]})
        keep = timedelta(hours=data.get("keep_hours", 0))
        secret = registry.renew_secret(self.actor, client, keep)
        until = Client.objects.get(pk=client.pk).previous_secret_until
        return Response(
            ClientSecretSerializer({"client_secret": secret, "previous_until": until}).data
        )


class PreviousSecretView(ClientBase):
    @operation(
        "endPreviousSecret",
        "Anular ya el secreto anterior",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
    )
    def delete(
        self, request: Request, organization_id: UUID, application_id: UUID, client_id: int
    ) -> Response:
        client = self.client(self.owned(application_id), client_id)
        registry.forget_previous_secret(self.actor, client)
        return Response(status=204)


class ClientRoleView(ClientBase):
    @operation(
        "grantClientRole",
        "Dar un rol a un servicio o un agente",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        within=True,
        description="Uno de los que define la aplicación. Vale en esta organización.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        errors=(serializers.ValidationError,),
    )
    def put(
        self,
        request: Request,
        organization_id: UUID,
        application_id: UUID,
        client_id: int,
        role: str,
    ) -> Response:
        application = self.owned(application_id)
        client, found = self.client(application, client_id), self.role(application, role)
        if not client.has_roles:
            raise serializers.ValidationError({"kind": [NO_ROLES[client.manages_kroniam]]})
        with suppress(AlreadyAssignedError):  # Ya está como se pide.
            machines.grant_role(self.actor, client, found)
        return Response(status=204)

    @operation(
        "revokeClientRole",
        "Retirar un rol a un servicio o un agente",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        within=True,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
    )
    def delete(
        self,
        request: Request,
        organization_id: UUID,
        application_id: UUID,
        client_id: int,
        role: str,
    ) -> Response:
        application = self.owned(application_id)
        client, found = self.client(application, client_id), self.role(application, role)
        with suppress(NotAssignedError):  # Ya está como se pide.
            machines.revoke_role(self.actor, client, found)
        return Response(status=204)
