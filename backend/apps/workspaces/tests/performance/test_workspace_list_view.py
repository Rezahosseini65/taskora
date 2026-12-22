from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.users.models import User


class WorkspaceListCreateViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-list-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Workspace List Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_workspaces(self, count, prefix, start_index=0):
        for index in range(start_index, start_index + count):
            create_workspace(
                organization=self.organization,
                name=f"{prefix} Performance Workspace {index}",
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
            (
                status.HTTP_200_OK
                if method == "GET"
                else status.HTTP_201_CREATED
            ),
            response.data,
        )

        return response, queries, elapsed

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nWorkspaceListCreateView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_list_query_count_does_not_grow_with_workspace_count(self):
        query_counts = {}

        url = (
            f"/api/workspaces/organizations/"
            f"{self.organization.pk}/"
        )

        # First measurement: exactly 1 workspace.
        self._create_workspaces(
            count=1,
            prefix="GET",
            start_index=0,
        )

        cache.clear()

        _, queries, elapsed = self._measure_request(
            method="GET",
            url=url,
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "GET with 1 workspace",
            queries,
            elapsed,
        )

        # Second measurement: exactly 20 workspaces.
        self._create_workspaces(
            count=19,
            prefix="GET",
            start_index=1,
        )

        # Ensure both measurements use a cold cache.
        cache.clear()

        _, queries, elapsed = self._measure_request(
            method="GET",
            url=url,
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "GET with 20 workspaces",
            queries,
            elapsed,
        )

        print("\nGET query count by workspace count:")
        for workspace_count, query_count in query_counts.items():
            print(f"{workspace_count} workspaces: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible N+1 query problem: GET query count increased "
                f"with workspace count: {query_counts}"
            ),
        )

    def test_create_query_count_does_not_grow_with_workspace_count(self):
        query_counts = {}

        url = (
            f"/api/workspaces/organizations/"
            f"{self.organization.pk}/"
        )

        # First measurement: 1 existing workspace.
        self._create_workspaces(
            count=1,
            prefix="POST",
            start_index=0,
        )

        payload = {
            "name": "New Performance Workspace 1",
        }

        _, queries, elapsed = self._measure_request(
            method="POST",
            url=url,
            payload=payload,
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "POST with 1 existing workspace",
            queries,
            elapsed,
        )

        # Add 19 more: now there are exactly 20 existing workspaces.
        self._create_workspaces(
            count=19,
            prefix="POST",
            start_index=1,
        )

        payload = {
            "name": "New Performance Workspace 20",
        }

        _, queries, elapsed = self._measure_request(
            method="POST",
            url=url,
            payload=payload,
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "POST with 20 existing workspaces",
            queries,
            elapsed,
        )

        print("\nPOST query count by existing workspace count:")
        for workspace_count, query_count in query_counts.items():
            print(
                f"{workspace_count} existing workspaces: "
                f"{query_count} queries"
            )

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible unnecessary query growth: POST query count "
                "increased with existing workspace count: "
                f"{query_counts}"
            ),
        )
