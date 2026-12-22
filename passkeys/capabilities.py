from authorization.services import refuse_lockout
from capabilities import catalog
from capabilities.definitions import Capability
from installation.services import public_url
from passkeys.services import domain


def _missing() -> tuple[str, ...]:
    if public_url() is None:
        return ("Define KRONIAM_PUBLIC_URL: cada passkey queda ligada a ese dominio.",)
    if domain() is None:
        return (
            "La dirección pública usa una IP y los navegadores exigen un nombre de dominio, "
            "o localhost.",
        )
    return ()


PASSKEYS = Capability(
    code=catalog.PASSKEYS,
    name="Passkeys",
    summary=(
        "Permite entrar con la huella, la cara o el PIN del dispositivo, o con una llave de "
        "seguridad, sin contraseña ni código. Quedan ligadas al dominio de la dirección "
        "pública: si lo cambias, dejan de servir y cada persona crea otras."
    ),
    missing=_missing,
    before_off=refuse_lockout,
)
