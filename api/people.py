"""Personas de toda la instancia y los roles del sistema."""

from contextlib import suppress
from typing import Any, ClassVar
from uuid import UUID

from django.http import Http404
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from accounts import second_factor
from accounts.models import User
from accounts.reach import passkeys
from api.base import ApiView, ListView, listed
from api.fields import Email, LinkSerializer, Query, Strict, link
from api.operations import operation
from api.rules import Effect, Recent, Risk
from authorization import people
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Scope
from authorization.people import (
    AlreadyAssignedError,
    LastOwnerError,
    NoSecondFactorError,
    OwnAccountError,
    StatusError,
)
from core.access import SESSION

TAG = "Personas"


class PersonSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            *("id", "email", "display_name", "status", "created_at", "last_login"),
        )
        read_only_fields = fields


class AssignedRoleSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(source="role.code")
    name = serializers.CharField(source="role.name")
    scope = serializers.ChoiceField(choices=Scope.choices)
    organization_id = serializers.UUIDField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)


class PersonDetailSerializer(PersonSerializer):
    roles = AssignedRoleSerializer(many=True)
    second_factor = serializers.BooleanField()
    passkeys = serializers.IntegerField(help_text="Cuántas tiene.")

    class Meta(PersonSerializer.Meta):
        fields = (*PersonSerializer.Meta.fields, "roles", "second_factor", "passkeys")
        read_only_fields = fields


class NewPersonSerializer(serializers.Serializer[Any]):
    person = PersonDetailSerializer()
    link = LinkSerializer(help_text="Con él fija su contraseña y activa la cuenta.")


class PeopleQuery(Query):
    q = serializers.CharField(
        required=False, max_length=254, help_text="Parte del correo o del nombre."
    )


class PersonBody(Strict):
    email = Email()
    display_name = serializers.CharField(max_length=150, required=False, allow_blank=True)


class SystemRoleSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    name = serializers.CharField()
    scope = serializers.ChoiceField(choices=Scope.choices)
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=[p.value for p in Permission])
    )


class SystemRolesView(ApiView):
    @operation(
        "listSystemRoles",
        "Roles del sistema y lo que permiten",
        tag="Instancia",
        access=SESSION,
        answer=SystemRoleSerializer(many=True),
        description=(
            "Los de administrar KronIAM: son fijos y los mismos en toda instalación. Los de tus "
            "aplicaciones los defines tú con `defineApplicationRole`."
        ),
    )
    def get(self, request: Request) -> Response:
        rows = [
            {
                "code": role.code,
                "name": role.name,
                "scope": role.scope,
                # En el orden del catálogo.
                "permissions": [p.value for p in Permission if p in role.permissions],
            }
            for role in SYSTEM_ROLES.values()
        ]
        return listed(rows, SystemRoleSerializer)


class PersonBase(ApiView):
    def detail(self, person: User) -> dict[str, Any]:
        person.refresh_from_db()
        rows = people.assignments(self.actor, person)
        return {
            **PersonSerializer(person).data,
            "roles": AssignedRoleSerializer(rows, many=True).data,
            "second_factor": second_factor.enabled(person),
            "passkeys": passkeys(person),
        }


