import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application

from core.config import ConfigurationError
from core.keys import MISSING

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

if settings.KRONIAM_KEYS is None:
    raise ConfigurationError([MISSING])

application = get_wsgi_application()
