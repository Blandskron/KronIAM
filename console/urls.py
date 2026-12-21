from django.urls import path

from console import views

urlpatterns = [
    path("", views.root, name="root"),
    path("console/", views.home, name="console"),
    path("console/system/", views.system_page, name="console-system"),
]
