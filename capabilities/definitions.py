"""Qué es una capacidad: sus datos, cómo se comprueban y de qué otra depende."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

# Todos los datos se guardan como texto, ya normalizado por ``Field.clean``.
type Values = Mapping[str, str]


class CheckError(Exception):
    """La prueba falla. Lleva un código propio: nunca lo que respondió el otro servidor."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _same(value: str) -> str:
    return value


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    # Devuelve el valor normalizado, o ``ValueError`` con lo que "debe ser".
    clean: Callable[[str], str] = _same
    default: str = ""
    required: bool = True
    # Se cifra, no se vuelve a mostrar y no llega a la auditoría.
    secret: bool = False
    # Puede ser un correo: la auditoría dice que cambió, no a qué.
    private: bool = False
    choices: tuple[tuple[str, str], ...] = ()
    help: str = ""


@dataclass(frozen=True)
class Capability:
    code: str
    name: str
    summary: str
    fields: tuple[Field, ...]
    # Prueba real con los datos y la dirección de quien la pide. ``CheckError`` si falla.
    check: Callable[[Values, str], None]
    # Texto de cada código de ``CheckError``.
    failures: Mapping[str, str]
    # Lo que fija el despliegue: manda sobre la consola.
    deployed: Callable[[], Values] = dict
    # Problemas entre campos: nombre del campo y qué le pasa.
    rule: Callable[[Values], Mapping[str, str]] = lambda values: {}
    # Un secreto guardado solo vale para estos datos. Si cambian, hay que escribirlo otra vez:
    # si no, bastaría cambiar el servidor para que se lo enviáramos a otro.
    bound: frozenset[str] = frozenset()
    requires: tuple[str, ...] = ()

    def field(self, name: str) -> Field:
        return next(field for field in self.fields if field.name == name)
