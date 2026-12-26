from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationRole,
)
from apps.workspaces.cache import (
    build_workspace_list_cache_key,
    cache_workspaces,
    get_cached_workspaces,
)
from apps.workspaces.models import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.workspaces.services import (
    change_workspace_member_role,
    create_workspace,
    delete_workspace,
    get_workspace_detail,
    get_workspaces_for_read,
    join_workspace,
    leave_workspace,
    reactivate_workspace_membership,
    restore_workspace,
    suspend_workspace_membership,
    transfer_workspace_ownership,
    update_workspace,
    get_workspace_members_for_read,
    add_workspace_member,
)

User = get_user_model()


class WorkspaceServiceTestCase(TestCase):
    """Shared fixtures and helpers for workspace service tests."""

    def setUp(self):
        self.owner = self.create_user("owner")
        self.admin = self.create_user("admin")
        self.admin2 = self.create_user("admin2")
        self.member = self.create_user("member")
        self.member2 = self.create_user("member2")
        self.outsider = self.create_user("outsider")

        self.organization = Organization.objects.create(
            name="Test Organization",
            created_by=self.owner,
        )

        self.create_organization_membership(
            self.owner,
            OrganizationRole.OWNER,
        )
        self.create_organization_membership(
            self.admin,
            OrganizationRole.ADMIN,
        )
        self.create_organization_membership(
            self.admin2,
            OrganizationRole.ADMIN,
        )
        self.create_organization_membership(
            self.member,
            OrganizationRole.MEMBER,
        )
        self.create_organization_membership(
            self.member2,
            OrganizationRole.MEMBER,
        )

        self.workspace = Workspace.objects.create(
            organization=self.organization,
            name="Test Workspace",
            created_by=self.owner,
        )

        self.owner_membership = self.create_workspace_membership(
            self.owner,
            WorkspaceRole.OWNER,
        )
        self.admin_membership = self.create_workspace_membership(
            self.admin,
            WorkspaceRole.ADMIN,
        )
        self.admin2_membership = self.create_workspace_membership(
            self.admin2,
            WorkspaceRole.ADMIN,
        )
        self.member_membership = self.create_workspace_membership(
            self.member,
            WorkspaceRole.MEMBER,
        )
        self.member2_membership = self.create_workspace_membership(
            self.member2,
            WorkspaceRole.MEMBER,
        )

    def create_user(self, username):
        return User.objects.create_user(
            email=f"{username}@example.com",
            password="test-password-123",
        )

    def create_organization_membership(
        self,
        user,
        role=OrganizationRole.MEMBER,
        status=OrganizationMembershipStatus.ACTIVE,
    ):
        return OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=role,
            status=status,
        )

    def create_workspace_membership(
        self,
        user,
        role=WorkspaceRole.MEMBER,
        status=MembershipStatus.ACTIVE,
    ):
        return WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=user,
            role=role,
            status=status,
        )

    def set_organization_status(self, user, status):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=user,
        ).update(status=status)

    def set_workspace_status(self, user, status):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=user,
        ).update(status=status)


# ---------------------------------------------------------------------
# Workspace creation
# ---------------------------------------------------------------------

