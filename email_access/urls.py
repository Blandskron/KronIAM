from django.urls import path

from email_access import views

urlpatterns = [
    path("recover/", views.recover, name="recover"),
    path("signup/", views.signup, name="signup"),
    path("signup/<str:token>/", views.finish_signup, name="signup-finish"),
    path("login/code/", views.login_code, name="login-code"),
    path("login/code/enter/", views.enter_code, name="login-code-enter"),
    path("account/email/", views.send_verification, name="email-verification"),
    path("account/email/change/", views.change, name="email-change"),
    path("account/email/change/<str:token>/", views.confirm_change, name="email-change-confirm"),
    path("account/email/<str:token>/", views.verify, name="email-verify"),
]
