from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.boardlists.cache import build_board_list_cache_key
from apps.boardlists.services import create_board_list
from apps.boards.services import create_board
from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization, join_organization
from apps.users.models import User
from apps.workspaces.services import create_workspace, join_workspace


class BoardListListViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="boardlist-list-perf-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="boardlist-list-perf-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="BoardList List Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="BoardList List Performance Workspace",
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

        self.url = f"/api/boardlists/boards/{self.board.pk}/"

        self.client.force_authenticate(user=self.member)

    def _create_board_lists(self, count):
        return [
            create_board_list(
                board=self.board,
                actor=self.owner,
                name=f"Performance list {index}",
            )
            for index in range(count)
        ]

    def _measure_list(self):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.get(self.url)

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
            f"\nBoardListListView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_list_cache_hit_uses_fewer_queries_than_cache_miss(self):
        cache_key = build_board_list_cache_key(
            board_id=self.board.pk,
            user_id=self.member.pk,
            organization_id=self.organization.pk,
            workspace_id=self.workspace.pk,
        )

        cache.delete(cache_key)

        _, miss_queries, miss_elapsed = self._measure_list()

        self.assertIsNotNone(cache.get(cache_key))

        _, hit_queries, hit_elapsed = self._measure_list()

        self._print_queries(
            "cache miss",
            miss_queries,
            miss_elapsed,
        )
        self._print_queries(
            "cache hit",
            hit_queries,
            hit_elapsed,
        )

        print("\nCache query comparison:")
        print(f"Cache miss: {len(miss_queries)} queries")
        print(f"Cache hit: {len(hit_queries)} queries")

        self.assertLess(
            len(hit_queries),
            len(miss_queries),
            msg=(
                "Cache hit should execute fewer queries than cache miss."
            ),
        )

    def test_list_query_count_does_not_grow_with_board_list_count(self):
        query_counts = {}

        for list_count in (1, 20):
            if list_count == 20:
                self._create_board_lists(19)

            cache.clear()

            response, queries, elapsed = self._measure_list()

            self.assertEqual(len(response.data), list_count + 2)

            query_counts[list_count] = len(queries)

            self._print_queries(
                f"with {list_count + 2} board lists",
                queries,
                elapsed,
            )

        print("\nBoardList query count by list count:")
        for list_count, query_count in query_counts.items():
            print(f"{list_count + 2} lists: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible N+1 query problem: query count increased "
                f"with board list count: {query_counts}"
            ),
        )


    def _measure_create(self, name):
        self.client.force_authenticate(user=self.owner)

        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.post(
                self.url,
                {"name": name},
                format="json",
            )

            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            response.data,
        )

        return response, queries, elapsed

    def test_create_board_list_query_count(self):
        _, queries, elapsed = self._measure_create(
            "Performance create"
        )

        self._print_queries(
            "create",
            queries,
            elapsed,
        )

        print(f"Create query count: {len(queries)}")


    def test_create_query_count_does_not_grow_with_board_list_count(self):
        query_counts = {}

        for list_count in (3, 22):
            if list_count == 22:
                self._create_board_lists(19)

            self.client.force_authenticate(user=self.owner)

            cache.clear()

            with CaptureQueriesContext(connection) as queries:
                response = self.client.post(
                    self.url,
                    {"name": f"Performance create {list_count}"},
                    format="json",
                )

            self.assertEqual(
                response.status_code,
                status.HTTP_201_CREATED,
                response.data,
            )

            query_counts[list_count] = len(queries)

            self._print_queries(
                f"create with {list_count + 1} board lists",
                queries,
                0,
            )

        print("\nCreate query count comparison:")
        for list_count, query_count in query_counts.items():
            print(f"{list_count + 1} lists: {query_count} queries")

        self.assertEqual(
            query_counts[3],
            query_counts[22],
            msg=(
                "Create query count should not grow with board list count: "
                f"{query_counts}"
            ),
        )
