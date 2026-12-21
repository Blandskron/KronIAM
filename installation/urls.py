from django.urls import path

from installation import views

urlpatterns = [path("", views.setup, name="setup")]
