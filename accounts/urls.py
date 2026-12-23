from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    ChangePasswordView,
    ForgotPasswordView,
    MeView,
    ResetPasswordConfirmView,
    StaffLoginView,
    StaffTokenRefreshView,
    StaffViewSet,
)

router = DefaultRouter()
router.register("staff", StaffViewSet, basename="staff")

urlpatterns = [
    path("auth/login/", StaffLoginView.as_view(), name="auth-login"),
    path("auth/refresh/", StaffTokenRefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("auth/change-password/", ChangePasswordView.as_view(), name="auth-change-password"),
    path("auth/forgot-password/", ForgotPasswordView.as_view(), name="auth-forgot-password"),
    path(
        "auth/reset-password-confirm/",
        ResetPasswordConfirmView.as_view(),
        name="auth-reset-password-confirm",
    ),
    path("", include(router.urls)),
]
