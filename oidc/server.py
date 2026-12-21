from typing import Any

from oauthlib.oauth2.rfc6749.endpoints import AuthorizationEndpoint, TokenEndpoint
from oauthlib.oauth2.rfc6749.tokens import BearerToken
from oauthlib.openid.connect.core.endpoints.userinfo import UserInfoEndpoint
from oauthlib.openid.connect.core.grant_types import AuthorizationCodeGrant


class Server(AuthorizationEndpoint, TokenEndpoint, UserInfoEndpoint):  # type: ignore[misc]
    """Solo el código de autorización. Lo demás que trae DOT no está, ni desactivado.

    Tampoco emite renovaciones: llegan con su revocación y su introspección (T3-06).
    """

    def __init__(
        self,
        request_validator: Any,
        token_expires_in: int | None = None,
        token_generator: Any = None,
        **kwargs: Any,
    ) -> None:
        code = AuthorizationCodeGrant(request_validator, refresh_token=False)
        bearer = BearerToken(request_validator, token_generator, token_expires_in)
        AuthorizationEndpoint.__init__(
            self,
            default_response_type="code",
            default_token_type=bearer,
            response_types={"code": code},
        )
        TokenEndpoint.__init__(
            self,
            default_grant_type="authorization_code",
            default_token_type=bearer,
            grant_types={"authorization_code": code},
        )
        UserInfoEndpoint.__init__(self, request_validator)
