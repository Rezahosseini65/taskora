
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationRole,
)
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)
from common.permissions import IsWorkspaceManager

User = get_user_model()


class IsWorkspaceManagerTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="owner@example.com",
            password="test-password-123",
        )
        self.admin = User.objects.create_user(
            email="admin@example.com",
            password="test-password-123",
        )
        self.member = User.objects.create_user(
            email="member@example.com",
            password="test-password-123",
        )
        self.outsider = User.objects.create_user(
            email="outsider@example.com",
            password="test-password-123",
        )

        self.organization = Organization.objects.create(
            name="Taskora",
            created_by=self.owner,
        )

        for user, role in (
            (self.owner, OrganizationRole.OWNER),
            (self.admin, OrganizationRole.ADMIN),
            (self.member, OrganizationRole.MEMBER),
        ):
            OrganizationMembership.objects.create(
                organization=self.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        self.workspace = Workspace.objects.create(
            organization=self.organization,
            name="Development",
            created_by=self.owner,
        )

        for user, role in (
            (self.owner, WorkspaceRole.OWNER),
            (self.admin, WorkspaceRole.ADMIN),
            (self.member, WorkspaceRole.MEMBER),
        ):
            WorkspaceMembership.objects.create(
                workspace=self.workspace,
                user=user,
                role=role,
                status=WorkspaceMembershipStatus.ACTIVE,
            )

        self.permission = IsWorkspaceManager()
        self.view = SimpleNamespace(
            get_workspace=lambda: self.workspace,
        )

    def has_permission(self, user, view=None):
        request = SimpleNamespace(user=user)
        return self.permission.has_permission(
            request,
            view or self.view,
        )

    def test_workspace_owner_has_permission(self):
        self.assertTrue(self.has_permission(self.owner))

    def test_workspace_admin_has_permission(self):
        self.assertTrue(self.has_permission(self.admin))

    def test_workspace_member_does_not_have_permission(self):
        self.assertFalse(self.has_permission(self.member))

    def test_non_member_does_not_have_permission(self):
        self.assertFalse(self.has_permission(self.outsider))

    def test_organization_membership_must_be_active(self):
        membership = OrganizationMembership.objects.get(
            organization=self.organization,
            user=self.owner,
        )
        membership.status = OrganizationMembershipStatus.SUSPENDED
        membership.save(update_fields=["status"])

        self.assertFalse(self.has_permission(self.owner))

    def test_workspace_membership_must_be_active(self):
        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.owner,
        )
        membership.status = WorkspaceMembershipStatus.SUSPENDED
        membership.save(update_fields=["status"])

        self.assertFalse(self.has_permission(self.owner))

    def test_deleted_workspace_denies_permission(self):
        self.workspace.deleted_at = timezone.now()
        self.workspace.save(update_fields=["deleted_at"])

        self.assertFalse(self.has_permission(self.owner))

    def test_deleted_organization_denies_permission(self):
        self.organization.deleted_at = timezone.now()
        self.organization.save(update_fields=["deleted_at"])

        self.assertFalse(self.has_permission(self.owner))

    def test_view_without_get_workspace_denies_permission(self):
        view = SimpleNamespace()

        self.assertFalse(self.has_permission(self.owner, view))

    def test_object_permission_uses_workspace_permission(self):
        request = SimpleNamespace(user=self.owner)

        self.assertTrue(
            self.permission.has_object_permission(
                request,
                self.view,
                object(),
            )
        )
