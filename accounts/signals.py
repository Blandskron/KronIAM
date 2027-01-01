from django.dispatch import Signal

# Alguien cambia su contraseña, recupera su acceso o lo pierde: lo entregado antes a otros deja
# de valer. Se envía con ``user`` en la transacción del cambio. ``oidc`` revoca sus tokens.
access_reset = Signal()
