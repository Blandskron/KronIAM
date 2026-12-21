"""Legacy identifiers kept only to migrate deployments created before the KronFlow rename.

The product, service and runtime identifiers were renamed from ``flowkron`` to
``kronflow`` and the service from ``auth-service`` to ``auth``. Values below are
accepted (never emitted) so that in-flight refresh tokens, encrypted signing keys,
signed links and revocation markers keep working during the transition window.

Removal plan: once every refresh token issued before the rename has expired
(``REFRESH_TOKEN_LIFETIME`` = 14 days) operators can set ``JWT_LEGACY_ISSUERS``,
``JWT_LEGACY_AUDIENCES`` and ``SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`` to an empty
value; signing keys are re-encrypted with the current salt on first use.
"""

LEGACY_JWT_ISSUER = "flowkron-auth-service"
LEGACY_JWT_AUDIENCE = "flowkron"
LEGACY_SIGNING_KEY_ENCRYPTION_SALT = "flowkron-auth-service"
LEGACY_REVOCATION_KEY_PREFIX = "flowkron:jwt_revoked:"
LEGACY_REFRESH_COOKIE_NAME = "flowkron_refresh"
LEGACY_GOOGLE_NONCE_SALT = "flowkron.google-login"
LEGACY_SIGNUP_SALT = "flowkron.email-signup"
LEGACY_PLATFORM_TENANT_SLUG = "flowkron-platform"
LEGACY_LOCAL_SUBSCRIPTION_PROVIDER = "flowkron-local"
LEGACY_SERVICE_ACCOUNT_NAME = "auth-service"
