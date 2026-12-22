"""Políticas de una organización (T5-05), frente a la sesión de quien pide algo en ella.

Solo restringen: se miran después de las de la instancia y nunca en su lugar.
"""

from datetime import UTC, datetime

from django.http import HttpRequest

from accounts.sessions import AUTHENTICATED_AT, SECOND_FACTOR
from organizations.models import Organization


def lacks_second_factor(request: HttpRequest, organization: Organization) -> bool:
    return organization.requires_second_factor and not request.session.get(SECOND_FACTOR)


def login_expired(request: HttpRequest, organization: Organization) -> bool:
    at = datetime.fromtimestamp(request.session.get(AUTHENTICATED_AT, 0), UTC)
    return organization.login_expired(at)
