from unittest.mock import patch

from django.core.cache import cache

from rest_framework import status
from rest_framework.test import APITestCase

from apps.boards.services import create_board
from apps.boardlists.cache import build_board_list_cache_key
from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.organizations.services import create_organization, join_organization
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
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

        self.client.force_authenticate(user=self.member)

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

        self.assertIsNotNone(cache.get(cache_key))
        self.assertEqual(len(cache.get(cache_key)), 3)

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
