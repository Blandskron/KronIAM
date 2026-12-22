from django.urls import path

from social_access import views

urlpatterns = [
    path("login/google/", views.log_in, name="google-login"),
    path("login/google/callback/", views.callback, name="google-callback"),
    path("account/google/link/", views.link, name="google-link"),
    path("account/google/unlink/", views.unlink, name="google-unlink"),
]
