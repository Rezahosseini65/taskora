from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase, APIClient

from apps.organizations.models import (
    Organization,
    OrganizationMembership,
    OrganizationRole,
    MembershipStatus as OrganizationMembershipStatus,
)
from apps.workspaces.models import (
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
    MembershipStatus as WorkspaceMembershipStatus,
)


User = get_user_model()


class WorkspaceListCreateViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="owner@example.com",
            password="test-password-123",
        )
        cls.admin = User.objects.create_user(
            email="admin@example.com",
            password="test-password-123",
        )
        cls.member = User.objects.create_user(
            email="member@example.com",
            password="test-password-123",
        )
        cls.outsider = User.objects.create_user(
            email="outsider@example.com",
            password="test-password-123",
        )

        cls.organization = Organization.objects.create(
            name="Taskora",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, OrganizationRole.OWNER),
            (cls.admin, OrganizationRole.ADMIN),
            (cls.member, OrganizationRole.MEMBER),
        ]:
            OrganizationMembership.objects.create(
                organization=cls.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        cls.workspace = Workspace.objects.create(
            organization=cls.organization,
            name="Development",
            created_by=cls.owner,
        )

        WorkspaceMembership.objects.create(
            workspace=cls.workspace,
            user=cls.owner,
            role=WorkspaceRole.OWNER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.url = reverse(
            "workspaces:workspace-list-create",
            kwargs={"organization_id": self.organization.pk},
        )

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------

    def test_active_organization_member_can_list_workspaces(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            str(response.data[0]["id"]),
            str(self.workspace.pk),
        )

    def test_workspace_membership_is_not_required_for_listing(self):
        self.client.force_authenticate(user=self.member)

        self.assertFalse(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=self.member,
            ).exists()
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_only_active_workspaces_are_listed(self):
        deleted_workspace = Workspace.objects.create(
            organization=self.organization,
            name="Deleted Workspace",
            created_by=self.owner,
        )
        deleted_workspace.soft_delete()

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_non_organization_member_cannot_list_workspaces(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_suspended_organization_member_cannot_list_workspaces(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_left_organization_member_cannot_list_workspaces(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(
            status=OrganizationMembershipStatus.LEFT,
        )

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deleted_organization_cannot_list_workspaces(self):
        self.organization.soft_delete()

        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_nonexistent_organization_returns_bad_request(self):
        self.client.force_authenticate(user=self.owner)

        url = reverse(
            "workspaces:workspace-list-create",
            kwargs={
                "organization_id": "00000000-0000-0000-0000-000000000000",
            },
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_list_workspaces(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_workspace_list_is_cached(self):
        self.client.force_authenticate(user=self.member)

        first_response = self.client.get(self.url)
        second_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)
        self.assertEqual(first_response.data, second_response.data)

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------

    def test_organization_owner_can_create_workspace(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Backend"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        workspace = Workspace.objects.get(
            organization=self.organization,
            name="Backend",
        )

        self.assertEqual(workspace.created_by, self.owner)

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=workspace,
                user=self.owner,
                role=WorkspaceRole.OWNER,
                status=WorkspaceMembershipStatus.ACTIVE,
            ).exists()
        )

    def test_organization_admin_can_create_workspace(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            self.url,
            {"name": "Design"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        workspace = Workspace.objects.get(
            organization=self.organization,
            name="Design",
        )

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=workspace,
                user=self.admin,
                role=WorkspaceRole.OWNER,
                status=WorkspaceMembershipStatus.ACTIVE,
            ).exists()
        )

    def test_regular_organization_member_cannot_create_workspace(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.post(
            self.url,
            {"name": "Testing"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.assertFalse(
            Workspace.objects.filter(
                organization=self.organization,
                name="Testing",
            ).exists()
        )

    def test_non_organization_member_cannot_create_workspace(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.post(
            self.url,
            {"name": "External"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_suspended_organization_admin_cannot_create_workspace(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.admin,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            self.url,
            {"name": "Suspended Admin Workspace"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deleted_organization_cannot_create_workspace(self):
        self.organization.soft_delete()

        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Deleted Organization Workspace"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_workspace_name_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_blank_workspace_name_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_create_workspace(self):
        response = self.client.post(
            self.url,
            {"name": "Unauthorized"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class WorkspaceDetailViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="detail-owner@example.com",
            password="test-password-123",
        )
        cls.admin = User.objects.create_user(
            email="detail-admin@example.com",
            password="test-password-123",
        )
        cls.member = User.objects.create_user(
            email="detail-member@example.com",
            password="test-password-123",
        )
        cls.organization_admin_only = User.objects.create_user(
            email="detail-org-admin@example.com",
            password="test-password-123",
        )
        cls.outsider = User.objects.create_user(
            email="detail-outsider@example.com",
            password="test-password-123",
        )

        cls.organization = Organization.objects.create(
            name="Detail Organization",
            created_by=cls.owner,
        )

        organization_members = [
            (cls.owner, OrganizationRole.OWNER),
            (cls.admin, OrganizationRole.ADMIN),
            (cls.member, OrganizationRole.MEMBER),
            (
                cls.organization_admin_only,
                OrganizationRole.ADMIN,
            ),
        ]

        for user, role in organization_members:
            OrganizationMembership.objects.create(
                organization=cls.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        cls.workspace = Workspace.objects.create(
            organization=cls.organization,
            name="Detail Workspace",
            created_by=cls.owner,
        )

        workspace_members = [
            (cls.owner, WorkspaceRole.OWNER),
            (cls.admin, WorkspaceRole.ADMIN),
            (cls.member, WorkspaceRole.MEMBER),
        ]

        for user, role in workspace_members:
            WorkspaceMembership.objects.create(
                workspace=cls.workspace,
                user=user,
                role=role,
                status=WorkspaceMembershipStatus.ACTIVE,
            )

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.url = reverse(
            "workspaces:workspace-detail",
            kwargs={"workspace_id": self.workspace.pk},
        )

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------

    def test_active_organization_member_can_retrieve_workspace(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            str(response.data["id"]),
            str(self.workspace.pk),
        )
        self.assertEqual(response.data["name"], self.workspace.name)

    def test_workspace_membership_is_not_required_for_retrieval(self):
        user = User.objects.create_user(
            email="detail-non-workspace-member@example.com",
            password="test-password-123",
        )
        OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=user)

        self.assertFalse(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=user,
            ).exists()
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_non_organization_member_cannot_retrieve_workspace(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_retrieve_workspace(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_organization_member_cannot_retrieve_workspace(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.LEFT)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_be_retrieved(self):
        self.workspace.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_prevents_workspace_retrieval(self):
        self.organization.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_workspace_returns_bad_request(self):
        self.client.force_authenticate(user=self.owner)

        url = reverse(
            "workspaces:workspace-detail",
            kwargs={
                "workspace_id": "00000000-0000-0000-0000-000000000000",
            },
        )

        response = self.client.get(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_retrieve_workspace(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # ------------------------------------------------------------------
    # PATCH
    # ------------------------------------------------------------------

    def test_workspace_owner_can_update_workspace(self):
        self.client.force_authenticate(user=self.owner)

        payload = {
            "name": "Updated Workspace",
            "slug": "updated-workspace",
            "description": "Updated description",
            "settings": {
                "theme": "dark",
                "notifications": True,
            },
        }

        response = self.client.patch(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.workspace.refresh_from_db()

        self.assertEqual(self.workspace.name, "Updated Workspace")
        self.assertEqual(self.workspace.slug, "updated-workspace")
        self.assertEqual(
            self.workspace.description,
            "Updated description",
        )
        self.assertEqual(
            self.workspace.settings,
            {
                "theme": "dark",
                "notifications": True,
            },
        )

    def test_workspace_admin_can_update_workspace(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            self.url,
            {"name": "Admin Updated Workspace"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.workspace.refresh_from_db()

        self.assertEqual(
            self.workspace.name,
            "Admin Updated Workspace",
        )

    def test_regular_workspace_member_cannot_update_workspace(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.patch(
            self.url,
            {"name": "Unauthorized Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name, "Detail Workspace")

    def test_organization_admin_without_workspace_admin_role_cannot_update(self):
        self.client.force_authenticate(
            user=self.organization_admin_only,
        )

        response = self.client.patch(
            self.url,
            {"name": "Unauthorized Organization Admin Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name, "Detail Workspace")

    def test_non_organization_member_cannot_update_workspace(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.patch(
            self.url,
            {"name": "Outsider Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_update_workspace(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "Suspended Owner Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_prevents_workspace_update(self):
        self.organization.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "Deleted Organization Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_be_updated(self):
        self.workspace.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "Deleted Workspace Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_empty_update_payload_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_blank_workspace_name_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "   "},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_update_does_not_change_workspace_creator(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            self.url,
            {"name": "Creator Preservation Test"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.created_by, self.owner)

    def test_unauthenticated_user_cannot_update_workspace(self):
        response = self.client.patch(
            self.url,
            {"name": "Unauthorized Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # ------------------------------------------------------------------
    # DELETE
    # ------------------------------------------------------------------

    def test_workspace_owner_can_delete_workspace(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertFalse(
            Workspace.objects.filter(pk=self.workspace.pk).exists()
        )
        self.assertTrue(
            Workspace.all_objects.filter(
                pk=self.workspace.pk,
                deleted_at__isnull=False,
            ).exists()
        )

    def test_workspace_admin_can_delete_workspace(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertTrue(
            Workspace.all_objects.filter(
                pk=self.workspace.pk,
                deleted_at__isnull=False,
            ).exists()
        )

    def test_regular_workspace_member_cannot_delete_workspace(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertTrue(
            Workspace.objects.filter(pk=self.workspace.pk).exists()
        )

    def test_organization_admin_without_workspace_admin_role_cannot_delete(self):
        self.client.force_authenticate(
            user=self.organization_admin_only,
        )

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertTrue(
            Workspace.objects.filter(pk=self.workspace.pk).exists()
        )

    def test_non_organization_member_cannot_delete_workspace(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_owner_cannot_delete_workspace(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_prevents_workspace_deletion(self):
        self.organization.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_be_deleted_again(self):
        self.workspace.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_delete_preserves_workspace_memberships(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=self.owner,
            ).exists()
        )
        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=self.admin,
            ).exists()
        )

    def test_unauthenticated_user_cannot_delete_workspace(self):
        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )


class WorkspaceMembersViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="members-owner@example.com",
            password="test-password-123",
        )
        cls.admin = User.objects.create_user(
            email="members-admin@example.com",
            password="test-password-123",
        )
        cls.member = User.objects.create_user(
            email="members-member@example.com",
            password="test-password-123",
        )
        cls.outsider = User.objects.create_user(
            email="members-outsider@example.com",
            password="test-password-123",
        )

        cls.organization = Organization.objects.create(
            name="Members Organization",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, OrganizationRole.OWNER),
            (cls.admin, OrganizationRole.ADMIN),
            (cls.member, OrganizationRole.MEMBER),
        ]:
            OrganizationMembership.objects.create(
                organization=cls.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        cls.workspace = Workspace.objects.create(
            organization=cls.organization,
            name="Members Workspace",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, WorkspaceRole.OWNER),
            (cls.admin, WorkspaceRole.ADMIN),
            (cls.member, WorkspaceRole.MEMBER),
        ]:
            WorkspaceMembership.objects.create(
                workspace=cls.workspace,
                user=user,
                role=role,
                status=WorkspaceMembershipStatus.ACTIVE,
            )

    def setUp(self):
        self.client = APIClient()
        self.url = reverse(
            "workspaces:workspace-members",
            kwargs={"workspace_id": self.workspace.pk},
        )

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------

    def test_active_workspace_member_can_list_members(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 3)

        returned_user_ids = {
            str(item["user"])
            for item in response.data
        }

        expected_user_ids = {
            str(self.owner.pk),
            str(self.admin.pk),
            str(self.member.pk),
        }

        self.assertSetEqual(returned_user_ids, expected_user_ids)

    def test_membership_response_contains_expected_fields(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertSetEqual(
            set(response.data[0].keys()),
            {
                "id",
                "workspace",
                "user",
                "role",
                "status",
                "joined_at",
                "created_at",
            },
        )

    def test_only_active_workspace_members_are_returned(self):
        suspended_user = User.objects.create_user(
            email="members-suspended@example.com",
            password="test-password-123",
        )
        left_user = User.objects.create_user(
            email="members-left@example.com",
            password="test-password-123",
        )

        for user in [suspended_user, left_user]:
            OrganizationMembership.objects.create(
                organization=self.organization,
                user=user,
                role=OrganizationRole.MEMBER,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=suspended_user,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.SUSPENDED,
        )
        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=left_user,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.LEFT,
        )

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 3)

        returned_user_ids = {
            str(item["user"])
            for item in response.data
        }

        self.assertNotIn(str(suspended_user.pk), returned_user_ids)
        self.assertNotIn(str(left_user.pk), returned_user_ids)

    def test_non_workspace_member_cannot_list_members(self):
        user = User.objects.create_user(
            email="members-org-only@example.com",
            password="test-password-123",
        )
        OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=user)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_non_organization_member_cannot_list_members(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_list_members(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_organization_member_cannot_list_members(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.LEFT)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_list_members(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_workspace_member_cannot_list_members(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.LEFT)

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_list_members(self):
        self.workspace.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_cannot_list_members(self):
        self.organization.soft_delete()
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_workspace_returns_bad_request(self):
        self.client.force_authenticate(user=self.owner)

        url = reverse(
            "workspaces:workspace-members",
            kwargs={
                "workspace_id": "00000000-0000-0000-0000-000000000000",
            },
        )

        response = self.client.get(url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_list_members(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------

    def create_target_user(self, email):
        return User.objects.create_user(
            email=email,
            password="test-password-123",
        )

    def add_member(self, actor, user_id):
        self.client.force_authenticate(user=actor)

        return self.client.post(
            self.url,
            {"user_id": str(user_id)},
            format="json",
        )

    def create_organization_member(self, user):
        return OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

    def test_owner_can_add_organization_member(self):
        target = self.create_target_user("post-owner-target@example.com")
        self.create_organization_member(target)

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(response.data["user"]), str(target.pk))
        self.assertEqual(str(response.data["workspace"]), str(self.workspace.pk))
        self.assertEqual(response.data["role"], WorkspaceRole.MEMBER)
        self.assertEqual(response.data["status"], OrganizationMembershipStatus.ACTIVE)

        self.assertTrue(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=target,
                role=WorkspaceRole.MEMBER,
                status=WorkspaceMembershipStatus.ACTIVE,
            ).exists()
        )

    def test_admin_can_add_organization_member(self):
        target = self.create_target_user("post-admin-target@example.com")
        self.create_organization_member(target)

        response = self.add_member(self.admin, target.pk)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(response.data["user"]), str(target.pk))

    def test_member_cannot_add_workspace_member(self):
        target = self.create_target_user("post-member-target@example.com")
        self.create_organization_member(target)

        response = self.add_member(self.member, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertFalse(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=target,
            ).exists()
        )

    def test_outsider_cannot_add_workspace_member(self):
        target = self.create_target_user("post-outsider-target@example.com")
        self.create_organization_member(target)

        response = self.add_member(self.outsider, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_target_must_be_active_organization_member(self):
        target = self.create_target_user("post-no-org-target@example.com")

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertFalse(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=target,
            ).exists()
        )

    def test_suspended_organization_member_cannot_be_added(self):
        target = self.create_target_user("post-suspended-org@example.com")

        membership = self.create_organization_member(target)
        membership.status = OrganizationMembershipStatus.SUSPENDED
        membership.save(update_fields=["status"])

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_organization_member_cannot_be_added(self):
        target = self.create_target_user("post-left-org@example.com")

        membership = self.create_organization_member(target)
        membership.status = OrganizationMembershipStatus.LEFT
        membership.save(update_fields=["status"])

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_existing_active_membership_cannot_be_added_again(self):
        response = self.add_member(self.owner, self.member.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(
            WorkspaceMembership.objects.filter(
                workspace=self.workspace,
                user=self.member,
            ).count(),
            1,
        )

    def test_left_membership_is_reactivated(self):
        target = self.create_target_user("post-left-target@example.com")
        self.create_organization_member(target)

        old_membership = WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=target,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.LEFT,
        )
        old_id = old_membership.pk

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(response.data["id"]), str(old_id))
        self.assertEqual(response.data["role"], WorkspaceRole.MEMBER)
        self.assertEqual(response.data["status"], WorkspaceMembershipStatus.ACTIVE)

        old_membership.refresh_from_db()

        self.assertEqual(old_membership.status, WorkspaceMembershipStatus.ACTIVE)
        self.assertEqual(old_membership.role, WorkspaceRole.MEMBER)

    def test_suspended_membership_is_reactivated(self):
        target = self.create_target_user("post-suspended-target@example.com")
        self.create_organization_member(target)

        old_membership = WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=target,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.SUSPENDED,
        )
        old_id = old_membership.pk

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(response.data["id"]), str(old_id))
        self.assertEqual(response.data["role"], WorkspaceRole.MEMBER)
        self.assertEqual(response.data["status"], WorkspaceMembershipStatus.ACTIVE)

        old_membership.refresh_from_db()

        self.assertEqual(old_membership.status, WorkspaceMembershipStatus.ACTIVE)
        self.assertEqual(old_membership.role, WorkspaceRole.MEMBER)

    def test_invalid_user_id_returns_bad_request(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"user_id": "not-a-uuid"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_missing_user_id_returns_bad_request(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_user_returns_bad_request(self):
        response = self.add_member(
            self.owner,
            "00000000-0000-0000-0000-000000000000",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_add_member(self):
        target = self.create_target_user("post-deleted-ws@example.com")
        self.create_organization_member(target)

        self.workspace.soft_delete()

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_cannot_add_member(self):
        target = self.create_target_user("post-deleted-org@example.com")
        self.create_organization_member(target)

        self.organization.soft_delete()

        response = self.add_member(self.owner, target.pk)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_add_member(self):
        target = self.create_target_user("post-unauth-target@example.com")
        self.create_organization_member(target)

        response = self.client.post(
            self.url,
            {"user_id": str(target.pk)},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )


class WorkspaceMemberRoleUpdateViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="role-owner@example.com",
            password="test-password-123",
        )
        cls.admin = User.objects.create_user(
            email="role-admin@example.com",
            password="test-password-123",
        )
        cls.member = User.objects.create_user(
            email="role-member@example.com",
            password="test-password-123",
        )
        cls.organization_admin_only = User.objects.create_user(
            email="role-org-admin@example.com",
            password="test-password-123",
        )
        cls.outsider = User.objects.create_user(
            email="role-outsider@example.com",
            password="test-password-123",
        )

        cls.organization = Organization.objects.create(
            name="Role Organization",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, OrganizationRole.OWNER),
            (cls.admin, OrganizationRole.ADMIN),
            (cls.member, OrganizationRole.MEMBER),
            (cls.organization_admin_only, OrganizationRole.ADMIN),
        ]:
            OrganizationMembership.objects.create(
                organization=cls.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        cls.workspace = Workspace.objects.create(
            organization=cls.organization,
            name="Role Workspace",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, WorkspaceRole.OWNER),
            (cls.admin, WorkspaceRole.ADMIN),
            (cls.member, WorkspaceRole.MEMBER),
        ]:
            WorkspaceMembership.objects.create(
                workspace=cls.workspace,
                user=user,
                role=role,
                status=WorkspaceMembershipStatus.ACTIVE,
            )

    def setUp(self):
        self.client = APIClient()

    def get_url(self, user_id):
        return reverse(
            "workspaces:workspace-member-role-update",
            kwargs={
                "workspace_id": self.workspace.pk,
                "user_id": user_id,
            },
        )

    def update_role(self, actor, target, role):
        self.client.force_authenticate(user=actor)

        return self.client.patch(
            self.get_url(target.pk),
            {"role": role},
            format="json",
        )

    # ------------------------------------------------------------------
    # Successful role updates
    # ------------------------------------------------------------------

    def test_owner_can_promote_member_to_admin(self):
        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], WorkspaceRole.ADMIN)
        self.assertEqual(response.data["status"], WorkspaceMembershipStatus.ACTIVE)
        self.assertEqual(str(response.data["user"]), str(self.member.pk))

        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.member,
        )
        self.assertEqual(membership.role, WorkspaceRole.ADMIN)

    def test_owner_can_demote_admin_to_member(self):
        response = self.update_role(
            self.owner,
            self.admin,
            WorkspaceRole.MEMBER,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], WorkspaceRole.MEMBER)

        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.admin,
        )
        self.assertEqual(membership.role, WorkspaceRole.MEMBER)

    # ------------------------------------------------------------------
    # Permission checks
    # ------------------------------------------------------------------

    def test_workspace_admin_cannot_change_member_role(self):
        response = self.update_role(
            self.admin,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.member_membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.member,
        )
        self.assertEqual(
            self.member_membership.role,
            WorkspaceRole.MEMBER,
        )

    def test_workspace_member_cannot_change_member_role(self):
        response = self.update_role(
            self.member,
            self.admin,
            WorkspaceRole.MEMBER,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_organization_admin_without_workspace_membership_cannot_change_role(self):
        response = self.update_role(
            self.organization_admin_only,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_outsider_cannot_change_member_role(self):
        response = self.update_role(
            self.outsider,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_owner_cannot_change_role(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Target membership validation
    # ------------------------------------------------------------------

    def test_owner_cannot_change_own_role(self):
        response = self.update_role(
            self.owner,
            self.owner,
            WorkspaceRole.MEMBER,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.owner,
        )
        self.assertEqual(membership.role, WorkspaceRole.OWNER)

    def test_workspace_owner_membership_cannot_be_changed(self):
        response = self.update_role(
            self.owner,
            self.owner,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_workspace_membership_cannot_be_changed(self):
        target = User.objects.create_user(
            email="role-no-membership@example.com",
            password="test-password-123",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=target,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        response = self.update_role(
            self.owner,
            target,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_membership_role_cannot_be_changed(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_membership_role_cannot_be_changed(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.LEFT)

        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Input validation
    # ------------------------------------------------------------------

    def test_invalid_role_is_rejected(self):
        response = self.update_role(
            self.owner,
            self.member,
            "INVALID",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_owner_role_cannot_be_assigned(self):
        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.OWNER,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_same_role_is_rejected(self):
        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.MEMBER,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_missing_role_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.get_url(self.member.pk),
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Workspace and organization validation
    # ------------------------------------------------------------------

    def test_deleted_workspace_cannot_update_member_role(self):
        self.workspace.soft_delete()

        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_cannot_update_member_role(self):
        self.organization.soft_delete()

        response = self.update_role(
            self.owner,
            self.member,
            WorkspaceRole.ADMIN,
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_user_returns_not_found(self):
        self.client.force_authenticate(user=self.owner)

        url = self.get_url(
            "00000000-0000-0000-0000-000000000000",
        )

        response = self.client.patch(
            url,
            {"role": WorkspaceRole.ADMIN},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_unauthenticated_user_cannot_update_member_role(self):
        response = self.client.patch(
            self.get_url(self.member.pk),
            {"role": WorkspaceRole.ADMIN},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )


class WorkspaceMemberMembershipStatusViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="status-owner@example.com",
            password="test-password-123",
        )
        cls.admin = User.objects.create_user(
            email="status-admin@example.com",
            password="test-password-123",
        )
        cls.member = User.objects.create_user(
            email="status-member@example.com",
            password="test-password-123",
        )
        cls.second_admin = User.objects.create_user(
            email="status-second-admin@example.com",
            password="test-password-123",
        )
        cls.organization_admin_only = User.objects.create_user(
            email="status-org-admin@example.com",
            password="test-password-123",
        )
        cls.outsider = User.objects.create_user(
            email="status-outsider@example.com",
            password="test-password-123",
        )

        cls.organization = Organization.objects.create(
            name="Status Organization",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, OrganizationRole.OWNER),
            (cls.admin, OrganizationRole.ADMIN),
            (cls.member, OrganizationRole.MEMBER),
            (cls.second_admin, OrganizationRole.ADMIN),
            (cls.organization_admin_only, OrganizationRole.ADMIN),
        ]:
            OrganizationMembership.objects.create(
                organization=cls.organization,
                user=user,
                role=role,
                status=OrganizationMembershipStatus.ACTIVE,
            )

        cls.workspace = Workspace.objects.create(
            organization=cls.organization,
            name="Status Workspace",
            created_by=cls.owner,
        )

        for user, role in [
            (cls.owner, WorkspaceRole.OWNER),
            (cls.admin, WorkspaceRole.ADMIN),
            (cls.member, WorkspaceRole.MEMBER),
            (cls.second_admin, WorkspaceRole.ADMIN),
        ]:
            WorkspaceMembership.objects.create(
                workspace=cls.workspace,
                user=user,
                role=role,
                status=WorkspaceMembershipStatus.ACTIVE,
            )

    def setUp(self):
        self.client = APIClient()

    def get_url(self, user_id, action):
        url_names = {
            "suspend": "workspaces:workspace-member-suspend",
            "reactivate": "workspaces:workspace-member-reactivate",
        }

        return reverse(
            url_names[action],
            kwargs={
                "workspace_id": self.workspace.pk,
                "user_id": user_id,
            },
        )

    def perform_action(self, actor, target, action):
        self.client.force_authenticate(user=actor)

        return self.client.post(
            self.get_url(target.pk, action),
        )

    def set_membership_status(self, user, membership_status):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=user,
        ).update(status=membership_status)

    # ------------------------------------------------------------------
    # Successful suspension
    # ------------------------------------------------------------------

    def test_owner_can_suspend_member(self):
        response = self.perform_action(
            self.owner,
            self.member,
            "suspend",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.SUSPENDED,
        )

        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.member,
        )
        self.assertEqual(
            membership.status,
            WorkspaceMembershipStatus.SUSPENDED,
        )

    def test_owner_can_suspend_admin(self):
        response = self.perform_action(
            self.owner,
            self.admin,
            "suspend",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.SUSPENDED,
        )

    def test_admin_can_suspend_member(self):
        response = self.perform_action(
            self.admin,
            self.member,
            "suspend",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.SUSPENDED,
        )

    # ------------------------------------------------------------------
    # Successful reactivation
    # ------------------------------------------------------------------

    def test_owner_can_reactivate_member(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.member,
            "reactivate",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.ACTIVE,
        )

    def test_owner_can_reactivate_admin(self):
        self.set_membership_status(
            self.admin,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.admin,
            "reactivate",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.ACTIVE,
        )

    def test_admin_can_reactivate_member(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.admin,
            self.member,
            "reactivate",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["status"],
            WorkspaceMembershipStatus.ACTIVE,
        )

    # ------------------------------------------------------------------
    # Permission checks
    # ------------------------------------------------------------------

    def test_admin_cannot_suspend_another_admin(self):
        response = self.perform_action(
            self.admin,
            self.second_admin,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_admin_cannot_reactivate_another_admin(self):
        self.set_membership_status(
            self.second_admin,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.admin,
            self.second_admin,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_member_cannot_suspend_another_member(self):
        response = self.perform_action(
            self.member,
            self.admin,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_member_cannot_reactivate_another_member(self):
        self.set_membership_status(
            self.admin,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.member,
            self.admin,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_actor_cannot_suspend_own_membership(self):
        response = self.perform_action(
            self.owner,
            self.owner,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_actor_cannot_reactivate_own_membership(self):
        self.set_membership_status(
            self.owner,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.owner,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_organization_admin_without_workspace_membership_cannot_suspend(self):
        response = self.perform_action(
            self.organization_admin_only,
            self.member,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_outsider_cannot_suspend_member(self):
        response = self.perform_action(
            self.outsider,
            self.member,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Target membership validation
    # ------------------------------------------------------------------

    def test_nonexistent_membership_cannot_be_suspended(self):
        target = User.objects.create_user(
            email="status-no-membership@example.com",
            password="test-password-123",
        )
        OrganizationMembership.objects.create(
            organization=self.organization,
            user=target,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        response = self.perform_action(
            self.owner,
            target,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_membership_cannot_be_reactivated(self):
        target = User.objects.create_user(
            email="status-no-membership-reactivate@example.com",
            password="test-password-123",
        )
        OrganizationMembership.objects.create(
            organization=self.organization,
            user=target,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        response = self.perform_action(
            self.owner,
            target,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_membership_cannot_be_suspended_again(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.member,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_active_membership_cannot_be_reactivated(self):
        response = self.perform_action(
            self.owner,
            self.member,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_left_membership_cannot_be_reactivated(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.LEFT,
        )

        response = self.perform_action(
            self.owner,
            self.member,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_workspace_owner_cannot_be_suspended(self):
        response = self.perform_action(
            self.admin,
            self.owner,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Organization and workspace validation
    # ------------------------------------------------------------------

    def test_target_without_active_organization_membership_cannot_be_reactivated(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.SUSPENDED,
        )

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.member,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_actor_cannot_suspend_member(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.perform_action(
            self.owner,
            self.member,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_suspend_member(self):
        self.workspace.soft_delete()

        response = self.perform_action(
            self.owner,
            self.member,
            "suspend",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_cannot_reactivate_member(self):
        self.set_membership_status(
            self.member,
            WorkspaceMembershipStatus.SUSPENDED,
        )
        self.organization.soft_delete()

        response = self.perform_action(
            self.owner,
            self.member,
            "reactivate",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def test_unauthenticated_user_cannot_suspend_member(self):
        response = self.client.post(
            self.get_url(self.member.pk, "suspend"),
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_unauthenticated_user_cannot_reactivate_member(self):
        response = self.client.post(
            self.get_url(self.member.pk, "reactivate"),
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
