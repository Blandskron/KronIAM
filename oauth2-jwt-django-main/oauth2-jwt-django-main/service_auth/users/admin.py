from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    """Expose the custom email constraint while preserving Django's familiar Admin."""

    list_display = ("username", "email", "first_name", "last_name", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name")
    ordering = ("username",)


admin.site.site_header = "Laboratorio OAuth2 y JWT"
admin.site.site_title = "Administración de autenticación"
admin.site.index_title = "Usuarios, permisos, aplicaciones y tokens"
