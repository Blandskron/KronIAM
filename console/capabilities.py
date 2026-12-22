"""Centro de configuración: añadir, configurar, probar y activar capacidades."""

from collections.abc import Callable
from typing import Any

from django import forms
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from accounts.confirmation import recent_password_required, recent_password_to_open
from accounts.models import User
from accounts.services import TooManyLoginsError
from accounts.views import form_view
from audit.services import Actor
from authorization.access import permission_required
from authorization.catalog import Permission
from authorization.services import is_allowed
from capabilities import services
from capabilities.definitions import Capability, Field
from capabilities.models import CapabilityRevision
from capabilities.services import CapabilityError, InvalidValuesError, Resolved, State
from console.confirm import ask
from core.forms import KronForm
from core.http import leave

# Color de cada estado. El texto lo dice siempre.
TONES = {
    State.ACTIVE: "success",
    State.INCOMPLETE: "warning",
    State.DISABLED: "warning",
    State.FAILING: "error",
}


class ValuesForm(KronForm):
    """Un campo por dato que no fije el despliegue. Un secreto guardado nunca se escribe aquí."""

    def __init__(
        self,
        *args: Any,
        capability: Capability,
        current: Resolved,
        revision: CapabilityRevision | None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        for field in capability.fields:
            if field.name not in current.managed:
                self.fields[field.name] = _form_field(field, current, revision)


def _form_field(
    field: Field, current: Resolved, revision: CapabilityRevision | None
) -> forms.Field:
    # Los espacios los quita, si toca, la limpieza de cada campo: en un secreto cuentan.
    options: dict[str, Any] = {"label": field.label, "required": field.required}
    attrs = {"class": "k-input", "autocomplete": "off"}
    if field.choices:
        select = forms.Select(attrs={"class": "k-input"})
        return forms.ChoiceField(
            choices=field.choices, initial=current.values[field.name], widget=select, **options
        )
    if field.secret:
        text = field.help
        if revision is not None and field.name in revision.secrets:
            text = (
                f"Guardada el {revision.created_at:%Y-%m-%d}. Déjala vacía para conservarla; "
                "si cambias la conexión, escríbela otra vez."
            )
        widget = forms.PasswordInput(attrs=attrs | {"autocomplete": "new-password"})
        return forms.CharField(help_text=text, strip=False, widget=widget, **options)
    return forms.CharField(
        help_text=field.help,
        initial=current.values[field.name],
        widget=forms.TextInput(attrs=attrs),
        **options,
    )


@permission_required(Permission.SYSTEM_READ)
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    found = [_shown(status) for status in services.statuses()]
    context = {
        "used": [item for item in found if item["status"].state is not State.AVAILABLE],
        "available": [item for item in found if item["status"].state is State.AVAILABLE],
        "can_manage": is_allowed(request.user, Permission.SYSTEM_MANAGE),
    }
    return render(request, "console/capabilities/index.html", context)


@permission_required(Permission.SYSTEM_READ)
@require_safe
def detail(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    current, revision = services.latest(found)
    status = services.status(found)
    context = _shown(status) | {
        "capability": found,
        "facts": [_fact(field, current, revision) for field in found.fields],
        "given": found.given(),
        "added": status.state is not State.AVAILABLE,
        "editable": len(current.managed) < len(found.fields),
        "previous": services.previous(found),
        "checked_at": revision.checked_at if revision else None,
        "can_manage": is_allowed(request.user, Permission.SYSTEM_MANAGE),
    }
    return render(request, "console/capabilities/detail.html", context)


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_required
@require_POST
def add(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    services.add(found, _actor(request))
    return redirect("capability-configure", found.code)


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_to_open
@form_view
def configure(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    current, revision = services.latest(found)
    if revision is None or len(current.managed) == len(found.fields):
        return redirect("capability", found.code)
    form = ValuesForm(request.POST or None, capability=found, current=current, revision=revision)
    if form.is_valid():
        try:
            changed = services.configure(found, form.cleaned_data, _actor(request))
        except InvalidValuesError as error:
            for name, text in error.errors.items():
                form.add_error(name if name in form.fields else None, text)
        except CapabilityError as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request, "Guardado. Pruébalo antes de activarlo." if changed else "Sin cambios."
            )
            return redirect("capability", found.code)
    context = {
        "capability": found,
        "form": form,
        "managed": bool(current.managed),
        "given": found.given(),
    }
    return render(request, "console/capabilities/configure.html", context)


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_required
@require_POST
def check(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    if not isinstance(request.user, User):
        raise Http404
    if found.trial is not None:
        try:
            return leave(request, services.start_trial(found, request, _actor(request)))
        except (CapabilityError, TooManyLoginsError) as error:
            messages.error(request, str(error))
            return redirect("capability", found.code)
    try:
        # Solo a quien la pide: así no sirve para escribir a otras personas.
        failure = services.check(found, _actor(request), request.user.email)
    except CapabilityError as error:
        messages.error(request, str(error))
    else:
        if failure:
            messages.error(request, f"La prueba falla: {failure}")
        else:
            messages.success(request, f"Funciona. Mira el mensaje en {request.user.email}.")
    return redirect("capability", found.code)


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_required
@require_POST
def activate(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    return _apply(request, found, lambda: services.activate(found, _actor(request)), "Activada.")


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_required
@require_POST
def deactivate(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    question = ask(
        request,
        f"Desactivar {found.name}",
        "Dejará de usarse ahora mismo. Su configuración se conserva y puedes volver a activarla.",
        "Desactivar",
        reverse("capability", args=[found.code]),
    )
    if question:
        return question
    return _apply(
        request, found, lambda: services.deactivate(found, _actor(request)), "Desactivada."
    )


@permission_required(Permission.SYSTEM_MANAGE)
@recent_password_required
@require_POST
def restore(request: HttpRequest, capability: str) -> HttpResponse:
    found = _find(capability)
    return _apply(
        request,
        found,
        lambda: services.restore(found, _actor(request)),
        "Has vuelto a la última configuración que funcionó.",
    )


def _find(code: str) -> Capability:
    found = services.find(code)
    if found is None:
        raise Http404
    return found


def _actor(request: HttpRequest) -> Actor:
    # ``permission_required`` ya lo garantiza.
    if not isinstance(request.user, User):
        raise Http404
    return Actor.user(request.user.pk)


def _shown(status: services.Status) -> dict[str, Any]:
    return {"status": status, "tone": TONES.get(status.state, "")}


def _fact(
    field: Field, current: Resolved, revision: CapabilityRevision | None
) -> tuple[str, str, bool]:
    """Nombre, valor visible y si lo fija el despliegue. De un secreto, solo si lo hay."""
    value = current.values[field.name]
    managed = field.name in current.managed
    if field.name in current.unreadable:
        value = "No se puede leer"
    elif field.secret and value:
        saved = "" if managed or revision is None else f" el {revision.created_at:%Y-%m-%d}"
        value = f"Configurada{saved}"
    elif field.choices:
        value = dict(field.choices).get(value, value)
    return field.label, value, managed


def _apply(
    request: HttpRequest, capability: Capability, change: Callable[[], object], done: str
) -> HttpResponse:
    try:
        change()
    except CapabilityError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, done)
    return redirect("capability", capability.code)
