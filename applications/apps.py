from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_save


class ApplicationsConfig(AppConfig):
    name = "applications"

    def ready(self) -> None:
        from accounts.models import User

        post_save.connect(_forget_roles, sender=User, dispatch_uid="applications.forget_roles")


def _forget_roles(sender: Any, instance: Any, **kwargs: Any) -> None:
    """La baja es definitiva: sus roles de aplicación se borran en la misma transacción."""
    from applications.roles import forget

    if instance.status == instance.Status.DELETED:
        forget(instance)
