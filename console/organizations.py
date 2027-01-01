"""Organizaciones: crearlas y suspenderlas, sus miembros, sus roles y sus grupos.

La plataforma ve todas; quien administra una organización solo ve las suyas y, dentro, lo que
su rol le deja. La organización en uso de la consola es la del selector.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from accounts.confirmation import recent_password_required
from accounts.forms import EmailField
from accounts.models import User
from accounts.services import TooManyLoginsError
from accounts.views import form_view
from applications import administration
from applications import services as apps
from applications.models import ClientPermission
from authorization import denials, groups, people
from authorization import organizations as registry
from authorization.access import permission_required
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Group, Scope
from authorization.people import BeyondRoleError, PeopleError
from authorization.services import is_allowed
from capabilities.catalog import INVITATIONS
from capabilities.email import EMAIL
from capabilities.services import in_use
from console.confirm import ask
from core.forms import KronForm
from installation.services import public_url
from invitations import services as invitations
from organizations.models import Organization

SESSION_KEY = "console_organization"


def current(request: HttpRequest, kwargs: dict[str, Any] | None = None) -> Organization:
    """La organización en uso: la del selector si aún la puede ver, o la primera que ve.

    Quien no ve ninguna recibe la de por defecto, donde el permiso se le negará.
    """
    if isinstance(request.user, User):
        mine = registry.visible(request.user)
        chosen = _uuid(str(request.session.get(SESSION_KEY, "")))
        if chosen and (found := mine.filter(pk=chosen).first()):
            return found
        if first := mine.first():
            return first
    return Organization.objects.get(is_default=True)


def from_route(request: HttpRequest, kwargs: dict[str, Any]) -> Organization:
    found = Organization.objects.filter(pk=kwargs["organization_id"]).first()
    if found is None:
        raise Http404
    return found


class OrganizationForm(KronForm):
    name = forms.CharField(label="Nombre", max_length=150)
    slug = forms.SlugField(
        label="Identificador",
        max_length=63,
        help_text="Minúsculas, cifras y guiones. Aparece en los registros y no cambia.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


class PoliciesForm(KronForm):
    second_factor = forms.BooleanField(label="Exigir segundo factor", required=False)
    max_login_age = forms.TypedChoiceField(
        label="Volver a pedir la contraseña",
        coerce=int,
        empty_value=None,
        required=False,
        choices=[
            ("", "Lo que diga KronIAM"),
            *((age.value, f"Pasados {age.label}") for age in Organization.LoginAge),
        ],
    )


class MemberForm(KronForm):
    email = EmailField(label="Correo", widget=forms.EmailInput(attrs={"autocomplete": "off"}))
    display_name = forms.CharField(
        label="Nombre",
        max_length=150,
        required=False,
        help_text="Solo si aún no tiene cuenta en KronIAM.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


class InvitationForm(KronForm):
    email = EmailField(label="Correo", widget=forms.EmailInput(attrs={"autocomplete": "off"}))


class ChoiceForm(KronForm):
    """Una lista para elegir: un rol o una persona."""

    choice = forms.ChoiceField(label="Rol")

    def __init__(
        self, *args: Any, choices: list[tuple[str, str]], label: str = "Rol", **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        field = self.fields["choice"]
        field.label = label
        field.choices = [("", f"Elige {label.lower()}"), *choices]  # type: ignore[attr-defined]


class GroupForm(KronForm):
    name = forms.CharField(label="Nombre del grupo", max_length=150)


class MachineForm(KronForm):
    """Lo que puede un servicio o un agente en la organización."""

    members = forms.ChoiceField(
        label="Miembros y grupos",
        choices=[
            ("nothing", "Nada"),
            (ClientPermission.Code.MEMBERS_READ, "Ver"),
            (ClientPermission.Code.MEMBERS_MANAGE, "Gestionar"),
        ],
        help_text="Gestionar es añadir, invitar y suspender miembros, crear grupos y decidir "
        "quién está en cada uno: también en los que dan roles de tus aplicaciones.",
    )
    applications = forms.ChoiceField(
        label="Aplicaciones",
        choices=[
            ("nothing", "Nada"),
            (ClientPermission.Code.APPLICATIONS_READ, "Ver"),
            (ClientPermission.Code.APPLICATIONS_MANAGE, "Gestionar"),
        ],
        help_text="Gestionar es registrar aplicaciones, activarlas o desactivarlas y definir sus "
        "permisos y sus roles. No crea credenciales ni concede roles.",
    )

    def __init__(self, *args: Any, codes: list[str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            # Gestionar va el último: quien gestiona también ve.
            held = [code for code, _ in field.choices if code in codes]  # type: ignore[attr-defined]
            field.initial = held[-1] if held else "nothing"

    def codes(self) -> list[str]:
        return [code for code in self.cleaned_data.values() if code != "nothing"]


# Selector


@permission_required(Permission.MEMBERS_READ, within=current)
@require_POST
def select(request: HttpRequest) -> HttpResponse:
    actor = _actor(request)
    pk = _uuid(request.POST.get("organization", ""))
    organization = registry.visible(actor).filter(pk=pk).first() if pk else None
    if organization is None:
        raise Http404
    request.session[SESSION_KEY] = str(organization.pk)
    # Vuelve al apartado en que estaba, no a una ficha de la organización anterior.
    section = request.POST.get("next", "").split("/")[2:3]
    if section == ["applications"]:
        return redirect("applications")
    return redirect("organization", organization.pk)


# Organizaciones


@permission_required(Permission.MEMBERS_READ, within=current)
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    actor = _actor(request)
    context = {
        "organizations": registry.visible(actor),
        "can_create": is_allowed(actor, Permission.ORGANIZATIONS_MANAGE),
    }
    return render(request, "console/organizations/index.html", context)


@permission_required(Permission.ORGANIZATIONS_MANAGE)
@form_view
def new(request: HttpRequest) -> HttpResponse:
    form = OrganizationForm(request.POST or None)
    if form.is_valid():
        try:
            organization = registry.create(_actor(request), **form.cleaned_data)
        except ValidationError as error:
            _add_errors(form, error)
        else:
            request.session[SESSION_KEY] = str(organization.pk)
            messages.success(request, "Organización creada. Añade ahora a quien la administra.")
            return redirect("organization", organization.pk)
    return render(request, "console/organizations/new.html", {"form": form})


@permission_required(Permission.MEMBERS_READ, within=from_route)
@require_safe
def detail(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    actor, organization = _actor(request), _organization(request)
    can_assign = is_allowed(actor, Permission.ROLES_ASSIGN, organization)
    members = list(registry.members(actor, organization))
    assignable = [r for r in people.assignable_roles(actor, organization) if _local(r.code)]
    can_manage = is_allowed(actor, Permission.MEMBERS_MANAGE, organization)
    can_invite = can_manage and in_use(INVITATIONS)
    context = {
        "organization": organization,
        "can_invite": can_invite,
        "invitations": invitations.pending(actor, organization) if can_invite else [],
        "members": members,
        "roles": list(registry.roles(actor, organization)),
        "groups": groups.listing(actor, organization),
        "can_manage": can_manage,
        "can_assign": can_assign,
        "can_suspend": is_allowed(actor, Permission.ORGANIZATIONS_MANAGE)
        and not organization.is_default,
        "role_form": _role_form(members, assignable) if can_assign and assignable else None,
        "can_set_policies": is_allowed(actor, Permission.POLICIES_MANAGE, organization),
        "group_form": GroupForm(),
        "applications": apps.used_by(actor, organization)
        if is_allowed(actor, Permission.APPLICATIONS_READ, organization)
        else [],
        # Solo quien gestiona sus aplicaciones y ve sus miembros puede dar el directorio.
        "can_share": is_allowed(actor, Permission.APPLICATIONS_MANAGE, organization)
        and is_allowed(actor, Permission.MEMBERS_READ, organization),
        "machines": [
            {"client": client, "can": abilities(codes)}
            for client, codes in administration.listing(actor, organization)
        ]
        if is_allowed(actor, Permission.APPLICATIONS_READ, organization)
        else [],
    }
    return render(request, "console/organizations/detail.html", context)


@permission_required(Permission.APPLICATIONS_MANAGE, within=from_route)
@recent_password_required
@require_POST
def directory(request: HttpRequest, organization_id: UUID, application_id: UUID) -> HttpResponse:
    """Deja o no que una aplicación que usa lea su directorio de miembros (T5-08)."""
    organization = _organization(request)
    access = next(
        (
            row
            for row, _ in apps.used_by(_actor(request), organization)
            if row.application_id == application_id
        ),
        None,
    )
    if access is None:
        raise Http404
    application = access.application
    code = Permission.MEMBERS_READ
    if request.POST.get("allow") == "1":
        change = lambda: apps.grant_permission(_actor(request), organization, application, code)  # noqa: E731
        done = f"{application.name} puede leer los miembros de {organization.name}."
    else:
        change = lambda: apps.revoke_permission(_actor(request), organization, application, code)  # noqa: E731
        done = f"{application.name} ya no lee los miembros de {organization.name}."
    return _apply(request, organization, change, done)


@permission_required(Permission.ROLES_ASSIGN, within=from_route)
@recent_password_required
@form_view
def machine(request: HttpRequest, organization_id: UUID, client_id: int) -> HttpResponse:
    """Qué puede aquí un servicio o un agente que administra KronIAM (ADR-32)."""
    actor, organization = _actor(request), _organization(request)
    rows = administration.listing(actor, organization)
    found = next(((client, codes) for client, codes in rows if client.pk == client_id), None)
    if found is None:
        raise Http404
    client, codes = found
    form = MachineForm(request.POST or None, codes=codes)
    if form.is_valid():
        chosen = form.codes()
        return _apply(
            request,
            organization,
            lambda: administration.set_permissions(actor, organization, client, chosen),
            f"Guardado. Vale desde la próxima petición de {client.name}."
            if chosen
            else f"{client.name} ya no puede nada en {organization.name}.",
        )
    context = {"organization": organization, "client": client, "form": form}
    return render(request, "console/organizations/machine.html", context)


@permission_required(Permission.ORGANIZATIONS_MANAGE)
@recent_password_required
@require_POST
def set_status(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    organization = from_route(request, {"organization_id": organization_id})
    active = request.POST.get("active") == "1"
    done = (
        "Organización reactivada." if active else "Organización suspendida: nadie entra por ella."
    )
    return _apply(
        request,
        organization,
        lambda: registry.set_status(_actor(request), organization, active),
        done,
    )


@permission_required(Permission.POLICIES_MANAGE, within=from_route)
@recent_password_required
@form_view
def policies(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    organization = _organization(request)
    initial = {
        "second_factor": organization.requires_second_factor,
        "max_login_age": organization.max_login_age,
    }
    # Sin marcar nada no llega ningún campo, y también es una respuesta.
    form = PoliciesForm(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_valid():
        registry.set_policies(_actor(request), organization, **form.cleaned_data)
        messages.success(request, "Políticas guardadas. Ya se aplican.")
        return redirect("organization", organization.pk)
    context = {"organization": organization, "form": form}
    return render(request, "console/organizations/policies.html", context)


# Miembros


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@form_view
def add_member(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    organization = _organization(request)
    form = MemberForm(request.POST or None)
    if form.is_valid():
        try:
            person, token, expires_at = registry.add_member(
                _actor(request), organization, **form.cleaned_data
            )
        except PeopleError as error:
            form.add_error(None, str(error))
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if token is None:
                messages.success(request, f"{person.email} ya tenía cuenta y ahora es miembro.")
                return redirect("organization", organization.pk)
            context = {
                "organization": organization,
                "person": person,
                "link": f"{public_url() or ''}{reverse('set-password', args=[token])}",
                "has_base": bool(public_url()),
                "expires_at": expires_at,
            }
            return render(request, "console/organizations/link.html", context)
    context = {"organization": organization, "form": form}
    return render(request, "console/organizations/new_member.html", context)


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@form_view
def invite(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    if not in_use(INVITATIONS):
        raise Http404
    organization = _organization(request)
    form = InvitationForm(request.POST or None)
    status = 200
    if form.is_valid():
        email = form.cleaned_data["email"]
        try:
            sent = invitations.invite(_actor(request), organization, email)
        except PeopleError as error:
            form.add_error(None, str(error))
        except ValidationError as error:
            form.add_error(None, error)
        except TooManyLoginsError:
            form.add_error(None, "Demasiadas invitaciones. Prueba dentro de una hora.")
            status = 429
        else:
            if not sent.token:
                messages.success(request, f"Invitación enviada a {email}.")
                return redirect("organization", organization.pk)
            context = {
                "organization": organization,
                "email": email,
                "link": f"{public_url()}{reverse('invitation', args=[sent.token])}",
                "expires_at": sent.expires_at,
            }
            return render(request, "console/organizations/invited.html", context)
    context = {"organization": organization, "form": form, "by_email": in_use(EMAIL.code)}
    return render(request, "console/organizations/invite.html", context, status=status)


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@require_POST
def cancel_invitation(
    request: HttpRequest, organization_id: UUID, invitation_id: UUID
) -> HttpResponse:
    if not in_use(INVITATIONS):
        raise Http404
    organization = _organization(request)
    if not invitations.cancel(_actor(request), organization, invitation_id):
        raise Http404
    messages.success(request, "Invitación anulada: el enlace ya no vale.")
    return redirect("organization", organization.pk)


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@require_POST
def member_status(request: HttpRequest, organization_id: UUID, person_id: UUID) -> HttpResponse:
    organization, person = _organization(request), _member(request, person_id)
    active = request.POST.get("active") == "1"
    return _apply(
        request,
        organization,
        lambda: registry.set_member_status(_actor(request), organization, person, active),
        "Membresía reactivada." if active else "Membresía suspendida.",
    )


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@recent_password_required
@require_POST
def remove_member(request: HttpRequest, organization_id: UUID, person_id: UUID) -> HttpResponse:
    organization, person = _organization(request), _member(request, person_id)
    if page := ask(
        request,
        "Sacar de la organización",
        f"{person.email} pierde en el acto los roles, los grupos y las aplicaciones que le da "
        f"{organization.name}. Su cuenta sigue, pero al añadirla otra vez entra sin nada de eso.",
        "Sacar",
        reverse("organization", args=[organization.pk]),
    ):
        return page
    return _apply(
        request,
        organization,
        lambda: registry.remove_member(_actor(request), organization, person),
        "Ya no es miembro. Su cuenta sigue.",
    )


@permission_required(Permission.ROLES_ASSIGN, within=from_route)
@recent_password_required
@require_POST
def assign(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    actor, organization = _actor(request), _organization(request)
    person = _member(request, _uuid(request.POST.get("person", "")))
    code = request.POST.get("choice", "")
    if not _local(code):
        messages.error(request, "Elige un rol de la lista.")
        return redirect("organization", organization.pk)
    return _apply(
        request,
        organization,
        lambda: people.assign_role(actor, person, code, organization),
        "Rol concedido.",
    )


@permission_required(Permission.ROLES_ASSIGN, within=from_route)
@recent_password_required
@require_POST
def revoke(
    request: HttpRequest, organization_id: UUID, person_id: UUID, assignment_id: UUID
) -> HttpResponse:
    actor, organization = _actor(request), _organization(request)
    person = _member(request, person_id)
    mine = registry.roles(actor, organization).filter(pk=assignment_id, user=person)
    if not mine.exists():
        raise Http404
    return _apply(
        request,
        organization,
        lambda: people.revoke_role(actor, person, assignment_id),
        "Rol retirado.",
    )


# Grupos


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@require_POST
def new_group(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    organization = _organization(request)
    form = GroupForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe el nombre del grupo.")
        return redirect("organization", organization.pk)
    try:
        group = groups.create(_actor(request), organization, form.cleaned_data["name"])
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("organization", organization.pk)
    messages.success(request, "Grupo creado.")
    return redirect("group", organization.pk, group.pk)


@permission_required(Permission.MEMBERS_READ, within=from_route)
@require_safe
def group(request: HttpRequest, organization_id: UUID, group_id: UUID) -> HttpResponse:
    actor, organization = _actor(request), _organization(request)
    found = _group(request, group_id)
    members = list(groups.members(actor, found))
    inside = {m.user_id for m in members}
    candidates = [
        (str(m.user_id), m.user.email)
        for m in registry.members(actor, organization).filter(status="active")
        if m.user_id not in inside
    ]
    granted = list(groups.roles(actor, found))
    have = {g.role.code for g in granted}
    assignable = [
        (r.code, r.name)
        for r in people.assignable_roles(actor, organization)
        if _local(r.code) and r.code not in have
    ]
    can_assign = is_allowed(actor, Permission.ROLES_ASSIGN, organization)
    context = {
        "organization": organization,
        "group": found,
        "members": members,
        "roles": granted,
        "can_manage": is_allowed(actor, Permission.MEMBERS_MANAGE, organization),
        "can_assign": can_assign,
        "member_form": ChoiceForm(choices=candidates, label="Persona") if candidates else None,
        "role_form": ChoiceForm(choices=assignable) if can_assign and assignable else None,
    }
    return render(request, "console/organizations/group.html", context)


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@require_POST
def group_add(request: HttpRequest, organization_id: UUID, group_id: UUID) -> HttpResponse:
    found = _group(request, group_id)
    person = _member(request, _uuid(request.POST.get("choice", "")))
    return _apply(
        request,
        found,
        lambda: groups.add_member(_actor(request), found, person),
        "Añadida al grupo.",
    )


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@require_POST
def group_remove(
    request: HttpRequest, organization_id: UUID, group_id: UUID, person_id: UUID
) -> HttpResponse:
    found = _group(request, group_id)
    person = _member(request, person_id)
    return _apply(
        request,
        found,
        lambda: groups.remove_member(_actor(request), found, person),
        "Ya no está en el grupo: pierde al momento lo que el grupo le daba.",
    )


@permission_required(Permission.ROLES_ASSIGN, within=from_route)
@recent_password_required
@require_POST
def group_grant(request: HttpRequest, organization_id: UUID, group_id: UUID) -> HttpResponse:
    found = _group(request, group_id)
    code = request.POST.get("choice", "")
    if not _local(code):
        messages.error(request, "Elige un rol de la lista.")
        return redirect("group", found.organization_id, found.pk)
    return _apply(
        request, found, lambda: groups.grant(_actor(request), found, code), "Rol concedido."
    )


@permission_required(Permission.ROLES_ASSIGN, within=from_route)
@recent_password_required
@require_POST
def group_revoke(
    request: HttpRequest, organization_id: UUID, group_id: UUID, code: str
) -> HttpResponse:
    found = _group(request, group_id)
    return _apply(
        request, found, lambda: groups.revoke(_actor(request), found, code), "Rol retirado."
    )


@permission_required(Permission.MEMBERS_MANAGE, within=from_route)
@recent_password_required
@require_POST
def group_delete(request: HttpRequest, organization_id: UUID, group_id: UUID) -> HttpResponse:
    found = _group(request, group_id)
    organization = found.organization
    if page := ask(
        request,
        f"Eliminar {found.name}",
        "Sus miembros pierden en el acto los roles que el grupo les daba. No se puede deshacer.",
        "Eliminar grupo",
        reverse("group", args=[organization.pk, found.pk]),
    ):
        return page
    try:
        groups.delete(_actor(request), found)
    except (PeopleError, PermissionDenied) as error:
        _note(request, error)
        messages.error(request, str(error) or "No puedes borrar un grupo con roles.")
        return redirect("group", organization.pk, found.pk)
    messages.success(request, "Grupo eliminado.")
    return redirect("organization", organization.pk)


# Comunes


def _actor(request: HttpRequest) -> User:
    if not isinstance(request.user, User):
        raise Http404
    return request.user


def _organization(request: HttpRequest) -> Organization:
    organization: Organization = request.organization  # type: ignore[attr-defined]
    return organization


def _member(request: HttpRequest, person_id: UUID | None) -> User:
    if person_id is None:
        raise Http404
    rows = registry.members(_actor(request), _organization(request)).filter(user_id=person_id)
    membership = rows.select_related("user").first()
    if membership is None:
        raise Http404
    return membership.user


def _group(request: HttpRequest, group_id: UUID) -> Group:
    found = groups.find(_actor(request), _organization(request), group_id)
    if found is None:
        raise Http404
    return found


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _local(code: str) -> bool:
    role = SYSTEM_ROLES.get(code)
    return role is not None and role.scope == Scope.ORGANIZATION


def abilities(codes: list[str]) -> str:
    """Lo que puede un servicio o un agente, sin repetir que quien gestiona también ve."""
    found = [
        code.label.lower()
        for code in ClientPermission.Code
        if code in codes and code.replace(":read", ":manage") not in {*codes} - {code}
    ]
    return ", ".join(found).capitalize() or "Nada todavía"


def _role_form(members: list[Any], assignable: list[Any]) -> forms.Form:
    form = ChoiceForm(choices=[(r.code, r.name) for r in assignable])
    form.fields["person"] = forms.ChoiceField(
        label="Persona",
        choices=[("", "Elige persona")]
        + [(str(m.user_id), m.user.email) for m in members if m.status == "active"],
    )
    form.fields["person"].widget.attrs["class"] = "k-input"
    form.order_fields(["person", "choice"])
    return form


def _add_errors(form: forms.Form, error: ValidationError) -> None:
    if not hasattr(error, "error_dict"):
        form.add_error(None, error)
        return
    for name, problems in error.message_dict.items():
        form.add_error(name if name in form.fields else None, problems)


def _apply(
    request: HttpRequest,
    where: Organization | Group,
    change: Callable[[], object],
    done: str,
) -> HttpResponse:
    try:
        change()
    except (PeopleError, PermissionDenied) as error:
        _note(request, error)
        messages.error(request, str(error) or "No puedes conceder o retirar ese rol.")
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, done)
    if isinstance(where, Group):
        return redirect("group", where.organization_id, where.pk)
    return redirect("organization", where.pk)


def _note(request: HttpRequest, error: Exception) -> None:
    """La consola no ofrece dar más de lo que se tiene: quien lo pide lo ha escrito a mano."""
    if isinstance(error, BeyondRoleError | PermissionDenied):
        permission: Permission = request.permission  # type: ignore[attr-defined]
        denials.note(_actor(request), permission, _organization(request), beyond_role=True)
