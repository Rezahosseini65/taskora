from time import perf_counter

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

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
from apps.tasks.cache import invalidate_task_detail
from apps.tasks.models import Task, TaskAssignee
from apps.tasks.services import create_task
from apps.users.models import User


class TaskDetailViewPerformanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-detail-perf-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-detail-perf-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Detail Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Detail Performance Workspace",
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

        self.task = create_task(
            board_list=self.board_list,
            title="Performance task",
            created_by=self.member,
        )

        self.url = f"/api/tasks/{self.task.pk}/"

        self.client.force_authenticate(user=self.member)

    def _print_queries(self, label, queries, elapsed):
        print(
            f"\n{'=' * 70}"
            f"\nTaskDetailView {label} performance"
            f"\nTotal queries: {len(queries)}"
            f"\nResponse time: {elapsed:.4f}s"
            f"\n{'=' * 70}"
        )

        for index, query in enumerate(queries, start=1):
            print(f"\n[{index}] {query['time']}s")
            print(query["sql"])

        print(f"\n{'=' * 70}\n")

    def test_retrieve_task_query_count_and_response_time(self):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()
            response = self.client.get(self.url)
            elapsed = perf_counter() - started_at

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self._print_queries("GET", queries, elapsed)

    def test_update_task_query_count_and_response_time(self):
        payload = {
            "title": "Updated performance task",
        }

        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()
            response = self.client.patch(
                self.url,
                payload,
                format="json",
            )
            elapsed = perf_counter() - started_at

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.task.refresh_from_db()
        self.assertEqual(
            self.task.title,
            "Updated performance task",
        )

        self._print_queries("PATCH", queries, elapsed)

    def test_delete_task_query_count_and_response_time(self):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()
            response = self.client.delete(self.url)
            elapsed = perf_counter() - started_at

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertTrue(
            Task.all_objects.filter(
                pk=self.task.pk,
                deleted_at__isnull=False,
            ).exists()
        )

        self._print_queries("DELETE", queries, elapsed)

    def test_retrieve_task_query_count_is_constant_with_multiple_assignees(self):
        query_counts = {}

        # Warm up task hierarchy cache before measuring query counts.
        warmup_response = self.client.get(self.url)
        self.assertEqual(
            warmup_response.status_code,
            status.HTTP_200_OK,
        )

        for assignee_count in (1, 5, 20):
            users = [
                User.objects.create_user(
                    email=(
                        f"task-perf-assignee-{assignee_count}-{index}"
                        "@example.com"
                    ),
                    password="TestPassword123!",
                )
                for index in range(assignee_count)
            ]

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
                        task=self.task,
                        user=user,
                        assigned_by=self.member,
                    )
                    for user in users
                ]
            )

            # Direct database writes bypass service-level cache invalidation.
            with self.captureOnCommitCallbacks(execute=True):
                invalidate_task_detail(task_id=self.task.pk)

            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(self.url)

            self.assertEqual(
                response.status_code,
                status.HTTP_200_OK,
            )
            self.assertEqual(
                len(response.data["assignees"]),
                assignee_count,
            )

            query_counts[assignee_count] = len(queries)

            # Preserve assignment history by marking assignments inactive.
            TaskAssignee.objects.filter(
                task=self.task,
                user__in=users,
                unassigned_at__isnull=True,
            ).update(unassigned_at=timezone.now())

            # Invalidate cached response after direct database update.
            with self.captureOnCommitCallbacks(execute=True):
                invalidate_task_detail(task_id=self.task.pk)

            # Membership history is preserved; these users are unique
            # to this iteration and need no cleanup.

        self.assertEqual(
            len(set(query_counts.values())),
            1,
            msg=(
                "Query count increased with assignee count: "
                f"{query_counts}"
            ),
        )

        print("\nGET query count by assignee count:")
        for assignee_count, query_count in query_counts.items():
            print(f"{assignee_count} assignees: {query_count} queries")
