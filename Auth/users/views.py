from collections.abc import Mapping

from django.contrib.auth.models import Group, Permission, User
from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import F, Q
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import BasePermission, IsAuthenticated, AllowAny, IsAdminUser, SAFE_METHODS

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from drf_spectacular.utils import extend_schema, OpenApiResponse, inline_serializer
from .models import Tenant, TenantArea, TenantGroup, TenantMembership, TenantUserGroup
from .relation_conflicts import TenantRelationConflict, is_relation_conflict, relation_conflict_schema
from .login_protection import audit_auth_event, login_retry_after
from .serializers import (
    ChangePasswordSerializer,
    CurrentClaimsRefreshSerializer,
    GroupSerializer,
    MyTokenObtainPairSerializer,
    PermissionSerializer,
    TenantAreaSerializer,
    TenantGroupSerializer,
    TenantMembershipSerializer,
    TenantSerializer,
    TenantUserGroupSerializer,
    TenantUserProvisionSerializer,
    UserSerializer,
    UserProfileSerializer,
    serialize_user_profile,
)


class IsSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


def user_active_memberships(user):
    return TenantMembership.objects.filter(user_id=str(user.id), status="ACTIVE", tenant__status="ACTIVE")


def tenant_admin_ids(user):
    return set(
        user_active_memberships(user)
        .filter(role="TENANT_ADMIN")
        .values_list("tenant_id", flat=True)
    )


class IsTenantAdminOrSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        return request.user.is_superuser or bool(tenant_admin_ids(request.user))


def user_can_manage_ai_settings(user, tenant_id=None) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = serialize_user_profile(user)
    target_tenant = tenant_id or profile["active_tenant_id"]
    if not target_tenant:
        return False
    for membership in profile["tenant_memberships"]:
        if membership["tenant_id"] == target_tenant:
            return "manage_ai_settings" in membership["permissions"]
    return False


class CanManageAISettings(BasePermission):
    def has_permission(self, request, view):
        return user_can_manage_ai_settings(request.user)


class AuditedModelViewSet(viewsets.ModelViewSet):
    def handle_exception(self, exc):
        if is_relation_conflict(exc):
            exc = TenantRelationConflict()
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if request.method not in SAFE_METHODS and 200 <= response.status_code < 300:
            audit_auth_event(
                "admin_write", actor_id=request.user.pk, resource=self.basename, action=self.action,
                status=response.status_code,
            )
        return response

# --- SECCIÓN: USUARIOS (CRUD) ---

@extend_schema(tags=['Usuarios'])
class UserViewSet(AuditedModelViewSet):
    """
    Reserva las mutaciones de identidad al superadministrador.
    Los administradores de empresa pueden consultar a sus miembros.
    """
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsTenantAdminOrSuperAdmin]

    def get_permissions(self):
        if self.request.method not in SAFE_METHODS:
            return [IsSuperAdmin()]
        return super().get_permissions()

    def get_queryset(self):
        users = User.objects.order_by("username")
        if self.action in {"list", "retrieve"}:
            users = users.prefetch_related("groups", "user_permissions")
        if self.request.user.is_superuser:
            if self.action in {"update", "partial_update"}:
                return users.select_for_update()
            return users
        tenant_ids = tenant_admin_ids(self.request.user)
        user_ids = TenantMembership.objects.filter(tenant_id__in=tenant_ids).values_list("user_id", flat=True)
        return users.filter(id__in=[int(user_id) for user_id in user_ids if str(user_id).isdigit()])

    @extend_schema(summary="Listar usuarios", description="Obtiene la lista de todos los usuarios.")
    def list(self, request, *args, **kwargs): return super().list(request, *args, **kwargs)

    @extend_schema(summary="Crear usuario", description="Registra un nuevo usuario en el sistema.")
    def create(self, request, *args, **kwargs): return super().create(request, *args, **kwargs)

    @extend_schema(summary="Obtener usuario", description="Recupera los detalles de un usuario específico por ID.")
    def retrieve(self, request, *args, **kwargs): return super().retrieve(request, *args, **kwargs)

    @extend_schema(summary="Actualizar usuario", description="Actualización completa de un usuario.")
    @transaction.atomic
    def update(self, request, *args, **kwargs): return super().update(request, *args, **kwargs)

    @extend_schema(summary="Eliminar usuario", description="Borra permanentemente un usuario.")
    def destroy(self, request, *args, **kwargs): return super().destroy(request, *args, **kwargs)


