"""Lo que comparte cada página de la consola: el selector y los apartados permitidos."""

from typing import Any

from django.http import HttpRequest

from accounts.models import User
from authorization import organizations
from authorization.catalog import Permission
from authorization.services import is_allowed


def console(request: HttpRequest) -> dict[str, Any]:
    user = getattr(request, "user", None)
    if not request.path.startswith("/console/") or not isinstance(user, User):
        return {}
    from console.organizations import current

    visible = list(organizations.visible(user))
    selected = current(request)
    return {
        "console_organizations": visible if len(visible) > 1 else [],
        "console_organization": selected,
        "console_can": {
            "system": is_allowed(user, Permission.SYSTEM_READ),
            "people": is_allowed(user, Permission.USERS_READ),
            "audit": is_allowed(user, Permission.AUDIT_READ),
            "applications": is_allowed(user, Permission.APPLICATIONS_READ, selected),
            "organizations": bool(visible) and is_allowed(user, Permission.MEMBERS_READ, selected),
        },
    }
