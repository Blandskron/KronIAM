from django.apps import AppConfig


class InvitationsConfig(AppConfig):
    name = "invitations"

    def ready(self) -> None:
        from capabilities.catalog import register
        from invitations.capabilities import INVITATIONS

        register(INVITATIONS)
