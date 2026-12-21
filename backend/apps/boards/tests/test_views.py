from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.boards.models import Board
from apps.boards.services import create_board
from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
    OrganizationRole,
)
from apps.organizations.services import create_organization, join_organization
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.workspaces.services import create_workspace, join_workspace


class BoardListCreateViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-api-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="board-api-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board API Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board API Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        join_organization(
            organization=cls.organization,
            user=cls.member,
        )

        join_workspace(
            workspace=cls.workspace,
            user=cls.member,
        )

    def setUp(self):
        cache.clear()

        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )

        self.url = (
            f"/api/boards/workspaces/{self.workspace.pk}/"
        )

        self.client.force_authenticate(user=self.member)

    def tearDown(self):
        cache.clear()

    # ------------------------------------------------------------------
    # GET tests
    # ------------------------------------------------------------------

    def test_authenticated_member_can_list_boards(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            response.data[0]["id"],
            str(self.board.pk),
        )

    def test_unauthenticated_user_cannot_list_boards(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_inactive_workspace_member_cannot_list_boards(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_inactive_organization_member_cannot_list_boards(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_workspace_returns_bad_request(self):
        response = self.client.get(
            "/api/boards/workspaces/"
            "00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_returns_bad_request(self):
        self.workspace.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_boards_are_included_in_response(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(len(response.data), 1)
        self.assertTrue(response.data[0]["is_archived"])

    def test_deleted_boards_are_excluded_from_response(self):
        self.board.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(len(response.data), 0)

    def test_boards_are_returned_in_created_at_order(self):
        second_board = create_board(
            workspace=self.workspace,
            name="Second Board",
            created_by=self.owner,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        returned_ids = [
            item["id"] for item in response.data
        ]

        self.assertEqual(
            returned_ids,
            [
                str(self.board.pk),
                str(second_board.pk),
            ],
        )

    def test_member_can_list_boards_regardless_of_workspace_role(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

    def test_second_get_request_uses_cached_boards(self):
        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)

        with CaptureQueriesContext(connection) as queries:
            second_response = self.client.get(self.url)

        self.assertEqual(
            second_response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(first_response.data, second_response.data)

        board_queries = [
            query["sql"]
            for query in queries
            if "boards_board" in query["sql"].lower()
        ]

        self.assertEqual(
            board_queries,
            [],
            "Second GET request should use cached board data.",
        )

    def test_creating_board_invalidates_cached_board_list(self):
        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(first_response.data), 1)

        self.client.force_authenticate(user=self.owner)

        with self.captureOnCommitCallbacks(execute=True):
            create_response = self.client.post(
                self.url,
                {"name": "New Cached Board"},
                format="json",
            )

        self.assertEqual(
            create_response.status_code,
            status.HTTP_201_CREATED,
            create_response.data,
        )

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

        returned_ids = [item["id"] for item in response.data]

        self.assertIn(create_response.data["id"], returned_ids)

    def test_deleting_board_invalidates_cached_board_list(self):
        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(first_response.data), 1)

        self.client.force_authenticate(user=self.owner)

        delete_url = f"/api/boards/{self.board.pk}/"

        with self.captureOnCommitCallbacks(execute=True):
            delete_response = self.client.delete(delete_url)

        self.assertEqual(
            delete_response.status_code,
            status.HTTP_200_OK,
            delete_response.data,
        )

        self.client.force_authenticate(user=self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    # ------------------------------------------------------------------
    # POST permission tests
    # ------------------------------------------------------------------

    def test_owner_can_create_board(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {
                "name": "Product Roadmap",
                "description": "Roadmap board",
                "settings": {"color": "blue"},
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            response.data,
        )
        self.assertEqual(
            response.data["name"],
            "Product Roadmap",
        )
        self.assertEqual(
            response.data["description"],
            "Roadmap board",
        )
        self.assertEqual(
            response.data["settings"],
            {"color": "blue"},
        )
        self.assertEqual(
            response.data["created_by"],
            self.owner.pk,
        )
        self.assertEqual(
            response.data["workspace"],
            self.workspace.pk,
        )
        self.assertEqual(
            response.data["slug"],
            "product-roadmap",
        )

    def test_admin_can_create_board(self):
        admin = User.objects.create_user(
            email="board-admin-create@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.post(
            self.url,
            {"name": "Admin Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            response.data,
        )
        self.assertEqual(
            response.data["name"],
            "Admin Board",
        )
        self.assertEqual(
            response.data["created_by"],
            admin.pk,
        )

    def test_member_cannot_create_board(self):
        response = self.client.post(
            self.url,
            {"name": "Member Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_create_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            {"name": "Unauthenticated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # ------------------------------------------------------------------
    # POST validation tests
    # ------------------------------------------------------------------

    def test_empty_name_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "   "},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)

    def test_missing_name_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"description": "Board without a name"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)

    def test_name_longer_than_max_length_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "A" * 161},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)

    def test_invalid_slug_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {
                "name": "Product Roadmap",
                "slug": "invalid slug",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("slug", response.data)

    def test_custom_slug_is_accepted(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {
                "name": "Product Roadmap",
                "slug": "custom-roadmap",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            response.data,
        )
        self.assertEqual(
            response.data["slug"],
            "custom-roadmap",
        )

    def test_optional_fields_use_default_values(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Default Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            response.data,
        )
        self.assertEqual(response.data["description"], "")
        self.assertEqual(response.data["settings"], {})

    def test_created_board_is_persisted(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Persisted Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            Board.objects.filter(
                pk=response.data["id"],
                workspace=self.workspace,
            ).exists()
        )

    def test_created_board_has_default_board_lists(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Board With Default Lists"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        board = Board.objects.get(pk=response.data["id"])

        self.assertEqual(
            list(
                board.lists.order_by("position").values_list(
                    "name",
                    flat=True,
                )
            ),
            ["To Do", "In Progress", "Done"],
        )

    # ------------------------------------------------------------------
    # POST parent access tests
    # ------------------------------------------------------------------

    def test_nonexistent_workspace_cannot_accept_board_creation(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            "/api/boards/workspaces/"
            "00000000-0000-0000-0000-000000000000/",
            {"name": "Invalid Workspace Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_cannot_accept_board_creation(self):
        self.client.force_authenticate(user=self.owner)

        self.workspace.soft_delete()

        response = self.client.post(
            self.url,
            {"name": "Deleted Workspace Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_create_board(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.post(
            self.url,
            {"name": "Suspended Workspace Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_create_board(self):
        self.client.force_authenticate(user=self.owner)

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.post(
            self.url,
            {"name": "Suspended Organization Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_organization_admin_without_workspace_admin_role_cannot_create_board(self):
        admin = User.objects.create_user(
            email="organization-admin-board@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.ADMIN,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.post(
            self.url,
            {"name": "Organization Admin Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


class BoardDetailViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-detail-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="board-detail-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board Detail Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board Detail Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        join_organization(
            organization=cls.organization,
            user=cls.member,
        )

        join_workspace(
            workspace=cls.workspace,
            user=cls.member,
        )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )

        self.url = f"/api/boards/{self.board.pk}/"

        self.client.force_authenticate(user=self.member)

    # ------------------------------------------------------------------
    # GET tests
    # ------------------------------------------------------------------

    def test_active_member_can_retrieve_board(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(
            response.data["id"],
            str(self.board.pk),
        )
        self.assertEqual(
            response.data["name"],
            self.board.name,
        )

    def test_unauthenticated_user_cannot_retrieve_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_inactive_workspace_member_cannot_retrieve_board(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_inactive_organization_member_cannot_retrieve_board(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_returns_bad_request(self):
        response = self.client.get(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_returns_bad_request(self):
        self.board.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_prevents_board_retrieval(self):
        self.workspace.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_prevents_board_retrieval(self):
        self.organization.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_can_be_retrieved(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertTrue(response.data["is_archived"])

    # ------------------------------------------------------------------
    # PATCH permission tests
    # ------------------------------------------------------------------

    def test_owner_can_update_board(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(
            response.data["name"],
            "Updated Board",
        )

        self.board.refresh_from_db()
        self.assertEqual(self.board.name, "Updated Board")

    def test_workspace_admin_can_update_board(self):
        admin = User.objects.create_user(
            email="board-detail-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.patch(
            self.url,
            {"description": "Updated by workspace admin"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(
            response.data["description"],
            "Updated by workspace admin",
        )

    def test_member_cannot_update_board(self):
        response = self.client.patch(
            self.url,
            {"name": "Member Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_update_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.patch(
            self.url,
            {"name": "Unauthenticated Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_organization_admin_without_workspace_admin_role_cannot_update_board(self):
        admin = User.objects.create_user(
            email="board-detail-org-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.ADMIN,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.patch(
            self.url,
            {"name": "Organization Admin Update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # PATCH validation tests
    # ------------------------------------------------------------------

    def test_empty_update_data_is_rejected(self):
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

    def test_empty_name_is_rejected(self):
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
        self.assertIn("name", response.data)

    def test_name_longer_than_max_length_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "A" * 161},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)

    def test_invalid_slug_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"slug": "invalid slug"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("slug", response.data)

    # ------------------------------------------------------------------
    # PATCH update behavior tests
    # ------------------------------------------------------------------

    def test_board_name_can_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"name": "New Board Name"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(response.data["name"], "New Board Name")

    def test_board_slug_can_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"slug": "new-board-slug"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(response.data["slug"], "new-board-slug")

    def test_board_description_can_be_cleared(self):
        self.client.force_authenticate(user=self.owner)

        self.board.description = "Original description"
        self.board.save(update_fields=["description"])

        response = self.client.patch(
            self.url,
            {"description": ""},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(response.data["description"], "")

    def test_board_settings_can_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"settings": {"color": "red"}},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(
            response.data["settings"],
            {"color": "red"},
        )

    def test_partial_update_preserves_unspecified_fields(self):
        self.client.force_authenticate(user=self.owner)

        self.board.description = "Original description"
        self.board.settings = {"color": "blue"}
        self.board.save(update_fields=["description", "settings"])

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(response.data["name"], "Updated Board")
        self.assertEqual(
            response.data["description"],
            "Original description",
        )
        self.assertEqual(
            response.data["settings"],
            {"color": "blue"},
        )

    def test_multiple_fields_can_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {
                "name": "Updated Board",
                "slug": "updated-board",
                "description": "Updated description",
                "settings": {"color": "green"},
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(response.data["name"], "Updated Board")
        self.assertEqual(response.data["slug"], "updated-board")
        self.assertEqual(
            response.data["description"],
            "Updated description",
        )
        self.assertEqual(
            response.data["settings"],
            {"color": "green"},
        )

    # ------------------------------------------------------------------
    # PATCH parent and board state tests
    # ------------------------------------------------------------------

    def test_nonexistent_board_cannot_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/",
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_cannot_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        self.board.soft_delete()

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_cannot_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_prevents_board_update(self):
        self.client.force_authenticate(user=self.owner)

        self.workspace.soft_delete()

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_update_board(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_update_board(self):
        self.client.force_authenticate(user=self.owner)

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.patch(
            self.url,
            {"name": "Updated Board"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # DELETE permission tests
    # ------------------------------------------------------------------

    def test_owner_can_delete_board(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_workspace_admin_can_delete_board(self):
        admin = User.objects.create_user(
            email="board-detail-delete-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_member_cannot_delete_board(self):
        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_delete_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_organization_admin_without_workspace_admin_role_cannot_delete_board(self):
        admin = User.objects.create_user(
            email="board-detail-delete-org-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=admin,
            role=OrganizationRole.ADMIN,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=admin,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # DELETE state and parent access tests
    # ------------------------------------------------------------------

    def test_already_deleted_board_cannot_be_deleted_again(self):
        self.board.soft_delete()

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_cannot_be_deleted(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_prevents_board_deletion(self):
        self.client.force_authenticate(user=self.owner)
        self.workspace.soft_delete()

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_organization_prevents_board_deletion(self):
        self.client.force_authenticate(user=self.owner)
        self.organization.soft_delete()

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_delete_board(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_delete_board(self):
        self.client.force_authenticate(user=self.owner)

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # DELETE behavior tests
    # ------------------------------------------------------------------

    def test_deleted_board_is_excluded_from_active_queryset(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertFalse(
            Board.objects.filter(pk=self.board.pk).exists()
        )

        self.assertTrue(
            Board.all_objects.filter(
                pk=self.board.pk,
                deleted_at__isnull=False,
            ).exists()
        )


class BoardArchiveUnarchiveViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-archive-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="board-archive-member@example.com",
            password="TestPassword123!",
        )

        cls.admin = User.objects.create_user(
            email="board-archive-admin@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board Archive Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board Archive Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        join_organization(
            organization=cls.organization,
            user=cls.member,
        )

        join_workspace(
            workspace=cls.workspace,
            user=cls.member,
        )

        OrganizationMembership.objects.create(
            organization=cls.organization,
            user=cls.admin,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=cls.workspace,
            user=cls.admin,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )

        self.archive_url = (
            f"/api/boards/{self.board.pk}/archive/"
        )
        self.unarchive_url = (
            f"/api/boards/{self.board.pk}/unarchive/"
        )

        self.client.force_authenticate(user=self.owner)

    # ------------------------------------------------------------------
    # Archive permission tests
    # ------------------------------------------------------------------

    def test_owner_can_archive_board(self):
        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertTrue(response.data["is_archived"])

        self.board.refresh_from_db()
        self.assertTrue(self.board.is_archived)

    def test_workspace_admin_can_archive_board(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertTrue(response.data["is_archived"])

    def test_member_cannot_archive_board(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_archive_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_organization_admin_without_workspace_admin_role_cannot_archive_board(self):
        organization_admin = User.objects.create_user(
            email="board-archive-org-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=organization_admin,
            role=OrganizationRole.ADMIN,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=organization_admin,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=organization_admin)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Archive validation and state tests
    # ------------------------------------------------------------------

    def test_already_archived_board_cannot_be_archived_again(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_cannot_be_archived(self):
        response = self.client.post(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/archive/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_cannot_be_archived(self):
        self.board.soft_delete()

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_prevents_board_archiving(self):
        self.workspace.soft_delete()

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_archive_board(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_archive_board(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Unarchive permission tests
    # ------------------------------------------------------------------

    def test_owner_can_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertFalse(response.data["is_archived"])

        self.board.refresh_from_db()
        self.assertFalse(self.board.is_archived)

    def test_workspace_admin_can_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        self.client.force_authenticate(user=self.admin)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertFalse(response.data["is_archived"])

    def test_member_cannot_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        self.client.force_authenticate(user=self.member)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        self.client.force_authenticate(user=None)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    # ------------------------------------------------------------------
    # Unarchive validation and state tests
    # ------------------------------------------------------------------

    def test_active_board_cannot_be_unarchived(self):
        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_cannot_be_unarchived(self):
        response = self.client.post(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/unarchive/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_cannot_be_unarchived(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])
        self.board.soft_delete()

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_workspace_prevents_board_unarchiving(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])
        self.workspace.soft_delete()

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_unarchive_board(self):
        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


class BoardRestoreViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-restore-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="board-restore-member@example.com",
            password="TestPassword123!",
        )

        cls.admin = User.objects.create_user(
            email="board-restore-admin@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board Restore Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board Restore Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        join_organization(
            organization=cls.organization,
            user=cls.member,
        )

        join_workspace(
            workspace=cls.workspace,
            user=cls.member,
        )

        OrganizationMembership.objects.create(
            organization=cls.organization,
            user=cls.admin,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=cls.workspace,
            user=cls.admin,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )
        self.board.soft_delete()

        self.url = f"/api/boards/{self.board.pk}/restore/"
        self.client.force_authenticate(user=self.owner)

    # ------------------------------------------------------------------
    # Permission tests
    # ------------------------------------------------------------------

    def test_owner_can_restore_board(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.board.refresh_from_db()
        self.assertIsNone(self.board.deleted_at)
        self.assertEqual(response.data["id"], str(self.board.pk))

    def test_workspace_admin_can_restore_board(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.board.refresh_from_db()
        self.assertIsNone(self.board.deleted_at)

    def test_member_cannot_restore_board(self):
        self.client.force_authenticate(user=self.member)

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_unauthenticated_user_cannot_restore_board(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_organization_admin_without_workspace_admin_role_cannot_restore_board(self):
        organization_admin = User.objects.create_user(
            email="board-restore-org-admin@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=organization_admin,
            role=OrganizationRole.ADMIN,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=organization_admin,
            role=WorkspaceRole.MEMBER,
            status=WorkspaceMembershipStatus.ACTIVE,
        )

        self.client.force_authenticate(user=organization_admin)

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # State and existence tests
    # ------------------------------------------------------------------

    def test_active_board_cannot_be_restored(self):
        self.board.restore()

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_cannot_be_restored(self):
        response = self.client.post(
            "/api/boards/"
            "00000000-0000-0000-0000-000000000000/restore/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Parent access tests
    # ------------------------------------------------------------------

    def test_deleted_workspace_prevents_board_restoration(self):
        self.workspace.soft_delete()

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_deleted_organization_prevents_board_restoration(self):
        self.organization.soft_delete()

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_suspended_workspace_member_cannot_restore_board(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    def test_suspended_organization_member_cannot_restore_board(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board.refresh_from_db()
        self.assertIsNotNone(self.board.deleted_at)

    # ------------------------------------------------------------------
    # Restore behavior tests
    # ------------------------------------------------------------------

    def test_restored_board_is_available_in_active_queryset(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.assertTrue(
            Board.objects.filter(pk=self.board.pk).exists()
        )

        self.assertFalse(
            Board.all_objects.filter(
                pk=self.board.pk,
                deleted_at__isnull=False,
            ).exists()
        )