class PeopleView(PersonBase, ListView):
    @operation(
        "listPeople",
        "Personas, por orden de alta",
        tag=TAG,
        access=Permission.USERS_READ,
        query=PeopleQuery,
        answer=PersonSerializer(many=True),
        description="Sin las dadas de baja.",
    )
    def get(self, request: Request) -> Response:
        search = self.criteria(PeopleQuery).get("q", "")
        return self.page(people.people(self.actor, search), PersonSerializer)

    @operation(
        "createPerson",
        "Dar de alta a una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        body=PersonBody,
        answer=NewPersonSerializer,
        status=201,
        description=(
            "En la organización inicial y sin roles. Queda `invited` hasta que fija su "
            "contraseña con el enlace. Para añadirla a otra organización, `addMember`."
        ),
        examples={"Alta": {"email": "eva@example.org", "display_name": "Eva"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
    )
    def post(self, request: Request) -> Response:
        data = self.sent()
        person, token, expires_at = people.create(
            self.actor, data["email"], data.get("display_name", "")
        )
        found = {"person": self.detail(person), "link": link("set-password", token, expires_at)}
        return Response(found, status=201)


class PersonView(PersonBase):
    @operation(
        "getPerson",
        "Una persona y sus roles",
        tag=TAG,
        access=Permission.USERS_READ,
        answer=PersonDetailSerializer,
        description="Incluye sus roles en la plataforma y en todas las organizaciones.",
        found=True,
    )
    def get(self, request: Request, person_id: UUID) -> Response:
        return Response(self.detail(self.person(person_id)))

    @operation(
        "deletePerson",
        "Dar de baja a una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        description=(
            "Definitivo: borra sus datos personales, sus roles y sus accesos. Queda el "
            "identificador en la auditoría. Para cortar el acceso sin borrar, `suspendPerson`."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.DESTRUCTIVE,
        risk=Risk.CRITICAL,
        found=True,
        errors=(OwnAccountError, StatusError, LastOwnerError),
    )
    def delete(self, request: Request, person_id: UUID) -> Response:
        people.delete(self.actor, self.person(person_id))
        return Response(status=204)


class PersonLinkView(PersonBase):
    @operation(
        "createPersonLink",
        "Dar otro enlace de contraseña",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        answer=LinkSerializer,
        description="Quien lo tenga entra en esa cuenta. El anterior deja de valer.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(StatusError,),
    )
    def post(self, request: Request, person_id: UUID) -> Response:
        token, expires_at = people.issue_link(self.actor, self.person(person_id))
        return Response(link("set-password", token, expires_at))


class PersonSuspendView(PersonBase):
    @operation(
        "suspendPerson",
        "Suspender a una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        answer=PersonDetailSerializer,
        description="Corta en el acto sus sesiones y sus tokens. Conserva los roles.",
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(OwnAccountError, StatusError, LastOwnerError),
    )
    def post(self, request: Request, person_id: UUID) -> Response:
        person = self.person(person_id)
        people.suspend(self.actor, person)
        return Response(self.detail(person))


class PersonReactivateView(PersonBase):
    @operation(
        "reactivatePerson",
        "Reactivar a una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        answer=PersonDetailSerializer,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(StatusError,),
    )
    def post(self, request: Request, person_id: UUID) -> Response:
        person = self.person(person_id)
        people.reactivate(self.actor, person)
        return Response(self.detail(person))


class PersonSessionsView(PersonBase):
    @operation(
        "closePersonSessions",
        "Cerrar las sesiones de una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        description="Puede volver a entrar.",
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        found=True,
        errors=(OwnAccountError,),
    )
    def delete(self, request: Request, person_id: UUID) -> Response:
        people.revoke_sessions(self.actor, self.person(person_id))
        return Response(status=204)


class PersonSecondFactorView(PersonBase):
    @operation(
        "removePersonSecondFactor",
        "Retirar el segundo factor de una persona",
        tag=TAG,
        access=Permission.USERS_MANAGE,
        description=(
            "Para quien perdió el teléfono y sus códigos. Retira también sus passkeys, cierra "
            "todo lo abierto y le avisa por correo."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        found=True,
        errors=(OwnAccountError,),
    )
    def delete(self, request: Request, person_id: UUID) -> Response:
        with suppress(NoSecondFactorError):  # Ya está como se pide.
            people.remove_second_factor(self.actor, self.person(person_id))
        return Response(status=204)


def system_role_or_404(code: str, scope: Scope) -> str:
    role = SYSTEM_ROLES.get(code)
    if role is None or role.scope != scope:
        raise Http404
    return code


class PersonRoleView(PersonBase):
    @operation(
        "grantPlatformRole",
        "Conceder un rol de plataforma",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        description=(
            "`platform.owner` o `platform.auditor`. Nadie concede lo que no tiene. Los de una "
            "organización, con `grantMemberRole`."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.CRITICAL,
        found=True,
        errors=(StatusError,),
    )
    def put(self, request: Request, person_id: UUID, role: str) -> Response:
        person, code = self.person(person_id), system_role_or_404(role, Scope.PLATFORM)
        with suppress(AlreadyAssignedError):  # Ya está como se pide.
            people.assign_role(self.actor, person, code)
        return Response(status=204)

    @operation(
        "revokePlatformRole",
        "Retirar un rol de plataforma",
        tag=TAG,
        access=Permission.ROLES_ASSIGN,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        found=True,
        errors=(LastOwnerError,),
    )
    def delete(self, request: Request, person_id: UUID, role: str) -> Response:
        person, code = self.person(person_id), system_role_or_404(role, Scope.PLATFORM)
        rows = people.assignments(self.actor, person).filter(role__code=code, organization=None)
        if found := rows.first():
            people.revoke_role(self.actor, person, found.pk)
        return Response(status=204)
