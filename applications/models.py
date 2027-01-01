import uuid
from functools import cached_property
from typing import Any, ClassVar, Self

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from jwcrypto import jwk
from oauth2_provider.models import AbstractApplication

from applications.uris import only_this_machine, origin_of, validate_redirects, validate_resource
from authorization.models import Group
from core import signing
from organizations.models import Membership, Organization, OrganizationManager


class Application(models.Model):
    """Producto que usa KronIAM. Pertenece a una organización y puede darse a otras."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Activa"
        DISABLED = "disabled", "Desactivada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="applications"
    )
    # Identifica a la aplicación ante cualquiera, así que es único en la instancia.
    code = models.CharField(
        "código",
        max_length=63,
        unique=True,
        validators=[
            RegexValidator(r"\A[a-z][a-z0-9-]*\Z", "Usa minúsculas, cifras y guiones."),
            RegexValidator(r"\Akroniam\Z", "Está reservado.", inverse_match=True),
        ],
    )
    name = models.CharField("nombre", max_length=150)
    # La audiencia de sus tokens. Sin él, la aplicación no ofrece ninguna API.
    resource = models.CharField(
        "identificador de recurso", max_length=255, blank=True, validators=[validate_resource]
    )
    # Para un servidor MCP: sin pedir ``resource`` no se emite nada (ADR-27).
    requires_resource = models.BooleanField("exige pedir su recurso", default=False)
    status = models.CharField("estado", max_length=16, choices=Status, default=Status.ACTIVE)
    # De quien opera la plataforma: quien entra ve su nombre y no se le pide permiso (ADR-25).
    first_party = models.BooleanField("aplicación propia", default=False)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "aplicación"
        verbose_name_plural = "aplicaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["resource"],
                condition=~models.Q(resource=""),
                name="application_unique_resource",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["active", "disabled"]),
                name="application_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(requires_resource=False) | ~models.Q(resource=""),
                name="application_required_resource_exists",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ApplicationAccess(models.Model):
    """La organización usa la aplicación. La dueña también tiene su fila."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="accesses")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="application_accesses"
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "uso de una aplicación"
        verbose_name_plural = "usos de aplicaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["application", "organization"], name="application_access_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} en {self.organization_id}"


class ApplicationPermission(models.Model):
    """Un permiso de KronIAM que una organización da a una aplicación que usa (T5-08).

    Vale solo en esa organización y solo mientras la use. Hoy solo ``kroniam:members:read``,
    para el directorio de miembros.
    """

    class Code(models.TextChoices):
        MEMBERS_READ = "kroniam:members:read", "Leer el directorio de miembros"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    access = models.ForeignKey(
        ApplicationAccess, on_delete=models.CASCADE, related_name="permissions"
    )
    permission = models.CharField("permiso", max_length=64, choices=Code)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField("concedido", auto_now_add=True)

    class Meta:
        verbose_name = "permiso de una aplicación"
        verbose_name_plural = "permisos de aplicaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["access", "permission"], name="application_permission_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(permission__in=["kroniam:members:read"]),
                name="application_permission_known",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.permission} para {self.access_id}"


class ClientManager(models.Manager["Client"]):
    """Trae la aplicación y su organización: hacen falta para saber si se puede usar."""

    def get_queryset(self) -> models.QuerySet[Client]:
        return super().get_queryset().select_related("application__organization")


