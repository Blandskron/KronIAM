"""Organizaciones: sus miembros, sus roles, sus invitaciones y lo que exigen."""

from contextlib import suppress
from typing import Any
from uuid import UUID

from django.db.models import Q
from django.http import Http404
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.models import User
from accounts.services import TooManyLoginsError
from api.access import ApplicationAuthentication, SessionAuthentication
from api.base import ApiView, ListView, listed, require_capability
from api.fields import Email, LinkSerializer, Query, Strict, link
from api.operations import operation
from api.people import system_role_or_404
from api.rules import Effect, Recent, Risk
from applications.services import members_for
from authorization import organizations as registry
from authorization import people
from authorization.catalog import Permission
from authorization.models import GroupMember, Scope
from authorization.organizations import (
    AlreadyMemberError,
    DefaultOrganizationError,
    MembershipError,
)
from authorization.people import (
    AlreadyAssignedError,
    BeyondRoleError,
    LastOrganizationOwnerError,
    NotMemberError,
    OwnAccountError,
)
from authorization.services import is_allowed
from capabilities.catalog import INVITATIONS
from core.access import SESSION
from invitations import services as invitations
from organizations.models import Organization

TAG = "Organizaciones"
MEMBERS = "Miembros"


class OrganizationNameSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    slug = serializers.SlugField()
    name = serializers.CharField()


class OrganizationSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    slug = serializers.SlugField()
    name = serializers.CharField()
    status = serializers.ChoiceField(choices=Organization.Status.choices)
    is_default = serializers.BooleanField(help_text="La que se creó con la instancia.")
    requires_second_factor = serializers.BooleanField()
    max_login_age = serializers.IntegerField(
        allow_null=True, help_text="Horas que vale haber entrado. `null` si no pone un máximo."
    )
    created_at = serializers.DateTimeField()


class OrganizationDetailSerializer(OrganizationSerializer):
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=[p.value for p in Permission]),
        help_text="Los tuyos en ella, ahora mismo: con ellos un front decide qué enseñar.",
    )


class OrganizationBody(Strict):
    name = serializers.CharField(max_length=150)
    slug = serializers.CharField(max_length=63, help_text="Único, en minúsculas y con guiones.")


class PoliciesBody(Strict):
    requires_second_factor = serializers.BooleanField()
    max_login_age = serializers.ChoiceField(
        choices=[8, 24, 168], allow_null=True, help_text="En horas. `null` para no pedirlo."
    )


class OrganizationBase(ApiView):
    def detail(self, organization: Organization, status: int = 200) -> Response:
        organization.refresh_from_db()
        mine = [p for p in Permission if is_allowed(self.actor, p, organization)]
        data = OrganizationSerializer(organization).data
        return Response({**data, "permissions": [p.value for p in mine]}, status=status)


