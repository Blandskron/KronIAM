"""Personas: buscar, dar de alta, suspender, dar de baja y repartir roles."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from accounts import second_factor
from accounts.confirmation import recent_password_required
from accounts.forms import EmailField
from accounts.models import User
from accounts.reach import passkeys, provider_name, providers
from accounts.sessions import open_sessions
from accounts.views import form_view
from authorization import people
from authorization.access import permission_required
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Scope
from authorization.people import PeopleError
from authorization.services import is_allowed
from console.confirm import ask
from core.forms import KronForm
from installation.services import public_url
from organizations.models import Organization

PAGE_SIZE = 50


class NewPersonForm(KronForm):
    email = EmailField(label="Correo", widget=forms.EmailInput(attrs={"autocomplete": "off"}))
    display_name = forms.CharField(
        label="Nombre",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


class RoleForm(KronForm):
    role = forms.ChoiceField(label="Rol")

    def __init__(self, *args: Any, choices: list[tuple[str, str]], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [("", "Elige un rol"), *choices]  # type: ignore[attr-defined]


class DeleteForm(KronForm):
    confirm = forms.BooleanField(
        label="Entiendo que no se puede deshacer",
        error_messages={"required": "Marca la casilla para continuar."},
    )


@permission_required(Permission.USERS_READ)
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    search = request.GET.get("q", "").replace("\0", "").strip()
    found = people.people(_actor(request), search)
    context = {
        "page": Paginator(found, PAGE_SIZE).get_page(request.GET.get("page")),
        "search": search,
        "can_manage": is_allowed(request.user, Permission.USERS_MANAGE),
    }
    return render(request, "console/people/index.html", context)


@permission_required(Permission.USERS_MANAGE)
@form_view
def new(request: HttpRequest) -> HttpResponse:
    form = NewPersonForm(request.POST or None)
    if form.is_valid():
        try:
            person, token, expires_at = people.create(_actor(request), **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return _show_link(request, person, token, expires_at)
    return render(request, "console/people/new.html", {"form": form})


@permission_required(Permission.USERS_READ)
@require_safe
def detail(request: HttpRequest, person_id: UUID) -> HttpResponse:
    actor, person = _actor(request), _person(request, person_id)
    delegable = {role.code for role in people.assignable_roles(actor, _organization())}
    assignments = list(people.assignments(actor, person))
    choices = _choices(actor, {a.role.code for a in assignments})
    context = {
        "person": person,
        # Un rol ajeno al catálogo se muestra con su código y no concede nada.
        "roles": [(a, a.role.code in delegable) for a in assignments],
        "form": RoleForm(choices=choices) if choices else None,
        "can_manage": is_allowed(actor, Permission.USERS_MANAGE),
        "is_self": actor.pk == person.pk,
        "sessions": open_sessions(person).count(),
        "second_factor": second_factor.enabled(person),
        "passkeys": passkeys(person),
        "providers": [provider_name(code) for code in providers(person)],
    }
    return render(request, "console/people/detail.html", context)


@permission_required(Permission.USERS_MANAGE)
@recent_password_required
@require_POST
def link(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    try:
        token, expires_at = people.issue_link(_actor(request), person)
    except PeopleError as error:
        messages.error(request, str(error))
        return redirect("person", person_id)
    return _show_link(request, person, token, expires_at)


@permission_required(Permission.USERS_MANAGE)
@require_POST
def close_sessions(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    return _apply(
        request,
        person,
        lambda: people.revoke_sessions(_actor(request), person),
        "Sesiones cerradas.",
    )


@permission_required(Permission.USERS_MANAGE)
@recent_password_required
@require_POST
def remove_second_factor(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    question = ask(
        request,
        "Retirar el segundo factor",
        f"{person.email} podrá entrar solo con su contraseña, sus passkeys dejarán de servir y "
        "se cerrará todo lo que tenga abierto. Comprueba antes, por otro medio, que te lo pide "
        "esa persona.",
        "Retirar",
        reverse("person", args=[person.pk]),
    )
    if question:
        return question
    return _apply(
        request,
        person,
        lambda: people.remove_second_factor(_actor(request), person),
        "Segundo factor retirado. Sus sesiones se han cerrado.",
    )


@permission_required(Permission.USERS_MANAGE)
@require_POST
def suspend(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    return _apply(
        request,
        person,
        lambda: people.suspend(_actor(request), person),
        "Cuenta suspendida. Sus sesiones se han cerrado.",
    )


@permission_required(Permission.USERS_MANAGE)
@require_POST
def reactivate(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    return _apply(
        request,
        person,
        lambda: people.reactivate(_actor(request), person),
        "Cuenta reactivada, con los roles que tenía.",
    )


@permission_required(Permission.USERS_MANAGE)
@recent_password_required
@form_view
def delete(request: HttpRequest, person_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    form = DeleteForm(request.POST or None)
    if form.is_valid():
        try:
            people.delete(_actor(request), person)
        except PeopleError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Persona dada de baja. Sus datos se han borrado.")
            return redirect("people")
    return render(request, "console/people/delete.html", {"form": form, "person": person})


@permission_required(Permission.ROLES_ASSIGN)
@recent_password_required
@require_POST
def assign(request: HttpRequest, person_id: UUID) -> HttpResponse:
    actor, person = _actor(request), _person(request, person_id)
    form = RoleForm(request.POST, choices=_choices(actor))
    if not form.is_valid():
        messages.error(request, "Elige un rol de la lista.")
        return redirect("person", person_id)
    code = form.cleaned_data["role"]
    local = SYSTEM_ROLES[code].scope == Scope.ORGANIZATION
    organization = _organization() if local else None
    return _apply(
        request,
        person,
        lambda: people.assign_role(actor, person, code, organization),
        "Rol concedido.",
    )


@permission_required(Permission.ROLES_ASSIGN)
@recent_password_required
@require_POST
def revoke(request: HttpRequest, person_id: UUID, assignment_id: UUID) -> HttpResponse:
    person = _person(request, person_id)
    return _apply(
        request,
        person,
        lambda: people.revoke_role(_actor(request), person, assignment_id),
        "Rol retirado.",
    )


def _actor(request: HttpRequest) -> User:
    # ``permission_required`` ya lo garantiza.
    if not isinstance(request.user, User):
        raise Http404
    return request.user


def _person(request: HttpRequest, person_id: UUID) -> User:
    person = people.people(_actor(request)).filter(pk=person_id).first()
    if person is None:
        raise Http404
    return person


def _organization() -> Organization:
    """La única que muestra la consola hasta que se puedan crear más (E5)."""
    return Organization.objects.get(is_default=True)


def _choices(actor: User, exclude: set[str] | None = None) -> list[tuple[str, str]]:
    return [
        (role.code, role.name)
        for role in people.assignable_roles(actor, _organization())
        if role.code not in (exclude or set())
    ]


def _apply(
    request: HttpRequest, person: User, change: Callable[[], None], done: str
) -> HttpResponse:
    """Ejecuta el cambio y vuelve a la ficha con el resultado."""
    try:
        change()
    except PeopleError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, done)
    # Quien se retira su propio rol ya no puede ver la ficha.
    if not is_allowed(request.user, Permission.USERS_READ):
        return redirect("root")
    return redirect("person", person.pk)


def _show_link(
    request: HttpRequest, person: User, token: str, expires_at: datetime
) -> HttpResponse:
    """Muestra el enlace en la propia respuesta: solo se guarda su hash."""
    base = public_url()
    context = {
        "person": person,
        "link": f"{base or ''}{reverse('set-password', args=[token])}",
        "has_base": base is not None,
        "expires_at": expires_at,
    }
    return render(request, "console/people/link.html", context)