class Client(AbstractApplication):  # type: ignore[misc]
    """Cliente OAuth de una aplicación, que puede tener varios: web, móvil o servicio.

    Es el modelo «Application» de DOT. Su organización es la de la aplicación.
    """

    class Kind(models.TextChoices):
        """Quien se ejecuta en un servidor guarda un secreto; quien llega a la persona, no.

        Una API no inicia sesión: solo se identifica para consultar tokens. Un servicio y un
        agente llaman a la API de la aplicación con su propia identidad, sin una persona.
        """

        WEB = "web", "Web"
        FRONTEND = "frontend", "Frontend"
        API = "api", "API"
        SERVICE = "service", "Cuenta de servicio"
        AGENT = "agent", "Agente"

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="clients")
    kind = models.CharField("tipo", max_length=16, choices=Kind, default=Kind.WEB)
    enabled = models.BooleanField("activo", default=True)
    # El hash del que se renovó, mientras se cambia en la aplicación sin pararla.
    previous_secret = models.CharField(max_length=255, blank=True, editable=False)
    previous_secret_until = models.DateTimeField(
        "el secreto anterior vale hasta", null=True, blank=True, editable=False
    )
    # Solo de un servicio, si se quiere, y de un agente, siempre.
    expires_at = models.DateTimeField("caduca", null=True, blank=True)
    # Quien responde de un agente. Si deja de estar activo, el agente se desactiva.
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="agents",
    )
    # Su destino es la API de KronIAM y no la de su aplicación. Se decide al crearlo (ADR-32).
    manages_kroniam = models.BooleanField("administra KronIAM", default=False, editable=False)

    objects: ClassVar[ClientManager] = ClientManager()

    class Meta:
        verbose_name = "cliente"
        verbose_name_plural = "clientes"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            # Lo demás de DOT no se ofrece. Quien no inicia sesión lo limita ``allows_grant_type``.
            models.CheckConstraint(
                condition=models.Q(authorization_grant_type="authorization-code"),
                name="client_grant_type_allowed",
            ),
            models.CheckConstraint(
                condition=models.Q(algorithm="RS256"), name="client_signs_with_rs256"
            ),
            models.CheckConstraint(
                condition=models.Q(hash_client_secret=True), name="client_secret_is_hashed"
            ),
            models.CheckConstraint(
                condition=models.Q(previous_secret="", previous_secret_until=None)
                | (~models.Q(previous_secret="") & models.Q(previous_secret_until__isnull=False)),
                name="client_previous_secret_ends",
            ),
            models.CheckConstraint(
                condition=models.Q(kind="frontend", client_type="public")
                | models.Q(kind__in=["web", "api", "service", "agent"], client_type="confidential"),
                name="client_kind_matches_type",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["service", "agent"]) | models.Q(expires_at=None),
                name="client_only_machines_expire",
            ),
            models.CheckConstraint(
                condition=models.Q(kind="agent") | models.Q(responsible=None),
                name="client_only_agents_have_responsible",
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="agent")
                | models.Q(enabled=False)
                | models.Q(responsible__isnull=False, expires_at__isnull=False),
                name="client_agent_has_responsible_and_end",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["service", "agent"]) | models.Q(manages_kroniam=False),
                name="client_only_machines_manage_kroniam",
            ),
        ]

    @property
    def is_machine(self) -> bool:
        """Un servicio o un agente: actúa con su propia identidad."""
        return self.kind in (self.Kind.SERVICE, self.Kind.AGENT)

    @property
    def has_roles(self) -> bool:
        """Si llama a la API de su aplicación, que es donde valen sus roles."""
        return self.is_machine and not self.manages_kroniam

    @property
    def signs_in(self) -> bool:
        """Si lleva a una persona a la página de acceso."""
        return self.kind in (self.Kind.WEB, self.Kind.FRONTEND)

    @property
    def previous_secret_works(self) -> bool:
        until = self.previous_secret_until
        return until is not None and until > timezone.now()

    @property
    def secret_hashes(self) -> set[str]:
        return {self.client_secret, self.previous_secret} - {""}

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    @property
    def answered_for(self) -> bool:
        """Si el responsable sigue activo, él y su membresía en la organización dueña."""
        person = self.responsible
        return (
            person is not None
            and person.is_active
            and Membership.objects.in_organization(self.application.organization)
            .filter(user=person, status=Membership.Status.ACTIVE)
            .exists()
        )

    def clean(self) -> None:
        try:
            super().clean()
        except ValidationError as error:
            problems = error.message_dict
            if not self.signs_in:
                # DOT exige un retorno a todo cliente de código; estos no lo usan.
                problems.pop("redirect_uris", None)
            if problems:
                raise ValidationError(problems) from None
        if not self.signs_in and (
            self.redirect_uris.strip() or self.post_logout_redirect_uris.strip()
        ):
            text = (
                "Una API no inicia sesión: no lleva retornos."
                if self.kind == self.Kind.API
                else "Un servicio o un agente no inicia sesión: no lleva retornos."
            )
            raise ValidationError({"redirect_uris": [text]})
        validate_redirects(self.redirect_uris.split())
        logouts = self.post_logout_redirect_uris.split()
        validate_redirects(logouts, "post_logout_redirect_uris")

    def allows_grant_type(self, *grant_types: str) -> bool:
        """Quien no inicia sesión solo pide tokens para sí mismo; quien la inicia, nunca."""
        if not self.signs_in:
            return grant_types == (self.GRANT_CLIENT_CREDENTIALS,)
        return bool(super().allows_grant_type(*grant_types))

    def is_usable(self, request: object) -> bool:
        """DOT lo pregunta al cargar el cliente y al aceptar cada token suyo."""
        application = self.application
        return (
            self.enabled
            and application.status == Application.Status.ACTIVE
            and application.organization.status == Organization.Status.ACTIVE
            and not self.expired
            and (self.kind != self.Kind.AGENT or self.answered_for)
        )

    def redirect_uri_allowed(self, uri: str) -> bool:
        """Carácter a carácter. DOT admite cualquier puerto en 127.0.0.1."""
        return uri in self.redirect_uris.split()

    def origins(self) -> set[str]:
        """Desde dónde puede canjear su código un navegador: el origen de cada retorno.

        Solo un frontend: quien guarda un secreto no lo usa desde una página.
        """
        if self.kind != self.Kind.FRONTEND:
            return set()
        return {origin_of(uri) for uri in self.redirect_uris.split()}

    def post_logout_redirect_uri_allowed(self, uri: str) -> bool:
        return uri in self.post_logout_redirect_uris.split()

    def get_allowed_schemes(self) -> list[str]:
        """``http`` solo si no sale de la propia máquina."""
        local = only_this_machine(self.redirect_uris.split())
        return ["https", "http"] if local else ["https"]

    @cached_property
    def jwk_key(self) -> jwk.JWK:
        """La misma durante toda la petición: DOT la pide una vez para ``kid`` y otra al firmar."""
        return signing.active()


