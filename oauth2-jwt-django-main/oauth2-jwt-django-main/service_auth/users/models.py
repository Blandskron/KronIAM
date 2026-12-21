from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Project user with a database-level unique email address."""

    email = models.EmailField("correo electrónico", unique=True)

    REQUIRED_FIELDS = ["email"]

    def __str__(self):
        return f"{self.username} <{self.email}>"
