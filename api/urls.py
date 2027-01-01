from django.urls import URLPattern, path

from api import (
    account,
    applications,
    auditing,
    clients,
    documentation,
    entering,
    groups,
    instance,
    machines,
    organizations,
    people,
)
from api.base import ApiView

PERSON = "v1/people/<uuid:person_id>/"
ORGANIZATION = "v1/organizations/<uuid:organization_id>/"
MEMBER = f"{ORGANIZATION}members/<uuid:person_id>/"
GROUP = f"{ORGANIZATION}groups/<uuid:group_id>/"
APPLICATION = f"{ORGANIZATION}applications/<uuid:application_id>/"
CLIENT = f"{APPLICATION}clients/<int:client_id>/"
CAPABILITY = "v1/capabilities/<slug:code>/"


def route(address: str, view: type[ApiView], name: str | None = None) -> URLPattern:
    pattern: URLPattern = path(address, view.as_view(), name=name)
    return pattern


urlpatterns = [
    path("docs/", documentation.swagger, name="api-docs"),
    path("redoc/", documentation.redoc, name="api-redoc"),
    path("v1/openapi.json", documentation.schema, name="api-schema"),
    # Acceso
    route("v1/auth/", entering.AccessView, name="api-access"),
    route("v1/auth/login/", entering.LoginView),
    route("v1/auth/second-factor/", entering.SecondFactorView),
    route("v1/auth/passkey/options/", entering.PasskeyOptionsView),
    route("v1/auth/passkey/", entering.PasskeyLoginView),
    route("v1/auth/providers/<slug:provider>/", entering.ProviderLoginView),
    route("v1/auth/code/", entering.LoginCodeView),
    route("v1/auth/code/finish/", entering.LoginCodeFinishView),
    route("v1/auth/logout/", entering.LogoutView),
    route("v1/auth/confirm/", entering.ConfirmView),
    route("v1/auth/signup/", entering.SignupView),
    route("v1/auth/signup/finish/", entering.SignupFinishView),
    route("v1/auth/recovery/", entering.RecoveryView),
    route("v1/auth/password/", entering.LinkPasswordView),
    route("v1/auth/invitation/", entering.InvitationView),
    route("v1/auth/invitation/accept/", entering.InvitationAcceptView),
    route("v1/auth/invitation/signup/", entering.InvitationSignupView),
    # La cuenta propia
    route("v1/me/", account.MeView),
    route("v1/me/access/", account.MyAccessView),
    route("v1/me/password/", account.PasswordView),
    route("v1/me/sessions/", account.SessionsView),
    route("v1/me/sessions/<uuid:session_id>/", account.SessionView),
    route("v1/me/second-factor/", account.MySecondFactorView),
    route("v1/me/second-factor/setup/", account.SecondFactorSetupView),
    route("v1/me/second-factor/enable/", account.SecondFactorEnableView),
    route("v1/me/second-factor/recovery-codes/", account.RecoveryCodesView),
    route("v1/me/email/verification/", account.EmailVerificationView),
    route("v1/me/email/verification/finish/", account.EmailVerificationFinishView),
    route("v1/me/email/change/", account.EmailChangeView),
    route("v1/me/email/change/finish/", account.EmailChangeFinishView),
    route("v1/me/passkeys/", account.PasskeysView),
    route("v1/me/passkeys/options/", account.NewPasskeyOptionsView),
    route("v1/me/passkeys/<int:passkey>/", account.PasskeyView),
    route("v1/me/consents/", account.ConsentsView),
    route("v1/me/consents/<uuid:consent_id>/", account.ConsentView),
    route("v1/me/providers/", account.ProvidersView),
    route("v1/me/providers/<slug:provider>/", account.ProviderView),
    route("v1/me/data/", account.DataView),
    # Un servicio o un agente, con su token
    route("v1/machine/", machines.OwnMachineView),
    # Instancia
    route("v1/system/", instance.SystemView),
    route("v1/system-roles/", people.SystemRolesView),
    route("v1/capabilities/", instance.CapabilitiesView),
    route(CAPABILITY, instance.CapabilityView),
    route(f"{CAPABILITY}test/", instance.CapabilityTestView),
    route(f"{CAPABILITY}activate/", instance.CapabilityActivateView),
    route(f"{CAPABILITY}deactivate/", instance.CapabilityDeactivateView),
    route(f"{CAPABILITY}restore/", instance.CapabilityRestoreView),
    route("v1/people/", people.PeopleView),
    route(PERSON, people.PersonView),
    route(f"{PERSON}link/", people.PersonLinkView),
    route(f"{PERSON}suspend/", people.PersonSuspendView),
    route(f"{PERSON}reactivate/", people.PersonReactivateView),
    route(f"{PERSON}sessions/", people.PersonSessionsView),
    route(f"{PERSON}second-factor/", people.PersonSecondFactorView),
    route(f"{PERSON}roles/<str:role>/", people.PersonRoleView),
    route("v1/audit-events/", auditing.AuditView),
    route("v1/audit-events/<uuid:event_id>/", auditing.AuditEventView),
    # Organizaciones
    route("v1/organizations/", organizations.OrganizationsView),
    route(ORGANIZATION, organizations.OrganizationView),
    route(f"{ORGANIZATION}policies/", organizations.PoliciesView),
    route(f"{ORGANIZATION}suspend/", organizations.OrganizationSuspendView),
    route(f"{ORGANIZATION}reactivate/", organizations.OrganizationReactivateView),
    route(f"{ORGANIZATION}members/", organizations.MembersView),
    route(MEMBER, organizations.MemberView),
    route(f"{MEMBER}suspend/", organizations.MemberSuspendView),
    route(f"{MEMBER}reactivate/", organizations.MemberReactivateView),
    route(f"{MEMBER}roles/<str:role>/", organizations.MemberRoleView),
    route(f"{ORGANIZATION}invitations/", organizations.InvitationsView),
    route(f"{ORGANIZATION}invitations/<uuid:invitation_id>/", organizations.OneInvitationView),
    # Grupos
    route(f"{ORGANIZATION}groups/", groups.GroupsView),
    route(GROUP, groups.GroupView),
    route(f"{GROUP}members/", groups.GroupMembersView),
    route(f"{GROUP}members/<uuid:person_id>/", groups.GroupMemberView),
    route(f"{GROUP}roles/<str:role>/", groups.GroupRoleView),
    # Aplicaciones
    route(f"{ORGANIZATION}applications/", applications.ApplicationsView),
    route(APPLICATION, applications.ApplicationView),
    route(f"{APPLICATION}first-party/", applications.FirstPartyView),
    route(f"{APPLICATION}directory/", applications.DirectoryView),
    route(f"{APPLICATION}organizations/", applications.ApplicationOrganizationsView),
    route(f"{APPLICATION}organizations/<uuid:other_id>/", applications.ApplicationOrganizationView),
    route(f"{APPLICATION}permissions/", applications.DefinedPermissionsView),
    route(f"{APPLICATION}permissions/<str:permission>/", applications.DefinedPermissionView),
    route(f"{APPLICATION}roles/", applications.ApplicationRolesView),
    route(f"{APPLICATION}roles/<str:role>/", applications.ApplicationRoleView),
    route(f"{APPLICATION}roles/<str:role>/permissions/", applications.RolePermissionsView),
    route(f"{APPLICATION}people/", applications.HoldersView),
    route(f"{APPLICATION}people/<uuid:person_id>/roles/<str:role>/", applications.HolderRoleView),
    route(f"{APPLICATION}groups/", applications.HolderGroupsView),
    route(
        f"{APPLICATION}groups/<uuid:group_id>/roles/<str:role>/", applications.HolderGroupRoleView
    ),
    # Clientes
    route(f"{APPLICATION}clients/", clients.ClientsView),
    route(CLIENT, clients.ClientView),
    route(f"{CLIENT}enable/", clients.ClientEnableView),
    route(f"{CLIENT}disable/", clients.ClientDisableView),
    route(f"{CLIENT}secret/", clients.ClientSecretView),
    route(f"{CLIENT}previous-secret/", clients.PreviousSecretView),
    route(f"{CLIENT}roles/<str:role>/", clients.ClientRoleView),
    # Servicios y agentes que administran la organización
    route(f"{ORGANIZATION}machines/", machines.MachinesView),
    route(f"{ORGANIZATION}machines/<int:client_id>/permissions/", machines.MachinePermissionsView),
]
