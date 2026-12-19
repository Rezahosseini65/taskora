from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APITestCase

from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.organizations.services import (
    create_organization,
    join_organization,
)
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
)
from apps.workspaces.services import (
    create_workspace,
    join_workspace,
)
from apps.boards.services import create_board
from apps.tasks.models import TaskAssignee
from apps.tasks.services import create_task
from apps.users.models import User


class TaskAssignmentViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-assignment-perf-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-assignment-perf-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Assignment Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Assignment Performance Workspace",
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
        board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )
        self.board_list = board.lists.get(position=1)

        # 20 existing assignees + 1 target user.
        self.assignees = [
            User.objects.create_user(
                email=f"task-assignment-perf-{index}@example.com",
                password="TestPassword123!",
            )
            for index in range(21)
        ]

        OrganizationMembership.objects.bulk_create(
            [
                OrganizationMembership(
                    organization=self.organization,
                    user=user,
                    role="member",
                    status=OrganizationMembershipStatus.ACTIVE,
                )
                for user in self.assignees
            ]
        )

        WorkspaceMembership.objects.bulk_create(
            [
                WorkspaceMembership(
                    workspace=self.workspace,
                    user=user,
                    role="member",
                    status=WorkspaceMembershipStatus.ACTIVE,
                )
                for user in self.assignees
            ]
        )

        self.target_assignee = self.assignees[20]

        self.client.force_authenticate(user=self.member)

    def _create_task_with_assignees(self, count, position):
        task = create_task(
            board_list=self.board_list,
            title=f"Assignment performance task {position}",
            created_by=self.member,
        )

        TaskAssignee.objects.bulk_create(
            [
                TaskAssignee(
                    task=task,
                    user=user,
                    assigned_by=self.member,
                )
                for user in self.assignees[:count]
            ]
        )

        return task

    def _measure_request(self, method, url, payload):
        started_at = perf_counter()

        with CaptureQueriesContext(connection) as queries:
            # Execute on_commit callbacks so cache invalidation
            # is included in the measured query count.
            with self.captureOnCommitCallbacks(execute=True):
                response = method(
                    url,
                    payload,
                    format="json",
                )

        elapsed = perf_counter() - started_at

        return response, len(queries), elapsed

    def _print_results(self, operation, results):
        print(
            f"\n{'=' * 70}"
            f"\nTask {operation} performance"
            f"\n{'=' * 70}"
        )

        for count, query_count, elapsed in results:
            print(
                f"Existing assignees: {count:2d} | "
                f"Queries: {query_count:2d} | "
                f"Response time: {elapsed:.4f}s"
            )

        print(f"{'=' * 70}\n")

    def test_assign_query_count_is_constant_with_multiple_assignees(self):
        results = []

        for index, count in enumerate((0, 1, 5, 20), start=1):
            task = self._create_task_with_assignees(
                count=count,
                position=index,
            )

            url = f"/api/tasks/{task.pk}/assign/"

            response, query_count, elapsed = self._measure_request(
                self.client.post,
                url,
                {"user_id": str(self.target_assignee.pk)},
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_200_OK,
            )
            self.assertEqual(
                len(response.data["assignees"]),
                count + 1,
            )

            results.append((count, query_count, elapsed))

        self._print_results("ASSIGN", results)

        query_counts = [item[1] for item in results]

        self.assertEqual(
            len(set(query_counts)),
            1,
            msg=f"Assign query count is not constant: {query_counts}",
        )

    def test_unassign_query_count_is_constant_with_multiple_assignees(self):
        results = []

        for index, count in enumerate((0, 1, 5, 20), start=1):
            task = self._create_task_with_assignees(
                count=count,
                position=index,
            )

            TaskAssignee.objects.create(
                task=task,
                user=self.target_assignee,
                assigned_by=self.member,
            )

            url = f"/api/tasks/{task.pk}/unassign/"

            response, query_count, elapsed = self._measure_request(
                self.client.post,
                url,
                {"user_id": str(self.target_assignee.pk)},
            )

            self.assertEqual(
                response.status_code,
                status.HTTP_200_OK,
            )
            self.assertEqual(
                len(response.data["assignees"]),
                count,
            )

            results.append((count, query_count, elapsed))

        self._print_results("UNASSIGN", results)

        query_counts = [item[1] for item in results]

        # When no active assignees remain, membership queries are skipped.
        self.assertLess(query_counts[0], query_counts[1])

        # Query count must remain constant as remaining assignees increase.
        self.assertEqual(
            len(set(query_counts[1:])),
            1,
            msg=f"Unassign query count grows with assignees: {query_counts}",
        )
