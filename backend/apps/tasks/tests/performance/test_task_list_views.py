from time import perf_counter

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from rest_framework import status
from rest_framework.test import APIClient

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization, join_organization
from apps.workspaces.services import create_workspace, join_workspace
from apps.boards.services import create_board
from apps.tasks.services import create_task
from apps.tasks.models import Task
from apps.users.models import User


class TaskListCreateViewPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="performance-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="performance-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Performance Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Performance Workspace",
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
        self.client = APIClient()
        self.client.force_authenticate(user=self.member)

        self.board = create_board(
            workspace=self.workspace,
            name="Performance Board",
            created_by=self.owner,
        )
        self.board_list = self.board.lists.get(position=1)

        self.url = (
            f"/api/tasks/board-lists/{self.board_list.pk}/tasks/"
        )

    def _measure_list_request(self):
        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()
            response = self.client.get(self.url)
            elapsed = perf_counter() - started_at

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        return len(queries), elapsed

    def test_list_query_count_does_not_grow_with_task_count(self):
        create_task(
            board_list=self.board_list,
            title="Performance task 1",
            created_by=self.owner,
        )

        queries_for_one_task, time_for_one_task = (
            self._measure_list_request()
        )

        Task.objects.bulk_create([
            Task(
                board_list=self.board_list,
                title=f"Performance task {index}",
                created_by=self.owner,
                position=index,
            )
            for index in range(2, 21)
        ])

        queries_for_many_tasks, time_for_many_tasks = (
            self._measure_list_request()
        )

        print(
            "\nTaskListCreateView performance:"
            f"\n  1 task: {queries_for_one_task} queries, "
            f"{time_for_one_task:.4f}s"
            f"\n  20 tasks: {queries_for_many_tasks} queries, "
            f"{time_for_many_tasks:.4f}s"
        )

        self.assertLessEqual(
            queries_for_many_tasks - queries_for_one_task,
            2,
            msg=(
                "Possible N+1 query problem: query count increased "
                "with the number of tasks."
            ),
        )

    def test_create_task_query_count_and_response_time(self):
        payload = {
            "title": "Performance POST task",
            "description": "Created for performance testing",
            "priority": "high",
        }

        with CaptureQueriesContext(connection) as queries:
            started_at = perf_counter()

            response = self.client.post(
                self.url,
                payload,
                format="json",
            )

            elapsed = perf_counter() - started_at

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        print(
            "\nTaskListCreateView POST performance:"
            f"\n  Queries: {len(queries)}"
            f"\n  Response time: {elapsed:.4f}s"
        )

        self.assertTrue(
            Task.objects.filter(
                board_list=self.board_list,
                title=payload["title"],
                created_by=self.member,
            ).exists()
        )