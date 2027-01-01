"""Aplicaciones de una organización: sus permisos, sus roles y a quién se conceden."""

from contextlib import suppress
from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from api.access import require_policies
from api.base import ListView, listed
from api.fields import Query, Strict
from api.groups import GroupBase
from api.operations import operation
from api.organizations import OrganizationNameSerializer
from api.rules import Effect, Recent, Risk
from applications import permissions, roles
from applications import services as registry
from applications.models import Application, ApplicationPermission, ApplicationRole
from applications.roles import NotUsedError
from authorization import organizations
from authorization.catalog import Permission
from authorization.people import AlreadyAssignedError, NotAssignedError, NotMemberError
from organizations.models import Organization

TAG = "Aplicaciones"
ROLES = "Roles y permisos"


class ApplicationNameSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()


class ApplicationSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    code = serializers.CharField(help_text="Único en la instancia.")
    name = serializers.CharField()
    status = serializers.ChoiceField(choices=Application.Status.choices)
    resource = serializers.CharField(
        help_text="La audiencia de los tokens de su API. Vacío si no tiene."
    )
    requires_resource = serializers.BooleanField(
        help_text="Si hay que pedir `resource` para entrar, como en un servidor MCP."
    )
    first_party = serializers.BooleanField(help_text="Si entra sin pedir permiso a la persona.")
    owned = serializers.SerializerMethodField(
        help_text="Si es de esta organización: solo entonces se puede cambiar desde aquí."
    )
    in_use = serializers.SerializerMethodField(
        help_text="Si los miembros de esta organización pueden entrar en ella."
    )
    reads_members = serializers.SerializerMethodField(
        help_text="Si esta organización le deja leer su directorio de miembros."
    )
    created_at = serializers.DateTimeField()

    def get_owned(self, application: Application) -> bool:
        return bool(application.organization_id == self.context["organization"].pk)

    def get_in_use(self, application: Application) -> bool:
        return application.pk in self.context["used"]

    def get_reads_members(self, application: Application) -> bool:
        return bool(self.context["used"].get(application.pk))


class ApplicationBody(Strict):
    code = serializers.CharField(max_length=63, help_text="En minúsculas. No cambia.")
    name = serializers.CharField(max_length=150)
    resource = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        help_text="La dirección de su API, si tiene.",
    )
    requires_resource = serializers.BooleanField(required=False)


class ApplicationChanges(Strict):
    active = serializers.BooleanField(
        required=False, help_text="Desactivada, nadie entra y sus tokens dejan de valer."
    )
    requires_resource = serializers.BooleanField(required=False)


class ApplicationBase(GroupBase):
    def owned(self, application_id: UUID) -> Application:
        found = registry.application(self.who, self.organization, application_id)
        if found is None:
            raise Http404
        return found

    def reachable(self, application_id: UUID) -> Application:
        """Suya o que usa: puede conceder sus roles aunque sea de otra."""
        rows = registry.reachable(self.who, self.organization)
        found = rows.select_related("organization").filter(pk=application_id).first()
        if found is None:
            raise Http404
        return found

    def role(self, application: Application, code: str) -> ApplicationRole:
        found = roles.offered(self.who, application, self.organization).filter(code=code).first()
        if found is None:
            raise Http404
        return found

    def described(self, *found: Application) -> list[Any]:
        used = registry.used_by(self.who, self.organization)
        context = {
            "organization": self.organization,
            "used": {access.application_id: reads for access, reads in used},
        }
        return list(ApplicationSerializer(found, many=True, context=context).data)

    def shown_now(self, application: Application, status: int = 200) -> Response:
        application.refresh_from_db()
        return Response(self.described(application)[0], status=status)


