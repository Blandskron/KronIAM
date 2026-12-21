from urllib.parse import urlsplit

from django.db import models
from oauth2_provider.models import AbstractApplication, ApplicationManager


class Client(AbstractApplication):
    """Cliente propio con organización, como lo necesita T3-02."""

    organization = models.ForeignKey("organizations.Organization", on_delete=models.CASCADE)
    enabled = models.BooleanField(default=True)
    # RFC 8707: los únicos recursos para los que puede pedir un token.
    resources = models.JSONField(default=list)

    objects = ApplicationManager()

    def is_usable(self, request):
        return self.enabled

    def get_allowed_schemes(self):
        """``http`` solo si todos sus retornos son de la propia máquina."""
        local = {"localhost", "127.0.0.1", "::1"}
        uris = [urlsplit(uri) for uri in self.redirect_uris.split()]
        if all(uri.scheme == "https" or uri.hostname in local for uri in uris):
            return ["https", "http"]
        return ["https"]
