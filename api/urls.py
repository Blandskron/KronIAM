from django.urls import path

from api import views

urlpatterns = [
    path("docs/", views.swagger, name="api-docs"),
    path("redoc/", views.redoc, name="api-redoc"),
    path("v1/openapi.json", views.SchemaView.as_view(), name="api-schema"),
    path("v1/me/", views.MeView.as_view(), name="api-me"),
    path("v1/people/", views.PeopleView.as_view(), name="api-people"),
    path("v1/people/<uuid:person_id>/", views.PersonView.as_view(), name="api-person"),
    path("v1/audit-events/", views.AuditView.as_view(), name="api-audit"),
    path(
        "v1/audit-events/<uuid:event_id>/", views.AuditEventView.as_view(), name="api-audit-event"
    ),
]