class OrganizationsView(OrganizationBase, ListView):
    @operation(
        "listOrganizations",
        "Organizaciones que administras",
        tag=TAG,
        access=SESSION,
        query=Query,
        answer=OrganizationSerializer(many=True),
        description=(
            "Todas para quien administra la plataforma; para los demás, las que pueden ver por "
            "dentro. Las que solo usas como miembro están en `getMe`."
        ),
    )
    def get(self, request: Request) -> Response:
        self.criteria(Query)
        return self.page(registry.visible(self.actor), OrganizationSerializer)

    @operation(
        "createOrganization",
        "Crear una organización",
        tag=TAG,
        access=Permission.ORGANIZATIONS_MANAGE,
        body=OrganizationBody,
        answer=OrganizationDetailSerializer,
        status=201,
        description="Vacía: añade después a sus miembros y dale a uno `org.owner`.",
        examples={"Crear": {"name": "Acme", "slug": "acme"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
    )
    def post(self, request: Request) -> Response:
        data = self.sent()
        return self.detail(registry.create(self.actor, data["name"], data["slug"]), status=201)


class OrganizationView(OrganizationBase):
    @operation(
        "getOrganization",
        "Una organización y tus permisos en ella",
        tag=TAG,
        access=Permission.MEMBERS_READ,
        within=True,
        answer=OrganizationDetailSerializer,
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        return self.detail(self.organization)


class PoliciesView(OrganizationBase):
    @operation(
        "setOrganizationPolicies",
        "Fijar lo que la organización exige de más",
        tag=TAG,
        access=Permission.POLICIES_MANAGE,
        within=True,
        body=PoliciesBody,
        answer=OrganizationDetailSerializer,
        description=(
            "A quien la administra y a quien entra por ella en una aplicación. Alcanza en el "
            "acto a las sesiones y los tokens abiertos. Solo restringe."
        ),
        examples={"Con segundo factor": {"requires_second_factor": True, "max_login_age": 24}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def put(self, request: Request, organization_id: UUID) -> Response:
        data = self.sent()
        registry.set_policies(
            self.actor, self.organization, data["requires_second_factor"], data["max_login_age"]
        )
        return self.detail(self.organization)


class OrganizationSuspendView(OrganizationBase):
    @operation(
        "suspendOrganization",
        "Suspender una organización",
        tag=TAG,
        access=Permission.ORGANIZATIONS_MANAGE,
        answer=OrganizationDetailSerializer,
        description="Corta en el acto los roles, las aplicaciones y los tokens que da.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.CRITICAL,
        found=True,
        errors=(DefaultOrganizationError,),
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        organization = self.named(organization_id)
        registry.set_status(self.actor, organization, active=False)
        return self.detail(organization)


class OrganizationReactivateView(OrganizationBase):
    @operation(
        "reactivateOrganization",
        "Reactivar una organización",
        tag=TAG,
        access=Permission.ORGANIZATIONS_MANAGE,
        answer=OrganizationDetailSerializer,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        found=True,
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        organization = self.named(organization_id)
        registry.set_status(self.actor, organization, active=True)
        return self.detail(organization)


# Miembros


class MemberSerializer(serializers.Serializer[Any]):
    """Lo mismo para una aplicación que para una persona: lo justo para un directorio."""

    sub = serializers.UUIDField(
        source="user.id", help_text="La persona: el `sub` de sus tokens y el `person_id` de aquí."
    )
    name = serializers.CharField(source="user.display_name")
    email = serializers.EmailField(source="user.email")
    status = serializers.ChoiceField(
        source="directory_status",
        choices=["active", "invited", "suspended"],
        help_text="De la membresía; `suspended` también si la cuenta está suspendida.",
    )


class GroupNameSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()


class MemberDetailSerializer(MemberSerializer):
    roles = serializers.ListField(
        child=serializers.CharField(),
        help_text="Roles de organización propios. Los de sus grupos están en cada grupo.",
    )
    groups = GroupNameSerializer(many=True)


class NewMemberSerializer(serializers.Serializer[Any]):
    member = MemberDetailSerializer()
    link = LinkSerializer(
        allow_null=True,
        help_text="Solo si la cuenta es nueva: con él fija su contraseña. Si ya existía, `null`.",
    )


class MembersQuery(Query):
    q = serializers.CharField(
        required=False, max_length=254, help_text="Parte del correo o del nombre."
    )


class MemberBody(Strict):
    email = Email()
    display_name = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        help_text="Solo para una cuenta nueva.",
    )


class MemberBase(ApiView):
    def member(self, person_id: UUID) -> User:
        """Un miembro de la organización de la ruta, también suspendido o invitado."""
        rows = registry.members(self.actor, self.organization)
        found = rows.filter(user_id=person_id).first()
        if found is None:
            raise Http404
        return found.user

    def shown(self, person: User) -> dict[str, Any]:
        organization = self.organization
        membership = members_for(organization).get(user=person)
        granted = registry.roles(self.actor, organization).filter(user=person)
        mine = GroupMember.objects.in_organization(organization).filter(user=person)
        rows = mine.select_related("group").order_by("group__name")
        return {
            **MemberSerializer(membership).data,
            "roles": [row.role.code for row in granted],
            "groups": GroupNameSerializer([row.group for row in rows], many=True).data,
        }


class MembersView(MemberBase, ListView):
    # A quien no trae ninguna se le responde como dice la primera: a una aplicación.
    authentication_classes = [  # noqa: RUF012 - así lo declara DRF
        ApplicationAuthentication,
        SessionAuthentication,
    ]

    @operation(
        "listOrganizationMembers",
        "Miembros de una organización",
        tag=MEMBERS,
        access=Permission.MEMBERS_READ,
        within=True,
        applications=True,
        query=MembersQuery,
        answer=MemberSerializer(many=True),
        description=(
            "Con sesión, para quien la administra. También para una aplicación con un token de "
            "credenciales de cliente de una API registrada: la organización debe usarla y "
            "haberle dado `kroniam:members:read`. Por orden de alta, sin los que salieron."
        ),
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        rows = members_for(self.organization)
        if search := self.criteria(MembersQuery).get("q"):
            matches = Q(user__email__icontains=search) | Q(user__display_name__icontains=search)
            rows = rows.filter(matches)
        return self.page(rows, MemberSerializer)

    @operation(
        "addMember",
        "Añadir a una persona a la organización",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        body=MemberBody,
        answer=NewMemberSerializer,
        status=201,
        description=(
            "Si no tiene cuenta, la crea y devuelve el enlace para su contraseña. Sin roles. "
            "Para que lo decida ella, `inviteMember`."
        ),
        examples={"Añadir": {"email": "luis@example.org", "display_name": "Luis"}},
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(AlreadyMemberError,),
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        data = self.sent()
        person, token, expires_at = registry.add_member(
            self.actor, self.organization, data["email"], data.get("display_name", "")
        )
        given = link("set-password", token, expires_at) if token and expires_at else None
        return Response({"member": self.shown(person), "link": given}, status=201)


class MemberView(MemberBase):
    @operation(
        "getMember",
        "Un miembro, con sus roles y grupos",
        tag=MEMBERS,
        access=Permission.MEMBERS_READ,
        within=True,
        answer=MemberDetailSerializer,
    )
    def get(self, request: Request, organization_id: UUID, person_id: UUID) -> Response:
        return Response(self.shown(self.member(person_id)))

    @operation(
        "removeMember",
        "Sacar a una persona de la organización",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        description="Pierde sus roles y grupos en ella. Su cuenta sigue.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        errors=(OwnAccountError, LastOrganizationOwnerError, BeyondRoleError),
    )
    def delete(self, request: Request, organization_id: UUID, person_id: UUID) -> Response:
        registry.remove_member(self.actor, self.organization, self.member(person_id))
        return Response(status=204)


class MemberSuspendView(MemberBase):
    @operation(
        "suspendMember",
        "Suspender a un miembro",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        answer=MemberDetailSerializer,
        description="Retira en el acto lo que la organización le daba, sin tocar su cuenta.",
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(OwnAccountError, MembershipError, LastOrganizationOwnerError, BeyondRoleError),
    )
    def post(self, request: Request, organization_id: UUID, person_id: UUID) -> Response:
        person = self.member(person_id)
        registry.set_member_status(self.actor, self.organization, person, active=False)
        return Response(self.shown(person))


class MemberReactivateView(MemberBase):
    @operation(
        "reactivateMember",
        "Reactivar a un miembro",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        answer=MemberDetailSerializer,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(OwnAccountError, MembershipError, BeyondRoleError),
    )
    def post(self, request: Request, organization_id: UUID, person_id: UUID) -> Response:
        person = self.member(person_id)
        registry.set_member_status(self.actor, self.organization, person, active=True)
        return Response(self.shown(person))


class MemberRoleView(MemberBase):
    @operation(
        "grantMemberRole",
        "Conceder un rol de organización",
        tag=MEMBERS,
        access=Permission.ROLES_ASSIGN,
        within=True,
        description=(
            "`org.owner` u `org.admin`, para administrar la organización en KronIAM. Nadie "
            "concede lo que no tiene. Los de una aplicación, con `grantApplicationRole`."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        errors=(NotMemberError,),
    )
    def put(self, request: Request, organization_id: UUID, person_id: UUID, role: str) -> Response:
        person, code = self.member(person_id), system_role_or_404(role, Scope.ORGANIZATION)
        with suppress(AlreadyAssignedError):  # Ya está como se pide.
            people.assign_role(self.actor, person, code, self.organization)
        return Response(status=204)

    @operation(
        "revokeMemberRole",
        "Retirar un rol de organización",
        tag=MEMBERS,
        access=Permission.ROLES_ASSIGN,
        within=True,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        errors=(LastOrganizationOwnerError,),
    )
    def delete(
        self, request: Request, organization_id: UUID, person_id: UUID, role: str
    ) -> Response:
        person, code = self.member(person_id), system_role_or_404(role, Scope.ORGANIZATION)
        rows = registry.roles(self.actor, self.organization)
        if found := rows.filter(user=person, role__code=code).first():
            people.revoke_role(self.actor, person, found.pk)
        return Response(status=204)


# Invitaciones


class InvitationSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    by_email = serializers.BooleanField(help_text="Si el enlace salió por correo.")
    expires_at = serializers.DateTimeField()


class SentInvitationSerializer(serializers.Serializer[Any]):
    expires_at = serializers.DateTimeField()
    link = LinkSerializer(
        allow_null=True, help_text="`null` si salió por correo: entonces nadie más lo ve."
    )


class InvitationBody(Strict):
    email = Email()


class InvitationsView(ApiView):
    @operation(
        "listInvitations",
        "Invitaciones sin contestar",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        answer=InvitationSerializer(many=True),
        description="Existe si la capacidad de invitar está activa.",
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        require_capability(INVITATIONS)
        return listed(invitations.pending(self.actor, self.organization), InvitationSerializer)

    @operation(
        "inviteMember",
        "Invitar por correo",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        body=InvitationBody,
        answer=SentInvitationSerializer,
        status=201,
        description=(
            "Vale siete días, sin roles. El enlace es `<dirección pública>/invitation/<token>/`. "
            "Repetirla anula la anterior. No dice si ese correo tiene cuenta."
        ),
        examples={"Invitar": {"email": "luis@example.org"}},
        effect=Effect.EXTERNAL,
        risk=Risk.MEDIUM,
        idempotent=False,
        errors=(AlreadyMemberError, TooManyLoginsError),
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        require_capability(INVITATIONS)
        sent = invitations.invite(self.actor, self.organization, self.sent()["email"])
        given = link("invitation", sent.token, sent.expires_at) if sent.token else None
        data = {"expires_at": sent.expires_at, "link": given}
        return Response(SentInvitationSerializer(data).data, status=201)


class OneInvitationView(ApiView):
    @operation(
        "cancelInvitation",
        "Anular una invitación",
        tag=MEMBERS,
        access=Permission.MEMBERS_MANAGE,
        within=True,
        effect=Effect.WRITE,
    )
    def delete(self, request: Request, organization_id: UUID, invitation_id: UUID) -> Response:
        require_capability(INVITATIONS)
        if not invitations.cancel(self.actor, self.organization, invitation_id):
            raise Http404
        return Response(status=204)
