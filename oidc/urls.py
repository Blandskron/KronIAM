"""El emisor está en la raíz y sus extremos, bajo ``/oauth/``."""

from django.urls import path

from oidc import views

urlpatterns = [
    path(".well-known/openid-configuration", views.metadata, name="oidc-metadata"),
    path(".well-known/oauth-authorization-server", views.metadata, name="oauth-metadata"),
    path(".well-known/oauth-protected-resource/api/v1/", views.api_metadata, name="api-metadata"),
    path("oauth/jwks.json", views.jwks, name="oidc-jwks"),
    path("oauth/authorize", views.authorize, name="oidc-authorize"),
    path("oauth/token", views.token, name="oidc-token"),
    path("oauth/userinfo", views.userinfo, name="oidc-userinfo"),
    path("oauth/revoke", views.revoke, name="oidc-revoke"),
    path("oauth/introspect", views.introspect, name="oidc-introspect"),
    path("oauth/logout", views.end_session, name="oidc-logout"),
]
