from django.urls import path

from console import audit, people, views

urlpatterns = [
    path("", views.root, name="root"),
    path("console/", views.home, name="console"),
    path("console/system/", views.system_page, name="console-system"),
    path("console/audit/", audit.index, name="audit"),
    path("console/audit/<uuid:event_id>/", audit.detail, name="audit-event"),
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
