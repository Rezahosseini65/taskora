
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
from apps.tasks.services import create_task, delete_task
from apps.users.models import User


class TaskRestoreViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-restore-perf-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-restore-perf-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Restore Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Restore Performance Workspace",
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

        self.client.force_authenticate(user=self.member)

    def _print_queries(self, assignee_count, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nTaskRestoreView ({assignee_count} assignees) performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")


    def test_restore_query_count_is_constant_with_multiple_assignees(self):
        query_counts = {}
        captured_queries = {}

        for assignee_count in (0, 1, 5, 20):
            task = create_task(
                board_list=self.board_list,
                title=f"Restore performance task {assignee_count}",
                created_by=self.member,
            )

            users = [
                User.objects.create_user(
                    email=(
                        f"task-restore-perf-{assignee_count}-{index}"
                        "@example.com"
                    ),
                    password="TestPassword123!",
                )
                for index in range(assignee_count)
            ]

            if users:
                OrganizationMembership.objects.bulk_create(
                    [
                        OrganizationMembership(
                            organization=self.organization,
                            user=user,
                            role="member",
                            status=OrganizationMembershipStatus.ACTIVE,
                        )
                        for user in users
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
                        for user in users
                    ]
                )

                TaskAssignee.objects.bulk_create(
                    [
                        TaskAssignee(
                            task=task,
                            user=user,
                            assigned_by=self.member,
                        )
                        for user in users
                    ]
                )

            with self.captureOnCommitCallbacks(execute=True):
                delete_task(task=task, actor=self.member)

            restore_url = f"/api/tasks/{task.pk}/restore/"

            with CaptureQueriesContext(connection) as queries:
                started_at = perf_counter()

                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.post(restore_url)

                elapsed = perf_counter() - started_at

            self.assertEqual(
                response.status_code,
                status.HTTP_200_OK,
                msg=(
                    f"Restore failed for {assignee_count} assignees: "
                    f"{response.data}"
                ),
            )

            self.assertEqual(
                len(response.data["assignees"]),
                assignee_count,
            )

            query_counts[assignee_count] = len(queries)
            captured_queries[assignee_count] = list(queries)

            print(
                f"\nAssignees: {assignee_count:2}"
                f" | Queries: {len(queries):2}"
                f" | Response time: {elapsed:.4f}s"
            )

        print("\n" + "=" * 70)
        print("RESTORE QUERY COUNT SUMMARY")
        print("=" * 70)

        for count, query_count in query_counts.items():
            print(f"{count:2} assignees -> {query_count:2} queries")

        baseline = query_counts[1]

        print("\nQUERY GROWTH")
        for count in (5, 20):
            difference = query_counts[count] - baseline
            print(
                f"1 -> {count} assignees: "
                f"{difference:+} queries"
            )

        print("\n" + "=" * 70)
        print("SQL QUERIES FOR 20 ASSIGNEES")
        print("=" * 70)

        for index, query in enumerate(
            captured_queries[20],
            start=1,
        ):
            print(f"\n[{index}] ({query['time']}s)")
            print(query["sql"])

        print("\n" + "=" * 70)

        # Zero assignees can skip the two bulk membership queries.
        # Compare non-empty cases to detect N+1 behavior.
        non_empty_counts = {
            count: query_counts[count]
            for count in (1, 5, 20)
        }

        self.assertEqual(
            len(set(non_empty_counts.values())),
            1,
            msg=(
                "Possible N+1 query problem detected. "
                f"Query counts: {non_empty_counts}"
            ),
        )
