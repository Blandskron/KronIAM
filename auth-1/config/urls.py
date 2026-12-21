import logging

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


logger = logging.getLogger(__name__)


def healthz(_request):
    """Liveness: the process answers HTTP. Never touches dependencies."""
    return JsonResponse({"status": "ok"})


def readyz(_request):
    """Readiness: the database accepts queries, so the service can serve traffic."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.warning("readiness_check dependency=database outcome=unavailable")
        return JsonResponse({"status": "unavailable", "checks": {"database": "unavailable"}}, status=503)
    return JsonResponse({"status": "ok", "checks": {"database": "ok"}})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", healthz, name="health"),
    path("healthz/", healthz, name="healthz"),
    path("readyz/", readyz, name="readyz"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/contact/", include("apps.contact.urls")),
    path("api/v1/tenants/", include("apps.tenants.urls")),
    path("api/v1/rbac/", include("apps.rbac.urls")),
    path("api/v1/sessions/", include("apps.sessions.urls")),
    path("api/v1/audit/", include("apps.audit.urls")),
    path("api/v1/security/", include("apps.security.urls")),
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
    re_path(r"^.*$", RedirectView.as_view(url="/api/docs/", permanent=False), name="api-docs-fallback"),
]
