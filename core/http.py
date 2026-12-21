from django.utils.http import url_has_allowed_host_and_scheme


def local_path(value: str | None, default: str) -> str:
    """``value`` si es una ruta de este sitio; si no, ``default``."""
    if value and value.startswith("/") and url_has_allowed_host_and_scheme(value, None):
        return value
    return default
