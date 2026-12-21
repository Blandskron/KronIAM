from django.urls import path

from console import applications, audit, people, views

urlpatterns = [
    path("", views.root, name="root"),
    path("console/", views.home, name="console"),
    path("console/system/", views.system_page, name="console-system"),
    path("console/audit/", audit.index, name="audit"),
    path("console/audit/<uuid:event_id>/", audit.detail, name="audit-event"),
    path("console/applications/", applications.index, name="applications"),
    path("console/applications/new/", applications.new, name="applications-new"),
    path("console/applications/<uuid:application_id>/", applications.detail, name="application"),
    path(
        "console/applications/<uuid:application_id>/active/",
        applications.set_active,
        name="application-active",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/new/",
        applications.add_client,
        name="application-client-new",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/",
        applications.client,
        name="application-client",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/redirects/",
        applications.redirects,
        name="application-client-redirects",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/secret/",
        applications.renew_secret,
        name="application-client-secret",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/enabled/",
        applications.set_client_enabled,
        name="application-client-enabled",
    ),
    path(
        "console/applications/<uuid:application_id>/roles/",
        applications.define_role,
        name="application-roles",
    ),
    path(
        "console/applications/<uuid:application_id>/grants/",
        applications.grant,
        name="application-grants",
    ),
    path(
        "console/applications/<uuid:application_id>/grants/<uuid:assignment_id>/revoke/",
        applications.revoke,
        name="application-grant-revoke",
    ),
    path("console/people/", people.index, name="people"),
    path("console/people/new/", people.new, name="people-new"),
    path("console/people/<uuid:person_id>/", people.detail, name="person"),
    path("console/people/<uuid:person_id>/link/", people.link, name="person-link"),
    path(
        "console/people/<uuid:person_id>/sessions/close/",
        people.close_sessions,
        name="person-sessions-close",
    ),
    path("console/people/<uuid:person_id>/suspend/", people.suspend, name="person-suspend"),
    path(
        "console/people/<uuid:person_id>/reactivate/", people.reactivate, name="person-reactivate"
    ),
    path("console/people/<uuid:person_id>/delete/", people.delete, name="person-delete"),
    path("console/people/<uuid:person_id>/roles/", people.assign, name="person-roles"),
    path(
        "console/people/<uuid:person_id>/roles/<uuid:assignment_id>/revoke/",
        people.revoke,
        name="person-role-revoke",
    ),
]
