from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

User = get_user_model()


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            "id",
            "staff_code",
            "username",
            "full_name",
            "email",
            "phone",
            "role",
            "is_active",
            "date_joined",
            "last_login",
        ]
        read_only_fields = ["id", "staff_code", "date_joined", "last_login"]


class StaffTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Custom JWT login serializer returning tokens plus staff profile/role."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["username"] = user.username
        token["role"] = user.role
        token["staff_code"] = user.staff_code
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserProfileSerializer(self.user).data
        return data


class StaffCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = [
            "id",
            "staff_code",
            "full_name",
            "email",
            "phone",
            "username",
            "password",
            "confirm_password",
            "role",
            "is_active",
        ]
        read_only_fields = ["id", "staff_code"]

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password(attrs["password"])
        return attrs

    def create(self, validated_data):
        validated_data.pop("confirm_password")
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class StaffUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            "id",
            "staff_code",
            "full_name",
            "email",
            "phone",
            "username",
            "role",
            "is_active",
        ]
        read_only_fields = ["id", "staff_code"]

    def validate(self, attrs):
        request = self.context.get("request")
        instance = self.instance
        if request and instance and instance.pk == request.user.pk:
            if attrs.get("is_active") is False:
                raise serializers.ValidationError(
                    {"is_active": "You cannot deactivate your own account."}
                )
            if "role" in attrs and attrs["role"] != User.Role.MANAGER and not instance.is_superuser:
                raise serializers.ValidationError(
                    {"role": "You cannot demote your own Manager account."}
                )
        return attrs


class PasswordResetActionSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password(attrs["new_password"])
        return attrs


class ChangePasswordSerializer(PasswordResetActionSerializer):
    old_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value


class ForgotPasswordSerializer(serializers.Serializer):
    identifier = serializers.CharField(
        help_text="Staff email address or username.",
    )


class ResetPasswordConfirmSerializer(PasswordResetActionSerializer):
    uid = serializers.CharField()
    token = serializers.CharField()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        try:
            user_id = force_str(urlsafe_base64_decode(attrs["uid"]))
            user = User.objects.get(pk=user_id, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            raise serializers.ValidationError({"uid": "Invalid password reset link."})

        if not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "Invalid or expired reset token."})

        attrs["user"] = user
        return attrs


class MessageResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
