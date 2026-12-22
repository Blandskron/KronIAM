from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_save


class OidcConfig(AppConfig):
    name = "oidc"

    def ready(self) -> None:
        from accounts.models import User
        from accounts.signals import access_reset

        post_save.connect(_withdraw_tokens, sender=User, dispatch_uid="oidc.withdraw_tokens")
        access_reset.connect(_reset_access, dispatch_uid="oidc.reset_access")


def _withdraw_tokens(sender: Any, instance: Any, **kwargs: Any) -> None:
    """Suspender o dar de baja revoca lo emitido, en la misma transacción."""
    from oidc.services import forget, withdraw_tokens

    if instance.status != instance.Status.ACTIVE and not kwargs.get("created"):
        withdraw_tokens(instance)
    if instance.status == instance.Status.DELETED:
        forget(instance)


def _reset_access(sender: Any, user: Any, **kwargs: Any) -> None:
    """Recuperar la cuenta también revoca lo que otro obtuviera con ella."""
    from oidc.services import withdraw_tokens

    withdraw_tokens(user)
