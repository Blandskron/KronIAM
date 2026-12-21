"""Auditoría: qué ha pasado, quién lo hizo y cuándo."""

from datetime import UTC, datetime, time
from typing import Any
from uuid import UUID

from django import forms
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from accounts.models import User
from audit.catalog import ACTIONS
from audit.models import AuditEvent
from authorization import people
from authorization.access import permission_required
from authorization.auditing import events
from authorization.catalog import Permission
from core.forms import KronForm

PAGE_SIZE = 50


class PersonField(forms.CharField):
    """Correo o identificador. Quien se dio de baja ya solo tiene identificador."""

    def clean(self, value: Any) -> UUID | None:
        text = super().clean(value)
        if not text:
            return None
        if identifier := _uuid(text):
            return identifier
        try:
            return User.objects.get_by_natural_key(text).pk
        except User.DoesNotExist:
            raise forms.ValidationError("No hay nadie con ese correo.") from None


class AuditForm(KronForm):
    actor_id = PersonField(label="Quién", max_length=254, required=False)
    subject_id = PersonField(label="A quién", max_length=254, required=False)
    action = forms.ChoiceField(
        label="Hecho",
        choices=[("", "Todos"), *sorted(ACTIONS.items(), key=lambda item: item[1])],
        required=False,
    )
    outcome = forms.ChoiceField(
        label="Resultado", choices=[("", "Todos"), *AuditEvent.Outcome.choices], required=False
    )
    since = forms.DateField(
        label="Desde", widget=forms.DateInput({"type": "date"}, "%Y-%m-%d"), required=False
    )
    until = forms.DateField(
        label="Hasta", widget=forms.DateInput({"type": "date"}, "%Y-%m-%d"), required=False
    )

    def criteria(self) -> dict[str, Any]:
        found = dict(self.cleaned_data)
        # Días completos, en UTC como todo lo que muestra la consola.
        for name, edge in (("since", time.min), ("until", time.max)):
            if found[name]:
                found[name] = datetime.combine(found[name], edge, UTC)
        return found


@permission_required(Permission.AUDIT_READ)
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    form = AuditForm(request.GET)
    found: list[AuditEvent] = []
    if form.is_valid():
        rows = events(_actor(request), **form.criteria())
        if before := _uuid(request.GET.get("before", "")):
            rows = rows.filter(pk__lt=before)
        found = list(rows[: PAGE_SIZE + 1])
    page = found[:PAGE_SIZE]
    context = {
        "form": form,
        "rows": _described(request, page),
        # Sin contar el total, que con muchos hechos sería lento.
        "next": page[-1].pk if len(found) > PAGE_SIZE else None,
        "before": request.GET.get("before"),
    }
    return render(request, "console/audit/index.html", context)


@permission_required(Permission.AUDIT_READ)
@require_safe
def detail(request: HttpRequest, event_id: UUID) -> HttpResponse:
    event = events(_actor(request)).filter(pk=event_id).first()
    if event is None:
        raise Http404
    (row,) = _described(request, [event])
    return render(request, "console/audit/detail.html", {"row": row, "event": event})


def _described(request: HttpRequest, found: list[AuditEvent]) -> list[dict[str, Any]]:
    """Cada hecho con su nombre y el correo actual de las personas, si aún lo tienen."""
    ids = {i for event in found for i in (event.actor_id, event.subject_id) if i}
    known = people.people(_actor(request)).filter(pk__in=ids)
    emails = dict(known.values_list("pk", "email"))
    return [
        {
            "event": event,
            "action": ACTIONS.get(event.action, event.action),
            "actor": emails.get(event.actor_id, event.actor_id)
            if event.actor_id
            else event.get_actor_type_display(),
            "subject": emails.get(event.subject_id, event.subject_id) if event.subject_id else "",
        }
        for event in found
    ]


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _actor(request: HttpRequest) -> User:
    # ``permission_required`` ya lo garantiza.
    if not isinstance(request.user, User):
        raise Http404
    return request.user
