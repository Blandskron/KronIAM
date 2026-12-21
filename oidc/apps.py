from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_save


class OidcConfig(AppConfig):
    name = "oidc"

    def ready(self) -> None:
        from accounts.models import User

        post_save.connect(_withdraw_tokens, sender=User, dispatch_uid="oidc.withdraw_tokens")


def _withdraw_tokens(sender: Any, instance: Any, **kwargs: Any) -> None:
    """Suspender o dar de baja revoca lo emitido, en la misma transacción."""
    from oidc.services import withdraw_tokens

    if instance.status != instance.Status.ACTIVE and not kwargs.get("created"):
        withdraw_tokens(instance)
