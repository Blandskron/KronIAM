from django.apps import AppConfig


class SharedConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.shared"

    def ready(self):
        from .authentication import install_transitional_token_backend

        install_transitional_token_backend()
