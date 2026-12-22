from typing import ClassVar

from django.db import models


class ImportedRecord(models.Model):
    """Qué registro de otro sistema es cada persona u organización de aquí.

    Permite repetir la importación sin duplicar. Guarda identificadores, no claves foráneas ni
    datos personales.
    """

    class Kind(models.TextChoices):
        PERSON = "person", "Persona"
        ORGANIZATION = "organization", "Organización"

    source = models.CharField("origen", max_length=63)
    kind = models.CharField("clase", max_length=16, choices=Kind)
    external_id = models.CharField("identificador en el origen", max_length=255)
    local_id = models.UUIDField("identificador aquí")
    created_at = models.DateTimeField("importado", auto_now_add=True)

    class Meta:
        verbose_name = "registro importado"
        verbose_name_plural = "registros importados"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["source", "kind", "external_id"], name="imported_record_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["person", "organization"]),
                name="imported_record_kind_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source}: {self.kind} {self.external_id}"
