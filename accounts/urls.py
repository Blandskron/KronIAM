from django.urls import path

from accounts import views

urlpatterns = [
    path("login/", views.login, name="login"),
    path("login/second-factor/", views.second_factor, name="second-factor"),
    path("logout/", views.logout, name="logout"),
    path("recover/<str:token>/", views.set_password, name="set-password"),
]
