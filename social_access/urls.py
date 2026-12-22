from django.urls import path

from social_access import views

urlpatterns = [
    path("login/with/<slug:provider>/", views.log_in, name="external-login"),
    path("login/with/<slug:provider>/callback/", views.callback, name="external-callback"),
    path("account/with/<slug:provider>/link/", views.link, name="external-link"),
    path("account/with/<slug:provider>/unlink/", views.unlink, name="external-unlink"),
]
