from django.contrib.auth.hashers import PBKDF2PasswordHasher


class ClientSecretHasher(PBKDF2PasswordHasher):
    """Una sola iteración, solo para secretos de cliente.

    Los genera KronIAM con 128 caracteres al azar: no hay nada que adivinar, y Argon2id
    quitaría turno a las contraseñas en cada petición de una aplicación. Nunca debe ser el
    primero de ``PASSWORD_HASHERS``.
    """

    algorithm = "client_secret"
    iterations = 1
