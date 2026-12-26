from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
    OrganizationRole,
)
from apps.organizations.services import create_organization
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.workspaces.services import create_workspace


class WorkspaceMemberStatusViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="workspace-status-owner@example.com",
            password="test-pass-123",
        )

        cls.organization = create_organization(
            name="Status Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )
        cls.workspace = create_workspace(
            organization=cls.organization,
            created_by=cls.owner,
            name="Status Performance Workspace",
        )

    def setUp(self):
        self.client.force_authenticate(user=self.owner)
        cache.clear()

    def _create_members(
        self,
        *,
        count,
        prefix,
        status,
        start_index=0,
    ):
        memberships = []

        for index in range(start_index, start_index + count):
            user = User.objects.create_user(
                email=f"{prefix}-perf-{index}@example.com",
                password="test-pass-123",
            )

            OrganizationMembership.objects.create(
                organization=self.organization,
                user=user,
                role=OrganizationRole.MEMBER,
                status=OrganizationMembershipStatus.ACTIVE,
            )

            membership = WorkspaceMembership.objects.create(
                workspace=self.workspace,
                user=user,
                role=WorkspaceRole.MEMBER,
                status=status,
            )

            memberships.append(membership)

        return memberships

    def _url(self, membership, action):
        return (
            f"/api/workspaces/{self.workspace.pk}/"
            f"members/{membership.user_id}/{action}/"
        )

    def _measure_request(self, url):
        with CaptureQueriesContext(connection) as queries:
            start = perf_counter()
            response = self.client.post(url)
            elapsed = perf_counter() - start

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        return len(queries), elapsed, queries

    def _print_queries(self, action, member_count, query_count, elapsed, queries):
        print(
            f"\n{'=' * 70}\n"
            f"WorkspaceMember {action.upper()} "
            f"with {member_count} members performance\n"
            f"Total queries: {query_count}\n"
            f"Response time: {elapsed:.4f}s\n"
            f"{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(
                f"\n[{index}] {query['time']}s\n"
                f"{query['sql']}"
            )

        print(f"\n{'=' * 70}\n")

    def _assert_query_counts_are_equal(
        self,
        first_count,
        second_count,
        action,
    ):
        self.assertEqual(
            first_count,
            second_count,
            (
                f"{action.upper()} query count grew with member count: "
                f"{first_count} vs {second_count}"
            ),
        )

    def test_suspend_query_count_does_not_grow_with_member_count(self):
        first_membership = self._create_members(
            count=1,
            prefix="suspend",
            status=MembershipStatus.ACTIVE,
        )[0]

        cache.clear()
        first_count, first_time, first_queries = self._measure_request(
            self._url(first_membership, "suspend")
        )

        self._print_queries(
            action="suspend",
            member_count=1,
            query_count=first_count,
            elapsed=first_time,
            queries=first_queries,
        )

        additional_memberships = self._create_members(
            count=19,
            prefix="suspend",
            status=MembershipStatus.ACTIVE,
            start_index=1,
        )

        cache.clear()
        last_count, last_time, last_queries = self._measure_request(
            self._url(additional_memberships[-1], "suspend")
        )

        self._print_queries(
            action="suspend",
            member_count=20,
            query_count=last_count,
            elapsed=last_time,
            queries=last_queries,
        )

        self._assert_query_counts_are_equal(
            first_count,
            last_count,
            action="suspend",
        )

    def test_reactivate_query_count_does_not_grow_with_member_count(self):
        first_membership = self._create_members(
            count=1,
            prefix="reactivate",
            status=MembershipStatus.SUSPENDED,
        )[0]

        cache.clear()
        first_count, first_time, first_queries = self._measure_request(
            self._url(first_membership, "reactivate")
        )

        self._print_queries(
            action="reactivate",
            member_count=1,
            query_count=first_count,
            elapsed=first_time,
            queries=first_queries,
        )

        additional_memberships = self._create_members(
            count=19,
            prefix="reactivate",
            status=MembershipStatus.SUSPENDED,
            start_index=1,
        )

        cache.clear()
        last_count, last_time, last_queries = self._measure_request(
            self._url(additional_memberships[-1], "reactivate")
        )

        self._print_queries(
            action="reactivate",
            member_count=20,
            query_count=last_count,
            elapsed=last_time,
            queries=last_queries,
        )

        self._assert_query_counts_are_equal(
            first_count,
            last_count,
            action="reactivate",
        )
