from capabilities import catalog
from capabilities.definitions import Capability
from installation.services import public_url
from invitations.services import forget_all


def _address() -> tuple[str, ...]:
    return () if public_url() else ("Define KRONIAM_PUBLIC_URL: los enlaces la necesitan.",)


INVITATIONS = Capability(
    code=catalog.INVITATIONS,
    name="Invitaciones",
    summary=(
        "Quien administra una organización invita por correo, y cada persona decide si entra. "
        "Quien no tenga cuenta la crea al aceptar. Si el correo no está activo, el enlace se "
        "copia y se entrega en mano. Al desactivarla, las pendientes dejan de valer."
    ),
    missing=_address,
    on_off=forget_all,
)
