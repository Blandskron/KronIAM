from django.urls import path
from . import views

app_name = "autentication"

urlpatterns = [
    # Interfaz de usuario
    path('', views.dashboard_page, name='dashboard'),
    path('login/', views.login_page, name='login'),
    path('logout/', views.logout_view, name='logout'),
    
    # Endpoints de Authlib para Google
    path('login/google/', views.login_with_google, name='login_with_google'),
    path('auth/google/callback/', views.google_auth_callback, name='google_auth_callback'),
]
