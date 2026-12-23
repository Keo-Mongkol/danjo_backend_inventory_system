from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsManager(BasePermission):
    """Allows access only to authenticated Manager (or superuser) accounts."""

    message = "Manager role is required for this action."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_manager)


class IsManagerOrReadOnly(BasePermission):
    """Allows read access to any authenticated staff; writes require Manager role."""

    message = "Only Managers can create, edit, or delete this resource."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return user.is_manager
