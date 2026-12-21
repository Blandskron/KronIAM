import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application

from kroniam.core.config import ConfigurationError
from kroniam.core.keys import MISSING

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "kroniam.settings")

if settings.KRONIAM_KEYS is None:
    raise ConfigurationError([MISSING])

application = get_wsgi_application()
