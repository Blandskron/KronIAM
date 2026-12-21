from hmac import compare_digest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.sessions.models import UserSession
from apps.sessions.revocation import revoke_user_tokens

from .models import APIKey, EmailVerificationToken, PasswordResetToken, ServiceAccount, SigningKey
from .services import hash_token, password_reset_code_hash

User = get_user_model()


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    """Password reset with a 6-digit emailed code.

    The code is bound to the account identified by ``email`` and every failed
    guess is counted: after ``PASSWORD_RESET_MAX_ATTEMPTS`` the code is burned.
    Errors are identical for unknown accounts, wrong codes and expired codes.
    """

    INVALID_MESSAGE = "El codigo es invalido o expiro. Solicita uno nuevo."

    email = serializers.EmailField(max_length=254)
    token = serializers.CharField(max_length=16, trim_whitespace=True)
    new_password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)

    def save(self, **kwargs):
        email = self.validated_data["email"]
        now = timezone.now()
        with transaction.atomic():
            user = User.objects.filter(email__iexact=email, is_active=True).first()
            reset = None
            if user is not None:
                reset = (
                    PasswordResetToken.objects.select_for_update()
                    .filter(user=user, used_at__isnull=True, expires_at__gt=now)
                    .order_by("-created_at")
                    .first()
                )
            if reset is None:
                raise serializers.ValidationError({"token": [self.INVALID_MESSAGE]}, code="TOKEN_INVALID")
            expected = password_reset_code_hash(user.pk, self.validated_data["token"])
            if not compare_digest(reset.token_hash, expected):
                reset.failed_attempts += 1
                fields = ["failed_attempts"]
                if reset.failed_attempts >= settings.PASSWORD_RESET_MAX_ATTEMPTS:
                    reset.used_at = now
                    fields.append("used_at")
                reset.save(update_fields=fields)
                return None
            try:
                validate_password(self.validated_data["new_password"], user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"new_password": list(exc.messages)}, code="PASSWORD_INVALID") from exc
            user.set_password(self.validated_data["new_password"])
            user.save(update_fields=["password"])
            reset.used_at = now
            reset.save(update_fields=["used_at"])
            UserSession.objects.filter(user=user, status=UserSession.Status.ACTIVE).update(
                status=UserSession.Status.REVOKED, revoked_at=now
            )
        revoke_user_tokens(user.pk)
        return user


class EmailConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(required=False, write_only=True)

    def validate_new_password(self, value):
        validate_password(value)
        return value

    def save(self, **kwargs):
        email_token = EmailVerificationToken.objects.select_related("user").filter(token_hash=hash_token(self.validated_data["token"]), used_at__isnull=True).first()
        if not email_token:
            raise serializers.ValidationError("Token invalido.", code="TOKEN_INVALID")
        if email_token.expires_at < timezone.now():
            raise serializers.ValidationError("Token expirado.", code="TOKEN_EXPIRED")
        email_token.user.profile.email_verified_at = timezone.now()
        if not email_token.user.profile.account_activated_at:
            email_token.user.profile.account_activated_at = timezone.now()
        if self.validated_data.get("new_password"):
            email_token.user.set_password(self.validated_data["new_password"])
            email_token.user.save(update_fields=["password"])
            email_token.user.profile.initial_password_set_at = timezone.now()
            UserSession.objects.filter(user=email_token.user, status=UserSession.Status.ACTIVE).update(
                status=UserSession.Status.REVOKED, revoked_at=timezone.now()
            )
            revoke_user_tokens(email_token.user.pk)
        profile_fields = ["email_verified_at", "account_activated_at", "updated_at"]
        if self.validated_data.get("new_password"):
            profile_fields.append("initial_password_set_at")
        email_token.user.profile.save(update_fields=profile_fields)
        email_token.used_at = timezone.now()
        email_token.save(update_fields=["used_at"])
        return email_token.user


class InitialPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        validate_password(value, self.context["request"].user)
        return value

    def save(self, **kwargs):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        user.profile.initial_password_set_at = timezone.now()
        if not user.profile.account_activated_at:
            user.profile.account_activated_at = timezone.now()
        user.profile.save(update_fields=["initial_password_set_at", "account_activated_at", "updated_at"])
        UserSession.objects.filter(user=user, status=UserSession.Status.ACTIVE).update(
            status=UserSession.Status.REVOKED, revoked_at=timezone.now()
        )
        revoke_user_tokens(user.pk)
        return user


class MfaCodeSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=6, max_length=12)


class SigningKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = SigningKey
        fields = ["id", "kid", "algorithm", "status", "created_at", "expires_at", "rotated_at"]
        read_only_fields = fields


class ServiceAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceAccount
        fields = ["id", "name", "client_id", "scopes", "status", "expires_at", "last_used_at", "created_at", "updated_at"]
        read_only_fields = ["client_id", "last_used_at", "created_at", "updated_at"]


class ServiceAccountCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    scopes = serializers.ListField(child=serializers.CharField(), required=False)
    expires_at = serializers.DateTimeField(required=False)


class ClientCredentialsSerializer(serializers.Serializer):
    client_id = serializers.CharField()
    client_secret = serializers.CharField(write_only=True)
    scopes = serializers.ListField(child=serializers.CharField(), required=False)


class APIKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = APIKey
        fields = ["id", "tenant", "name", "prefix", "scopes", "status", "expires_at", "last_used_at", "revoked_at", "created_at"]
        read_only_fields = fields


class APIKeyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    scopes = serializers.ListField(child=serializers.CharField())
    expires_at = serializers.DateTimeField(required=False)


class TokenIntrospectionSerializer(serializers.Serializer):
    token = serializers.CharField()
