"""Lo que comparte cada página de la consola: el selector y los apartados permitidos."""

from typing import Any

from django.http import HttpRequest
from django.urls import reverse

from accounts.models import User
from authorization import organizations
from authorization.catalog import Permission
from authorization.services import is_allowed

# La navegación, en orden: nombre, ruta, permiso y si se mira en la organización en uso.
# Un apartado nuevo es una línea aquí.
SECTIONS = (
    ("Inicio", "console", Permission.SYSTEM_READ, False),
    ("Organizaciones", "organizations", Permission.MEMBERS_READ, True),
    ("Aplicaciones", "applications", Permission.APPLICATIONS_READ, True),
    ("Personas", "people", Permission.USERS_READ, False),
    ("Auditoría", "audit", Permission.AUDIT_READ, False),
    ("Capacidades", "capabilities", Permission.SYSTEM_READ, False),
    ("Sistema", "console-system", Permission.SYSTEM_READ, False),
)


def console(request: HttpRequest) -> dict[str, Any]:
    user = getattr(request, "user", None)
    if not request.path.startswith("/console/") or not isinstance(user, User):
        return {}
    from console.organizations import current

    visible = list(organizations.visible(user))
    selected = current(request)
    sections = []
    for label, name, permission, local in SECTIONS:
        if (local and not visible) or not is_allowed(user, permission, selected if local else None):
            continue
        url = reverse(name)
        # Inicio es el principio de todas las rutas: solo coincide entera.
        here = request.path == url if name == "console" else request.path.startswith(url)
        sections.append({"label": label, "url": url, "current": here})
    return {
        "console_organizations": visible if len(visible) > 1 else [],
        "console_organization": selected,
        "sections": sections,
    }
