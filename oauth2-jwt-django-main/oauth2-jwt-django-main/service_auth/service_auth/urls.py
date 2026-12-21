from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from rest_framework_simplejwt.views import TokenRefreshView

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="docs:swagger-ui", permanent=False)),
    path("admin/", admin.site.urls),
    path("api/auth/", include("users.urls")),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("o/", include("oauth2_provider.urls", namespace="oauth2_provider")),
    path("", include("docs.urls")),
]
