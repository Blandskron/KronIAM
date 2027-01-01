"""Un front propio puede hacer todo lo que hacen las páginas de KronIAM.

Una página nueva se añade aquí con las operaciones que hacen lo mismo o con el motivo de que
no las tenga.
"""

from django.urls import get_resolver
from test_contract import OPERATIONS, OWNER, access, endpoints

from api.schema import openapi

# Páginas sin operación, y por qué.
ONLY_HERE = {
    "health-live": "Sonda del despliegue.",
    "health-ready": "Sonda del despliegue.",
    "setup": "El propietario nace en el servidor, con un código de instalación.",
    "root": "Portada.",
    "theme": "El aspecto de un front lo decide él.",
    "leave": "Aviso antes de salir de estas páginas: un front recibe la dirección y va.",
    "external-callback": "Vuelta del proveedor. El servidor del front la pasa a KronIAM.",
    "organization-select": "La API lleva la organización en la ruta.",
}
# Operaciones sin página, y por qué.
ONLY_IN_THE_API = {"getMachine": "Un servicio o un agente se pregunta quién es y qué puede."}
PAGES = {
    # Entrar
    "login": "logIn",
    "second-factor": "giveSecondFactor",
    "logout": "logOut",
    "passkey-login": "beginPasskeyLogin logInWithPasskey",
    "login-code": "requestLoginCode",
    "login-code-enter": "logInWithCode",
    "external-login": "beginProviderLogin",
    "signup": "requestSignup",
    "signup-finish": "finishSignup",
    "recover": "requestRecovery",
    "set-password": "setPasswordWithLink",
    "invitation": "getInvitation acceptInvitation signUpWithInvitation",
    # La cuenta
    "account": (
        "getAccess getMe updateMe getMyAccess listMySessions listMyPasskeys listMyConsents "
        "listMyProviders confirmPassword"
    ),
    "account-password": "changePassword",
    "account-second-factor": "beginSecondFactor enableSecondFactor",
    "account-second-factor-codes": "renewRecoveryCodes",
    "account-second-factor-remove": "disableSecondFactor",
    "account-passkey": "beginPasskey addPasskey",
    "account-passkey-remove": "removePasskey",
    "account-data": "exportMyData",
    "account-data-download": "exportMyData",
    "account-delete": "deleteMe",
    "account-sessions-close": "closeMyOtherSessions",
    "account-session-close": "closeMySession",
    "account-consent-revoke": "revokeMyConsent",
    "email-verification": "requestEmailVerification",
    "email-verify": "verifyEmail",
    "email-change": "requestEmailChange",
    "email-change-confirm": "changeEmail",
    "external-link": "linkProvider",
    "external-unlink": "unlinkProvider",
    # Personas
    "people": "listPeople",
    "people-new": "createPerson",
    "person": "getPerson listSystemRoles",
    "person-link": "createPersonLink",
    "person-sessions-close": "closePersonSessions",
    "person-second-factor-remove": "removePersonSecondFactor",
    "person-suspend": "suspendPerson",
    "person-reactivate": "reactivatePerson",
    "person-delete": "deletePerson",
    "person-roles": "grantPlatformRole",
    "person-role-revoke": "revokePlatformRole",
    # Organizaciones
    "organizations": "listOrganizations",
    "organizations-new": "createOrganization",
    "organization": "getOrganization listOrganizationMembers getMember listInvitations listGroups",
    "organization-status": "suspendOrganization reactivateOrganization",
    "organization-policies": "setOrganizationPolicies",
    "organization-member-new": "addMember",
    "organization-member-status": "suspendMember reactivateMember",
    "organization-member-remove": "removeMember",
    "organization-invite": "inviteMember",
    "organization-invitation-cancel": "cancelInvitation",
    "organization-roles": "grantMemberRole",
    "organization-role-revoke": "revokeMemberRole",
    "organization-directory": "allowDirectory denyDirectory",
    "organization-machine": "listMachines setMachinePermissions",
    "groups-new": "createGroup",
    "group": "getGroup listGroupMembers",
    "group-members": "addGroupMember",
    "group-member-remove": "removeGroupMember",
    "group-roles": "grantGroupRole",
    "group-role-revoke": "revokeGroupRole",
    "group-delete": "deleteGroup",
    # Aplicaciones
    "applications": "listApplications",
    "applications-new": "registerApplication",
    "application": (
        "getApplication listClients listPermissions listApplicationRoles "
        "listApplicationRoleHolders listApplicationRoleGroups"
    ),
    "application-active": "updateApplication",
    "application-requires-resource": "updateApplication",
    "application-first-party": "trustApplication distrustApplication",
    "application-client-new": "addClient",
    "application-client": "getClient",
    "application-client-redirects": "updateClient",
    "application-client-terms": "updateClient",
    "application-client-secret": "renewClientSecret",
    "application-client-previous-secret": "endPreviousSecret",
    "application-client-role": "grantClientRole revokeClientRole",
    "application-client-enabled": "enableClient disableClient",
    "application-permissions": "definePermission",
    "application-permission-delete": "deletePermission",
    "application-roles": "defineApplicationRole",
    "application-role": "listApplicationRoles",
    "application-role-permissions": "setRolePermissions",
    "application-role-delete": "deleteApplicationRole",
    "application-organizations": "listApplicationOrganizations giveApplication",
    "application-organization-withdraw": "withdrawApplication",
    "application-grants": "grantApplicationRole",
    "application-grant-revoke": "revokeApplicationRole",
    "application-group-grants": "grantApplicationRoleToGroup",
    "application-group-revoke": "revokeApplicationRoleFromGroup",
    # La instancia
    "console": "getSystem",
    "console-system": "getSystem",
    "audit": "listAuditEvents",
    "audit-event": "getAuditEvent",
    "capabilities": "listCapabilities",
    "capability": "getCapability",
    "capability-add": "configureCapability activateCapability",
    "capability-configure": "configureCapability",
    "capability-check": "testCapability",
    "capability-activate": "activateCapability",
    "capability-deactivate": "deactivateCapability",
    "capability-restore": "restoreCapability",
    # OAuth 2.0 y OpenID Connect
    "oidc-metadata": "getProviderMetadata",
    "oauth-metadata": "getProviderMetadata",
    "api-metadata": "getApiMetadata",
    "oidc-jwks": "getSigningKeys",
    "oidc-authorize": "authorize",
    "oidc-token": "getToken",
    "oidc-userinfo": "getUserInfo",
    "oidc-introspect": "introspectToken",
    "oidc-revoke": "revokeToken",
    "oidc-logout": "endSession",
}


def test_the_pages_and_the_api_do_the_same() -> None:
    pages = {
        str(found.name)
        for route, found in endpoints(get_resolver().url_patterns)
        if access(found) != OWNER and not route.startswith("/api/")
    }
    assert pages == {*PAGES, *ONLY_HERE}
    assert not set(PAGES) & set(ONLY_HERE)

    methods = openapi()["paths"].values()
    known = {found["operationId"] for path in methods for found in path.values()}
    used = {name for names in PAGES.values() for name in names.split()}
    assert used <= known
    # Y al revés: la consola tampoco se queda atrás.
    assert known - used == set(ONLY_IN_THE_API)
    assert len(known) > len(OPERATIONS)
