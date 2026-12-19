from unittest.mock import patch

from django.core.cache import cache

from rest_framework import status
from rest_framework.test import APITestCase

from apps.boards.services import create_board
from apps.boardlists.cache import build_board_list_cache_key
from apps.boardlists.models import BoardList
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


class BoardListListViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="boardlist-api-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="boardlist-api-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="BoardList API Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="BoardList API Workspace",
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

        self.url = f"/api/boardlists/boards/{self.board.pk}/"

        self.board_list = self.board.lists.get(position=1)
        self.update_url = f"/api/boardlists/{self.board_list.pk}/"
        self.reorder_url = (
            f"/api/boardlists/boards/{self.board.pk}/reorder/"
        )
        self.archive_url = (
            f"/api/boardlists/{self.board_list.pk}/archive/"
        )
        self.unarchive_url = (
            f"/api/boardlists/{self.board_list.pk}/unarchive/"
        )
        self.restore_url = (
            f"/api/boardlists/{self.board_list.pk}/restore/"
        )

        self.client.force_authenticate(user=self.member)

    # ------------------------------------------------------------------
    # GET tests
    # ------------------------------------------------------------------

    def test_authenticated_member_can_list_board_lists(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 3)
        self.assertEqual(
            [item["position"] for item in response.data],
            [1, 2, 3],
        )

    def test_unauthenticated_user_cannot_list_board_lists(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_inactive_workspace_member_cannot_list_board_lists(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_inactive_organization_member_cannot_list_board_lists(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_returns_bad_request(self):
        response = self.client.get(
            "/api/boardlists/boards/00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_lists_are_included_in_response(self):
        board_list = self.board.lists.get(position=1)
        board_list.is_archived = True
        board_list.save(update_fields=["is_archived", "updated_at"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 3)
        self.assertTrue(response.data[0]["is_archived"])

    def test_deleted_board_lists_are_excluded_from_response(self):
        board_list = self.board.lists.get(position=1)
        board_list.soft_delete()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

        returned_ids = {item["id"] for item in response.data}
        self.assertNotIn(str(board_list.pk), returned_ids)

    def test_board_lists_are_returned_in_position_order(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["position"] for item in response.data],
            [1, 2, 3],
        )

    # ------------------------------------------------------------------
    # GET cache tests
    # ------------------------------------------------------------------

    def test_first_request_caches_board_lists(self):
        cache.clear()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.member.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        cached_data = cache.get(cache_key)

        self.assertIsNotNone(cached_data)
        self.assertEqual(len(cached_data), 3)

    def test_second_request_uses_cached_board_lists(self):
        cache.clear()

        first_response = self.client.get(self.url)

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )

        with patch(
            "apps.boardlists.views.BoardListReadSerializer"
        ) as serializer_mock:
            second_response = self.client.get(self.url)

        self.assertEqual(
            second_response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            second_response.data,
            first_response.data,
        )
        serializer_mock.assert_not_called()

    def test_inactive_member_cannot_access_cached_board_lists(self):
        cache.clear()

        first_response = self.client.get(self.url)

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        second_response = self.client.get(self.url)

        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # POST permission tests
    # ------------------------------------------------------------------

    def test_owner_can_create_board_list(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {
                "name": "Review",
                "description": "Tasks under review",
                "settings": {"color": "yellow"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], "Review")
        self.assertEqual(
            response.data["description"],
            "Tasks under review",
        )
        self.assertEqual(
            response.data["settings"],
            {"color": "yellow"},
        )
        self.assertEqual(response.data["position"], 4)

    def test_admin_can_create_board_list(self):
        admin = User.objects.create_user(
            email="admin-create@example.com",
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
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], "Review")

    def test_member_cannot_create_board_list(self):
        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_create_board_list(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            {"name": "Review"},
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

    def test_duplicate_name_is_rejected_case_insensitively(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "to do"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_position_is_assigned_automatically(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["position"], 4)

    def test_optional_fields_use_default_values(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["description"], "")
        self.assertEqual(response.data["settings"], {})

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

    # ------------------------------------------------------------------
    # POST parent access tests
    # ------------------------------------------------------------------

    def test_archived_board_cannot_accept_new_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_create_board_list(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_create_board_list(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.post(
            self.url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # UPDATE tests
    # ------------------------------------------------------------------

    def test_owner_can_update_board_list(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "Backlog")


    def test_admin_can_update_board_list(self):
        admin = User.objects.create_user(
            email="admin-update@example.com",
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
            self.update_url,
            {"name": "Review"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "Review")


    def test_member_cannot_update_board_list(self):
        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_unauthenticated_user_cannot_update_board_list(self):
        self.client.force_authenticate(user=None)

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_empty_name_is_rejected_on_update(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.update_url,
            {"name": "   "},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)


    def test_duplicate_name_is_rejected_case_insensitively(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.update_url,
            {"name": "in progress"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("name", response.data)


    def test_empty_update_request_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.update_url,
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_name_longer_than_max_length_is_rejected_on_update(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.update_url,
            {"name": "A" * 161},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_list_cannot_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(update_fields=["is_archived", "updated_at"])

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_deleted_board_list_cannot_be_updated(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_archived_board_cannot_accept_board_list_updates(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_suspended_workspace_member_cannot_update_board_list(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.patch(
            self.update_url,
            {"name": "Backlog"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_update_board_list_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        # Populate cache.
        get_response = self.client.get(self.url)
        self.assertEqual(get_response.status_code, status.HTTP_200_OK)

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertIsNotNone(cache.get(old_cache_key))

        # Update board list.
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self.update_url,
                {"name": "Updated List"},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Versioned cache key must change.
        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))

    # ------------------------------------------------------------------
    # REORDER tests
    # ------------------------------------------------------------------

    def test_owner_can_reorder_board_lists(self):
        self.client.force_authenticate(user=self.owner)

        board_lists = list(
            self.board.lists.order_by("position")
        )

        ordered_ids = [
            str(board_lists[2].pk),
            str(board_lists[0].pk),
            str(board_lists[1].pk),
        ]

        response = self.client.post(
            self.reorder_url,
            {"ordered_list_ids": ordered_ids},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.assertEqual(
            [item["id"] for item in response.data],
            ordered_ids,
        )

        self.assertEqual(
            [item["position"] for item in response.data],
            [1, 2, 3],
        )

    def test_admin_can_reorder_board_lists(self):
        admin = User.objects.create_user(
            email="admin-reorder@example.com",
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

        board_lists = list(
            self.board.lists.order_by("position")
        )

        ordered_ids = [
            str(board_lists[1].pk),
            str(board_lists[2].pk),
            str(board_lists[0].pk),
        ]

        response = self.client.post(
            self.reorder_url,
            {"ordered_list_ids": ordered_ids},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

    def test_member_cannot_reorder_board_lists(self):
        board_lists = list(
            self.board.lists.order_by("position")
        )

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in board_lists
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_reorder_board_lists(self):
        self.client.force_authenticate(user=None)

        board_lists = list(
            self.board.lists.order_by("position")
        )

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in board_lists
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_empty_ordered_list_ids_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.reorder_url,
            {"ordered_list_ids": []},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_duplicate_board_list_ids_are_rejected(self):
        self.client.force_authenticate(user=self.owner)

        board_lists = list(self.board.lists.order_by("position"))
        first_id = str(board_lists[0].pk)

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    first_id,
                    first_id,
                    str(board_lists[2].pk),
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_incomplete_board_list_ids_are_rejected(self):
        self.client.force_authenticate(user=self.owner)

        board_lists = list(self.board.lists.order_by("position"))

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(board_lists[0].pk),
                    str(board_lists[1].pk),
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_board_list_from_another_board_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        another_board = create_board(
            workspace=self.workspace,
            name="Another Board",
            created_by=self.owner,
        )

        another_board_list = another_board.lists.get(position=1)
        board_lists = list(self.board.lists.order_by("position"))

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(board_lists[0].pk),
                    str(board_lists[1].pk),
                    str(another_board_list.pk),
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_list_id_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        deleted_board_list = self.board.lists.get(position=1)
        deleted_board_list.soft_delete()

        remaining_lists = list(
            self.board.lists.order_by("position")
        )

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in remaining_lists
                ] + [str(deleted_board_list.pk)]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_invalid_uuid_is_rejected(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    "invalid-uuid",
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_cannot_reorder_board_lists(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        board_lists = list(self.board.lists.order_by("position"))

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in reversed(board_lists)
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_reorder_board_lists(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        board_lists = list(self.board.lists.order_by("position"))

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in reversed(board_lists)
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_reorder_board_lists(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        board_lists = list(self.board.lists.order_by("position"))

        response = self.client.post(
            self.reorder_url,
            {
                "ordered_list_ids": [
                    str(item.pk) for item in reversed(board_lists)
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_reorder_board_lists_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        # Populate cache.
        get_response = self.client.get(self.url)

        self.assertEqual(
            get_response.status_code,
            status.HTTP_200_OK,
        )
        self.assertIsNotNone(cache.get(old_cache_key))

        board_lists = list(
            self.board.lists.order_by("position")
        )

        ordered_ids = [
            str(item.pk) for item in reversed(board_lists)
        ]

        # Reorder and execute on_commit callbacks.
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.reorder_url,
                {"ordered_list_ids": ordered_ids},
                format="json",
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))

    # ------------------------------------------------------------------
    # DELETE tests
    # ------------------------------------------------------------------

    def test_owner_can_delete_board_list(self):
        BoardList.objects.create(
            board=self.board,
            name="Review",
            position=4,
        )

        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.update_url)

        self.assertEqual(response.status_code, 204)

        deleted_board_list = BoardList.all_objects.get(
            pk=self.board_list.pk
        )
        self.assertIsNotNone(deleted_board_list.deleted_at)

    def test_admin_can_delete_board_list(self):
        BoardList.objects.create(
            board=self.board,
            name="Review",
            position=4,
        )

        admin = User.objects.create_user(
            email="admin-delete@example.com",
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

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

    def test_member_cannot_delete_board_list(self):
        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_delete_board_list(self):
        self.client.force_authenticate(user=None)

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_deleted_board_list_cannot_be_deleted_again(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_nonexistent_board_list_cannot_be_deleted(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(
            "/api/boardlists/00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_list_can_be_deleted(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

    def test_board_must_retain_at_least_three_non_archived_lists(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertIsNone(
            self.board_list.deleted_at
        )

    def test_deleting_archived_list_does_not_reduce_active_list_count(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

    def test_suspended_workspace_member_cannot_delete_board_list(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_delete_board_list(self):
        self.client.force_authenticate(user=self.owner)

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_cannot_delete_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_delete_board_list_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        # Archive one list first, so deleting it does not violate
        # the minimum non-archived list count.
        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        # Populate cache.
        get_response = self.client.get(self.url)

        self.assertEqual(
            get_response.status_code,
            status.HTTP_200_OK,
        )

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertIsNotNone(cache.get(old_cache_key))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self.update_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))

    # ------------------------------------------------------------------
    # ARCHIVE tests
    # ------------------------------------------------------------------

    def test_owner_can_archive_board_list(self):
        BoardList.objects.create(
            board=self.board,
            name="Review",
            position=4,
        )

        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertTrue(response.data["is_archived"])

        self.board_list.refresh_from_db()
        self.assertTrue(self.board_list.is_archived)

    def test_admin_can_archive_board_list(self):
        BoardList.objects.create(
            board=self.board,
            name="Review",
            position=4,
        )

        admin = User.objects.create_user(
            email="admin-archive@example.com",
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

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )
        self.assertTrue(response.data["is_archived"])

    def test_member_cannot_archive_board_list(self):
        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_archive_board_list(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_already_archived_board_list_cannot_be_archived_again(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_board_must_retain_at_least_three_non_archived_lists(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.board_list.refresh_from_db()
        self.assertFalse(self.board_list.is_archived)

    def test_deleted_board_list_cannot_be_archived(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_cannot_archive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_archive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_archive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archive_board_list_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        BoardList.objects.create(
            board=self.board,
            name="Review",
            position=4,
        )

        get_response = self.client.get(self.url)

        self.assertEqual(
            get_response.status_code,
            status.HTTP_200_OK,
        )

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertIsNotNone(cache.get(old_cache_key))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.archive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))

    # ------------------------------------------------------------------
    # UNARCHIVE tests
    # ------------------------------------------------------------------

    def test_owner_can_unarchive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertFalse(response.data["is_archived"])

        self.board_list.refresh_from_db()
        self.assertFalse(self.board_list.is_archived)

    def test_admin_can_unarchive_board_list(self):
        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        admin = User.objects.create_user(
            email="admin-unarchive@example.com",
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

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertFalse(response.data["is_archived"])

    def test_member_cannot_unarchive_board_list(self):
        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unauthenticated_user_cannot_unarchive_board_list(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_not_archived_board_list_cannot_be_unarchived(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_deleted_board_list_cannot_be_unarchived(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )
        self.board_list.soft_delete()

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_archived_board_cannot_unarchive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_workspace_member_cannot_unarchive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_suspended_organization_member_cannot_unarchive_board_list(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_unarchive_does_not_require_three_non_archived_lists(self):
        self.client.force_authenticate(user=self.owner)

        board_lists = list(
            self.board.lists.order_by("position")
        )

        for board_list in board_lists:
            board_list.is_archived = True
            board_list.save(
                update_fields=["is_archived", "updated_at"]
            )

        response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertFalse(response.data["is_archived"])

        self.assertEqual(
            self.board.lists.filter(is_archived=False).count(),
            1,
        )

    def test_unarchive_board_list_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )

        # Populate cache.
        get_response = self.client.get(self.url)

        self.assertEqual(
            get_response.status_code,
            status.HTTP_200_OK,
        )

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertIsNotNone(cache.get(old_cache_key))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.unarchive_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))


    # ------------------------------------------------------------------
    # RESTORE tests
    # ------------------------------------------------------------------

    def test_owner_can_restore_board_list(self):
        self.client.force_authenticate(user=self.owner)
        self.board_list.soft_delete()

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.board_list.refresh_from_db()

        self.assertIsNone(self.board_list.deleted_at)
        self.assertTrue(
            BoardList.objects.filter(pk=self.board_list.pk).exists()
        )

    def test_admin_can_restore_board_list(self):
        self.board_list.soft_delete()

        admin = User.objects.create_user(
            email="admin-restore@example.com",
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

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )


    def test_member_cannot_restore_board_list(self):
        self.board_list.soft_delete()

        self.client.force_authenticate(user=self.member)

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_unauthenticated_user_cannot_restore_board_list(self):
        self.client.force_authenticate(user=None)

        self.board_list.soft_delete()

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )


    def test_active_board_list_cannot_be_restored(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_deleted_board_list_cannot_be_restored_when_board_is_archived(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_deleted_board_list_cannot_be_restored_when_workspace_membership_is_suspended(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_deleted_board_list_cannot_be_restored_when_organization_membership_is_suspended(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )


    def test_restore_preserves_archived_status(self):
        self.client.force_authenticate(user=self.owner)

        self.board_list.is_archived = True
        self.board_list.save(
            update_fields=["is_archived", "updated_at"]
        )
        self.board_list.soft_delete()

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertTrue(response.data["is_archived"])


    def test_restore_preserves_original_position(self):
        self.client.force_authenticate(user=self.owner)

        original_position = self.board_list.position
        self.board_list.soft_delete()

        response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )
        self.assertEqual(
            response.data["position"],
            original_position,
        )


    def test_restore_invalidates_cached_collection(self):
        cache.clear()
        self.client.force_authenticate(user=self.owner)

        self.board_list.soft_delete()

        get_response = self.client.get(self.url)

        self.assertEqual(
            get_response.status_code,
            status.HTTP_200_OK,
        )

        old_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertIsNotNone(cache.get(old_cache_key))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.restore_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        new_cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.owner.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        self.assertNotEqual(old_cache_key, new_cache_key)
        self.assertIsNone(cache.get(new_cache_key))
