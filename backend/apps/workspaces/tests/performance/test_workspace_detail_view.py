from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.users.models import User
from apps.workspaces.services import create_workspace


class WorkspaceDetailViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-detail-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Workspace Detail Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_workspaces(self, count, prefix, start_index=0):
        workspaces = []

        for index in range(start_index, start_index + count):
            workspace = create_workspace(
                organization=self.organization,
                name=f"{prefix} Performance Workspace {index}",
                created_by=self.owner,
            )
            workspaces.append(workspace)

        return workspaces

    def _detail_url(self, workspace):
        return f"/api/workspaces/{workspace.pk}/"

    def _measure_request(self, method, url, payload=None):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            if method == "GET":
                response = self.client.get(url)

            elif method == "PATCH":
                response = self.client.patch(
                    url,
                    payload,
                    format="json",
                )

            elif method == "DELETE":
                response = self.client.delete(url)

            else:
                raise ValueError(f"Unsupported HTTP method: {method}")

            elapsed = perf_counter() - started_at

        expected_status = {
            "GET": status.HTTP_200_OK,
            "PATCH": status.HTTP_200_OK,
            "DELETE": status.HTTP_204_NO_CONTENT,
        }[method]

        self.assertEqual(
            response.status_code,
            expected_status,
            getattr(response, "data", None),
        )

        return response, queries, elapsed

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nWorkspaceDetailView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def _assert_query_counts_are_equal(self, query_counts, operation):
        print(f"\n{operation} query count by workspace count:")

        for workspace_count, query_count in query_counts.items():
            print(f"{workspace_count} workspaces: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                f"Possible unnecessary query growth in {operation}: "
                f"query count increased with workspace count: {query_counts}"
            ),
        )

    def test_detail_query_count_does_not_grow_with_workspace_count(self):
        query_counts = {}

        # First measurement: exactly 1 workspace.
        workspace = self._create_workspaces(
            count=1,
            prefix="GET",
            start_index=0,
        )[0]

        cache.clear()

        _, queries, elapsed = self._measure_request(
            method="GET",
            url=self._detail_url(workspace),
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

        cache.clear()

        _, queries, elapsed = self._measure_request(
            method="GET",
            url=self._detail_url(workspace),
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "GET with 20 workspaces",
            queries,
            elapsed,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            "GET Workspace Detail",
        )

    def test_update_query_count_does_not_grow_with_workspace_count(self):
        query_counts = {}

        # First measurement: exactly 1 workspace.
        workspace = self._create_workspaces(
            count=1,
            prefix="PATCH",
            start_index=0,
        )[0]

        payload = {
            "description": "Updated with one existing workspace",
        }

        _, queries, elapsed = self._measure_request(
            method="PATCH",
            url=self._detail_url(workspace),
            payload=payload,
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "PATCH with 1 workspace",
            queries,
            elapsed,
        )

        # Second measurement: exactly 20 workspaces.
        workspace = self._create_workspaces(
            count=19,
            prefix="PATCH",
            start_index=1,
        )[-1]

        payload = {
            "description": "Updated with twenty existing workspaces",
        }

        _, queries, elapsed = self._measure_request(
            method="PATCH",
            url=self._detail_url(workspace),
            payload=payload,
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "PATCH with 20 workspaces",
            queries,
            elapsed,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            "PATCH Workspace Detail",
        )

    def test_delete_query_count_does_not_grow_with_workspace_count(self):
        query_counts = {}

        # First measurement: exactly 1 workspace.
        workspace = self._create_workspaces(
            count=1,
            prefix="DELETE",
            start_index=0,
        )[0]

        _, queries, elapsed = self._measure_request(
            method="DELETE",
            url=self._detail_url(workspace),
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "DELETE with 1 workspace",
            queries,
            elapsed,
        )

        # Second measurement: exactly 20 workspaces.
        workspace = self._create_workspaces(
            count=19,
            prefix="DELETE",
            start_index=1,
        )[-1]

        _, queries, elapsed = self._measure_request(
            method="DELETE",
            url=self._detail_url(workspace),
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "DELETE with 20 workspaces",
            queries,
            elapsed,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            "DELETE Workspace Detail",
        )
