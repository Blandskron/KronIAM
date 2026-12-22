from django.apps import AppConfig


class EmailAccessConfig(AppConfig):
    name = "email_access"

    def ready(self) -> None:
        from capabilities.catalog import register
        from email_access.capabilities import CAPABILITIES

        register(*CAPABILITIES)
