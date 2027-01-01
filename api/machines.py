"""Servicios y agentes que administran KronIAM con su token (ADR-32)."""

from typing import Any
from uuid import UUID

from django.http import Http404
from rest_framework import serializers
from rest_framework.exceptions import NotAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from api.applications import ApplicationNameSerializer
from api.base import ApiView
from api.clients import MACHINE_KINDS, TAG, ResponsibleSerializer
from api.fields import Strict
from api.operations import operation
from api.organizations import OrganizationNameSerializer
from api.rules import Effect, Recent, Risk
from applications import administration
from applications.administration import Administrator
from applications.models import Client, ClientPermission
from authorization.catalog import Permission
from core.access import MACHINE

GIVEN = ClientPermission.Code.choices


class MachineOrganizationSerializer(serializers.Serializer[Any]):
    organization = OrganizationNameSerializer()
    permissions = serializers.ListField(child=serializers.ChoiceField(choices=GIVEN))


class OwnMachineSerializer(serializers.Serializer[Any]):
    client_id = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=MACHINE_KINDS)
    expires_at = serializers.DateTimeField(
        allow_null=True, help_text="Cuándo dejas de poder pedir tokens, si caducas."
    )
    organizations = MachineOrganizationSerializer(
        many=True, help_text="Las que te dejan hacer algo, y qué. Vacía al empezar."
    )


class MachineSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField(help_text="El de estas rutas.")
    client_id = serializers.CharField(
        help_text="El de sus tokens y el que aparece en la auditoría como `actor_client`."
    )
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=MACHINE_KINDS)
    enabled = serializers.BooleanField()
    expires_at = serializers.DateTimeField(allow_null=True)
    application = ApplicationNameSerializer(help_text="La que lo registró y guarda su secreto.")
    responsible = ResponsibleSerializer(
        allow_null=True,
        help_text="Quién responde de un agente. Solo si la aplicación es de esta organización.",
    )
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=GIVEN),
        help_text="Lo que puede en esta organización. Vacía: nada.",
    )


class MachinePermissionsBody(Strict):
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=GIVEN),
        max_length=len(GIVEN),
        help_text="La lista entera: lo que no esté, se retira. Gestionar incluye ver.",
    )


class OwnMachineView(ApiView):
    @operation(
        "getMachine",
        "Quién eres y qué puedes, con tu token",
        tag=TAG,
        access=MACHINE,
        answer=OwnMachineSerializer,
        description=(
            "Lo primero que llama un servicio o un agente que administra KronIAM: de aquí salen "
            "los identificadores de las organizaciones. Lo demás lo hace con las operaciones que "
            "admiten `machine`, que son las mismas que usa un front."
        ),
    )
    def get(self, request: Request) -> Response:
        machine = self.request.user
        if not isinstance(machine, Administrator):  # Ya lo garantiza ``HasDeclaredAccess``.
            raise NotAuthenticated
        found = [
            {"organization": organization, "permissions": codes}
            for organization, codes in administration.given(machine)
        ]
        client = machine.client
        data = {name: getattr(client, name) for name in ("client_id", "name", "kind", "expires_at")}
        return Response(OwnMachineSerializer({**data, "organizations": found}).data)


class MachineBase(ApiView):
    def shown(self, client: Client, codes: list[str]) -> dict[str, Any]:
        names = ("id", "client_id", "name", "kind", "enabled", "expires_at", "application")
        own = client.application.organization_id == self.organization.pk
        data = {
            **{name: getattr(client, name) for name in names},
            "responsible": client.responsible if own else None,
            "permissions": codes,
        }
        return dict(MachineSerializer(data).data)


class MachinesView(MachineBase):
    @operation(
        "listMachines",
        "Servicios y agentes que administran la organización",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=MachineSerializer(many=True),
        description=(
            "Los que se crearon para administrar KronIAM, de las aplicaciones que usa esta "
            "organización. También los que todavía no pueden nada en ella."
        ),
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        rows = administration.listing(self.who, self.organization)
        return Response({"results": [self.shown(client, codes) for client, codes in rows]})


class MachinePermissionsView(MachineBase):
    @operation(
        "setMachinePermissions",
        "Decidir qué puede un servicio o un agente en la organización",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        within=True,
        body=MachinePermissionsBody,
        answer=MachineSerializer,
        description=(
            "Vale desde su siguiente petición, y solo en esta organización. Nunca puede conceder "
            "roles, cambiar políticas ni lo que pide tu contraseña. Nadie da lo que no tiene. Si "
            "la aplicación es de otra organización, es ella quien guarda su secreto: dárselos es "
            "confiar en ella."
        ),
        examples={
            "Que lleve los grupos": {"permissions": ["kroniam:members:manage"]},
            "Nada": {"permissions": []},
        },
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def put(self, request: Request, organization_id: UUID, client_id: int) -> Response:
        rows = administration.machines(self.actor, self.organization)
        client = rows.select_related("responsible").filter(pk=client_id).first()
        if client is None:
            raise Http404
        codes = administration.set_permissions(
            self.actor, self.organization, client, self.sent()["permissions"]
        )
        return Response(self.shown(client, codes))
