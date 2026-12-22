"""Capacidades opcionales de esta versión. La que no está aquí no existe para nadie."""

from capabilities.definitions import Capability
from capabilities.email import EMAIL

CATALOG: dict[str, Capability] = {capability.code: capability for capability in (EMAIL,)}
