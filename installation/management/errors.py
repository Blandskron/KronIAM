from collections.abc import Iterator
from contextlib import contextmanager

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.db import Error

from core.config import ConfigurationError
from core.keys import MISSING
from installation.services import InstallationError


@contextmanager
def readable_errors(*, needs_keys: bool = True) -> Iterator[None]:
    """Convierte los fallos previstos en un mensaje, sin traza."""
    if needs_keys and settings.KRONIAM_KEYS is None:
        raise CommandError(MISSING)
    try:
        yield
    except ValidationError as error:
        raise CommandError("\n".join(error.messages)) from None
    except (ConfigurationError, InstallationError) as error:
        raise CommandError(str(error)) from None
    except OSError as error:
        raise CommandError(
            f"No se puede escribir en el volumen ({type(error).__name__})."
        ) from None
    except Error as error:
        raise CommandError(
            f"La base de datos no responde o le faltan tablas ({type(error).__name__}). "
            "Comprueba la conexión y ejecuta 'kroniam migrate'."
        ) from None
