"""Qué es una capacidad: sus datos, cómo se comprueban y de qué otra depende."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from uuid import UUID

from django.http import HttpRequest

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
    fields: tuple[Field, ...] = ()
    # Prueba real con los datos y la dirección de quien la pide. ``CheckError`` si falla.
    # ``None`` si no habla con nadie: le basta con que funcione aquello de lo que depende.
    check: Callable[[Values, str], None] | None = None
    # O una prueba que hace la persona en otro sitio: devuelve la dirección a la que ir con la
    # revisión que se prueba, o ``CheckError``. Al volver, su módulo llama a
    # ``services.finish_trial``.
    trial: Callable[[HttpRequest, UUID, Values], str] | None = None
    # Qué hará la prueba, para decirlo antes.
    trial_help: str = ""
    # Texto de cada código de ``CheckError``.
    failures: Mapping[str, str] = dataclass_field(default_factory=dict)
    # Lo que fija el despliegue: manda sobre la consola.
    deployed: Callable[[], Values] = dict
    # Problemas entre campos: nombre del campo y qué le pasa.
    rule: Callable[[Values], Mapping[str, str]] = lambda values: {}
    # Un secreto guardado solo vale para estos datos. Si cambian, hay que escribirlo otra vez:
    # si no, bastaría cambiar el servidor para que se lo enviáramos a otro.
    bound: frozenset[str] = frozenset()
    requires: tuple[str, ...] = ()
    # Lo que falta fuera de la capacidad, por ejemplo la dirección pública.
    missing: Callable[[], tuple[str, ...]] = tuple
    # Lo que hay que copiar en el otro servicio: nombre y valor.
    given: Callable[[], tuple[tuple[str, str], ...]] = tuple
    # Por qué no se puede desactivar, preguntado cuando ya no se usa y antes de confirmarlo.
    before_off: Callable[[], str] = str
    # Lo que deja de valer al desactivarla, en la misma transacción.
    on_off: Callable[[], None] = lambda: None

    @property
    def needs_test(self) -> bool:
        return self.check is not None or self.trial is not None

    def field(self, name: str) -> Field:
        return next(field for field in self.fields if field.name == name)
