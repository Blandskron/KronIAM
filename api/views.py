import secrets
from typing import Any
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from api.access import ApplicationAuthentication
from api.base import ApiView
from api.pagination import Cursor, Newest, Oldest
from api.schema import openapi
from api.serializers import (
    AuditEventSerializer,
    AuditQuery,
    ErrorSerializer,
    MemberSerializer,
    MeSerializer,
    PeopleQuery,
    PersonDetailSerializer,
    PersonSerializer,
    QuerySerializer,
    RoleSerializer,
)
from applications.models import Client
from applications.services import application_may, members_for, organizations_using
from authorization import people
from authorization.access import permission_required
from authorization.auditing import events
from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import APPLICATION, SESSION
from core.middleware import SecurityHeadersMiddleware
from organizations.models import Organization

# Dos hojas fijas que ReDoc inserta sin ese valor, la primera vacía. Son de la versión instalada.
REDOC_STYLES = (
    "'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=' "
    "'sha256-QMIg+bpjm3JdElJ388KYke01izlUW0UoNOeKjpMxdgc='"
)

UNAUTHENTICATED = {401: ErrorSerializer}
FORBIDDEN = UNAUTHENTICATED | {403: ErrorSerializer}
LIST = FORBIDDEN | {400: ErrorSerializer, 404: ErrorSerializer}
DETAIL = FORBIDDEN | {404: ErrorSerializer}


class ListView(ApiView):
    """Lista paginada. Los filtros los declara ``query``."""

    pagination_class: type[Cursor]
    query: type[QuerySerializer]

    def criteria(self) -> dict[str, Any]:
        query = self.query(data=self.request.query_params.dict())
        query.is_valid(raise_exception=True)
        return dict(query.validated_data)

    def page(self, rows: Any, serializer: Any) -> Response:
        paginator = self.pagination_class()
        found = paginator.paginate_queryset(rows, self.request, self)
        return paginator.get_paginated_response(serializer(found, many=True).data)


class MeView(ApiView):
    access = SESSION

    @extend_schema(
        operation_id="getMe",
        summary="Tu cuenta y tus permisos",
        description="Basta con haber entrado. Los permisos son los que cuentan ahora mismo.",
        tags=["Cuenta"],
        responses={200: MeSerializer} | UNAUTHENTICATED,
    )
    def get(self, request: Request) -> Response:
        actor = self.actor
        granted = [permission for permission in Permission if is_allowed(actor, permission)]
        data = {
            "id": actor.pk,
            "email": actor.email,
            "display_name": actor.display_name,
            "permissions": granted,
        }
        return Response(MeSerializer(data).data)


class PeopleView(ListView):
    access = Permission.USERS_READ
    pagination_class = Oldest
    query = PeopleQuery

    @extend_schema(
        operation_id="listPeople",
        summary="Personas, por orden de alta",
        description="Sin las dadas de baja.",
        tags=["Personas"],
        parameters=[PeopleQuery],
        responses={200: PersonSerializer(many=True)} | LIST,
    )
    def get(self, request: Request) -> Response:
        return self.page(people.people(self.actor, self.criteria().get("q", "")), PersonSerializer)


class MembersView(ApiView):
    """El directorio de una organización para una aplicación que lo puede leer (T5-08)."""

    access = APPLICATION
    authentication_classes = [ApplicationAuthentication]  # noqa: RUF012
    pagination_class = Oldest

    @extend_schema(
        operation_id="listOrganizationMembers",
        summary="Miembros de una organización, para una aplicación",
        description=(
            "Con un token de credenciales de cliente de una API registrada. La organización "
            "debe usar la aplicación y haberle dado `kroniam:members:read`. Por orden de alta, "
            "sin los que salieron."
        ),
        tags=["Organizaciones"],
        responses={200: MemberSerializer(many=True)} | DETAIL,
    )
    def get(self, request: Request, organization_id: UUID) -> Response:
        client = request.auth
        if not isinstance(client, Client):  # ``HasDeclaredAccess`` ya lo exige.
            raise NotFound
        organization = Organization.objects.filter(pk=organization_id).first()
        application = client.application
        if (
            organization is None
            or not organizations_using(application).filter(pk=organization.pk).exists()
        ):
            raise NotFound
        if not application_may(application, Permission.MEMBERS_READ, organization):
            raise PermissionDenied("La organización no le dio a la aplicación este permiso.")
        paginator = self.pagination_class()
        found = paginator.paginate_queryset(members_for(organization), request, self)
        return paginator.get_paginated_response(MemberSerializer(found, many=True).data)


class PersonView(ApiView):
    access = Permission.USERS_READ

    @extend_schema(
        operation_id="getPerson",
        summary="Una persona y sus roles",
        description="Incluye sus roles en la plataforma y en todas las organizaciones.",
        tags=["Personas"],
        responses={200: PersonDetailSerializer} | DETAIL,
    )
    def get(self, request: Request, person_id: UUID) -> Response:
        person = get_object_or_404(people.people(self.actor), pk=person_id)
        roles = RoleSerializer(people.assignments(self.actor, person), many=True)
        return Response({**PersonSerializer(person).data, "roles": roles.data})


class AuditView(ListView):
    access = Permission.AUDIT_READ
    pagination_class = Newest
    query = AuditQuery

    @extend_schema(
        operation_id="listAuditEvents",
        summary="Auditoría, del hecho más reciente al más antiguo",
        description="Las personas aparecen por identificador: el hecho sobrevive a su baja.",
        tags=["Auditoría"],
        parameters=[AuditQuery],
        responses={200: AuditEventSerializer(many=True)} | LIST,
    )
    def get(self, request: Request) -> Response:
        return self.page(events(self.actor, **self.criteria()), AuditEventSerializer)


class AuditEventView(ApiView):
    access = Permission.AUDIT_READ

    @extend_schema(
        operation_id="getAuditEvent",
        summary="Un hecho de la auditoría",
        description="Con todos sus detalles.",
        tags=["Auditoría"],
        responses={200: AuditEventSerializer} | DETAIL,
    )
    def get(self, request: Request, event_id: UUID) -> Response:
        event = get_object_or_404(events(self.actor), pk=event_id)
        return Response(AuditEventSerializer(event).data)


@extend_schema(exclude=True)
class SchemaView(ApiView):
    access = Permission.SYSTEM_READ

    def get(self, request: Request) -> Response:
        return Response(openapi())


@permission_required(Permission.SYSTEM_READ)
@require_safe
def swagger(request: HttpRequest) -> HttpResponse:
    return render(request, "api/swagger.html")


@permission_required(Permission.SYSTEM_READ)
@require_safe
def redoc(request: HttpRequest) -> HttpResponse:
    # ReDoc inserta sus estilos: un valor de un solo uso evita abrir la política a cualquiera.
    nonce = secrets.token_urlsafe(16)
    response = render(request, "api/redoc.html", {"nonce": nonce})
    response["Content-Security-Policy"] = SecurityHeadersMiddleware.POLICY.replace(
        "style-src 'self'", f"style-src 'self' 'nonce-{nonce}' {REDOC_STYLES}"
    )
    return response
