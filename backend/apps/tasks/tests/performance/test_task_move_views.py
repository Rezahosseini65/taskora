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
from apps.workspaces.services import create_workspace, join_workspace
from apps.boards.services import create_board
from apps.boardlists.services import create_board_list
from apps.tasks.models import TaskAssignee
from apps.tasks.services import create_task
from apps.users.models import User


class TaskMoveViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-move-perf-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-move-perf-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Move Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Move Performance Workspace",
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
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )

        self.source_list = self.board.lists.get(position=1)

        self.target_list = create_board_list(
            board=self.board,
            actor=self.owner,
            name="Target list",
        )

        self.client.force_authenticate(user=self.member)

    def _create_tasks(self, count):
        return [
            create_task(
                board_list=self.source_list,
                title=f"Performance task {index}",
                created_by=self.member,
            )
            for index in range(count)
        ]

    def _create_assignees(self, task, count):
        users = [
            User.objects.create_user(
                email=f"task-move-assignee-{count}-{index}@example.com",
                password="TestPassword123!",
            )
            for index in range(count)
        ]

        OrganizationMembership.objects.bulk_create([
            OrganizationMembership(
                organization=self.organization,
                user=user,
                role="member",
                status=OrganizationMembershipStatus.ACTIVE,
            )
            for user in users
        ])

        WorkspaceMembership.objects.bulk_create([
            WorkspaceMembership(
                workspace=self.workspace,
                user=user,
                role="member",
                status=WorkspaceMembershipStatus.ACTIVE,
            )
            for user in users
        ])

        TaskAssignee.objects.bulk_create([
            TaskAssignee(
                task=task,
                user=user,
                assigned_by=self.member,
            )
            for user in users
        ])

    def _measure_move(self, task):
        url = f"/api/tasks/{task.pk}/move/"

        payload = {
            "target_board_list_id": str(self.target_list.pk),
            "position": 1,
        }

        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.post(
                url,
                payload,
                format="json",
            )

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
            f"\nTaskMoveView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_move_query_count_does_not_grow_with_source_task_count(self):
        query_counts = {}

        for task_count in (1, 20):
            tasks = self._create_tasks(task_count)

            _, queries, elapsed = self._measure_move(tasks[0])

            query_counts[task_count] = len(queries)

            self._print_queries(
                f"with {task_count} source tasks",
                queries,
                elapsed,
            )

        print("\nMove query count by source task count:")
        for task_count, query_count in query_counts.items():
            print(f"{task_count} tasks: {query_count} queries")

        self.assertLessEqual(
            query_counts[20] - query_counts[1],
            2,
            msg=(
                "Possible N+1 query problem: query count increased "
                f"with source task count: {query_counts}"
            ),
        )

    def test_move_query_count_does_not_grow_with_assignee_count(self):
        query_counts = {}

        for assignee_count in (1, 20):
            task = self._create_tasks(1)[0]
            self._create_assignees(task, assignee_count)

            response, queries, elapsed = self._measure_move(task)

            self.assertEqual(
                len(response.data["assignees"]),
                assignee_count,
            )

            query_counts[assignee_count] = len(queries)

            self._print_queries(
                f"with {assignee_count} assignees",
                queries,
                elapsed,
            )

        print("\nMove query count by assignee count:")
        for assignee_count, query_count in query_counts.items():
            print(f"{assignee_count} assignees: {query_count} queries")

        self.assertEqual(
            query_counts[1],
            query_counts[20],
            msg=(
                "Possible N+1 query problem: query count increased "
                f"with assignee count: {query_counts}"
            ),
        )
