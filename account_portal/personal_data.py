"""Llevarse los datos propios y borrar la cuenta (T4-10)."""

import json
from typing import Any

from allauth.socialaccount.models import SocialAccount
from django.contrib import auth
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from accounts import second_factor, services
from accounts.confirmation import recent_login_to_open
from accounts.models import EmailChangeLink, User
from accounts.sessions import open_sessions
from accounts.views import form_view
from applications.models import ApplicationRoleAssignment, Client
from audit.models import AuditEvent
from authorization import people
from authorization.models import GroupMember, RoleAssignment
from authorization.people import PeopleError
from core.access import session_required
from oidc.services import grants
from organizations.models import Invitation, Membership
from passkeys.services import owned


def export(user: User) -> dict[str, Any]:
    """Todo lo que KronIAM guarda de la persona, y nada de otra.

    Lo secreto no sale: ni el hash de la contraseña, ni el segundo factor, ni las claves
    públicas de sus passkeys. Tampoco quién le concedió cada cosa.
    """
    memberships = Membership.objects.across_organizations().filter(user=user)
    roles = RoleAssignment.objects.across_organizations().filter(user=user)
    app_roles = ApplicationRoleAssignment.objects.across_organizations().filter(user=user)
    invitations = Invitation.objects.across_organizations().filter(email=user.email)
    groups = GroupMember.objects.across_organizations().filter(user=user)
    events = AuditEvent.objects.filter(
        Q(subject_id=user.pk) | Q(actor_id=user.pk) | Q(responsible_id=user.pk)
    )
    return {
        "format": 1,
        "exported_at": timezone.now(),
        "account": {
            "id": user.pk,
            "email": user.email,
            "email_verified_at": user.email_verified_at,
            "requested_email": EmailChangeLink.objects.filter(user=user)
            .values_list("email", flat=True)
            .first(),
            "name": user.display_name,
            "status": user.status,
            "created_at": user.created_at,
            "last_login": user.last_login,
            "has_password": user.has_usable_password(),
            "second_factor": second_factor.enabled(user),
        },
        "organizations": [
            {"id": m.organization_id, "name": m.organization.name, "status": m.status}
            for m in memberships.select_related("organization")
        ],
        "invitations": [
            {"organization": i.organization.name, "expires_at": i.expires_at}
            for i in invitations.select_related("organization")
        ],
        "groups": [
            {"organization": g.group.organization.name, "name": g.group.name}
            for g in groups.select_related("group__organization")
        ],
        "roles": [
            {
                "role": r.role.code,
                "organization": r.organization.name if r.organization else None,
                "expires_at": r.expires_at,
            }
            for r in roles.select_related("role", "organization")
        ],
        "application_roles": [
            {
                "application": r.role.application.name,
                "role": r.role.code,
                "organization": r.organization.name,
                "expires_at": r.expires_at,
            }
            for r in app_roles.select_related("role__application", "organization")
        ],
        "agents": [
            {
                "application": c.application.name,
                "name": c.name,
                "active": c.enabled,
                "expires_at": c.expires_at,
            }
            for c in Client.objects.filter(responsible=user).order_by("created")
        ],
        "applications_with_permission": [
            {
                "application": g.consent.client.application.name,
                "scopes": sorted(g.consent.scopes),
                "granted_at": g.consent.granted_at,
            }
            for g in grants(user)
        ],
        "external_accounts": [
            {
                "provider": s.provider,
                "id": s.uid,
                "label": s.extra_data.get("label", ""),
                "linked_at": s.date_joined,
            }
            for s in SocialAccount.objects.filter(user=user)
        ],
        "passkeys": [
            {
                "name": p.data.get("name", ""),
                "created_at": p.created_at,
                "last_used_at": p.last_used_at,
            }
            for p in owned(user)
        ],
        "sessions": [
            {
                "address": s.address,
                "browser": s.user_agent,
                "authenticated_at": s.authenticated_at,
                "last_seen_at": s.last_seen_at,  # type: ignore[attr-defined]
            }
            for s in open_sessions(user)
        ],
        "activity": [_event(event, user) for event in events.order_by("created_at")],
    }


def _event(event: AuditEvent, user: User) -> dict[str, Any]:
    """De lo que hizo sobre otra persona se dice que lo hizo, no sobre quién."""
    found = {
        "at": event.created_at,
        "action": event.action,
        "outcome": event.outcome,
        "by_me": event.actor_id == user.pk,
        "by_my_agent": event.responsible_id == user.pk,
        "about_me": event.subject_id == user.pk,
    }
    if event.subject_id == user.pk:
        found["details"] = event.metadata
    return found


@session_required
@recent_login_to_open
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    return render(request, "account_portal/data.html")


@session_required
@recent_login_to_open
@require_POST
def download(request: HttpRequest) -> HttpResponse:
    user = services.logged_in(request)
    content = json.dumps(export(user), ensure_ascii=False, indent=2, default=_text)
    response = HttpResponse(content, content_type="application/json")
    response["Content-Disposition"] = 'attachment; filename="kroniam-mis-datos.json"'
    return response


def _text(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


@session_required
@recent_login_to_open
@form_view
def delete(request: HttpRequest) -> HttpResponse:
    error = ""
    if request.method == "POST" and request.POST.get("confirmed") == "1":
        try:
            people.delete_own(services.logged_in(request))
        except PeopleError as failure:
            error = str(failure)
        else:
            auth.logout(request)
            return _deleted(request)
    status = 409 if error else 200
    return render(request, "account_portal/delete.html", {"error": error}, status=status)


def _deleted(request: HttpRequest) -> HttpResponse:
    return render(request, "account_portal/deleted.html")
