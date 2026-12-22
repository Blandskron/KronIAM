from django.urls import path

from invitations import views

urlpatterns = [path("invitation/<str:token>/", views.answer, name="invitation")]
