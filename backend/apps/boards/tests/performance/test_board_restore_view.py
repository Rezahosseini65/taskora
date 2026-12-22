from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.boards.services import create_board
from apps.users.models import User


class BoardRestoreViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-restore-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board Restore Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board Restore Performance Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_boards(self, count, prefix):
        boards = []

        for index in range(count):
            board = create_board(
                workspace=self.workspace,
                name=f"{prefix} {count} Performance Board {index}",
                created_by=self.owner,
            )

            board.soft_delete()
            boards.append(board)

        return boards

    def _measure_request(self, url):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.post(url)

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
            f"\nBoardRestoreView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_restore_query_count_does_not_grow_with_board_count(self):
        query_counts = {}

        for board_count in (1, 20):
            boards = self._create_boards(
                count=board_count,
                prefix="RESTORE",
            )

            target_board = boards[0]
            url = f"/api/boards/{target_board.pk}/restore/"

            response, queries, elapsed = self._measure_request(url)

            query_counts[board_count] = len(queries)

            self.assertEqual(
                response.data["id"],
                str(target_board.pk),
            )

            target_board.refresh_from_db()
            self.assertIsNone(target_board.deleted_at)

            self._print_queries(
                f"RESTORE with {board_count} boards",
                queries,
                elapsed,
            )

        print("\nRESTORE query count by board count:")
        for board_count, query_count in query_counts.items():
            print(f"{board_count} boards: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible unnecessary query growth: RESTORE query count "
                f"increased with board count: {query_counts}"
            ),
        )
