"""Django Admin: herramienta de diagnóstico, solo lectura y solo para propietarios."""

from typing import TYPE_CHECKING, Any, NoReturn

from django.contrib import admin
from django.contrib.auth.views import redirect_to_login
from django.db.models import Model, QuerySet
from django.http import Http404, HttpRequest, HttpResponse

from accounts.confirmation import confirm, console_is_idle
from accounts.models import User
from accounts.views import logout
from applications.models import (
    Application,
    ApplicationAccess,
    ApplicationRoleGroupAssignment,
    Client,
    ClientPermission,
    ClientRole,
    DefinedPermission,
)
from audit.models import AuditEvent
from authorization.models import Group, GroupMember, GroupRole, Role, RoleAssignment
from authorization.services import is_platform_owner
from capabilities.models import CapabilityRevision, CapabilityState
from core.access import public
from core.http import local_path
from core.models import SigningKey
from installation.models import InstallationState
from oidc.models import Consent
from organizations.models import Membership, Organization, OrganizationManager

if TYPE_CHECKING:
    ModelAdmin = admin.ModelAdmin[Any]
else:
    ModelAdmin = admin.ModelAdmin


class DiagnosticSite(admin.AdminSite):
    site_header = site_title = "KronIAM · Django Admin"
    index_title = "Diagnóstico (solo lectura)"
    site_url = "/console/"

    def has_permission(self, request: HttpRequest) -> bool:
        return is_platform_owner(request.user) and bool(request.user.is_superuser)

    def admin_view(self, view: Any, cacheable: bool = False) -> Any:
        protected = super().admin_view(view, cacheable)

        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            if "%00" in request.META["QUERY_STRING"]:
                # Un filtro llega a la base tal cual, y PostgreSQL falla con el carácter nulo.
                raise Http404
            idle = self.has_permission(request) and console_is_idle(request)
            if idle and (response := confirm(request)):
                return response
            return protected(request, *args, **kwargs)

        return wrapper

    @public
    def login(self, request: HttpRequest, extra_context: Any = None) -> HttpResponse:
        """Se entra por la página de KronIAM, con sus límites y su auditoría."""
        if request.user.is_authenticated:
            raise Http404
        return redirect_to_login(local_path(request.GET.get("next"), "/django-admin/"))

    def logout(self, request: HttpRequest, extra_context: Any = None) -> Any:
        return logout(request)

    def password_change(self, request: HttpRequest, extra_context: Any = None) -> NoReturn:
        raise Http404

    def password_change_done(self, request: HttpRequest, extra_context: Any = None) -> NoReturn:
        raise Http404


class ReadOnlyAdmin(ModelAdmin):
    actions = None

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        """Diagnóstico de toda la instancia: aquí sí se ven todas las organizaciones."""
        manager = self.model._default_manager
        if not isinstance(manager, OrganizationManager):
            return super().get_queryset(request)
        return manager.across_organizations().order_by(*self.get_ordering(request))

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


site = DiagnosticSite(name="admin")


def show(model: type[Model], *fields: str, filters: tuple[str, ...] = ()) -> None:
    """Muestra solo ``fields``: un campo nuevo no aparece hasta decidirlo aquí."""
    options = {"fields": fields, "list_display": fields, "list_filter": filters}
    site.register(model, type(f"{model.__name__}Admin", (ReadOnlyAdmin,), options))


show(User, "email", "display_name", "status", "is_superuser", "created_at", "last_login")
show(Organization, "name", "slug", "status", "is_default", "created_at")
show(Membership, "user", "organization", "status", "created_at")
show(Role, "code", "name", "scope", "is_system", "created_at")
show(RoleAssignment, "role", "user", "scope", "organization", "granted_by", "expires_at")
show(Group, "name", "organization", "created_at")
show(GroupMember, "group", "user", "organization", "created_at")
show(GroupRole, "group", "role", "organization", "granted_by", "created_at")
show(
    Application,
    *(
        "code",
        "name",
        "organization",
        "resource",
        "requires_resource",
        "first_party",
        "status",
        "created_at",
    ),
)
show(ApplicationAccess, "application", "organization", "created_at")
show(ApplicationRoleGroupAssignment, "role", "group", "organization", "granted_by", "created_at")
show(
    Client,
    *("client_id", "name", "application", "kind", "redirect_uris", "enabled", "created"),
    *("expires_at", "responsible", "manages_kroniam"),
)
show(ClientRole, "client", "role", "granted_by", "created_at")
show(ClientPermission, "client", "access", "permission", "granted_by", "created_at")
show(DefinedPermission, "code", "name", "application", "created_at")
show(Consent, "user", "client", "scope", "granted_at")
show(SigningKey, "kid", "signs_from", "created_at")
show(CapabilityState, "code", "switch", "latest", "active", "changed_at")
show(
    CapabilityRevision,
    *("code", "created_at", "created_by", "checked_at", "worked_at", "failure", "failing_since"),
)
show(
    AuditEvent,
    *("created_at", "action", "outcome", "actor_type", "actor_id", "actor_client"),
    *("responsible_id", "subject_id", "target_type", "target_id", "correlation_id"),
    filters=("outcome", "actor_type"),
)
show(
    InstallationState,
    *("state", "instance_id", "initialized_at", "initialized_version", "public_url"),
)
