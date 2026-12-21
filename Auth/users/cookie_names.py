"""Nombres de las cookies HttpOnly de sesión.

Viven aparte de `cookie_session` para que la clase de autenticación por cookie
pueda importarlos sin cargar las vistas (DRF importa las clases de
autenticación mientras inicializa `rest_framework.views`).
"""

ACCESS_COOKIE_NAME = "bd_access_token"
REFRESH_COOKIE_NAME = "bd_refresh_token"
