from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_save


class ApplicationsConfig(AppConfig):
    name = "applications"

    def ready(self) -> None:
        from accounts.models import User
        from organizations.models import Membership

        post_save.connect(_forget_roles, sender=User, dispatch_uid="applications.forget_roles")
        post_save.connect(_left_agents, sender=User, dispatch_uid="applications.left_agents")
        post_save.connect(
            _left_organization, sender=Membership, dispatch_uid="applications.left_organization"
        )


def _forget_roles(sender: Any, instance: Any, **kwargs: Any) -> None:
    """La baja es definitiva: sus roles de aplicación se borran en la misma transacción."""
    from applications.roles import forget

    if instance.status == instance.Status.DELETED:
        forget(instance)


def _left_agents(sender: Any, instance: Any, **kwargs: Any) -> None:
    """Sin responsable activo, un agente se desactiva en la misma transacción (ADR-27)."""
    from applications.machines import forget, suspend_agents

    if instance.status == instance.Status.ACTIVE or kwargs.get("created"):
        return
    suspend_agents(instance)
    if instance.status == instance.Status.DELETED:
        forget(instance)


def _left_organization(sender: Any, instance: Any, **kwargs: Any) -> None:
    from applications.machines import suspend_agents

    if instance.status != instance.Status.ACTIVE and not kwargs.get("created"):
        suspend_agents(instance.user, instance.organization)
