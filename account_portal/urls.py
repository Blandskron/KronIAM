from django.urls import path

from account_portal import passkeys, personal_data, second_factor, views

urlpatterns = [
    path("", views.home, name="account"),
    path("password/", views.password, name="account-password"),
    path("second-factor/", second_factor.setup, name="account-second-factor"),
    path("second-factor/codes/", second_factor.renew, name="account-second-factor-codes"),
    path("second-factor/remove/", second_factor.disable, name="account-second-factor-remove"),
    path("passkeys/", passkeys.add, name="account-passkey"),
    path("passkeys/<int:passkey>/remove/", passkeys.remove, name="account-passkey-remove"),
    path("data/", personal_data.index, name="account-data"),
    path("data/download/", personal_data.download, name="account-data-download"),
    path("data/delete/", personal_data.delete, name="account-delete"),
    path("sessions/close/", views.close_other_sessions, name="account-sessions-close"),
    path("sessions/<uuid:session_id>/close/", views.close_session, name="account-session-close"),
    path("applications/<uuid:consent_id>/revoke/", views.revoke, name="account-consent-revoke"),
]