class DefinedPermission(models.Model):
    """Algo que se puede hacer en una aplicación, como ``facturas:leer``.

    Lo define ella para sí misma y lo dan sus roles. En KronIAM no concede nada. No es un
    ``ApplicationPermission``, que es de KronIAM y lo recibe la aplicación.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(
        Application, on_delete=models.PROTECT, related_name="defined_permissions"
    )
    # Sin el código de la aplicación, como los roles: solo lo lee ella.
    code = models.CharField(
        "código",
        max_length=100,
        validators=[
            RegexValidator(
                r"\A[a-z][a-z0-9._-]*(:[a-z][a-z0-9._-]*)+\Z",
                "Escribe recurso:acción, como facturas:leer, en minúsculas.",
            )
        ],
    )
    name = models.CharField("nombre", max_length=150)
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        verbose_name = "permiso definido por una aplicación"
        verbose_name_plural = "permisos definidos por aplicaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["application", "code"], name="defined_permission_unique"
            ),
        ]

    def __str__(self) -> str:
        return self.code


class ApplicationRole(models.Model):
    """Rol que define una aplicación para sí misma. En KronIAM no concede nada."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="roles")
    # Es lo que lee la aplicación en el claim ``roles``.
    code = models.CharField(
        "código",
        max_length=63,
        validators=[
            RegexValidator(r"\A[a-z][a-z0-9._-]*\Z", "Usa minúsculas, cifras, puntos y guiones.")
        ],
    )
    name = models.CharField("nombre", max_length=150)
    # De la misma aplicación: lo comprueba ``applications.permissions``.
    permissions = models.ManyToManyField(
        DefinedPermission, verbose_name="permisos", related_name="roles", blank=True
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        verbose_name = "rol de aplicación"
        verbose_name_plural = "roles de aplicación"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["application", "code"], name="application_role_unique"),
        ]

    def __str__(self) -> str:
        return self.code


