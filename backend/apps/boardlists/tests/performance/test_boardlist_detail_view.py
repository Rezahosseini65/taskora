from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.boards.services import create_board
from apps.boardlists.services import create_board_list
from apps.users.models import User


class BoardListDetailViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="boardlist-detail-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="BoardList Detail Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="BoardList Detail Performance Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_board(self, name):
        return create_board(
            workspace=self.workspace,
            name=name,
            created_by=self.owner,
        )

    def _create_board_lists(self, board, count):
        for index in range(count):
            create_board_list(
                board=board,
                actor=self.owner,
                name=f"Additional list {index}",
            )

    def _measure_update(self, board_list):
        url = f"/api/boardlists/{board_list.pk}/"

        payload = {
            "description": "Updated performance description",
            "settings": {
                "color": "blue",
                "display": "compact",
            },
        }

        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.patch(
                url,
                payload,
                format="json",
            )

            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        return response, queries, elapsed

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nBoardListDetailView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_update_query_count_does_not_grow_with_board_list_count(self):
        query_counts = {}

        for list_count in (3, 23):
            board = self._create_board(
                name=f"Board with {list_count} lists",
            )

            if list_count > 3:
                self._create_board_lists(
                    board=board,
                    count=list_count - 3,
                )

            board_list = board.lists.get(position=1)

            _, queries, elapsed = self._measure_update(board_list)

            query_counts[list_count] = len(queries)

            self._print_queries(
                f"with {list_count} board lists",
                queries,
                elapsed,
            )

        print("\nUpdate query count by board list count:")
        for list_count, query_count in query_counts.items():
            print(f"{list_count} lists: {query_count} queries")

        self.assertEqual(
            query_counts[3],
            query_counts[23],
            msg=(
                "Possible unnecessary query growth: query count increased "
                f"with board list count: {query_counts}"
            ),
        )

    def test_update_query_count_does_not_grow_with_board_count(self):
        query_counts = {}

        for board_count in (1, 20):
            boards = [
                self._create_board(
                    name=f"Board {board_count}-{index}",
                )
                for index in range(board_count)
            ]

            board_list = boards[0].lists.get(position=1)

            _, queries, elapsed = self._measure_update(board_list)

            query_counts[board_count] = len(queries)

            self._print_queries(
                f"with {board_count} boards in workspace",
                queries,
                elapsed,
            )

        print("\nUpdate query count by board count:")
        for board_count, query_count in query_counts.items():
            print(f"{board_count} boards: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible unnecessary query growth: query count increased "
                f"with board count: {query_counts}"
            ),
        )
