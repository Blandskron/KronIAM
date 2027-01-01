"""Quién pide algo: una persona, o un servicio o un agente con su propio token (ADR-32).

Este módulo no conoce las aplicaciones, así que aquí está solo lo que necesita saber de una
máquina para decidir. Lo cumple ``applications.administration``.
"""

from abc import ABC, abstractmethod

from django.db.models import QuerySet

from accounts.models import User
from audit.services import Actor
from authorization.catalog import Permission
from organizations.models import Organization


class Machine(ABC):
    """Un servicio o un agente. No es miembro de nada ni tiene roles: solo lo que le dieron."""

    # Lo mira quien pregunta si alguien se ha identificado.
    is_authenticated = True

    @property
    @abstractmethod
    def by(self) -> Actor:
        """Quién figura en la auditoría."""

    @abstractmethod
    def may(self, permission: Permission, organization: Organization) -> bool:
        """Si esa organización se lo permite ahora. Se lee de la base en cada pregunta."""

    @abstractmethod
    def knows(self, organization: Organization) -> bool:
        """Si está activa y usa su aplicación. Las demás no existen para ella."""

    @abstractmethod
    def organizations(self) -> QuerySet[Organization]:
        """De las que conoce, las que le han dado algún permiso."""


type Who = User | Machine


def by(who: Who) -> Actor:
    return Actor.user(who.pk) if isinstance(who, User) else who.by
