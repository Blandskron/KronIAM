from capabilities.catalog import SECOND_FACTOR
from capabilities.definitions import Capability

REQUIRED = Capability(
    code=SECOND_FACTOR,
    name="Segundo factor obligatorio",
    summary=(
        "Nadie entra solo con la contraseña. A quien no tenga segundo factor se le pide "
        "configurarlo en su siguiente página, también si ya había entrado, y no puede seguir "
        "sin él. Sin esto, cada persona decide."
    ),
)