class CreateWorkspaceServiceTests(WorkspaceServiceTestCase):

    def test_owner_can_create_workspace(self):
        workspace = create_workspace(
            organization=self.organization,
            name="Development",
            created_by=self.owner,
        )

        self.assertEqual(workspace.created_by, self.owner)
        self.assertEqual(workspace.organization, self.organization)

        membership = WorkspaceMembership.objects.get(
            workspace=workspace,
            user=self.owner,
        )

        self.assertEqual(membership.role, WorkspaceRole.OWNER)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_admin_can_create_workspace(self):
        workspace = create_workspace(
            organization=self.organization,
            name="Design",
            created_by=self.admin,
        )

        self.assertEqual(workspace.created_by, self.admin)

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=workspace,
                user=self.admin,
                role=WorkspaceRole.OWNER,
                status=MembershipStatus.ACTIVE,
            ).exists()
        )

    def test_regular_member_cannot_create_workspace(self):
        with self.assertRaises(ValidationError):
            create_workspace(
                organization=self.organization,
                name="Testing",
                created_by=self.member,
            )

        self.assertFalse(
            Workspace.objects.filter(
                organization=self.organization,
                name="Testing",
            ).exists()
        )

    def test_non_member_cannot_create_workspace(self):
        with self.assertRaises(ValidationError):
            create_workspace(
                organization=self.organization,
                name="External",
                created_by=self.outsider,
            )

    def test_suspended_organization_member_cannot_create_workspace(self):
        self.set_organization_status(
            self.admin,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            create_workspace(
                organization=self.organization,
                name="Suspended",
                created_by=self.admin,
            )

    def test_left_organization_member_cannot_create_workspace(self):
        self.set_organization_status(
            self.admin,
            OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            create_workspace(
                organization=self.organization,
                name="Left",
                created_by=self.admin,
            )

    def test_deleted_organization_cannot_create_workspace(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            create_workspace(
                organization=self.organization,
                name="Deleted Organization Workspace",
                created_by=self.owner,
            )

    def test_workspace_and_owner_membership_are_created_together(self):
        workspace = create_workspace(
            organization=self.organization,
            name="Atomic Workspace",
            created_by=self.owner,
        )

        self.assertTrue(
            Workspace.objects.filter(pk=workspace.pk).exists()
        )
        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=workspace,
                user=self.owner,
                role=WorkspaceRole.OWNER,
                status=MembershipStatus.ACTIVE,
            ).exists()
        )

    def test_workspace_name_is_normalized(self):
        workspace = create_workspace(
            organization=self.organization,
            name="  Development  ",
            created_by=self.owner,
        )

        self.assertEqual(workspace.name, "Development")

    def test_workspace_slug_is_generated(self):
        workspace = create_workspace(
            organization=self.organization,
            name="Development Team",
            created_by=self.owner,
        )

        self.assertEqual(workspace.slug, "development-team")


# ---------------------------------------------------------------------
# Workspace list and detail
# ---------------------------------------------------------------------

class WorkspaceReadServiceTests(WorkspaceServiceTestCase):

    def test_active_organization_member_can_list_workspaces(self):
        result = get_workspaces_for_read(
            organization_id=self.organization.pk,
            actor=self.member,
        )

        self.assertIn(self.workspace, result)

    def test_workspace_list_does_not_require_workspace_membership(self):
        non_workspace_member = self.create_user("org-only")

        self.create_organization_membership(
            non_workspace_member,
            OrganizationRole.MEMBER,
        )

        result = get_workspaces_for_read(
            organization_id=self.organization.pk,
            actor=non_workspace_member,
        )

        self.assertIn(self.workspace, result)

    def test_non_organization_member_cannot_list_workspaces(self):
        with self.assertRaises(ValidationError):
            get_workspaces_for_read(
                organization_id=self.organization.pk,
                actor=self.outsider,
            )

    def test_suspended_organization_member_cannot_list_workspaces(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            get_workspaces_for_read(
                organization_id=self.organization.pk,
                actor=self.member,
            )

    def test_deleted_organization_cannot_list_workspaces(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            get_workspaces_for_read(
                organization_id=self.organization.pk,
                actor=self.owner,
            )

    def test_nonexistent_organization_cannot_be_listed(self):
        with self.assertRaises(ValidationError):
            get_workspaces_for_read(
                organization_id="00000000-0000-0000-0000-000000000000",
                actor=self.owner,
            )

    def test_deleted_workspaces_are_not_returned(self):
        self.workspace.soft_delete()

        result = get_workspaces_for_read(
            organization_id=self.organization.pk,
            actor=self.owner,
        )

        self.assertNotIn(self.workspace, result)


class WorkspaceDetailServiceTests(WorkspaceServiceTestCase):

    def test_active_organization_member_can_read_detail(self):
        result = get_workspace_detail(
            workspace_id=self.workspace.pk,
            actor=self.member,
        )

        self.assertEqual(result.pk, self.workspace.pk)

    def test_workspace_membership_is_not_required_for_detail(self):
        organization_only_user = self.create_user("organization-only")

        self.create_organization_membership(
            organization_only_user,
            OrganizationRole.MEMBER,
        )

        result = get_workspace_detail(
            workspace_id=self.workspace.pk,
            actor=organization_only_user,
        )

        self.assertEqual(result.pk, self.workspace.pk)

    def test_organization_admin_can_read_detail_without_workspace_membership(self):
        organization_only_admin = self.create_user("org-admin-only")

        self.create_organization_membership(
            organization_only_admin,
            OrganizationRole.ADMIN,
        )

        result = get_workspace_detail(
            workspace_id=self.workspace.pk,
            actor=organization_only_admin,
        )

        self.assertEqual(result.pk, self.workspace.pk)

    def test_non_organization_member_cannot_read_detail(self):
        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id=self.workspace.pk,
                actor=self.outsider,
            )

    def test_suspended_organization_member_cannot_read_detail(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id=self.workspace.pk,
                actor=self.member,
            )

    def test_left_organization_member_cannot_read_detail(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id=self.workspace.pk,
                actor=self.member,
            )

    def test_deleted_workspace_cannot_be_read(self):
        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id=self.workspace.pk,
                actor=self.owner,
            )

    def test_deleted_organization_prevents_detail_access(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id=self.workspace.pk,
                actor=self.owner,
            )

    def test_nonexistent_workspace_cannot_be_read(self):
        with self.assertRaises(ValidationError):
            get_workspace_detail(
                workspace_id="00000000-0000-0000-0000-000000000000",
                actor=self.owner,
            )


# ---------------------------------------------------------------------
# Workspace update
# ---------------------------------------------------------------------

class UpdateWorkspaceServiceTests(WorkspaceServiceTestCase):

    def update(self, actor, **fields):
        return update_workspace(
            workspace_id=self.workspace.pk,
            actor=actor,
            **fields,
        )

    def test_owner_can_update_name(self):
        workspace = self.update(
            self.owner,
            name="Updated Workspace",
        )

        self.assertEqual(workspace.name, "Updated Workspace")

    def test_admin_can_update_name(self):
        workspace = self.update(
            self.admin,
            name="Admin Updated Workspace",
        )

        self.assertEqual(workspace.name, "Admin Updated Workspace")

    def test_owner_can_update_slug(self):
        workspace = self.update(
            self.owner,
            slug="custom-slug",
        )

        self.assertEqual(workspace.slug, "custom-slug")

    def test_admin_can_update_slug(self):
        workspace = self.update(
            self.admin,
            slug="admin-slug",
        )

        self.assertEqual(workspace.slug, "admin-slug")

    def test_owner_can_update_description(self):
        workspace = self.update(
            self.owner,
            description="New description",
        )

        self.assertEqual(workspace.description, "New description")

    def test_admin_can_update_description(self):
        workspace = self.update(
            self.admin,
            description="Admin description",
        )

        self.assertEqual(workspace.description, "Admin description")

    def test_owner_can_update_settings(self):
        settings = {"theme": "dark", "notifications": True}

        workspace = self.update(
            self.owner,
            settings=settings,
        )

        self.assertEqual(workspace.settings, settings)

    def test_admin_can_update_settings(self):
        settings = {"theme": "light"}

        workspace = self.update(
            self.admin,
            settings=settings,
        )

        self.assertEqual(workspace.settings, settings)

    def test_owner_can_update_membership_policy(self):
        workspace = self.update(
            self.owner,
            membership_policy="public",
        )

        self.assertEqual(workspace.membership_policy, "public")

    def test_admin_can_update_membership_policy(self):
        workspace = self.update(
            self.admin,
            membership_policy="public",
        )

        self.assertEqual(workspace.membership_policy, "public")

    def test_multiple_fields_can_be_updated_together(self):
        workspace = self.update(
            self.owner,
            name="New Name",
            slug="new-name",
            description="New description",
            settings={"theme": "dark"},
            membership_policy="public",
        )

        self.assertEqual(workspace.name, "New Name")
        self.assertEqual(workspace.slug, "new-name")
        self.assertEqual(workspace.description, "New description")
        self.assertEqual(workspace.settings, {"theme": "dark"})
        self.assertEqual(workspace.membership_policy, "public")

    def test_member_cannot_update_workspace(self):
        with self.assertRaises(ValidationError):
            self.update(self.member, name="Unauthorized")

        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name, "Test Workspace")

    def test_non_member_cannot_update_workspace(self):
        with self.assertRaises(ValidationError):
            self.update(self.outsider, name="Unauthorized")

    def test_organization_admin_without_workspace_admin_role_cannot_update(self):
        organization_admin = self.create_user("organization-admin")

        self.create_organization_membership(
            organization_admin,
            OrganizationRole.ADMIN,
        )

        with self.assertRaises(ValidationError):
            update_workspace(
                workspace_id=self.workspace.pk,
                actor=organization_admin,
                name="Unauthorized",
            )

    def test_suspended_workspace_owner_cannot_update(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.update(self.owner, name="Unauthorized")

    def test_left_workspace_admin_cannot_update(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.update(self.admin, name="Unauthorized")

    def test_suspended_organization_owner_cannot_update(self):
        self.set_organization_status(
            self.owner,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.update(self.owner, name="Unauthorized")

    def test_deleted_organization_prevents_update(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            self.update(self.owner, name="Unauthorized")

    def test_deleted_workspace_cannot_be_updated(self):
        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            self.update(self.owner, name="Unauthorized")

    def test_update_uses_workspace_id_to_find_workspace(self):
        workspace = update_workspace(
            workspace_id=self.workspace.pk,
            actor=self.owner,
            description="Updated through workspace ID",
        )

        self.assertEqual(
            workspace.description,
            "Updated through workspace ID",
        )

    def test_empty_update_data_does_not_change_workspace(self):
        old_name = self.workspace.name
        old_description = self.workspace.description

        workspace = self.update(self.owner)

        self.assertEqual(workspace.name, old_name)
        self.assertEqual(workspace.description, old_description)

    def test_duplicate_slug_is_rejected_by_database(self):
        Workspace.objects.create(
            organization=self.organization,
            name="Another Workspace",
            slug="another-slug",
            created_by=self.owner,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.update(
                    self.owner,
                    slug="another-slug",
                )

    def test_update_does_not_change_creator(self):
        original_creator = self.workspace.created_by

        self.update(
            self.admin,
            name="Updated by Admin",
        )

        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.created_by, original_creator)


# ---------------------------------------------------------------------
# Join workspace
# ---------------------------------------------------------------------

class JoinWorkspaceServiceTests(WorkspaceServiceTestCase):

    def setUp(self):
        super().setUp()
        self.workspace.membership_policy = "public"
        self.workspace.save(update_fields=["membership_policy"])

    def test_active_organization_member_can_join_public_workspace(self):
        user = self.create_user("new-joiner")
        self.create_organization_membership(user)

        membership = join_workspace(
            workspace=self.workspace,
            user=user,
        )

        self.assertEqual(membership.role, WorkspaceRole.MEMBER)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_non_organization_member_cannot_join(self):
        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.outsider,
            )

    def test_suspended_organization_member_cannot_join(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_left_organization_member_cannot_join(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_private_workspace_rejects_direct_join(self):
        self.workspace.membership_policy = "private"
        self.workspace.save(update_fields=["membership_policy"])

        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_existing_active_membership_is_rejected(self):
        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_suspended_workspace_membership_cannot_rejoin(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_left_membership_is_reactivated(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        membership = join_workspace(
            workspace=self.workspace,
            user=self.member,
        )

        self.assertEqual(membership.status, MembershipStatus.ACTIVE)
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    def test_rejoining_preserves_membership_record(self):
        old_id = self.member_membership.pk

        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        membership = join_workspace(
            workspace=self.workspace,
            user=self.member,
        )

        self.assertEqual(membership.pk, old_id)

    def test_deleted_workspace_cannot_be_joined(self):
        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            join_workspace(
                workspace=self.workspace,
                user=self.member,
            )


# ---------------------------------------------------------------------
# Leave workspace
# ---------------------------------------------------------------------

class LeaveWorkspaceServiceTests(WorkspaceServiceTestCase):

    def test_active_member_can_leave(self):
        membership = leave_workspace(
            workspace=self.workspace,
            user=self.member,
        )

        self.assertEqual(membership.status, MembershipStatus.LEFT)

    def test_membership_record_is_retained(self):
        membership_id = self.member_membership.pk

        leave_workspace(
            workspace=self.workspace,
            user=self.member,
        )

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                pk=membership_id,
                status=MembershipStatus.LEFT,
            ).exists()
        )

    def test_owner_cannot_leave(self):
        with self.assertRaises(ValidationError):
            leave_workspace(
                workspace=self.workspace,
                user=self.owner,
            )

    def test_admin_can_leave(self):
        membership = leave_workspace(
            workspace=self.workspace,
            user=self.admin,
        )

        self.assertEqual(membership.status, MembershipStatus.LEFT)

    def test_non_member_cannot_leave(self):
        with self.assertRaises(ValidationError):
            leave_workspace(
                workspace=self.workspace,
                user=self.outsider,
            )

    def test_suspended_member_cannot_leave(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            leave_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_left_member_cannot_leave_again(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            leave_workspace(
                workspace=self.workspace,
                user=self.member,
            )

    def test_leaving_does_not_require_active_organization_membership(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        membership = leave_workspace(
            workspace=self.workspace,
            user=self.member,
        )

        self.assertEqual(membership.status, MembershipStatus.LEFT)


# ---------------------------------------------------------------------
# Transfer workspace ownership
# ---------------------------------------------------------------------

class TransferWorkspaceOwnershipServiceTests(WorkspaceServiceTestCase):

    def transfer(self, current_owner, new_owner):
        return transfer_workspace_ownership(
            self.workspace,
            current_owner,
            new_owner,
        )

    def test_owner_can_transfer_to_active_member(self):
        result = self.transfer(self.owner, self.member)

        self.owner_membership.refresh_from_db()
        self.member_membership.refresh_from_db()

        self.assertEqual(result.pk, self.member_membership.pk)
        self.assertEqual(self.owner_membership.role, WorkspaceRole.ADMIN)
        self.assertEqual(self.member_membership.role, WorkspaceRole.OWNER)

    def test_admin_cannot_transfer_ownership(self):
        with self.assertRaises(ValidationError):
            self.transfer(self.admin, self.member)

    def test_cannot_transfer_to_self(self):
        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.owner)

    def test_new_owner_must_be_workspace_member(self):
        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.outsider)

    def test_new_owner_must_be_active_workspace_member(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.member)

    def test_new_owner_must_be_active_organization_member(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.member)

    def test_new_owner_can_be_workspace_admin(self):
        result = self.transfer(self.owner, self.admin)

        self.owner_membership.refresh_from_db()
        self.admin_membership.refresh_from_db()

        self.assertEqual(result.role, WorkspaceRole.OWNER)
        self.assertEqual(self.owner_membership.role, WorkspaceRole.ADMIN)
        self.assertEqual(self.admin_membership.role, WorkspaceRole.OWNER)

    def test_only_one_active_owner_remains(self):
        self.transfer(self.owner, self.member)

        active_owners = WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            role=WorkspaceRole.OWNER,
            status=MembershipStatus.ACTIVE,
        )

        self.assertEqual(active_owners.count(), 1)
        self.assertEqual(active_owners.get().user, self.member)

    def test_suspended_current_owner_cannot_transfer(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.member)

    def test_non_active_organization_owner_cannot_transfer(self):
        self.set_organization_status(
            self.owner,
            OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.transfer(self.owner, self.member)


# ---------------------------------------------------------------------
# Suspend workspace membership
# ---------------------------------------------------------------------

class SuspendWorkspaceMembershipTests(WorkspaceServiceTestCase):

    def suspend(self, actor, user):
        return suspend_workspace_membership(
            workspace=self.workspace,
            actor=actor,
            user=user,
        )

    def test_owner_can_suspend_member(self):
        membership = self.suspend(self.owner, self.member)
        self.assertEqual(membership.status, MembershipStatus.SUSPENDED)

    def test_owner_can_suspend_admin(self):
        membership = self.suspend(self.owner, self.admin)
        self.assertEqual(membership.status, MembershipStatus.SUSPENDED)

    def test_admin_can_suspend_member(self):
        membership = self.suspend(self.admin, self.member)
        self.assertEqual(membership.status, MembershipStatus.SUSPENDED)

    def test_admin_cannot_suspend_another_admin(self):
        with self.assertRaises(ValidationError):
            self.suspend(self.admin, self.admin2)

    def test_admin_cannot_suspend_owner(self):
        with self.assertRaises(ValidationError):
            self.suspend(self.admin, self.owner)

    def test_member_cannot_suspend_member(self):
        with self.assertRaises(ValidationError):
            self.suspend(self.member, self.member2)

    def test_outsider_cannot_suspend_member(self):
        with self.assertRaises(ValidationError):
            self.suspend(self.outsider, self.member)

    def test_suspended_admin_cannot_suspend_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.suspend(self.admin, self.member)

    def test_left_admin_cannot_suspend_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.suspend(self.admin, self.member)

    def test_cannot_suspend_nonexistent_membership(self):
        with self.assertRaises(ValidationError):
            self.suspend(self.owner, self.outsider)

    def test_cannot_suspend_already_suspended_membership(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.suspend(self.owner, self.member)

    def test_cannot_suspend_left_membership(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.suspend(self.owner, self.member)

    def test_suspension_does_not_delete_membership(self):
        self.suspend(self.owner, self.member)

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=self.member,
            ).exists()
        )

    def test_suspension_does_not_change_organization_membership(self):
        self.suspend(self.owner, self.member)

        organization_membership = OrganizationMembership.objects.get(
            organization=self.organization,
            user=self.member,
        )

        self.assertEqual(
            organization_membership.status,
            OrganizationMembershipStatus.ACTIVE,
        )

    def test_suspension_does_not_change_role(self):
        self.suspend(self.owner, self.member)
        self.member_membership.refresh_from_db()

        self.assertEqual(
            self.member_membership.role,
            WorkspaceRole.MEMBER,
        )


# ---------------------------------------------------------------------
# Reactivate workspace membership
# ---------------------------------------------------------------------

class ReactivateWorkspaceMembershipTests(WorkspaceServiceTestCase):

    def setUp(self):
        super().setUp()

        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )
        self.set_workspace_status(
            self.member2,
            MembershipStatus.SUSPENDED,
        )

    def reactivate(self, actor, user):
        return reactivate_workspace_membership(
            workspace=self.workspace,
            actor=actor,
            user=user,
        )

    def test_owner_can_reactivate_member(self):
        membership = self.reactivate(self.owner, self.member)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_owner_can_reactivate_admin(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.SUSPENDED,
        )

        membership = self.reactivate(self.owner, self.admin)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_admin_can_reactivate_member(self):
        membership = self.reactivate(self.admin, self.member)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_admin_cannot_reactivate_another_admin(self):
        self.set_workspace_status(
            self.admin2,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.admin, self.admin2)

    def test_admin_cannot_reactivate_owner(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.admin, self.owner)

    def test_member_cannot_reactivate_another_member(self):
        with self.assertRaises(ValidationError):
            self.reactivate(self.member, self.member2)

    def test_outsider_cannot_reactivate_member(self):
        with self.assertRaises(ValidationError):
            self.reactivate(self.outsider, self.member)

    def test_suspended_admin_cannot_reactivate_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.admin, self.member)

    def test_left_admin_cannot_reactivate_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.admin, self.member)

    def test_cannot_reactivate_nonexistent_membership(self):
        with self.assertRaises(ValidationError):
            self.reactivate(self.owner, self.outsider)

    def test_cannot_reactivate_active_membership(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.ACTIVE,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.owner, self.member)

    def test_cannot_reactivate_left_membership(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.owner, self.member)

    def test_target_must_be_active_organization_member(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.owner, self.member)

    def test_actor_must_be_active_organization_member(self):
        self.set_organization_status(
            self.admin,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.reactivate(self.admin, self.member)

    def test_reactivation_preserves_role(self):
        self.reactivate(self.owner, self.member)
        self.member_membership.refresh_from_db()

        self.assertEqual(
            self.member_membership.role,
            WorkspaceRole.MEMBER,
        )

    def test_reactivation_preserves_membership_record(self):
        membership_id = self.member_membership.pk

        self.reactivate(self.owner, self.member)

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                pk=membership_id,
                status=MembershipStatus.ACTIVE,
            ).exists()
        )


# ---------------------------------------------------------------------
# Change workspace member role
# ---------------------------------------------------------------------

class ChangeWorkspaceMemberRoleTests(WorkspaceServiceTestCase):

    def change_role(self, actor, user, new_role):
        return change_workspace_member_role(
            workspace=self.workspace,
            actor=actor,
            user=user,
            new_role=new_role,
        )

    def test_owner_can_promote_member_to_admin(self):
        membership = self.change_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(membership.role, WorkspaceRole.ADMIN)

    def test_owner_can_demote_admin_to_member(self):
        membership = self.change_role(
            self.owner,
            self.admin,
            WorkspaceRole.MEMBER,
        )

        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    def test_admin_cannot_change_member_role(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.admin,
                self.member,
                WorkspaceRole.ADMIN,
            )

    def test_member_cannot_change_member_role(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.member,
                self.member2,
                WorkspaceRole.ADMIN,
            )

    def test_outsider_cannot_change_member_role(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.outsider,
                self.member,
                WorkspaceRole.ADMIN,
            )

    def test_owner_cannot_change_own_role(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.owner,
                WorkspaceRole.MEMBER,
            )

    def test_owner_role_cannot_be_changed(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.owner,
                WorkspaceRole.ADMIN,
            )

    def test_suspended_membership_role_cannot_be_changed(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.member,
                WorkspaceRole.ADMIN,
            )

    def test_left_membership_role_cannot_be_changed(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.member,
                WorkspaceRole.ADMIN,
            )

    def test_nonexistent_membership_role_cannot_be_changed(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.outsider,
                WorkspaceRole.ADMIN,
            )

    def test_invalid_new_role_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.member,
                "INVALID",
            )

    def test_same_role_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.change_role(
                self.owner,
                self.member,
                WorkspaceRole.MEMBER,
            )

    def test_role_change_does_not_change_membership_status(self):
        self.change_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.member_membership.refresh_from_db()

        self.assertEqual(
            self.member_membership.status,
            MembershipStatus.ACTIVE,
        )

    def test_role_change_does_not_change_organization_membership(self):
        self.change_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        organization_membership = OrganizationMembership.objects.get(
            organization=self.organization,
            user=self.member,
        )

        self.assertEqual(
            organization_membership.status,
            OrganizationMembershipStatus.ACTIVE,
        )
        self.assertEqual(
            organization_membership.role,
            OrganizationRole.MEMBER,
        )

    def test_role_can_be_changed_using_user_id(self):
        membership = change_workspace_member_role(
            workspace=self.workspace,
            actor=self.owner,
            user_id=self.member.pk,
            new_role=WorkspaceRole.ADMIN,
        )

        self.assertEqual(membership.role, WorkspaceRole.ADMIN)

    def test_nonexistent_user_id_raises_does_not_exist(self):
        with self.assertRaises(User.DoesNotExist):
            change_workspace_member_role(
                workspace=self.workspace,
                actor=self.owner,
                user_id="00000000-0000-0000-0000-000000000000",
                new_role=WorkspaceRole.ADMIN,
            )


# ---------------------------------------------------------------------
# Delete workspace
# ---------------------------------------------------------------------

class DeleteWorkspaceServiceTests(WorkspaceServiceTestCase):

    def delete(self, actor):
        return delete_workspace(
            workspace_id=self.workspace.pk,
            actor=actor,
        )

    def test_owner_can_delete_workspace(self):
        workspace = self.delete(self.owner)
        self.assertIsNotNone(workspace.deleted_at)

    def test_admin_can_delete_workspace(self):
        workspace = self.delete(self.admin)
        self.assertIsNotNone(workspace.deleted_at)

    def test_member_cannot_delete_workspace(self):
        with self.assertRaises(ValidationError):
            self.delete(self.member)

    def test_outsider_cannot_delete_workspace(self):
        with self.assertRaises(ValidationError):
            self.delete(self.outsider)

    def test_organization_admin_without_workspace_role_cannot_delete(self):
        organization_admin = self.create_user("org-admin-delete")

        self.create_organization_membership(
            organization_admin,
            OrganizationRole.ADMIN,
        )

        with self.assertRaises(ValidationError):
            self.delete(organization_admin)

    def test_suspended_owner_cannot_delete_workspace(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.delete(self.owner)

    def test_left_owner_cannot_delete_workspace(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.delete(self.owner)

    def test_suspended_admin_cannot_delete_workspace(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.delete(self.admin)

    def test_already_deleted_workspace_cannot_be_deleted_again(self):
        self.delete(self.owner)

        with self.assertRaises(ValidationError):
            self.delete(self.owner)

    def test_deleted_workspace_is_excluded_from_active_manager(self):
        self.delete(self.owner)

        self.assertFalse(
            Workspace.objects.filter(pk=self.workspace.pk).exists()
        )

    def test_deleted_workspace_remains_in_all_objects(self):
        self.delete(self.owner)

        self.assertTrue(
            Workspace.all_objects.filter(pk=self.workspace.pk).exists()
        )

    def test_deletion_does_not_delete_memberships(self):
        self.delete(self.owner)

        self.assertEqual(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
            ).count(),
            5,
        )

    def test_deletion_does_not_change_membership_statuses(self):
        self.delete(self.owner)

        self.member_membership.refresh_from_db()
        self.admin_membership.refresh_from_db()

        self.assertEqual(
            self.member_membership.status,
            MembershipStatus.ACTIVE,
        )
        self.assertEqual(
            self.admin_membership.status,
            MembershipStatus.ACTIVE,
        )

    def test_deleted_organization_prevents_workspace_deletion(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            self.delete(self.owner)

    def test_suspended_organization_owner_cannot_delete(self):
        self.set_organization_status(
            self.owner,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.delete(self.owner)

    def test_delete_uses_workspace_id_to_find_workspace(self):
        workspace = delete_workspace(
            workspace_id=self.workspace.pk,
            actor=self.owner,
        )

        self.assertEqual(workspace.pk, self.workspace.pk)
        self.assertIsNotNone(workspace.deleted_at)


# ---------------------------------------------------------------------
# Restore workspace
# ---------------------------------------------------------------------

class RestoreWorkspaceServiceTests(WorkspaceServiceTestCase):

    def setUp(self):
        super().setUp()
        self.workspace.soft_delete()

    def restore(self, actor):
        return restore_workspace(
            workspace=self.workspace,
            actor=actor,
        )

    def test_owner_can_restore_workspace(self):
        workspace = self.restore(self.owner)
        self.assertIsNone(workspace.deleted_at)

    def test_admin_cannot_restore_workspace(self):
        with self.assertRaises(ValidationError):
            self.restore(self.admin)

    def test_member_cannot_restore_workspace(self):
        with self.assertRaises(ValidationError):
            self.restore(self.member)

    def test_outsider_cannot_restore_workspace(self):
        with self.assertRaises(ValidationError):
            self.restore(self.outsider)

    def test_suspended_owner_cannot_restore_workspace(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.restore(self.owner)

    def test_left_owner_cannot_restore_workspace(self):
        self.set_workspace_status(
            self.owner,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.restore(self.owner)

    def test_active_workspace_cannot_be_restored(self):
        self.workspace.restore()

        with self.assertRaises(ValidationError):
            self.restore(self.owner)

    def test_deleted_organization_prevents_restore(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            self.restore(self.owner)

    def test_suspended_organization_owner_cannot_restore(self):
        self.set_organization_status(
            self.owner,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.restore(self.owner)

    def test_memberships_remain_after_restore(self):
        self.restore(self.owner)

        self.assertEqual(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
            ).count(),
            5,
        )

    def test_membership_statuses_remain_unchanged_after_restore(self):
        self.restore(self.owner)

        self.member_membership.refresh_from_db()
        self.admin_membership.refresh_from_db()

        self.assertEqual(
            self.member_membership.status,
            MembershipStatus.ACTIVE,
        )
        self.assertEqual(
            self.admin_membership.status,
            MembershipStatus.ACTIVE,
        )


# ---------------------------------------------------------------------
# Workspace cache invalidation
# ---------------------------------------------------------------------

class WorkspaceCacheInvalidationTests(WorkspaceServiceTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()

    def get_cache_key(self, user):
        return build_workspace_list_cache_key(
            organization_id=self.organization.pk,
            user_id=user.pk,
        )

    def test_create_workspace_invalidates_collection_after_commit(self):
        old_key = self.get_cache_key(self.owner)
        cached_data = [{"id": "old-workspace"}]

        cache_workspaces(
            key=old_key,
            data=cached_data,
        )

        with self.captureOnCommitCallbacks(execute=True):
            create_workspace(
                organization=self.organization,
                name="New Workspace",
                created_by=self.owner,
            )

        new_key = self.get_cache_key(self.owner)

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(get_cached_workspaces(key=new_key))

    def test_failed_workspace_creation_does_not_invalidate_collection(self):
        old_key = self.get_cache_key(self.member)
        cached_data = [{"id": "existing-workspace"}]

        cache_workspaces(
            key=old_key,
            data=cached_data,
        )

        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(ValidationError):
                create_workspace(
                    organization=self.organization,
                    name="Invalid Workspace",
                    created_by=self.member,
                )

        new_key = self.get_cache_key(self.member)

        self.assertEqual(old_key, new_key)
        self.assertEqual(
            get_cached_workspaces(key=old_key),
            cached_data,
        )

    def test_rollback_does_not_invalidate_collection(self):
        old_key = self.get_cache_key(self.owner)
        cached_data = [{"id": "existing-workspace"}]

        cache_workspaces(
            key=old_key,
            data=cached_data,
        )

        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    create_workspace(
                        organization=self.organization,
                        name="Rolled Back Workspace",
                        created_by=self.owner,
                    )
                    raise RuntimeError("Force rollback")
            except RuntimeError:
                pass

        new_key = self.get_cache_key(self.owner)

        self.assertEqual(old_key, new_key)
        self.assertEqual(
            get_cached_workspaces(key=old_key),
            cached_data,
        )

        self.assertFalse(
            Workspace.objects.filter(
                organization=self.organization,
                name="Rolled Back Workspace",
            ).exists()
        )

    def test_update_workspace_invalidates_collection(self):
        old_key = self.get_cache_key(self.owner)

        cache_workspaces(
            key=old_key,
            data=[{"id": "old"}],
        )

        with self.captureOnCommitCallbacks(execute=True):
            update_workspace(
                workspace_id=self.workspace.pk,
                actor=self.owner,
                name="Updated Workspace",
            )

        new_key = self.get_cache_key(self.owner)

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(get_cached_workspaces(key=new_key))

    def test_delete_workspace_invalidates_collection(self):
        old_key = self.get_cache_key(self.owner)

        cache_workspaces(
            key=old_key,
            data=[{"id": "old"}],
        )

        with self.captureOnCommitCallbacks(execute=True):
            delete_workspace(
                workspace_id=self.workspace.pk,
                actor=self.owner,
            )

        new_key = self.get_cache_key(self.owner)

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(get_cached_workspaces(key=new_key))


# ---------------------------------------------------------------------
# Workspace members read
# ---------------------------------------------------------------------


class GetWorkspaceMembersForReadTests(WorkspaceServiceTestCase):

    def get_members(self, actor):
        return get_workspace_members_for_read(
            workspace_id=self.workspace.pk,
            actor=actor,
        )

    def test_active_workspace_member_can_read_members(self):
        result = self.get_members(self.member)

        self.assertEqual(result.count(), 5)

        user_ids = set(result.values_list("user_id", flat=True))

        self.assertSetEqual(
            user_ids,
            {
                self.owner.pk,
                self.admin.pk,
                self.admin2.pk,
                self.member.pk,
                self.member2.pk,
            },
        )

    def test_only_active_workspace_members_are_returned(self):
        suspended_user = self.create_user("suspended-user")
        left_user = self.create_user("left-user")

        self.create_organization_membership(suspended_user)
        self.create_organization_membership(left_user)

        self.create_workspace_membership(
            suspended_user,
            status=MembershipStatus.SUSPENDED,
        )
        self.create_workspace_membership(
            left_user,
            status=MembershipStatus.LEFT,
        )

        result = self.get_members(self.member)

        user_ids = set(result.values_list("user_id", flat=True))

        self.assertNotIn(suspended_user.pk, user_ids)
        self.assertNotIn(left_user.pk, user_ids)

    def test_nonexistent_workspace_cannot_return_members(self):
        with self.assertRaises(ValidationError):
            get_workspace_members_for_read(
                workspace_id="00000000-0000-0000-0000-000000000000",
                actor=self.owner,
            )

    def test_deleted_workspace_cannot_return_members(self):
        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            self.get_members(self.owner)

    def test_deleted_organization_prevents_reading_members(self):
        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            self.get_members(self.owner)

    def test_non_organization_member_cannot_read_members(self):
        with self.assertRaises(ValidationError):
            self.get_members(self.outsider)

    def test_suspended_organization_member_cannot_read_members(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.get_members(self.member)

    def test_left_organization_member_cannot_read_members(self):
        self.set_organization_status(
            self.member,
            OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.get_members(self.member)

    def test_non_workspace_member_cannot_read_members(self):
        organization_only_user = self.create_user("organization-only")

        self.create_organization_membership(
            organization_only_user,
            OrganizationRole.MEMBER,
        )

        with self.assertRaises(ValidationError):
            self.get_members(organization_only_user)

    def test_suspended_workspace_member_cannot_read_members(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.get_members(self.member)

    def test_left_workspace_member_cannot_read_members(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.get_members(self.member)

    def test_only_requesting_active_member_is_returned(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
        ).exclude(
            user=self.owner,
        ).update(status=MembershipStatus.SUSPENDED)

        result = self.get_members(self.owner)

        self.assertEqual(result.count(), 1)
        self.assertEqual(result.get().user, self.owner)


# ---------------------------------------------------------------------
# Add workspace member
# ---------------------------------------------------------------------

class AddWorkspaceMemberServiceTests(WorkspaceServiceTestCase):

    def add_member(self, actor, user_id):
        return add_workspace_member(
            workspace=self.workspace,
            actor=actor,
            user_id=user_id,
        )

    def test_owner_can_add_new_member(self):
        user = self.create_user("new-member")
        self.create_organization_membership(user)

        membership = self.add_member(self.owner, user.pk)

        self.assertEqual(membership.user, user)
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_admin_can_add_new_member(self):
        user = self.create_user("admin-added-member")
        self.create_organization_membership(user)

        membership = self.add_member(self.admin, user.pk)

        self.assertEqual(membership.user, user)
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_private_workspace_allows_admin_to_add_member(self):
        self.workspace.membership_policy = "private"
        self.workspace.save(update_fields=["membership_policy"])

        user = self.create_user("private-member")
        self.create_organization_membership(user)

        membership = self.add_member(self.admin, user.pk)

        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_member_cannot_add_member(self):
        user = self.create_user("member-added")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.member, user.pk)

        self.assertFalse(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=user,
            ).exists()
        )

    def test_outsider_cannot_add_member(self):
        user = self.create_user("outsider-added")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.outsider, user.pk)

    def test_organization_admin_without_workspace_role_cannot_add_member(self):
        organization_admin = self.create_user("organization-admin-only")
        self.create_organization_membership(
            organization_admin,
            OrganizationRole.ADMIN,
        )

        user = self.create_user("new-member")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(organization_admin, user.pk)

    def test_suspended_workspace_admin_cannot_add_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.SUSPENDED,
        )

        user = self.create_user("new-member")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.admin, user.pk)

    def test_left_workspace_admin_cannot_add_member(self):
        self.set_workspace_status(
            self.admin,
            MembershipStatus.LEFT,
        )

        user = self.create_user("new-member")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.admin, user.pk)

    def test_suspended_organization_actor_cannot_add_member(self):
        self.set_organization_status(
            self.admin,
            OrganizationMembershipStatus.SUSPENDED,
        )

        user = self.create_user("new-member")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.admin, user.pk)

    def test_target_must_be_organization_member(self):
        user = self.create_user("non-organization-member")

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_suspended_organization_member_cannot_be_added(self):
        user = self.create_user("suspended-organization-member")
        self.create_organization_membership(
            user,
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_left_organization_member_cannot_be_added(self):
        user = self.create_user("left-organization-member")
        self.create_organization_membership(
            user,
            status=OrganizationMembershipStatus.LEFT,
        )

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_existing_active_membership_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.add_member(self.owner, self.member.pk)

    def test_left_membership_is_reactivated(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.LEFT,
        )

        membership = self.add_member(self.owner, self.member.pk)

        self.assertEqual(membership.status, MembershipStatus.ACTIVE)
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    def test_suspended_membership_is_reactivated(self):
        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        membership = self.add_member(self.owner, self.member.pk)

        self.assertEqual(membership.status, MembershipStatus.ACTIVE)
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    def test_reactivation_preserves_membership_record(self):
        membership_id = self.member_membership.pk

        self.set_workspace_status(
            self.member,
            MembershipStatus.SUSPENDED,
        )

        membership = self.add_member(self.owner, self.member.pk)

        self.assertEqual(membership.pk, membership_id)

    def test_reactivation_resets_previous_role_to_member(self):
        self.member_membership.role = WorkspaceRole.ADMIN
        self.member_membership.status = MembershipStatus.SUSPENDED
        self.member_membership.save(
            update_fields=["role", "status"],
        )

        membership = self.add_member(self.owner, self.member.pk)

        self.assertEqual(membership.role, WorkspaceRole.MEMBER)
        self.assertEqual(membership.status, MembershipStatus.ACTIVE)

    def test_new_membership_is_created_with_member_role(self):
        user = self.create_user("new-member")
        self.create_organization_membership(user)

        membership = self.add_member(self.admin, user.pk)

        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    def test_nonexistent_user_cannot_be_added(self):
        with self.assertRaises(ValidationError):
            self.add_member(
                self.owner,
                "00000000-0000-0000-0000-000000000000",
            )

    def test_deleted_workspace_cannot_add_member(self):
        user = self.create_user("new-member")
        self.create_organization_membership(user)

        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_deleted_organization_cannot_add_member(self):
        user = self.create_user("new-member")
        self.create_organization_membership(user)

        self.organization.soft_delete()

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_actor_must_have_active_organization_membership(self):
        self.set_organization_status(
            self.owner,
            OrganizationMembershipStatus.LEFT,
        )

        user = self.create_user("new-member")
        self.create_organization_membership(user)

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)

    def test_deleted_user_cannot_be_added(self):
        user = self.create_user("deleted-user")
        self.create_organization_membership(user)
        user.soft_delete()

        with self.assertRaises(ValidationError):
            self.add_member(self.owner, user.pk)