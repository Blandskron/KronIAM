"""Grupos de una organización: quién está y qué roles da."""

from contextlib import suppress
from typing import Any
from uuid import UUID

from django.http import Http404
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from api.base import ListView, listed
from api.fields import Query, Strict
from api.operations import operation
from api.organizations import MemberBase
from api.people import system_role_or_404
from api.rules import Effect, Recent, Risk
from applications import roles
from authorization import groups
from authorization.catalog import Permission
from authorization.groups import AlreadyInGroupError
from authorization.models import Group, Scope
from authorization.people import (
    AlreadyAssignedError,
    BeyondRoleError,
    LastOrganizationOwnerError,
    NotAssignedError,
    NotMemberError,
)

TAG = "Grupos"


class GroupSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    created_at = serializers.DateTimeField()


class GroupApplicationRoleSerializer(serializers.Serializer[Any]):
    application_id = serializers.UUIDField(source="role.application_id")
    application = serializers.CharField(source="role.application.code")
    role = serializers.CharField(source="role.code")


class GroupDetailSerializer(GroupSerializer):
    roles = serializers.ListField(
        child=serializers.CharField(), help_text="Roles para administrar la organización."
    )
    application_roles = GroupApplicationRoleSerializer(many=True)


class GroupBody(Strict):
    name = serializers.CharField(max_length=150, help_text="Único en la organización.")


class GroupMemberSerializer(serializers.Serializer[Any]):
    sub = serializers.UUIDField(source="user.id", help_text="La persona.")
    name = serializers.CharField(source="user.display_name")
    email = serializers.EmailField(source="user.email")


class GroupBase(MemberBase):
    def group(self, group_id: UUID) -> Group:
        found = groups.find(self.actor, self.organization, group_id)
        if found is None:
            raise Http404
        return found

    def detail(self, group: Group, status: int = 200) -> Response:
        data = {
            **GroupSerializer(group).data,
            "roles": [row.role.code for row in groups.roles(self.actor, group)],
            "application_roles": GroupApplicationRoleSerializer(
                roles.of_group(self.actor, group), many=True
            ).data,
        }
        return Response(data, status=status)


class GroupsView(GroupBase):
    @operation(
        "listGroups",
        "Grupos de la organización",
        tag=TAG,
        access=Permission.MEMBERS_READ,
        within=True,
        answer=GroupSerializer(many=True),
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        return listed(groups.listing(self.actor, self.organization), GroupSerializer)

    @operation(
        "createGroup",
        "Crear un grupo",
        tag=TAG,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        body=GroupBody,
        answer=GroupDetailSerializer,
        status=201,
        description=(
            "Vacío y sin roles. Después, `addGroupMember` y `grantApplicationRoleToGroup`: cada "
            "miembro tiene lo que da el grupo mientras siga en él."
        ),
        examples={"Crear": {"name": "Contabilidad"}},
        effect=Effect.WRITE,
        idempotent=False,
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        name = self.sent()["name"]
        return self.detail(groups.create(self.actor, self.organization, name), status=201)


class GroupView(GroupBase):
    @operation(
        "getGroup",
        "Un grupo y los roles que da",
        tag=TAG,
        access=Permission.MEMBERS_READ,
        within=True,
        answer=GroupDetailSerializer,
    )
    def get(self, request: Request, organization_id: UUID, group_id: UUID) -> Response:
        return self.detail(self.group(group_id))

    @operation(
        "deleteGroup",
        "Eliminar un grupo",
        tag=TAG,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        description="Sus miembros pierden en el acto lo que daba.",
        recent=Recent.PASSWORD,
        effect=Effect.DESTRUCTIVE,
        risk=Risk.HIGH,
        errors=(LastOrganizationOwnerError, BeyondRoleError),
    )
    def delete(self, request: Request, organization_id: UUID, group_id: UUID) -> Response:
        groups.delete(self.actor, self.group(group_id))
        return Response(status=204)


class GroupMembersView(GroupBase, ListView):
    @operation(
        "listGroupMembers",
        "Miembros de un grupo",
        tag=TAG,
        access=Permission.MEMBERS_READ,
        within=True,
        query=Query,
        answer=GroupMemberSerializer(many=True),
    )
    def get(self, request: Request, organization_id: UUID, group_id: UUID) -> Response:
        self.criteria(Query)
        rows = groups.members(self.actor, self.group(group_id))
        return self.page(rows, GroupMemberSerializer)


class GroupMemberView(GroupBase):
    @operation(
        "addGroupMember",
        "Añadir a una persona al grupo",
        tag=TAG,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        description=(
            "Tiene que ser miembro activo de la organización. Recibe los roles del grupo: si "
            "alguno la administra, tienes que poder concederlo."
        ),
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(NotMemberError, BeyondRoleError),
    )
    def put(
        self, request: Request, organization_id: UUID, group_id: UUID, person_id: UUID
    ) -> Response:
        group, person = self.group(group_id), self.member(person_id)
        with suppress(AlreadyInGroupError):  # Ya está como se pide.
            groups.add_member(self.actor, group, person)
        return Response(status=204)

    @operation(
        "removeGroupMember",
        "Sacar a una persona del grupo",
        tag=TAG,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        description="Pierde en el acto lo que daba.",
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(LastOrganizationOwnerError, BeyondRoleError),
    )
    def delete(
        self, request: Request, organization_id: UUID, group_id: UUID, person_id: UUID
    ) -> Response:
        group, person = self.group(group_id), self.member(person_id)
        with suppress(NotMemberError):  # Ya está como se pide.
            groups.remove_member(self.actor, group, person)
        return Response(status=204)


class GroupRoleView(GroupBase):
    @operation(
        "grantGroupRole",
        "Dar al grupo un rol de organización",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        within=True,
        description=(
            "`org.owner` u `org.admin`: cada miembro administra la organización en KronIAM. "
            "Nadie concede lo que no tiene."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def put(self, request: Request, organization_id: UUID, group_id: UUID, role: str) -> Response:
        group, code = self.group(group_id), system_role_or_404(role, Scope.ORGANIZATION)
        with suppress(AlreadyAssignedError):  # Ya está como se pide.
            groups.grant(self.actor, group, code)
        return Response(status=204)

    @operation(
        "revokeGroupRole",
        "Retirar al grupo un rol de organización",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        within=True,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        errors=(LastOrganizationOwnerError,),
    )
    def delete(
        self, request: Request, organization_id: UUID, group_id: UUID, role: str
    ) -> Response:
        group, code = self.group(group_id), system_role_or_404(role, Scope.ORGANIZATION)
        with suppress(NotAssignedError):  # Ya está como se pide.
            groups.revoke(self.actor, group, code)
        return Response(status=204)
