from rest_framework.permissions import BasePermission

from .models import Role


def roles(*allowed):
    """Build a permission class that admits authenticated users whose role is in `allowed`."""

    class _RolePermission(BasePermission):
        message = "Your role does not have access to this action."

        def has_permission(self, request, view):
            u = request.user
            return bool(u and u.is_authenticated and u.is_active and u.role in allowed)

    _RolePermission.__name__ = "Roles_" + "_".join(allowed)
    return _RolePermission


IsAdmin = roles(Role.ADMIN)
CanAudit = roles(Role.ADMIN, Role.AUDITOR)          # dashboard
CanOperate = roles(Role.ADMIN, Role.TECHNICIAN)     # load / unload
