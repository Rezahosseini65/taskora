from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.organizations.models import (
    MembershipPolicy,
    OrganizationMembership,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationRole,
)
from apps.users.models import User
from apps.workspaces.models import (
    WorkspaceRole,
    WorkspaceMembership,
    MembershipStatus as WorkspaceMembershipStatus,
)
from apps.workspaces.services import create_workspace


class WorkspaceMembersViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-members-perf-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Workspace Members Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Workspace Members Performance Workspace",
            created_by=cls.owner,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)

    def _create_members(self, count, prefix, start_index=0):
        users = []

        for index in range(start_index, start_index + count):
            user = User.objects.create_user(
                email=f"{prefix}-member-{index}@example.com",
                password="TestPassword123!",
            )

            # create_workspace creates the initial owner membership.
            if user.pk != self.owner.pk:
                from apps.organizations.models import (
                    OrganizationMembership,
                    MembershipStatus as OrganizationMembershipStatus,
                    OrganizationRole,
                )

                OrganizationMembership.objects.create(
                    organization=self.organization,
                    user=user,
                    role=OrganizationRole.MEMBER,
                    status=OrganizationMembershipStatus.ACTIVE,
                )

                from apps.workspaces.models import (
                    WorkspaceMembership,
                    MembershipStatus as WorkspaceMembershipStatus,
                )

                WorkspaceMembership.objects.create(
                    workspace=self.workspace,
                    user=user,
                    role=WorkspaceRole.MEMBER,
                    status=WorkspaceMembershipStatus.ACTIVE,
                )

            users.append(user)

        return users

    def _members_url(self):
        return f"/api/workspaces/{self.workspace.pk}/members/"

    def _measure_request(self, url):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.get(url)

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
            f"\nWorkspaceMembersView {label} performance"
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

    def test_members_query_count_does_not_grow_with_member_count(self):
        query_counts = {}

        # First measurement: exactly 1 active workspace member.
        self._create_members(
            count=0,
            prefix="GET",
        )

        # The workspace owner is the only active member.
        _, queries, elapsed = self._measure_request(
            url=self._members_url(),
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "GET with 1 member",
            queries,
            elapsed,
        )

        # Second measurement: exactly 20 active workspace members.
        self._create_members(
            count=19,
            prefix="GET",
        )

        _, queries, elapsed = self._measure_request(
            url=self._members_url(),
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "GET with 20 members",
            queries,
            elapsed,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            "GET Workspace Members",
        )

    def _create_organization_member(self, email):
        user = User.objects.create_user(
            email=email,
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        return user

    def _measure_add_member_request(self, user):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.post(
                self._members_url(),
                {"user_id": str(user.pk)},
                format="json",
            )

            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
            getattr(response, "data", None),
        )

        return response, queries, elapsed

    def test_add_member_query_count_does_not_grow_with_member_count(self):
        query_counts = {}

        # First measurement: exactly 1 active workspace member.
        target_user = self._create_organization_member(
            "POST-perf-target-1@example.com",
        )

        _, queries, elapsed = self._measure_add_member_request(
            target_user,
        )

        query_counts[1] = len(queries)

        self._print_queries(
            "POST with 1 existing member",
            queries,
            elapsed,
        )

        # Create 19 additional active workspace members.
        self._create_members(
            count=19,
            prefix="POST",
        )

        # The next target belongs to the organization,
        # but not to the workspace yet.
        target_user = self._create_organization_member(
            "POST-perf-target-20@example.com",
        )

        _, queries, elapsed = self._measure_add_member_request(
            target_user,
        )

        query_counts[20] = len(queries)

        self._print_queries(
            "POST with 20 existing members",
            queries,
            elapsed,
        )

        self._assert_query_counts_are_equal(
            query_counts,
            "POST Add Workspace Member",
        )