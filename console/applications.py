"""Aplicaciones: registrarlas, sus clientes, sus roles y a quién se conceden."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from accounts.confirmation import recent_password_required
from accounts.forms import EmailField
from accounts.models import User
from accounts.views import form_view
from applications import machines, roles
from applications import services as registry
from applications.models import Application, ApplicationRoleAssignment, Client
from authorization import groups
from authorization.access import permission_required
from authorization.catalog import Permission
from authorization.people import NotMemberError, PeopleError
from authorization.services import is_allowed
from console.confirm import ask
from console.organizations import current
from core.forms import KronForm
from installation.services import public_url
from organizations.models import Organization

KINDS = [
    (Client.Kind.WEB, "Web: se ejecuta en un servidor y guarda un secreto"),
    (Client.Kind.FRONTEND, "Frontend: se ejecuta en el navegador o el móvil, sin secreto"),
    (Client.Kind.API, "API: no inicia sesión, solo consulta tokens con su secreto"),
    (Client.Kind.SERVICE, "Cuenta de servicio: un programa que llama a la API de la aplicación"),
    (Client.Kind.AGENT, "Agente: un sistema de IA que llama a esa API; caduca y tiene responsable"),
]


def _uris(label: str, help_text: str) -> forms.CharField:
    return forms.CharField(
        label=label,
        required=False,
        help_text=help_text,
        widget=forms.Textarea(attrs={"rows": 3, "autocomplete": "off"}),
    )


def _until(help_text: str) -> forms.DateField:
    return forms.DateField(
        label="Hasta el día",
        required=False,
        help_text=help_text,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )


def _responsible() -> EmailField:
    return EmailField(
        label="Correo del responsable",
        required=False,
        help_text="Solo de un agente: un miembro activo de la organización. Si deja de estarlo, "
        "el agente se desactiva.",
        widget=forms.EmailInput(attrs={"autocomplete": "off"}),
    )


class ApplicationForm(KronForm):
    name = forms.CharField(label="Nombre", max_length=150)
    code = forms.CharField(
        label="Código",
        max_length=63,
        help_text="Minúsculas, cifras y guiones. Es único y no cambia.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    resource = forms.CharField(
        label="Identificador de su API",
        max_length=255,
        required=False,
        help_text="Una URL https, por ejemplo https://api.notas.example.org. "
        "Solo si ofrece una API que acepte tokens de KronIAM.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )

    requires_resource = forms.BooleanField(
        label="Exigir ese identificador en cada acceso",
        required=False,
        help_text="Para un servidor MCP: sin el parámetro resource no se emite ningún token.",
    )


class OwnApplicationForm(ApplicationForm):
    """Para quien gestiona las aplicaciones de toda la plataforma."""

    first_party = forms.BooleanField(
        label="Es una aplicación propia",
        required=False,
        initial=True,
        help_text="Tus usuarios verán su nombre al entrar, sin KronIAM ni página de permiso.",
    )


class ClientForm(KronForm):
    name = forms.CharField(label="Nombre", max_length=255)
    kind = forms.ChoiceField(label="Tipo", choices=KINDS, widget=forms.RadioSelect)
    redirects = _uris(
        "Retornos tras entrar", "Uno por línea, exactos. Solo de un cliente web o frontend."
    )
    logouts = _uris("Retornos tras salir", "Uno por línea. Opcional.")
    until = _until("Incluido, en UTC. Obligatorio en un agente; opcional en un servicio.")
    responsible = _responsible()


class TermsForm(KronForm):
    until = _until("Incluido, en UTC. Un servicio puede quedar sin fecha; un agente, no.")
    responsible = _responsible()

    def __init__(self, *args: Any, client: Client, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if client.kind != Client.Kind.AGENT:
            del self.fields["responsible"]


class RedirectsForm(KronForm):
    redirects = _uris("Retornos tras entrar", "Uno por línea, exactos.")
    logouts = _uris("Retornos tras salir", "Uno por línea. Opcional.")


class RoleForm(KronForm):
    name = forms.CharField(label="Nombre", max_length=150)
    code = forms.CharField(
        label="Código",
        max_length=63,
        help_text="Lo que recibe la aplicación en el claim roles, por ejemplo editor.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


class GrantForm(KronForm):
    email = EmailField(label="Correo de la persona", widget=forms.EmailInput())
    role = forms.ChoiceField(label="Rol")
    until = forms.DateField(
        label="Hasta el día",
        required=False,
        help_text="Incluido, en UTC. Vacío: sin caducidad.",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args: Any, choices: list[tuple[str, str]], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [("", "Elige un rol"), *choices]  # type: ignore[attr-defined]


class GroupGrantForm(KronForm):
    group = forms.ChoiceField(label="Grupo")
    role = forms.ChoiceField(label="Rol")

    def __init__(
        self,
        *args: Any,
        groups: list[tuple[str, str]],
        roles: list[tuple[str, str]],
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields["group"].choices = [("", "Elige un grupo"), *groups]  # type: ignore[attr-defined]
        self.fields["role"].choices = [("", "Elige un rol"), *roles]  # type: ignore[attr-defined]
        self.auto_id = "group_%s"


# Aplicaciones


@permission_required(Permission.APPLICATIONS_READ, within=current)
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    context = {
        "applications": registry.applications(_actor(request), _organization(request)),
        "can_manage": _can_manage(request),
    }
    return render(request, "console/applications/index.html", context)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@form_view
def new(request: HttpRequest) -> HttpResponse:
    form = (OwnApplicationForm if _can_own(request) else ApplicationForm)(request.POST or None)
    if form.is_valid():
        try:
            application = registry.register(
                _actor(request), _organization(request), **form.cleaned_data
            )
        except ValidationError as error:
            _add_errors(form, error)
        else:
            messages.success(request, "Aplicación registrada. Añade ahora un cliente.")
            return redirect("application", application.pk)
    return render(request, "console/applications/new.html", {"form": form})


@permission_required(Permission.APPLICATIONS_READ, within=current)
@require_safe
def detail(request: HttpRequest, application_id: UUID) -> HttpResponse:
    actor, application = _actor(request), _application(request, application_id)
    organization = _organization(request)
    defined = roles.listing(actor, application)
    can_assign = is_allowed(actor, Permission.ROLES_ASSIGN, organization)
    choices = [(role.code, role.name) for role in defined]
    issuer = public_url()
    context = {
        "application": application,
        "clients": registry.clients(actor, application),
        "roles": defined,
        "assignments": [
            (row, row.expires_at is None or row.expires_at > timezone.now())
            for row in roles.assignments(actor, application, organization)
        ],
        "issuer": issuer,
        "discovery": f"{issuer}/.well-known/openid-configuration" if issuer else None,
        "internal": settings.KRONIAM.internal_url,
        "can_manage": _can_manage(request),
        "can_own": _can_own(request),
        "can_assign": can_assign,
        "client_form": ClientForm(),
        "role_form": RoleForm(),
        "grant_form": GrantForm(choices=choices) if can_assign and choices else None,
        "group_grants": roles.group_grants(actor, application, organization),
        "group_form": GroupGrantForm(
            groups=[(str(g.pk), g.name) for g in groups.listing(actor, organization)],
            roles=choices,
        )
        if can_assign and choices and groups.listing(actor, organization).exists()
        else None,
    }
    return render(request, "console/applications/detail.html", context)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@require_POST
def set_active(request: HttpRequest, application_id: UUID) -> HttpResponse:
    application = _application(request, application_id)
    active = request.POST.get("active") == "1"
    registry.set_active(_actor(request), application, active)
    if active:
        messages.success(request, "Aplicación activada.")
    else:
        messages.success(request, "Aplicación desactivada: nadie entra y sus tokens no valen.")
    return redirect("application", application.pk)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@require_POST
def set_first_party(request: HttpRequest, application_id: UUID) -> HttpResponse:
    """Decide en nombre de quién se pide la contraseña: solo para toda la plataforma."""
    if not _can_own(request):
        raise Http404
    application = _application(request, application_id)
    own = request.POST.get("first_party") == "1"
    registry.set_first_party(_actor(request), application, own)
    if own:
        messages.success(request, f"Quien entre verá {application.name}, no KronIAM.")
    else:
        messages.success(request, "Quien entre verá KronIAM y la página de permiso.")
    return redirect("application", application.pk)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@require_POST
def set_requires_resource(request: HttpRequest, application_id: UUID) -> HttpResponse:
    application = _application(request, application_id)
    required = request.POST.get("required") == "1"
    done = "Sin resource ya no se emite nada." if required else "resource vuelve a ser opcional."
    return _apply(
        request,
        application,
        lambda: registry.set_requires_resource(_actor(request), application, required),
        done,
    )


# Clientes


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@form_view
def add_client(request: HttpRequest, application_id: UUID) -> HttpResponse:
    application = _application(request, application_id)
    form = ClientForm(request.POST or None)
    if form.is_valid():
        data = form.cleaned_data
        try:
            client, secret = registry.add_client(
                _actor(request),
                application,
                data["name"],
                Client.Kind(data["kind"]),
                _lines(data["redirects"]),
                _lines(data["logouts"]),
                expires_at=_end_of(data["until"]),
                responsible=_person(data["responsible"]),
            )
        except ValidationError as error:
            _add_errors(form, error)
        else:
            return _show_secret(request, client, secret)
    context = {"application": application, "form": form}
    return render(request, "console/applications/new_client.html", context)


@permission_required(Permission.APPLICATIONS_READ, within=current)
@require_safe
def client(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    application = _application(request, application_id)
    current = _client(request, application, client_id)
    initial = {
        "redirects": "\n".join(current.redirect_uris.split()),
        "logouts": "\n".join(current.post_logout_redirect_uris.split()),
    }
    return _client_page(request, application, current, RedirectsForm(initial=initial))


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@require_POST
def redirects(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    """Cambia adónde vuelve la persona: pide la contraseña reciente, como el secreto."""
    application = _application(request, application_id)
    current = _client(request, application, client_id)
    form = RedirectsForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            registry.set_redirects(
                _actor(request), current, _lines(data["redirects"]), _lines(data["logouts"])
            )
        except ValidationError as error:
            _add_errors(form, error)
        else:
            messages.success(request, "Retornos guardados.")
            return redirect("application-client", application.pk, current.pk)
    return _client_page(request, application, current, form)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@require_POST
def terms(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    """Caducidad y responsable de un servicio o un agente."""
    application = _application(request, application_id)
    current = _machine(request, application, client_id)
    form = TermsForm(request.POST, client=current)
    if form.is_valid():
        data = form.cleaned_data
        try:
            machines.set_terms(
                _actor(request),
                current,
                _end_of(data["until"]),
                _person(data.get("responsible", "")),
            )
        except ValidationError as error:
            _add_errors(form, error)
        else:
            messages.success(request, "Guardado.")
            return redirect("application-client", application.pk, current.pk)
    return _client_page(request, application, _client(request, application, client_id), None, form)


@permission_required(Permission.ROLES_ASSIGN, within=current)
@recent_password_required
@require_POST
def client_role(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    """Da o retira un rol a un servicio o un agente."""
    actor, application = _actor(request), _application(request, application_id)
    current = _machine(request, application, client_id)
    defined = {role.code: role for role in roles.listing(actor, application)}
    role = defined.get(request.POST.get("role", ""))
    if role is None:
        messages.error(request, "Elige un rol.")
        return redirect("application-client", application.pk, current.pk)
    give = request.POST.get("give") == "1"
    try:
        (machines.grant_role if give else machines.revoke_role)(actor, current, role)
    except PeopleError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Rol concedido." if give else "Rol retirado.")
    return redirect("application-client", application.pk, current.pk)


def _machine(request: HttpRequest, application: Application, client_id: int) -> Client:
    found = _client(request, application, client_id)
    if not found.is_machine:
        raise Http404
    return found


def _client_page(
    request: HttpRequest,
    application: Application,
    current: Client,
    form: RedirectsForm | None,
    terms_form: TermsForm | None = None,
) -> HttpResponse:
    context: dict[str, Any] = {
        "application": application,
        "client": current,
        "form": form if current.signs_in else None,
        "can_manage": _can_manage(request),
    }
    if current.is_machine:
        given = machines.assigned(current)
        last = current.expires_at - timedelta(days=1) if current.expires_at else None
        initial = {
            "until": last.date() if last else None,
            "responsible": current.responsible.email if current.responsible else "",
        }
        context |= {
            "machine_roles": given,
            "free_roles": [
                r for r in roles.listing(_actor(request), application) if r not in given
            ],
            "can_assign": is_allowed(request.user, Permission.ROLES_ASSIGN, _organization(request)),
            "terms_form": terms_form or TermsForm(initial=initial, client=current),
        }
    return render(request, "console/applications/client.html", context)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@require_POST
def renew_secret(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    application = _application(request, application_id)
    current = _client(request, application, client_id)
    keep = {"keep": registry.SECRET_OVERLAP, "1": timedelta()}.get(
        request.POST.get("confirmed", "")
    )
    if keep is None:
        context = {"application": application, "client": current}
        return render(request, "console/applications/renew_secret.html", context)
    try:
        secret = registry.renew_secret(_actor(request), current, keep)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("application-client", application.pk, current.pk)
    return _show_secret(request, _client(request, application, client_id), secret)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@recent_password_required
@require_POST
def end_previous_secret(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    application = _application(request, application_id)
    current = _client(request, application, client_id)
    back = reverse("application-client", args=[application.pk, current.pk])
    if page := ask(
        request,
        "Anular el secreto anterior",
        f"Lo que siga usando el secreto anterior de {current.name} deja de funcionar en el acto.",
        "Anular el secreto anterior",
        back,
    ):
        return page
    registry.forget_previous_secret(_actor(request), current)
    messages.success(request, "Secreto anterior anulado.")
    return redirect(back)


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@require_POST
def set_client_enabled(request: HttpRequest, application_id: UUID, client_id: int) -> HttpResponse:
    application = _application(request, application_id)
    current = _client(request, application, client_id)
    enabled = request.POST.get("enabled") == "1"
    try:
        registry.set_client_enabled(_actor(request), current, enabled)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "Cliente activado." if enabled else "Cliente desactivado.")
    return redirect("application-client", application.pk, current.pk)


# Roles


@permission_required(Permission.APPLICATIONS_MANAGE, within=current)
@require_POST
def define_role(request: HttpRequest, application_id: UUID) -> HttpResponse:
    application = _application(request, application_id)
    form = RoleForm(request.POST)
    if form.is_valid():
        try:
            roles.define(_actor(request), application, **form.cleaned_data)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Rol creado.")
    else:
        messages.error(request, "Escribe el nombre y el código del rol.")
    return redirect("application", application.pk)


@permission_required(Permission.ROLES_ASSIGN, within=current)
@recent_password_required
@require_POST
def grant(request: HttpRequest, application_id: UUID) -> HttpResponse:
    actor, application = _actor(request), _application(request, application_id)
    defined = {role.code: role for role in roles.listing(actor, application)}
    form = GrantForm(request.POST, choices=[(code, code) for code in defined])
    if not form.is_valid():
        messages.error(request, "Revisa el correo, el rol y la fecha.")
        return redirect("application", application.pk)
    data = form.cleaned_data
    person = User.objects.filter(email=data["email"]).first()
    expires_at = _end_of(data["until"])

    def change() -> None:
        if person is None:
            raise NotMemberError
        roles.grant(actor, defined[data["role"]], person, _organization(request), expires_at)

    return _apply(request, application, change, "Rol concedido.")


@permission_required(Permission.ROLES_ASSIGN, within=current)
@recent_password_required
@require_POST
def revoke(request: HttpRequest, application_id: UUID, assignment_id: UUID) -> HttpResponse:
    actor, application = _actor(request), _application(request, application_id)
    rows = ApplicationRoleAssignment.objects.in_organization(_organization(request))
    assignment = rows.filter(pk=assignment_id, role__application=application).first()
    if assignment is None:
        raise Http404
    return _apply(request, application, lambda: roles.revoke(actor, assignment), "Rol retirado.")


@permission_required(Permission.ROLES_ASSIGN, within=current)
@recent_password_required
@require_POST
def grant_group(request: HttpRequest, application_id: UUID) -> HttpResponse:
    actor, application = _actor(request), _application(request, application_id)
    organization = _organization(request)
    defined = {role.code: role for role in roles.listing(actor, application)}
    role = defined.get(request.POST.get("role", ""))
    group = groups.find(actor, organization, _uuid(request.POST.get("group", "")))
    if role is None or group is None:
        messages.error(request, "Elige un grupo y un rol.")
        return redirect("application", application.pk)
    return _apply(
        request,
        application,
        lambda: roles.grant_to_group(actor, role, group),
        "Rol concedido al grupo.",
    )


@permission_required(Permission.ROLES_ASSIGN, within=current)
@recent_password_required
@require_POST
def revoke_group(request: HttpRequest, application_id: UUID, grant_id: UUID) -> HttpResponse:
    actor, application = _actor(request), _application(request, application_id)
    found = next(
        (
            g
            for g in roles.group_grants(actor, application, _organization(request))
            if g.pk == grant_id
        ),
        None,
    )
    if found is None:
        raise Http404
    return _apply(
        request,
        application,
        lambda: roles.revoke_from_group(actor, found.role, found.group),
        "Rol retirado al grupo.",
    )


# Comunes


def _actor(request: HttpRequest) -> User:
    if not isinstance(request.user, User):
        raise Http404
    return request.user


def _organization(request: HttpRequest) -> Organization:
    """La del selector, que ``permission_required`` ya comprobó."""
    organization: Organization = request.organization  # type: ignore[attr-defined]
    return organization


def _can_manage(request: HttpRequest) -> bool:
    return is_allowed(request.user, Permission.APPLICATIONS_MANAGE, _organization(request))


def _can_own(request: HttpRequest) -> bool:
    return is_allowed(request.user, Permission.APPLICATIONS_MANAGE)


def _application(request: HttpRequest, application_id: UUID) -> Application:
    found = registry.application(_actor(request), _organization(request), application_id)
    if found is None:
        raise Http404
    return found


def _client(request: HttpRequest, application: Application, client_id: int) -> Client:
    found = registry.clients(_actor(request), application).filter(pk=client_id).first()
    if found is None:
        raise Http404
    return found


def _end_of(day: date | None) -> datetime | None:
    """El final de ese día en UTC: el día elegido todavía vale."""
    return datetime.combine(day + timedelta(days=1), time(), UTC) if day else None


def _person(email: str) -> User | None:
    """Que sirva como responsable lo comprueba el servicio, sin decir si la cuenta existe."""
    return User.objects.filter(email=email).first() if email else None


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise Http404 from None


def _lines(value: str) -> list[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


def _add_errors(form: forms.Form, error: ValidationError) -> None:
    """Los errores del modelo, junto a su campo del formulario."""
    fields = {"redirect_uris": "redirects", "post_logout_redirect_uris": "logouts"}
    fields["expires_at"] = "until"
    if not hasattr(error, "error_dict"):
        form.add_error(None, error)
        return
    for name, problems in error.message_dict.items():
        target = fields.get(name, name)
        form.add_error(target if target in form.fields else None, problems)


def _apply(
    request: HttpRequest, application: Application, change: Callable[[], None], done: str
) -> HttpResponse:
    try:
        change()
    except (PeopleError, ValidationError) as error:
        text = str(error) if isinstance(error, PeopleError) else " ".join(error.messages)
        messages.error(request, text)
    else:
        messages.success(request, done)
    return redirect("application", application.pk)


def _show_secret(request: HttpRequest, current: Client, secret: str) -> HttpResponse:
    """El secreto solo se ve en esta respuesta: se guarda su hash."""
    context = {"application": current.application, "client": current, "secret": secret}
    return render(request, "console/applications/secret.html", context)
