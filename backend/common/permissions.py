"""Role-based permissions (webapp.md 4.1, 9). Users are :class:`AppUser`, not Django
ORM users."""

from rest_framework.permissions import BasePermission


class IsAuthenticatedUser(BasePermission):
    message = "Authentication required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return user is not None and getattr(user, "is_authenticated", False)


class IsAdmin(IsAuthenticatedUser):
    message = "Administrator role required."

    def has_permission(self, request, view) -> bool:
        return super().has_permission(request, view) and bool(
            getattr(request.user, "is_admin", False)
        )


class IsExpertOrAdmin(IsAuthenticatedUser):
    message = "Expert or administrator role required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return super().has_permission(request, view) and (
            bool(getattr(user, "is_admin", False))
            or bool(getattr(user, "is_expert", False))
        )
