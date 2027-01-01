from django.urls import URLPattern, URLResolver, include, path

from console.admin import site
from core import health, http, theme

handler400 = "core.http.invalid"
handler404 = "core.http.missing"
handler500 = "core.http.failed"
urlpatterns: list[URLPattern | URLResolver] = [
    path("health/live", health.live, name="health-live"),
    path("health/ready", health.ready, name="health-ready"),
    path("theme/", theme.choose, name="theme"),
    path("leave/<str:key>/", http.leaving, name="leave"),
    path("setup/", include("installation.urls")),
    path("django-admin/", site.urls),
    path("", include("accounts.urls")),
    path("", include("email_access.urls")),
    path("", include("social_access.urls")),
    path("", include("passkeys.urls")),
    path("", include("invitations.urls")),
    path("account/", include("account_portal.urls")),
    path("api/", include("api.urls")),
    path("", include("oidc.urls")),
    path("", include("console.urls")),
]
