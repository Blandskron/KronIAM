from django.apps import AppConfig
from django.contrib.auth.signals import user_logged_in


class AccountsConfig(AppConfig):
    name = "accounts"

    def ready(self) -> None:
        from accounts.capabilities import REQUIRED
        from accounts.sessions import register
        from capabilities import catalog

        user_logged_in.connect(register, dispatch_uid="accounts.sessions.register")
        catalog.register(REQUIRED)
