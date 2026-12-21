from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.core.cache import cache

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.boards.services import create_board
from apps.users.models import User


class BoardListCreateViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-list-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Board List Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board List Performance Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_boards(self, count, prefix):
        for index in range(count):
            create_board(
                workspace=self.workspace,
                name=f"{prefix} {count} Performance Board {index}",
                created_by=self.owner,
            )
            
    def _measure_request(self, method, url, payload=None):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            if method == "GET":
                response = self.client.get(url)
            else:
                response = self.client.post(
                    url,
                    payload,
                    format="json",
                )

            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK if method == "GET" else status.HTTP_201_CREATED,
            response.data,
        )

        return response, queries, elapsed

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nBoardListCreateView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_list_query_count_does_not_grow_with_board_count(self):
        query_counts = {}

        url = f"/api/boards/workspaces/{self.workspace.pk}/"

        for board_count in (1, 20):
            self._create_boards(
                count=board_count,
                prefix="GET",
            )

            # Ensure both measurements use a cold cache.
            cache.clear()
            
            _, queries, elapsed = self._measure_request(
                method="GET",
                url=url,
            )

            query_counts[board_count] = len(queries)

            self._print_queries(
                f"GET with {board_count} boards",
                queries,
                elapsed,
            )

        print("\nGET query count by board count:")
        for board_count, query_count in query_counts.items():
            print(f"{board_count} boards: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible N+1 query problem: GET query count increased "
                f"with board count: {query_counts}"
            ),
        )

    def test_create_query_count_does_not_grow_with_board_count(self):
        query_counts = {}

        url = f"/api/boards/workspaces/{self.workspace.pk}/"

        for board_count in (1, 20):
            self._create_boards(
                count=board_count,
                prefix="POST",
            )

            payload = {
                "name": f"New Performance Board {board_count}",
            }

            _, queries, elapsed = self._measure_request(
                method="POST",
                url=url,
                payload=payload,
            )

            query_counts[board_count] = len(queries)

            self._print_queries(
                f"POST with {board_count} existing boards",
                queries,
                elapsed,
            )

        print("\nPOST query count by existing board count:")
        for board_count, query_count in query_counts.items():
            print(f"{board_count} existing boards: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible unnecessary query growth: POST query count "
                f"increased with existing board count: {query_counts}"
            ),
        )
