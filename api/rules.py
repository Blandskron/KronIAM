"""Lo que declara cada operación de la API: quién puede, qué pide antes y qué hace.

De aquí sale lo que comprueba ``api.access`` y lo que cuenta el esquema, así que la
documentación no puede decir otra cosa.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from applications.models import ClientPermission
from authorization.catalog import Permission
from core.access import MACHINE


class Effect(StrEnum):
    """Los nombres de efecto y de riesgo son los de Agnara (ADR-31)."""

    READ = "read"
    WRITE = "database-write"
    # Sale un correo o algo más que un cambio en la base.
    EXTERNAL = "external-write"
    DESTRUCTIVE = "destructive"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Recent(StrEnum):
    """Qué hay que haber hecho en los últimos diez minutos."""

    NOTHING = ""
    # Escribir la contraseña.
    PASSWORD = "password"  # noqa: S105
    # Escribirla o, quien no tiene, entrar.
    LOGIN = "login"


@dataclass(frozen=True)
class Rule:
    # ``PUBLIC``, ``SESSION``, ``MACHINE`` o un permiso.
    access: str
    # El permiso se pide en la organización de la ruta, no en toda la plataforma.
    within: bool = False
    # Sirve también a un cliente API con su token, si esa organización le dio el permiso.
    applications: bool = False
    recent: Recent = Recent.NOTHING
    effect: Effect = Effect.READ
    risk: Risk = Risk.LOW
    idempotent: bool = True

    @property
    def permission(self) -> Permission | None:
        return self.access if isinstance(self.access, Permission) else None

    @property
    def confirmation(self) -> str:
        """Si una persona debe aprobarla antes: siempre, nunca, o lo que decida quien la llama."""
        if self.effect == Effect.READ:
            return "never"
        if self.recent or self.effect == Effect.DESTRUCTIVE:
            return "required"
        return "policy"

    @property
    def grantable(self) -> Permission | None:
        """El permiso, si una organización se lo puede dar a un servicio o a un agente."""
        known = self.within and self.access in ClientPermission.Code.values
        return self.permission if known else None

    @property
    def machines(self) -> bool:
        """Si vale con el token de un servicio o un agente (ADR-32).

        No lo que confirma una persona: no hay aún cómo pedírselo.
        """
        if self.access == MACHINE:
            return True
        return self.grantable is not None and self.confirmation != "required"

    @property
    def by_token(self) -> bool:
        return self.applications or self.machines

    def described(self) -> dict[str, Any]:
        """``x-kroniam`` en el esquema."""
        found: dict[str, Any] = {
            "access": "permission" if self.permission else self.access,
            "effect": self.effect.value,
            "risk": self.risk.value,
            "confirmation": self.confirmation,
            "idempotent": self.idempotent,
        }
        if self.permission:
            found["permission"] = self.permission.value
            found["scope"] = "organization" if self.within else "platform"
        if self.recent:
            found["recent"] = self.recent.value
        return found
