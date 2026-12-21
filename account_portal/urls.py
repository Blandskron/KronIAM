from django.urls import path

from account_portal import views

urlpatterns = [
    path("", views.home, name="account"),
    path("password/", views.password, name="account-password"),
    path("sessions/close/", views.close_other_sessions, name="account-sessions-close"),
    path("sessions/<uuid:session_id>/close/", views.close_session, name="account-session-close"),
    path("applications/<uuid:consent_id>/revoke/", views.revoke, name="account-consent-revoke"),
]
