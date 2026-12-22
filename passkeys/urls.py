from django.urls import path

from passkeys import views

urlpatterns = [path("login/passkey/", views.log_in, name="passkey-login")]
