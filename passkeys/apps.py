from django.apps import AppConfig


class PasskeysConfig(AppConfig):
    name = "passkeys"

    def ready(self) -> None:
        from capabilities.catalog import register
        from passkeys.capabilities import PASSKEYS

        register(PASSKEYS)