class ApplicationsView(ApplicationBase):
    @operation(
        "listApplications",
        "Aplicaciones de la organización",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=ApplicationSerializer(many=True),
        description="Las suyas y las que usa, aunque sean de otra.",
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        found = registry.reachable(self.who, self.organization).order_by("name", "code")
        return Response({"results": self.described(*found)})

    @operation(
        "registerApplication",
        "Registrar una aplicación",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=ApplicationBody,
        answer=ApplicationSerializer,
        status=201,
        description=(
            "La organización empieza a usarla. Después, `addClient` para que se identifique y "
            "`defineApplicationRole` para lo que puede cada quien."
        ),
        examples={
            "Con API": {
                "code": "tienda",
                "name": "Tienda",
                "resource": "https://api.tienda.example.org/",
            }
        },
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        idempotent=False,
    )
    def post(self, request: Request, organization_id: UUID) -> Response:
        application = registry.register(self.who, self.organization, **self.sent())
        return self.shown_now(application, status=201)


class ApplicationView(ApplicationBase):
    @operation(
        "getApplication",
        "Una aplicación",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=ApplicationSerializer,
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        return self.shown_now(self.reachable(application_id))

    @operation(
        "updateApplication",
        "Activar, desactivar o cambiar una aplicación",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=ApplicationChanges,
        answer=ApplicationSerializer,
        description="Solo cambia lo que envías.",
        examples={"Desactivar": {"active": False}},
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def patch(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application, data = self.owned(application_id), self.sent()
        with transaction.atomic():
            if "active" in data:
                registry.set_active(self.who, application, data["active"])
            if "requires_resource" in data:
                registry.set_requires_resource(self.who, application, data["requires_resource"])
        return self.shown_now(application)


class FirstPartyView(ApplicationBase):
    @operation(
        "trustApplication",
        "Marcar una aplicación como propia",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        description=(
            "Entra sin pedir permiso a la persona, y la página de acceso muestra su nombre. Hace "
            "falta el permiso en toda la plataforma."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        found=True,
    )
    def put(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self._set(organization_id, application_id, first_party=True)
        return Response(status=204)

    @operation(
        "distrustApplication",
        "Dejar de tratar una aplicación como propia",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        found=True,
    )
    def delete(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self._set(organization_id, application_id, first_party=False)
        return Response(status=204)

    def _set(self, organization_id: UUID, application_id: UUID, *, first_party: bool) -> None:
        self.organization = self.named(organization_id)
        require_policies(self.http, self.organization)
        registry.set_first_party(self.actor, self.owned(application_id), first_party)


class DirectoryView(ApplicationBase):
    @operation(
        "allowDirectory",
        "Dejar que la aplicación lea el directorio",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        description=(
            "Con el token de su cliente API, `listOrganizationMembers` de esta organización: "
            "identificador, nombre, correo y estado de cada miembro."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def put(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self._set(application_id, registry.grant_permission)
        return Response(status=204)

    @operation(
        "denyDirectory",
        "Dejar de compartir el directorio",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
    )
    def delete(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self._set(application_id, registry.revoke_permission)
        return Response(status=204)

    def _set(self, application_id: UUID, change: Any) -> None:
        code = ApplicationPermission.Code.MEMBERS_READ
        change(self.actor, self.organization, self.reachable(application_id), code)


# Organizaciones que la usan


class ApplicationOrganizationsView(ApplicationBase, ListView):
    @operation(
        "listApplicationOrganizations",
        "Organizaciones que usan una aplicación",
        tag=TAG,
        access=Permission.APPLICATIONS_READ,
        within=True,
        query=Query,
        answer=OrganizationNameSerializer(many=True),
        description="De las que la usan, las que tú administras.",
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self.criteria(Query)
        using = registry.organizations_using(self.owned(application_id))
        rows = organizations.visible(self.who).filter(pk__in=using.values("pk"))
        return self.page(rows, OrganizationNameSerializer)


class ApplicationOrganizationView(ApplicationBase):
    @operation(
        "giveApplication",
        "Dar la aplicación a otra organización",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        description="Hace falta poder gestionar las aplicaciones de las dos.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
    )
    def put(
        self, request: Request, organization_id: UUID, application_id: UUID, other_id: UUID
    ) -> Response:
        registry.give(self.actor, self.owned(application_id), self._other(other_id))
        return Response(status=204)

    @operation(
        "withdrawApplication",
        "Retirar la aplicación a otra organización",
        tag=TAG,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        description="Sus miembros dejan de poder entrar en el acto.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def delete(
        self, request: Request, organization_id: UUID, application_id: UUID, other_id: UUID
    ) -> Response:
        registry.withdraw(self.actor, self.owned(application_id), self._other(other_id))
        return Response(status=204)

    def _other(self, other_id: UUID) -> Organization:
        found = organizations.visible(self.actor).filter(pk=other_id).first()
        if found is None:
            raise Http404
        return found


# Permisos y roles que define la aplicación


class DefinedPermissionSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(help_text="`recurso:acción`, como `facturas:leer`.")
    name = serializers.CharField()


class DefinedPermissionBody(Strict):
    code = serializers.CharField(max_length=100, help_text="`recurso:acción`, en minúsculas.")
    name = serializers.CharField(max_length=150, help_text="Para personas.")


class ApplicationRoleSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    name = serializers.CharField()
    permissions = serializers.SerializerMethodField()

    def get_permissions(self, role: ApplicationRole) -> list[str]:
        return sorted(permission.code for permission in role.permissions.all())


class ApplicationRoleBody(Strict):
    code = serializers.CharField(max_length=63, help_text="En minúsculas. No cambia.")
    name = serializers.CharField(max_length=150)
    permissions = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        max_length=500,
        help_text="Códigos ya definidos con `definePermission`.",
    )


class RolePermissionsBody(Strict):
    permissions = serializers.ListField(
        child=serializers.CharField(max_length=100),
        max_length=500,
        help_text="La lista entera: lo que no esté, se retira.",
    )


class DefinedPermissionsView(ApplicationBase):
    @operation(
        "listPermissions",
        "Permisos que define la aplicación",
        tag=ROLES,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=DefinedPermissionSerializer(many=True),
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application = self.reachable(application_id)
        found = permissions.offered(self.who, application, self.organization)
        return listed(found, DefinedPermissionSerializer)

    @operation(
        "definePermission",
        "Definir un permiso",
        tag=ROLES,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=DefinedPermissionBody,
        answer=DefinedPermissionSerializer,
        status=201,
        description=(
            "Algo que se puede hacer en la aplicación. No lo tiene nadie hasta ponerlo en un "
            "rol. Lo comprueba la aplicación, que lo recibe al introspeccionar un token, en "
            "`userinfo` o en `getMyAccess`."
        ),
        examples={"Definir": {"code": "facturas:leer", "name": "Ver las facturas"}},
        effect=Effect.WRITE,
        idempotent=False,
    )
    def post(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        found = permissions.define(self.who, self.owned(application_id), **self.sent())
        return Response(DefinedPermissionSerializer(found).data, status=201)


class DefinedPermissionView(ApplicationBase):
    @operation(
        "deletePermission",
        "Eliminar un permiso",
        tag=ROLES,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        description="Desaparece también de los roles que lo daban.",
        recent=Recent.PASSWORD,
        effect=Effect.DESTRUCTIVE,
        risk=Risk.HIGH,
    )
    def delete(
        self, request: Request, organization_id: UUID, application_id: UUID, permission: str
    ) -> Response:
        if not permissions.delete(self.actor, self.owned(application_id), permission):
            raise Http404
        return Response(status=204)


class ApplicationRolesView(ApplicationBase):
    @operation(
        "listApplicationRoles",
        "Roles que define la aplicación",
        tag=ROLES,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=ApplicationRoleSerializer(many=True),
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application = self.reachable(application_id)
        found = roles.offered(self.who, application, self.organization)
        return listed(found.prefetch_related("permissions"), ApplicationRoleSerializer)

    @operation(
        "defineApplicationRole",
        "Definir un rol",
        tag=ROLES,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=ApplicationRoleBody,
        answer=ApplicationRoleSerializer,
        status=201,
        description=(
            "Junta permisos con un nombre. En KronIAM no da poder: lo interpreta la aplicación. "
            "Nadie lo tiene hasta `grantApplicationRole` o `grantApplicationRoleToGroup`."
        ),
        examples={
            "Definir": {
                "code": "contable",
                "name": "Contable",
                "permissions": ["facturas:leer", "facturas:crear"],
            }
        },
        effect=Effect.WRITE,
        idempotent=False,
    )
    def post(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application, data = self.owned(application_id), self.sent()
        with transaction.atomic():
            role = roles.define(self.who, application, data["code"], data["name"])
            if given := data.get("permissions"):
                permissions.assign(self.who, role, given)
        return Response(ApplicationRoleSerializer(role).data, status=201)


class ApplicationRoleView(ApplicationBase):
    @operation(
        "deleteApplicationRole",
        "Eliminar un rol",
        tag=ROLES,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        description="Lo pierde quien lo tuviera, en todas las organizaciones que la usan.",
        recent=Recent.PASSWORD,
        effect=Effect.DESTRUCTIVE,
        risk=Risk.HIGH,
    )
    def delete(
        self, request: Request, organization_id: UUID, application_id: UUID, role: str
    ) -> Response:
        roles.delete(self.actor, self.role(self.owned(application_id), role))
        return Response(status=204)


class RolePermissionsView(ApplicationBase):
    @operation(
        "setRolePermissions",
        "Decidir qué permisos da un rol",
        tag=ROLES,
        access=Permission.APPLICATIONS_MANAGE,
        within=True,
        body=RolePermissionsBody,
        answer=ApplicationRoleSerializer,
        description=(
            "Cambia en el acto lo que puede quien ya lo tiene, en todas las organizaciones que "
            "la usan."
        ),
        examples={"Solo leer": {"permissions": ["facturas:leer"]}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
    )
    def put(
        self, request: Request, organization_id: UUID, application_id: UUID, role: str
    ) -> Response:
        found = self.role(self.owned(application_id), role)
        permissions.assign(self.actor, found, self.sent()["permissions"])
        return Response(ApplicationRoleSerializer(found).data)


# A quién se conceden, en la organización de la ruta


class HolderSerializer(serializers.Serializer[Any]):
    sub = serializers.UUIDField(source="user.id", help_text="La persona.")
    name = serializers.CharField(source="user.display_name")
    email = serializers.EmailField(source="user.email")
    role = serializers.CharField(source="role.code")
    expires_at = serializers.DateTimeField(allow_null=True)
    in_force = serializers.SerializerMethodField(help_text="`false` si ya caducó.")

    def get_in_force(self, row: Any) -> bool:
        return row.expires_at is None or row.expires_at > timezone.now()


class HolderGroupSerializer(serializers.Serializer[Any]):
    group_id = serializers.UUIDField()
    name = serializers.CharField(source="group.name")
    role = serializers.CharField(source="role.code")


class GrantBody(Strict):
    expires_at = serializers.DateTimeField(
        required=False, allow_null=True, help_text="Sin ella no caduca."
    )


class HoldersView(ApplicationBase, ListView):
    @operation(
        "listApplicationRoleHolders",
        "Personas con roles en la aplicación",
        tag=ROLES,
        access=Permission.APPLICATIONS_READ,
        within=True,
        query=Query,
        answer=HolderSerializer(many=True),
        description=(
            "Los concedidos a cada persona en esta organización, una fila por rol, también los "
            "caducados. Los que llegan por un grupo están en `listApplicationRoleGroups`."
        ),
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        self.criteria(Query)
        application = self.reachable(application_id)
        rows = roles.assignments(self.who, application, self.organization)
        return self.page(rows, HolderSerializer)


class HolderRoleView(ApplicationBase):
    @operation(
        "grantApplicationRole",
        "Conceder un rol de la aplicación a una persona",
        tag=ROLES,
        access=Permission.ROLES_ASSIGN,
        within=True,
        body=GrantBody,
        description=(
            "Vale en esta organización, mientras use la aplicación y la persona sea miembro "
            "activo. Repetirlo con otra fecha la cambia."
        ),
        examples={"Hasta junio": {"expires_at": "2027-06-30T23:59:59Z"}},
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(NotUsedError, NotMemberError),
    )
    def put(
        self,
        request: Request,
        organization_id: UUID,
        application_id: UUID,
        person_id: UUID,
        role: str,
    ) -> Response:
        application, person = self.reachable(application_id), self.member(person_id)
        found, expires_at = self.role(application, role), self.sent().get("expires_at")
        with transaction.atomic():
            rows = roles.assignments(self.actor, application, self.organization)
            current = rows.filter(role=found, user=person).first()
            if current and current.expires_at != expires_at:
                roles.revoke(self.actor, current)
            with suppress(AlreadyAssignedError):  # Ya está como se pide.
                roles.grant(self.actor, found, person, self.organization, expires_at)
        return Response(status=204)

    @operation(
        "revokeApplicationRole",
        "Retirar un rol de la aplicación a una persona",
        tag=ROLES,
        access=Permission.ROLES_ASSIGN,
        within=True,
        description="Deja de contar en el acto. Si lo tiene también por un grupo, lo conserva.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
    )
    def delete(
        self,
        request: Request,
        organization_id: UUID,
        application_id: UUID,
        person_id: UUID,
        role: str,
    ) -> Response:
        application, person = self.reachable(application_id), self.member(person_id)
        found = self.role(application, role)
        rows = roles.assignments(self.actor, application, self.organization)
        if current := rows.filter(role=found, user=person).first():
            with suppress(NotAssignedError):  # Ya está como se pide.
                roles.revoke(self.actor, current)
        return Response(status=204)


class HolderGroupsView(ApplicationBase):
    @operation(
        "listApplicationRoleGroups",
        "Grupos con roles en la aplicación",
        tag=ROLES,
        access=Permission.APPLICATIONS_READ,
        within=True,
        answer=HolderGroupSerializer(many=True),
    )
    def get(self, request: Request, organization_id: UUID, application_id: UUID) -> Response:
        application = self.reachable(application_id)
        rows = roles.group_grants(self.who, application, self.organization)
        return listed(rows, HolderGroupSerializer)


class HolderGroupRoleView(ApplicationBase):
    @operation(
        "grantApplicationRoleToGroup",
        "Conceder un rol de la aplicación a un grupo",
        tag=ROLES,
        access=Permission.ROLES_ASSIGN,
        within=True,
        description="Lo tiene cada miembro del grupo mientras siga en él.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        errors=(NotUsedError,),
    )
    def put(
        self,
        request: Request,
        organization_id: UUID,
        application_id: UUID,
        group_id: UUID,
        role: str,
    ) -> Response:
        application, group = self.reachable(application_id), self.group(group_id)
        with suppress(AlreadyAssignedError):  # Ya está como se pide.
            roles.grant_to_group(self.actor, self.role(application, role), group)
        return Response(status=204)

    @operation(
        "revokeApplicationRoleFromGroup",
        "Retirar un rol de la aplicación a un grupo",
        tag=ROLES,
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
        group_id: UUID,
        role: str,
    ) -> Response:
        application, group = self.reachable(application_id), self.group(group_id)
        with suppress(NotAssignedError):  # Ya está como se pide.
            roles.revoke_from_group(self.actor, self.role(application, role), group)
        return Response(status=204)
