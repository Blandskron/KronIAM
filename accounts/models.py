import uuid
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

from accounts.emails import normalize_email


class UserManager(BaseUserManager["User"]):
    """Sin ``create_superuser``: el propietario solo nace en ``installation.services``."""

    def create_user(self, email: str, password: str | None = None, **fields: Any) -> User:
        """Crea un usuario validado. Sin contraseña no puede entrar con ella."""
        user = self.model(email=normalize_email(email), **fields)
        if password is not None:
            validate_password(password, user)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def get_by_natural_key(self, username: str | None) -> User:
        try:
            return self.get(email=normalize_email(username or ""))
        except ValidationError:
            raise self.model.DoesNotExist from None


class User(AbstractBaseUser, PermissionsMixin):
    """Persona. Su ``id`` es el ``sub`` de OIDC; el correo puede cambiar (ADR-07)."""

    class Status(models.TextChoices):
        INVITED = "invited", "Invitado"
        ACTIVE = "active", "Activo"
        SUSPENDED = "suspended", "Suspendido"
        DELETED = "deleted", "Eliminado"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(
        "correo", unique=True, error_messages={"unique": "Ya existe un usuario con ese correo."}
    )
    display_name = models.CharField("nombre", max_length=150, blank=True)
    status = models.CharField(
        "estado", max_length=16, choices=Status, default=Status.INVITED, db_index=True
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)
    # Cuándo demostró que recibe el correo. Un enlace entregado en mano no lo demuestra.
    email_verified_at = models.DateTimeField("correo verificado", null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            # Con el índice único, impide dos correos que solo difieran en mayúsculas
            # aunque se escriba sin pasar por el modelo.
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")), name="user_email_lowercase"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["invited", "active", "suspended", "deleted"]),
                name="user_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.email

    @classmethod
    def normalize_username(cls, username: str) -> str:
        return normalize_email(username)

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.status == self.Status.ACTIVE

    @property
    def is_staff(self) -> bool:
        """Django Admin queda reservado a ``is_superuser``; la consola usa roles."""
        return self.is_superuser


class PersonalLink(models.Model):
    """Enlace vigente de un solo uso, uno por persona. Solo guarda el hash."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="+", primary_key=True)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"Enlace de {self.user_id}"


class PasswordLink(PersonalLink):
    """Para fijar la contraseña, entregado en mano o desde el servidor."""

    class Meta:
        verbose_name = "enlace de contraseña"
        verbose_name_plural = "enlaces de contraseña"


class RecoveryLink(PersonalLink):
    """Para fijar la contraseña, enviado por correo.

    Aparte del anterior: lo pide cualquiera, y no debe anular el que entregó un propietario.
    """

    class Meta:
        verbose_name = "enlace de recuperación"
        verbose_name_plural = "enlaces de recuperación"


class VerificationLink(PersonalLink):
    """Para demostrar que recibe el correo de su cuenta."""

    class Meta:
        verbose_name = "enlace de verificación"
        verbose_name_plural = "enlaces de verificación"


class EmailChangeLink(PersonalLink):
    """Para pasar la cuenta a otro correo. Se envía al nuevo; hasta usarlo, nada cambia."""

    email = models.EmailField()

    class Meta:
        verbose_name = "enlace de cambio de correo"
        verbose_name_plural = "enlaces de cambio de correo"


class SignupLink(models.Model):
    """Para crear una cuenta. Hasta que se usa no hay cuenta, nombre ni contraseña."""

    email = models.EmailField(primary_key=True)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = "enlace de registro"
        verbose_name_plural = "enlaces de registro"

    def __str__(self) -> str:
        return "Enlace de registro"


class LoginCode(models.Model):
    """Código para entrar. Solo sirve en el navegador que lo pidió, que guarda ``flow``."""

    flow_hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = "código de acceso"
        verbose_name_plural = "códigos de acceso"

    def __str__(self) -> str:
        return f"Código de {self.user_id}"


class TotpUse(models.Model):
    """El último código de la aplicación que se aceptó: ni ese ni uno anterior valen otra vez."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="+", primary_key=True)
    counter = models.BigIntegerField()

    class Meta:
        verbose_name = "uso del segundo factor"
        verbose_name_plural = "usos del segundo factor"

    def __str__(self) -> str:
        return f"Último código de {self.user_id}"


# Todo lo que se entrega para entrar o fijar una contraseña y caduca.
EXPIRING: tuple[type[models.Model], ...] = (
    *(PasswordLink, RecoveryLink, VerificationLink, EmailChangeLink, SignupLink, LoginCode),
)


class UserSession(models.Model):
    """Sesión abierta de una persona, para verla y cerrarla.

    Vive lo que la sesión de Django: se borran juntas. ``id`` la identifica en las páginas,
    donde nunca aparece la clave de la sesión.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    session = models.OneToOneField(Session, on_delete=models.CASCADE, related_name="+")
    # Última vez que se escribió la contraseña en ella.
    authenticated_at = models.DateTimeField(auto_now_add=True)
    address = models.GenericIPAddressField(null=True)
    user_agent = models.CharField(max_length=256, blank=True)

    class Meta:
        verbose_name = "sesión"
        verbose_name_plural = "sesiones"

    def __str__(self) -> str:
        return f"Sesión de {self.user_id}"
