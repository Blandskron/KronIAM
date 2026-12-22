"""Envío de mensajes con el correo que esté en uso."""

import logging

from capabilities import services
from capabilities.definitions import CheckError
from capabilities.email import EMAIL, deliver

logger = logging.getLogger("kroniam.mail")

# Dicen algo del destinatario o del mensaje, no de la configuración.
NOT_OURS = frozenset({"recipient", "rejected"})


def send(to: str, subject: str, body: str) -> bool:
    """Envía y anota si el servidor falla. Tarda lo que tarde: desde ``core.background``."""
    found = services.current(EMAIL.code)
    if found is None:
        return False
    revision, values = found
    reason = ""
    try:
        deliver(values, to, subject, body)
    except CheckError as error:
        reason = error.reason
        # Sin la dirección: los registros no llevan datos personales.
        logger.warning("No se pudo enviar un correo: %s", reason)
    if reason not in NOT_OURS:
        services.report(EMAIL, revision, values, reason)
    return not reason
