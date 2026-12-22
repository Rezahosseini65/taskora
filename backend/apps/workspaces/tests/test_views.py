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
