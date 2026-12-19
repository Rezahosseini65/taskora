from rest_framework.permissions import BasePermission

from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
    WorkspaceRole,
)


class IsWorkspaceManager(BasePermission):
    """
    Allow access only to active Workspace OWNERs and ADMINs.

    The view must implement get_workspace() and return the
    workspace associated with the current request.
    """

    message = "You must be an active workspace owner or admin."

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        get_workspace = getattr(view, "get_workspace", None)

        if not callable(get_workspace):
            return False

        workspace = get_workspace()

        if workspace is None or workspace.deleted_at is not None:
            return False

        organization = workspace.organization

        if organization.deleted_at is not None:
            return False

        has_active_organization_membership = (
            OrganizationMembership.objects.filter(
                organization=organization,
                user=user,
                status=OrganizationMembershipStatus.ACTIVE,
            ).exists()
        )

        if not has_active_organization_membership:
            return False

        workspace_membership = WorkspaceMembership.objects.filter(
            workspace=workspace,
            user=user,
            status=WorkspaceMembershipStatus.ACTIVE,
            role__in=[
                WorkspaceRole.OWNER,
                WorkspaceRole.ADMIN,
            ],
        )

        return workspace_membership.exists()

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)