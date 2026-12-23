from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db.models import Q
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .permissions import IsManager
from .serializers import (
    ChangePasswordSerializer,
    ForgotPasswordSerializer,
    MessageResponseSerializer,
    PasswordResetActionSerializer,
    ResetPasswordConfirmSerializer,
    StaffCreateSerializer,
    StaffTokenObtainPairSerializer,
    StaffUpdateSerializer,
    UserProfileSerializer,
)

User = get_user_model()


class StaffLoginView(TokenObtainPairView):
    permission_classes = [AllowAny]
    serializer_class = StaffTokenObtainPairSerializer


class StaffTokenRefreshView(TokenRefreshView):
    permission_classes = [AllowAny]


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=UserProfileSerializer)
    def get(self, request):
        return Response(UserProfileSerializer(request.user).data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=ChangePasswordSerializer,
        responses=MessageResponseSerializer,
    )
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "Password updated successfully."})


class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        request=ForgotPasswordSerializer,
        responses=MessageResponseSerializer,
    )
    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        identifier = serializer.validated_data["identifier"].strip()

        user = User.objects.filter(
            Q(email__iexact=identifier) | Q(username__iexact=identifier),
            is_active=True,
        ).first()

        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            send_mail(
                subject="Skincare POS — Password Reset",
                message=(
                    f"Hello {user.full_name},\n\n"
                    f"Use these credentials to reset your password via /api/auth/reset-password-confirm/:\n"
                    f"uid: {uid}\n"
                    f"token: {token}\n"
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@skincarepos.local"),
                recipient_list=[user.email],
                fail_silently=True,
            )

        return Response(
            {
                "detail": "If a matching active staff account exists, password reset instructions have been sent."
            }
        )


class ResetPasswordConfirmView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        request=ResetPasswordConfirmSerializer,
        responses=MessageResponseSerializer,
    )
    def post(self, request):
        serializer = ResetPasswordConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Password has been reset successfully."})


class StaffViewSet(viewsets.ModelViewSet):
    """Manager-only Staff Management endpoints (Screens 11 & 12)."""

    queryset = User.objects.all().order_by("id")
    permission_classes = [IsManager]
    filterset_fields = ["role", "is_active"]
    search_fields = ["staff_code", "full_name", "username", "email", "phone"]
    ordering_fields = ["id", "staff_code", "full_name", "role", "is_active", "date_joined"]

    def get_serializer_class(self):
        if self.action == "create":
            return StaffCreateSerializer
        if self.action in ("update", "partial_update"):
            return StaffUpdateSerializer
        if self.action == "reset_password":
            return PasswordResetActionSerializer
        return UserProfileSerializer

    def destroy(self, request, *args, **kwargs):
        """Soft-deactivate staff instead of hard-deleting so audit logs stay intact."""
        staff = self.get_object()
        if staff.pk == request.user.pk:
            return Response(
                {"detail": "You cannot deactivate your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        staff.is_active = False
        staff.save(update_fields=["is_active"])
        return Response(
            {
                "detail": f"Staff account '{staff.username}' has been deactivated.",
                "user": UserProfileSerializer(staff).data,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(request=None, responses=UserProfileSerializer)
    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        staff = self.get_object()
        if staff.pk == request.user.pk:
            return Response(
                {"detail": "You cannot change the active status of your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        staff.is_active = not staff.is_active
        staff.save(update_fields=["is_active"])
        return Response(UserProfileSerializer(staff).data)

    @extend_schema(
        request=PasswordResetActionSerializer,
        responses=MessageResponseSerializer,
    )
    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        staff = self.get_object()
        serializer = PasswordResetActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        staff.set_password(serializer.validated_data["new_password"])
        staff.save(update_fields=["password"])
        return Response({"detail": f"Password reset for '{staff.username}'."})
