
from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy, MembershipStatus
from apps.organizations.services import create_organization
from apps.users.models import User
from apps.workspaces.models import WorkspaceMembership, WorkspaceRole
from apps.workspaces.services import create_workspace


class WorkspaceMemberRoleUpdateViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-role-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Workspace Role Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_workspace_with_members(
        self,
        count,
        prefix,
        initial_role=WorkspaceRole.MEMBER,
    ):
        workspace = create_workspace(
            organization=self.organization,
            name=f"{prefix} Performance Workspace",
            created_by=self.owner,
        )

        members = []

        for index in range(count):
            user = User.objects.create_user(
                email=f"{prefix.lower()}-member-{index}@example.com",
                password="TestPassword123!",
            )

            membership = WorkspaceMembership.objects.create(
                workspace=workspace,
                user=user,
                role=initial_role,
                status=MembershipStatus.ACTIVE,
            )

            members.append((user, membership))

        return workspace, members

    def _role_update_url(self, workspace, user):
        return (
            f"/api/workspaces/{workspace.pk}/"
            f"members/{user.pk}/role/"
        )

    def _measure_request(self, workspace, user, new_role):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.patch(
                self._role_update_url(workspace, user),
                {"role": new_role},
                format="json",
            )

            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            getattr(response, "data", None),
        )

        return response, queries, elapsed

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nWorkspaceMemberRoleUpdateView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def _assert_query_counts_are_equal(self, query_counts, operation):
        print(f"\n{operation} query count by member count:")

        for member_count, query_count in query_counts.items():
            print(f"{member_count} members: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                f"Possible unnecessary query growth in {operation}: "
                f"query count increased with member count: {query_counts}"
            ),
        )

    def _run_measurement(
        self,
        member_count,
        prefix,
        initial_role,
        new_role,
    ):
        workspace, members = self._create_workspace_with_members(
            count=member_count,
            prefix=prefix,
            initial_role=initial_role,
        )

        target_user, _ = members[-1]

        cache.clear()

        _, queries, elapsed = self._measure_request(
            workspace=workspace,
            user=target_user,
            new_role=new_role,
        )

        self._print_queries(
            f"{initial_role} to {new_role} with {member_count} members",
            queries,
            elapsed,
        )

        return len(queries)

    def _assert_role_update_query_count(self, operation, initial_role, new_role):
        query_counts = {}

        query_counts[1] = self._run_measurement(
            member_count=1,
            prefix=f"{operation}-ONE",
            initial_role=initial_role,
            new_role=new_role,
        )

        query_counts[20] = self._run_measurement(
            member_count=20,
            prefix=f"{operation}-TWENTY",
            initial_role=initial_role,
            new_role=new_role,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            operation,
        )

    def test_promote_member_query_count_does_not_grow_with_member_count(self):
        self._assert_role_update_query_count(
            operation="Promote Workspace Member",
            initial_role=WorkspaceRole.MEMBER,
            new_role=WorkspaceRole.ADMIN,
        )

    def test_demote_admin_query_count_does_not_grow_with_member_count(self):
        self._assert_role_update_query_count(
            operation="Demote Workspace Admin",
            initial_role=WorkspaceRole.ADMIN,
            new_role=WorkspaceRole.MEMBER,
        )
