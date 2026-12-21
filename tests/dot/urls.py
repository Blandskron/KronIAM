"""Issuer en la raíz y extremos bajo ``/oauth/``, sin las pantallas de gestión de DOT."""

from django.urls import include, path
from oauth2_provider import views

from dot.extension import AuthorizationView, IntrospectView, TokenView

oidc = [
    path(
        ".well-known/openid-configuration",
        views.ConnectDiscoveryInfoView.as_view(),
        name="oidc-connect-discovery-info",
    ),
    path(
        ".well-known/oauth-authorization-server",
        views.OAuthServerMetadataView.as_view(),
        name="oauth-server-metadata",
    ),
    path("oauth/jwks.json", views.JwksInfoView.as_view(), name="jwks-info"),
    path("oauth/authorize", views.AuthorizationView.as_view(), name="authorize"),
    path("oauth/token", views.TokenView.as_view(), name="token"),
    path("oauth/revoke", views.RevokeTokenView.as_view(), name="revoke-token"),
    path("oauth/introspect", views.IntrospectTokenView.as_view(), name="introspect"),
    path("oauth/userinfo", views.UserInfoView.as_view(), name="user-info"),
    path("oauth/logout", views.RPInitiatedLogoutView.as_view(), name="rp-initiated-logout"),
    path("extended/authorize", AuthorizationView.as_view()),
    path("extended/token", TokenView.as_view()),
    path("extended/introspect", IntrospectView.as_view()),
]
urlpatterns = [path("", include((oidc, "oauth2_provider"))), path("", include("config.urls"))]