@extend_schema(tags=['Grupos'])
class GroupViewSet(AuditedModelViewSet):
    """
    Gestiona grupos de Django y sus permisos.
    Las mutaciones requieren superadministrador.
    """
    queryset = Group.objects.order_by("name").prefetch_related("permissions")
    serializer_class = GroupSerializer
    permission_classes = [IsAdminUser]

    def get_permissions(self):
        if self.request.method not in SAFE_METHODS:
            return [IsSuperAdmin()]
        return super().get_permissions()


@extend_schema(tags=['Permisos'])
class PermissionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Lista permisos disponibles para asignarlos a usuarios o grupos.
    Solo accesible para administradores.
    """
    queryset = Permission.objects.select_related("content_type").order_by("content_type__app_label", "codename")
    serializer_class = PermissionSerializer
    permission_classes = [IsAdminUser]


@extend_schema(tags=['Empresas'])
@relation_conflict_schema(TenantSerializer)
class TenantViewSet(AuditedModelViewSet):
    serializer_class = TenantSerializer
    permission_classes = [IsSuperAdmin]

    def get_queryset(self):
        return Tenant.objects.all().order_by("name")

    def perform_create(self, serializer):
        serializer.save(created_by_user_id=str(self.request.user.id))


@extend_schema(tags=['Areas'])
@relation_conflict_schema(TenantAreaSerializer)
class TenantAreaViewSet(AuditedModelViewSet):
    serializer_class = TenantAreaSerializer
    permission_classes = [IsTenantAdminOrSuperAdmin]

    def get_queryset(self):
        queryset = TenantArea.objects.select_related("tenant", "parent_area").order_by("tenant__name", "name")
        if self.request.user.is_superuser:
            return queryset
        return queryset.filter(
            Q(parent_area__isnull=True) | Q(parent_area__tenant_id=F("tenant_id")),
            tenant_id__in=tenant_admin_ids(self.request.user),
        )

    def perform_create(self, serializer):
        tenant_id = serializer.validated_data["tenant"].tenant_id
        if not self.request.user.is_superuser and tenant_id not in tenant_admin_ids(self.request.user):
            raise serializers.ValidationError("No tienes permisos para crear areas en esta empresa.")
        serializer.save()


    def perform_destroy(self, instance):
        if not self.request.user.is_superuser:
            raise PermissionDenied("Eliminar un área requiere revisar sus referencias documentales.")
        super().perform_destroy(instance)


@extend_schema(tags=['Membresias'])
@relation_conflict_schema(TenantMembershipSerializer)
class TenantMembershipViewSet(AuditedModelViewSet):
    serializer_class = TenantMembershipSerializer
    permission_classes = [IsTenantAdminOrSuperAdmin]

    def get_permissions(self):
        if self.action == "create":
            return [IsSuperAdmin()]
        return super().get_permissions()

    @extend_schema(request=TenantUserProvisionSerializer, responses={201: TenantMembershipSerializer, 409: OpenApiResponse(description="La relación cambió; recargar antes de reintentar.")})
    @action(detail=False, methods=["post"], url_path="provision", serializer_class=TenantUserProvisionSerializer)
    def provision(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = serializer.validated_data["tenant"].pk
        if not request.user.is_superuser and tenant_id not in tenant_admin_ids(request.user):
            raise PermissionDenied("No tienes permisos para crear usuarios en esta empresa.")
        membership = serializer.save()
        return Response(TenantMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)

    def get_queryset(self):
        queryset = TenantMembership.objects.select_related("tenant", "area").order_by("tenant__name", "role", "user_id")
        if self.request.user.is_superuser:
            return queryset
        return queryset.filter(
            Q(area__isnull=True) | Q(area__tenant_id=F("tenant_id")),
            tenant_id__in=tenant_admin_ids(self.request.user),
        )

    def perform_create(self, serializer):
        serializer.save(created_by_user_id=str(self.request.user.id))

    def perform_update(self, serializer):
        membership = serializer.instance
        if serializer.validated_data.get("user_id", membership.user_id) != membership.user_id:
            raise serializers.ValidationError("El usuario de la membresía es inmutable.")
        serializer.save()

    @transaction.atomic
    def perform_destroy(self, instance):
        membership = TenantMembership.objects.select_for_update().filter(pk=instance.pk).first()
        if membership is None:
            return
        TenantUserGroup.objects.filter(tenant_id=membership.tenant_id, user_id=membership.user_id).delete()
        super().perform_destroy(membership)


@extend_schema(tags=['Grupos Tenant'])
@relation_conflict_schema(TenantGroupSerializer)
class TenantGroupViewSet(AuditedModelViewSet):
    serializer_class = TenantGroupSerializer
    permission_classes = [IsTenantAdminOrSuperAdmin]

    def get_queryset(self):
        queryset = TenantGroup.objects.select_related("tenant").order_by("tenant__name", "name")
        if self.action in {"list", "retrieve"}:
            queryset = queryset.prefetch_related("tenantgrouppermission_set")
        if self.request.user.is_superuser:
            return queryset
        return queryset.filter(tenant_id__in=tenant_admin_ids(self.request.user))

    def perform_create(self, serializer):
        tenant_id = serializer.validated_data["tenant"].tenant_id
        if not self.request.user.is_superuser and tenant_id not in tenant_admin_ids(self.request.user):
            raise serializers.ValidationError("No tienes permisos para crear grupos en esta empresa.")
        serializer.save()

    @transaction.atomic
    def perform_destroy(self, instance):
        instance = TenantGroup.objects.select_for_update().filter(pk=instance.pk).first()
        if instance is None:
            return
        if not self.request.user.is_superuser and TenantUserGroup.objects.filter(
            group=instance
        ).exclude(tenant=instance.tenant_id).exists():
            raise PermissionDenied("El grupo tiene asignaciones de otra empresa que requieren revisión global.")
        super().perform_destroy(instance)


@extend_schema(tags=['Usuarios en grupos tenant'])
@relation_conflict_schema(TenantUserGroupSerializer)
class TenantUserGroupViewSet(AuditedModelViewSet):
    serializer_class = TenantUserGroupSerializer
    permission_classes = [IsTenantAdminOrSuperAdmin]

    def get_queryset(self):
        queryset = TenantUserGroup.objects.select_related("tenant", "group").order_by("tenant_id", "user_id")
        if self.request.user.is_superuser:
            return queryset
        return queryset.filter(
            tenant_id__in=tenant_admin_ids(self.request.user), group__tenant_id=F("tenant_id")
        )

    def perform_create(self, serializer):
        tenant_id = serializer.validated_data["tenant"].tenant_id
        if not self.request.user.is_superuser and tenant_id not in tenant_admin_ids(self.request.user):
            raise serializers.ValidationError("No tienes permisos para asignar grupos en esta empresa.")
        serializer.save()


# --- SECCIÓN: AUTENTICACIÓN ---

@method_decorator(never_cache, name="dispatch")
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        summary="Inicio de Sesión (JWT)",
        description="Autentica credenciales y entrega tokens con roles y permisos incluidos en el payload.",
        request=inline_serializer(
            name='LoginRequest',
            fields={
                'username': serializers.CharField(),
                'password': serializers.CharField(),
            }
        ),
        responses={
            200: inline_serializer(
                name='LoginResponse',
                fields={
                    'access': serializers.CharField(),
                    'refresh': serializers.CharField(),
                    'user': UserProfileSerializer(),
                }
            ),
            400: OpenApiResponse(description="Credenciales incorrectas"),
            429: OpenApiResponse(description="Límite de intentos alcanzado"),
        },
        tags=['Autenticación']
    )
    def post(self, request):
        data = request.data if isinstance(request.data, Mapping) else {}
        username = data.get('username')
        password = data.get('password')
        retry_after = login_retry_after(request, username)
        if retry_after:
            audit_auth_event("login_throttled", channel="api")
            raise Throttled(wait=retry_after)
        if not isinstance(username, str) or not isinstance(password, str):
            audit_auth_event("login_failed", channel="api")
            return Response({'error': 'Credenciales inválidas'}, status=status.HTTP_400_BAD_REQUEST)
        user = authenticate(username=username, password=password)
        
        if user:
            refresh = MyTokenObtainPairSerializer.get_token(user)
            response = Response({
                'access': str(refresh.access_token),
                'refresh': str(refresh),
                'user': serialize_user_profile(user),
            }, status=status.HTTP_200_OK)
            
            csrf_token = get_token(request)
            response.set_cookie('csrftoken', csrf_token)
            audit_auth_event("login_succeeded", channel="api", actor_id=user.pk)
            return response

        audit_auth_event("login_failed", channel="api")
        return Response({'error': 'Credenciales inválidas'}, status=status.HTTP_400_BAD_REQUEST)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Cerrar Sesión",
        description="Invalida el Refresh Token actual enviándolo a la lista negra.",
        request=inline_serializer(
            name='LogoutRequest',
            fields={'refresh': serializers.CharField()}
        ),
        responses={
            205: OpenApiResponse(description="Sesión cerrada correctamente"),
            400: OpenApiResponse(description="Refresh no válido"),
            401: OpenApiResponse(description="Sesión no válida"),
        },
        tags=['Autenticación']
    )
    def post(self, request):
        refresh_token = request.data.get("refresh") if isinstance(request.data, Mapping) else None
        if not isinstance(refresh_token, str) or not refresh_token:
            return Response({"error": "Token inválido"}, status=400)
        try:
            token = RefreshToken(refresh_token)
            if str(token.get(api_settings.USER_ID_CLAIM)) != str(request.user.pk):
                return Response({"error": "Token inválido"}, status=400)
            token.blacklist()
            return Response(status=status.HTTP_205_RESET_CONTENT)
        except TokenError:
            return Response({'error': 'Token inválido'}, status=status.HTTP_400_BAD_REQUEST)


@method_decorator(never_cache, name="dispatch")
class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Perfil del usuario autenticado",
        description="Entrega identidad, grupos, roles y permisos del usuario actual.",
        responses={200: UserProfileSerializer, 401: OpenApiResponse(description="Sesión no válida")},
        tags=['Autenticación']
    )
    def get(self, request):
        return Response(serialize_user_profile(request.user), status=status.HTTP_200_OK)


@extend_schema(
    summary="Refrescar Token de Acceso",
    description="Toma un Refresh Token válido y entrega un nuevo Access Token.",
    responses={
        200: inline_serializer(name="AccessRefreshResponse", fields={"access": serializers.CharField()}),
        400: OpenApiResponse(description="Falta refresh"),
        401: OpenApiResponse(description="Sesión no válida"),
    },
    tags=['Autenticación']
)
@method_decorator(never_cache, name="dispatch")
class DecoratedTokenRefreshView(TokenRefreshView):
    serializer_class = CurrentClaimsRefreshSerializer


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Cambiar contraseña",
        description="Permite al usuario autenticado cambiar su contraseña validando la anterior.",
        request=ChangePasswordSerializer,
        responses={
            200: inline_serializer(name="PasswordChanged", fields={"mensaje": serializers.CharField()}),
            401: OpenApiResponse(description="Sesión no válida"),
            403: OpenApiResponse(description="Cuenta inactiva o CSRF no válido"),
            400: OpenApiResponse(description="Datos incorrectos")
        },
        tags=['Autenticación']
    )
    @transaction.atomic
    def post(self, request):
        user = User.objects.select_for_update().filter(pk=request.user.pk, is_active=True).first()
        if user is None:
            raise PermissionDenied("La cuenta ya no está activa.")
        serializer = ChangePasswordSerializer(data=request.data, context={"user": user})
        if not serializer.is_valid():
            message = next(iter(serializer.errors.values()))[0]
            return Response({"error": message}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        audit_auth_event("password_changed", actor_id=user.pk)
        return Response({"mensaje": "Contraseña actualizada correctamente."}, status=status.HTTP_200_OK)
