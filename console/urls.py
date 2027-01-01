from django.urls import include, path

from console import applications, audit, capabilities, organizations, people, views

# Dentro de una organización.
organization_routes = [
    path("", organizations.detail, name="organization"),
    path("status/", organizations.set_status, name="organization-status"),
    path("policies/", organizations.policies, name="organization-policies"),
    path("members/new/", organizations.add_member, name="organization-member-new"),
    path(
        "members/<uuid:person_id>/status/",
        organizations.member_status,
        name="organization-member-status",
    ),
    path(
        "members/<uuid:person_id>/remove/",
        organizations.remove_member,
        name="organization-member-remove",
    ),
    path("invitations/new/", organizations.invite, name="organization-invite"),
    path(
        "invitations/<uuid:invitation_id>/cancel/",
        organizations.cancel_invitation,
        name="organization-invitation-cancel",
    ),
    path("roles/", organizations.assign, name="organization-roles"),
    path(
        "members/<uuid:person_id>/roles/<uuid:assignment_id>/revoke/",
        organizations.revoke,
        name="organization-role-revoke",
    ),
    path(
        "applications/<uuid:application_id>/directory/",
        organizations.directory,
        name="organization-directory",
    ),
    path("machines/<int:client_id>/", organizations.machine, name="organization-machine"),
    path("groups/", organizations.new_group, name="groups-new"),
    path("groups/<uuid:group_id>/", organizations.group, name="group"),
    path("groups/<uuid:group_id>/members/", organizations.group_add, name="group-members"),
    path(
        "groups/<uuid:group_id>/members/<uuid:person_id>/remove/",
        organizations.group_remove,
        name="group-member-remove",
    ),
    path("groups/<uuid:group_id>/roles/", organizations.group_grant, name="group-roles"),
    path(
        "groups/<uuid:group_id>/roles/<str:code>/revoke/",
        organizations.group_revoke,
        name="group-role-revoke",
    ),
    path("groups/<uuid:group_id>/delete/", organizations.group_delete, name="group-delete"),
]

urlpatterns = [
    path("", views.root, name="root"),
    path("console/", views.home, name="console"),
    path("console/system/", views.system_page, name="console-system"),
    path("console/audit/", audit.index, name="audit"),
    path("console/audit/<uuid:event_id>/", audit.detail, name="audit-event"),
    path("console/capabilities/", capabilities.index, name="capabilities"),
    path("console/capabilities/<slug:capability>/", capabilities.detail, name="capability"),
    path("console/capabilities/<slug:capability>/add/", capabilities.add, name="capability-add"),
    path(
        "console/capabilities/<slug:capability>/configure/",
        capabilities.configure,
        name="capability-configure",
    ),
    path(
        "console/capabilities/<slug:capability>/check/", capabilities.check, name="capability-check"
    ),
    path(
        "console/capabilities/<slug:capability>/activate/",
        capabilities.activate,
        name="capability-activate",
    ),
    path(
        "console/capabilities/<slug:capability>/deactivate/",
        capabilities.deactivate,
        name="capability-deactivate",
    ),
    path(
        "console/capabilities/<slug:capability>/restore/",
        capabilities.restore,
        name="capability-restore",
    ),
    path("console/applications/", applications.index, name="applications"),
    path("console/applications/new/", applications.new, name="applications-new"),
    path("console/applications/<uuid:application_id>/", applications.detail, name="application"),
    path(
        "console/applications/<uuid:application_id>/active/",
        applications.set_active,
        name="application-active",
    ),
    path(
        "console/applications/<uuid:application_id>/first-party/",
        applications.set_first_party,
        name="application-first-party",
    ),
    path(
        "console/applications/<uuid:application_id>/requires-resource/",
        applications.set_requires_resource,
        name="application-requires-resource",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/new/",
        applications.add_client,
        name="application-client-new",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/",
        applications.client,
        name="application-client",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/redirects/",
        applications.redirects,
        name="application-client-redirects",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/secret/",
        applications.renew_secret,
        name="application-client-secret",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/secret/previous/",
        applications.end_previous_secret,
        name="application-client-previous-secret",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/terms/",
        applications.terms,
        name="application-client-terms",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/roles/",
        applications.client_role,
        name="application-client-role",
    ),
    path(
        "console/applications/<uuid:application_id>/clients/<int:client_id>/enabled/",
        applications.set_client_enabled,
        name="application-client-enabled",
    ),
    path(
        "console/applications/<uuid:application_id>/organizations/",
        applications.give,
        name="application-organizations",
    ),
    path(
        "console/applications/<uuid:application_id>/organizations/<uuid:other_id>/withdraw/",
        applications.withdraw,
        name="application-organization-withdraw",
    ),
    path(
        "console/applications/<uuid:application_id>/permissions/",
        applications.define_permission,
        name="application-permissions",
    ),
    path(
        "console/applications/<uuid:application_id>/permissions/<uuid:permission_id>/delete/",
        applications.delete_permission,
        name="application-permission-delete",
    ),
    path(
        "console/applications/<uuid:application_id>/roles/",
        applications.define_role,
        name="application-roles",
    ),
    path(
        "console/applications/<uuid:application_id>/roles/<uuid:role_id>/",
        applications.role,
        name="application-role",
    ),
    path(
        "console/applications/<uuid:application_id>/roles/<uuid:role_id>/permissions/",
        applications.role_permission,
        name="application-role-permissions",
    ),
    path(
        "console/applications/<uuid:application_id>/roles/<uuid:role_id>/delete/",
        applications.delete_role,
        name="application-role-delete",
    ),
    path(
        "console/applications/<uuid:application_id>/grants/",
        applications.grant,
        name="application-grants",
    ),
    path(
        "console/applications/<uuid:application_id>/grants/<uuid:assignment_id>/revoke/",
        applications.revoke,
        name="application-grant-revoke",
    ),
    path("console/organization/", organizations.select, name="organization-select"),
    path("console/organizations/", organizations.index, name="organizations"),
    path("console/organizations/new/", organizations.new, name="organizations-new"),
    path("console/organizations/<uuid:organization_id>/", include(organization_routes)),
    path(
        "console/applications/<uuid:application_id>/group-grants/",
        applications.grant_group,
        name="application-group-grants",
    ),
    path(
        "console/applications/<uuid:application_id>/group-grants/<uuid:grant_id>/revoke/",
        applications.revoke_group,
        name="application-group-revoke",
    ),
    path("console/people/", people.index, name="people"),
    path("console/people/new/", people.new, name="people-new"),
    path("console/people/<uuid:person_id>/", people.detail, name="person"),
    path("console/people/<uuid:person_id>/link/", people.link, name="person-link"),
    path(
        "console/people/<uuid:person_id>/sessions/close/",
        people.close_sessions,
        name="person-sessions-close",
    ),
    path(
        "console/people/<uuid:person_id>/second-factor/remove/",
        people.remove_second_factor,
        name="person-second-factor-remove",
    ),
    path("console/people/<uuid:person_id>/suspend/", people.suspend, name="person-suspend"),
    path(
        "console/people/<uuid:person_id>/reactivate/", people.reactivate, name="person-reactivate"
    ),
    path("console/people/<uuid:person_id>/delete/", people.delete, name="person-delete"),
    path("console/people/<uuid:person_id>/roles/", people.assign, name="person-roles"),
    path(
        "console/people/<uuid:person_id>/roles/<uuid:assignment_id>/revoke/",
        people.revoke,
        name="person-role-revoke",
    ),
]