class ApplicationRoleAssignment(models.Model):
    """Rol de una aplicación concedido a una persona en una organización que la usa."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.ForeignKey(ApplicationRole, on_delete=models.PROTECT, related_name="assignments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="application_roles"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="application_role_assignments"
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="granted_application_roles",
    )
    expires_at = models.DateTimeField("caduca", null=True, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "asignación de rol de aplicación"
        verbose_name_plural = "asignaciones de rol de aplicación"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["role", "user", "organization"],
                name="application_role_assignment_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.role_id} para {self.user_id}"


class ClientRole(models.Model):
    """Rol de la aplicación dado a uno de sus servicios o agentes.

    Vale en la organización dueña de la aplicación, la única en la que actúa.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="machine_roles")
    role = models.ForeignKey(
        ApplicationRole, on_delete=models.CASCADE, related_name="machine_grants"
    )
    # Nadie, si lo dio el manifiesto.
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        verbose_name = "rol de un servicio o agente"
        verbose_name_plural = "roles de servicios y agentes"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["client", "role"], name="client_role_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.role_id} para {self.client_id}"


class ClientPermission(models.Model):
    """Un permiso de KronIAM que una organización da a un servicio o a un agente (ADR-32).

    Vale solo en esa organización y solo mientras use su aplicación. Como mucho, lo que puede
    quien la administra: nunca conceder roles, cambiar sus políticas ni nada de la plataforma.
    """

    class Code(models.TextChoices):
        MEMBERS_READ = "kroniam:members:read", "Ver los miembros y los grupos"
        MEMBERS_MANAGE = "kroniam:members:manage", "Gestionar los miembros y los grupos"
        APPLICATIONS_READ = (
            "kroniam:applications:read",
            "Ver las aplicaciones y quién tiene sus roles",
        )
        APPLICATIONS_MANAGE = "kroniam:applications:manage", "Gestionar las aplicaciones"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Dice la organización. Si deja de usar la aplicación, se borra.
    access = models.ForeignKey(
        ApplicationAccess, on_delete=models.CASCADE, related_name="client_permissions"
    )
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="permissions")
    permission = models.CharField("permiso", max_length=64, choices=Code)
    # Nadie, si lo dio el manifiesto.
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField("concedido", auto_now_add=True)

    class Meta:
        verbose_name = "permiso de un servicio o agente"
        verbose_name_plural = "permisos de servicios y agentes"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["access", "client", "permission"], name="client_permission_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    permission__in=[
                        *("kroniam:members:read", "kroniam:members:manage"),
                        *("kroniam:applications:read", "kroniam:applications:manage"),
                    ]
                ),
                name="client_permission_known",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.permission} para {self.client_id}"


class ApplicationRoleGroupAssignment(models.Model):
    """Rol de aplicación concedido a un grupo: lo tiene cada miembro mientras siga en él."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.ForeignKey(ApplicationRole, on_delete=models.CASCADE, related_name="group_grants")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="application_roles")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="application_group_roles"
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)

    objects: ClassVar[OrganizationManager[Self]] = OrganizationManager()

    class Meta:
        verbose_name = "rol de aplicación de un grupo"
        verbose_name_plural = "roles de aplicación de grupos"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["role", "group"], name="application_role_group_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.role_id} para {self.group_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.organization_id = self.group.organization_id
        super().save(*args, **kwargs)
