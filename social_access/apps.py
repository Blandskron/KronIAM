from django.apps import AppConfig


class SocialAccessConfig(AppConfig):
    name = "social_access"

    def ready(self) -> None:
        from capabilities.catalog import register
        from social_access.capabilities import CAPABILITIES

        register(*CAPABILITIES)
