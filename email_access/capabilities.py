"""Lo que se puede activar una vez que hay correo. Ninguna tiene datos propios que probar."""

from capabilities.catalog import LOGIN_CODE, RECOVERY, SIGNUP
from capabilities.definitions import Capability
from capabilities.email import EMAIL
from installation.services import public_url


def _address() -> tuple[str, ...]:
    """Los enlaces salen de la dirección pública, nunca de la petición."""
    return () if public_url() else ("Define KRONIAM_PUBLIC_URL: los enlaces la necesitan.",)


CAPABILITIES = (
    Capability(
        code=RECOVERY,
        name="Recuperación por correo",
        summary=(
            "Quien olvide su contraseña recibe un enlace para fijar otra. "
            "Quien lea el correo de una persona podrá entrar como ella."
        ),
        requires=(EMAIL.code,),
        missing=_address,
    ),
    Capability(
        code=LOGIN_CODE,
        name="Código por correo",
        summary=(
            "Permite entrar con un código en vez de la contraseña. Sustituye a la contraseña: "
            "no es un segundo factor. Lo sensible de la consola la sigue pidiendo."
        ),
        requires=(EMAIL.code,),
        missing=_address,
    ),
    Capability(
        code=SIGNUP,
        name="Registro abierto",
        summary=(
            "Cualquiera con un correo puede crear su cuenta. Entra sin roles en la organización "
            "inicial, así que podrá entrar en todas las aplicaciones que esa organización usa."
        ),
        requires=(EMAIL.code,),
        missing=_address,
    ),
)
