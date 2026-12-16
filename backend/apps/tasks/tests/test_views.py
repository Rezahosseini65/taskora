from unittest.mock import patch

from django.utils import timezone
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from apps.boardlists.services import create_board_list
from apps.boards.services import create_board
from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
    OrganizationRole
)
from apps.organizations.services import (
    create_organization,
    join_organization,
)
from apps.tasks.models import Task, TaskAssignee
from apps.tasks.services import create_task, delete_task
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
)
from apps.workspaces.services import (
    create_workspace,
    join_workspace,
)


class TaskListCreateViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-api-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-api-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task API Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task API Workspace",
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
        self.board_list = self.board.lists.get(position=1)

        self.url = (
            f"/api/tasks/board-lists/{self.board_list.pk}/tasks/"
        )

        self.client.force_authenticate(user=self.member)

    def test_authenticated_member_can_list_tasks(self):
        first_task = create_task(
            board_list=self.board_list,
            title="First task",
            created_by=self.owner,
        )
        second_task = create_task(
            board_list=self.board_list,
            title="Second task",
            created_by=self.owner,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)
        self.assertEqual(response.data[0]["id"], str(first_task.pk))
        self.assertEqual(response.data[1]["id"], str(second_task.pk))

    def test_deleted_tasks_are_excluded_from_list(self):
        active_task = create_task(
            board_list=self.board_list,
            title="Active task",
            created_by=self.owner,
        )
        deleted_task = create_task(
            board_list=self.board_list,
            title="Deleted task",
            created_by=self.owner,
        )

        deleted_task.deleted_at = timezone.now()
        deleted_task.save(update_fields=["deleted_at"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], str(active_task.pk))

    def test_unauthenticated_user_cannot_list_tasks(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_workspace_member_cannot_list_tasks(self):
        from apps.workspaces.models import WorkspaceMembership, MembershipStatus

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=MembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_organization_member_cannot_list_tasks(self):
        from apps.organizations.models import OrganizationMembership, MembershipStatus

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=MembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_nonexistent_board_list_returns_bad_request(self):
        response = self.client.get(
            "/api/tasks/board-lists/00000000-0000-0000-0000-000000000000/tasks/"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_member_can_create_task(self):
        payload = {
            "title": "New task",
            "description": "Created through API",
            "priority": "high",
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["title"], "New task")
        self.assertEqual(response.data["description"], "Created through API")
        self.assertEqual(response.data["priority"], "high")
        self.assertEqual(response.data["position"], 1)
        self.assertEqual(response.data["created_by"], self.member.pk)

        self.assertTrue(
            Task.objects.filter(
                board_list=self.board_list,
                title="New task",
                created_by=self.member,
            ).exists()
        )

    def test_member_can_create_task_with_assignees(self):
        payload = {
            "title": "Assigned task",
            "assignee_ids": [str(self.owner.pk)],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["title"], "Assigned task")
        self.assertEqual(len(response.data["assignees"]), 1)
        self.assertEqual(
            response.data["assignees"][0]["id"],
            str(self.owner.pk),
        )

    def test_create_task_rejects_blank_title(self):
        response = self.client.post(
            self.url,
            {"title": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_task_rejects_nonexistent_assignee(self):
        payload = {
            "title": "Task with invalid assignee",
            "assignee_ids": [
                "00000000-0000-0000-0000-000000000000",
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_create_task(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            {"title": "Unauthenticated task"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_second_list_request_uses_cache(self):
        create_task(
            board_list=self.board_list,
            title="Cached task",
            created_by=self.owner,
        )

        task_filter = Task.objects.filter

        with patch.object(
            Task.objects,
            "filter",
            wraps=task_filter,
        ) as mocked_filter:
            first_response = self.client.get(self.url)
            second_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)

        self.assertEqual(first_response.data, second_response.data)

        # Task.objects.filter must only run on the cache miss.
        self.assertEqual(mocked_filter.call_count, 1)

    def test_cached_task_list_excludes_inactive_assignees(self):
        create_task(
            board_list=self.board_list,
            title="Assigned task",
            created_by=self.owner,
            assignees=[self.owner],
        )

        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(first_response.data), 1)
        self.assertEqual(
            first_response.data[0]["assignees"][0]["id"],
            str(self.owner.pk),
        )

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.owner,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        second_response = self.client.get(self.url)

        self.assertEqual(second_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(second_response.data), 1)
        self.assertEqual(
            second_response.data[0]["assignees"],
            [],
        )

    def test_cached_task_list_excludes_assignees_with_inactive_organization_membership(self):
        create_task(
            board_list=self.board_list,
            title="Assigned task",
            created_by=self.owner,
            assignees=[self.owner],
        )

        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            first_response.data[0]["assignees"][0]["id"],
            str(self.owner.pk),
        )

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.owner,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        second_response = self.client.get(self.url)

        self.assertEqual(second_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            second_response.data[0]["assignees"],
            [],
        )


    def test_restore_invalidates_task_list_and_detail_caches(self):
        task = create_task(
            board_list=self.board_list,
            title="Task to restore",
            created_by=self.member,
        )
        detail_url = f"/api/tasks/{task.pk}/"

        # Prime both caches.
        list_response = self.client.get(self.url)
        detail_response = self.client.get(detail_url)

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_response.data), 1)

        # Delete through the service so cache invalidation runs.
        with self.captureOnCommitCallbacks(execute=True):
            delete_task(
                task=task,
                actor=self.member,
            )

        deleted_list_response = self.client.get(self.url)
        deleted_detail_response = self.client.get(detail_url)

        self.assertEqual(deleted_list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(deleted_list_response.data), 0)
        self.assertEqual(
            deleted_detail_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Restore through the API.
        with self.captureOnCommitCallbacks(execute=True):
            restore_response = self.client.post(f"{detail_url}restore/")

        self.assertEqual(restore_response.status_code, status.HTTP_200_OK)
        self.assertEqual(restore_response.data["id"], str(task.pk))

        # Both endpoints must return the restored task.
        restored_list_response = self.client.get(self.url)
        restored_detail_response = self.client.get(detail_url)

        self.assertEqual(restored_list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(restored_list_response.data), 1)
        self.assertEqual(
            restored_list_response.data[0]["id"],
            str(task.pk),
        )

        self.assertEqual(restored_detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(restored_detail_response.data["id"], str(task.pk))


class TaskDetailViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-detail-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-detail-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Detail Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Detail Workspace",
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
        self.board_list = self.board.lists.get(position=1)

        self.task = create_task(
            board_list=self.board_list,
            title="Original task",
            created_by=self.member,
        )

        self.url = f"/api/tasks/{self.task.pk}/"

        self.client.force_authenticate(user=self.member)

    # --------------------------------------------------
    # GET
    # --------------------------------------------------

    def test_member_can_retrieve_task(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(self.task.pk))
        self.assertEqual(response.data["title"], "Original task")

    def test_owner_can_retrieve_task_created_by_member(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(self.task.pk))

    def test_deleted_task_cannot_be_retrieved(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_nonexistent_task_returns_bad_request(self):
        response = self.client.get(
            "/api/tasks/00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_workspace_member_cannot_retrieve_task(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.member,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_organization_member_cannot_retrieve_task(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.member,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_retrieve_task(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # --------------------------------------------------
    # PATCH
    # --------------------------------------------------

    def test_member_can_update_own_task(self):
        response = self.client.patch(
            self.url,
            {"title": "Updated by member"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Updated by member")

        self.task.refresh_from_db()
        self.assertEqual(self.task.title, "Updated by member")

    def test_owner_can_update_task_created_by_member(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.url,
            {"title": "Updated by owner"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Updated by owner")

        self.task.refresh_from_db()
        self.assertEqual(self.task.title, "Updated by owner")

    def test_member_cannot_update_task_created_by_another_member(self):
        other_task = create_task(
            board_list=self.board_list,
            title="Other member task",
            created_by=self.owner,
        )

        response = self.client.patch(
            f"/api/tasks/{other_task.pk}/",
            {"title": "Unauthorized update"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        other_task.refresh_from_db()
        self.assertEqual(other_task.title, "Other member task")

    def test_update_task_rejects_blank_title(self):
        response = self.client.patch(
            self.url,
            {"title": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.task.refresh_from_db()
        self.assertEqual(self.task.title, "Original task")

    def test_update_task_rejects_invalid_date_range(self):
        response = self.client.patch(
            self.url,
            {
                "start_date": "2026-12-10",
                "due_date": "2026-12-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.task.refresh_from_db()
        self.assertIsNone(self.task.start_date)
        self.assertIsNone(self.task.due_date)

    def test_unauthenticated_user_cannot_update_task(self):
        self.client.force_authenticate(user=None)

        response = self.client.patch(
            self.url,
            {"title": "Unauthorized update"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # --------------------------------------------------
    # DELETE
    # --------------------------------------------------

    def test_member_can_delete_own_task(self):
        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.deleted_at)

    def test_owner_can_delete_task_created_by_member(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.deleted_at)

    def test_member_cannot_delete_task_created_by_another_member(self):
        other_task = create_task(
            board_list=self.board_list,
            title="Other member task",
            created_by=self.owner,
        )

        response = self.client.delete(
            f"/api/tasks/{other_task.pk}/"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        other_task.refresh_from_db()
        self.assertIsNone(other_task.deleted_at)

    def test_deleted_task_cannot_be_deleted_again(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_delete_task(self):
        self.client.force_authenticate(user=None)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # --------------------------------------------------
    # RESTORE
    # --------------------------------------------------

    def test_member_can_restore_own_deleted_task(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        response = self.client.post(
            f"{self.url}restore/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(self.task.pk))

        self.task.refresh_from_db()
        self.assertIsNone(self.task.deleted_at)

    def test_owner_can_restore_task_created_by_member(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            f"{self.url}restore/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.task.refresh_from_db()
        self.assertIsNone(self.task.deleted_at)

    def test_member_cannot_restore_another_users_task(self):
        self.task.created_by = self.owner
        self.task.save(update_fields=["created_by", "updated_at"])

        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        response = self.client.post(
            f"{self.url}restore/"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.deleted_at)

    def test_active_task_cannot_be_restored(self):
        response = self.client.post(
            f"{self.url}restore/"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_restore_task(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at"])

        self.client.force_authenticate(user=None)

        response = self.client.post(
            f"{self.url}restore/"
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # --------------------------------------------------
    # CACHE
    # --------------------------------------------------

    def test_retrieve_task_uses_cache_on_second_request(self):
        # First request: Cache Miss
        with CaptureQueriesContext(connection) as first_queries:
            first_response = self.client.get(self.url)

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )

        first_query_sql = [
            query["sql"].lower()
            for query in first_queries.captured_queries
        ]

        self.assertTrue(
            any("from \"tasks_task\"" in sql for sql in first_query_sql),
            "First request should query the Task table.",
        )

        # Second request: Cache Hit
        with CaptureQueriesContext(connection) as second_queries:
            second_response = self.client.get(self.url)

        self.assertEqual(
            second_response.status_code,
            status.HTTP_200_OK,
        )

        second_query_sql = [
            query["sql"].lower()
            for query in second_queries.captured_queries
        ]

        self.assertFalse(
            any("from \"tasks_task\"" in sql for sql in second_query_sql),
            "Second request should not query the Task table.",
        )

        self.assertFalse(
            any("from \"tasks_taskassignee\"" in sql for sql in second_query_sql),
            "Second request should not query TaskAssignee table.",
        )

        self.assertEqual(
            first_response.data,
            second_response.data,
        )

    def test_cached_task_filters_assignee_with_current_membership(self):
        assignee = User.objects.create_user(
            email="assignee@example.com",
            password="testpass123",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=assignee,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=assignee,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        TaskAssignee.objects.create(
            task=self.task,
            user=assignee,
            assigned_by=self.member,
        )

        # First request: populate detail cache
        first_response = self.client.get(self.url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            len(first_response.data["assignees"]),
            1,
        )

        # Deactivate assignee's workspace membership
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=assignee,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        # Second request: should use cache but filter inactive assignee
        second_response = self.client.get(self.url)

        self.assertEqual(second_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.data["assignees"], [])


class TaskMoveViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-move-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-move-member@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Move Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Move Workspace",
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

        self.task = create_task(
            board_list=self.source_list,
            title="Task to move",
            created_by=self.member,
        )

        self.url = f"/api/tasks/{self.task.pk}/move/"

        self.client.force_authenticate(user=self.member)

    def test_member_can_move_task_to_another_list(self):
        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(self.target_list.pk),
                "position": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["board_list"],
            str(self.target_list.pk),
        )
        self.assertEqual(response.data["position"], 1)

        self.task.refresh_from_db()
        self.assertEqual(self.task.board_list, self.target_list)

    def test_member_can_reorder_task_within_same_list(self):
        second_task = create_task(
            board_list=self.source_list,
            title="Second task",
            created_by=self.member,
        )
        third_task = create_task(
            board_list=self.source_list,
            title="Third task",
            created_by=self.member,
        )

        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(self.source_list.pk),
                "position": 3,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["position"], 3)

        self.task.refresh_from_db()
        second_task.refresh_from_db()
        third_task.refresh_from_db()

        self.assertEqual(self.task.position, 3)
        self.assertEqual(second_task.position, 1)
        self.assertEqual(third_task.position, 2)

    def test_move_preserves_assignees(self):
        from apps.tasks.services import assign_task

        assign_task(
            task=self.task,
            user=self.owner,
            actor=self.member,
        )

        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(self.target_list.pk),
                "position": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data["assignees"]],
            [str(self.owner.pk)],
        )

    def test_member_cannot_move_another_users_task(self):
        other_task = create_task(
            board_list=self.source_list,
            title="Owner task",
            created_by=self.owner,
        )

        response = self.client.post(
            f"/api/tasks/{other_task.pk}/move/",
            {
                "target_board_list_id": str(self.target_list.pk),
                "position": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        other_task.refresh_from_db()
        self.assertEqual(other_task.board_list, self.source_list)

    def test_move_rejects_target_list_from_another_board(self):
        another_board = create_board(
            workspace=self.workspace,
            name="Another board",
            created_by=self.owner,
        )
        another_list = another_board.lists.get(position=1)

        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(another_list.pk),
                "position": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.task.refresh_from_db()
        self.assertEqual(self.task.board_list, self.source_list)

    def test_move_rejects_invalid_position(self):
        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(self.target_list.pk),
                "position": 0,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_user_cannot_move_task(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            {
                "target_board_list_id": str(self.target_list.pk),
                "position": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class TaskAssignmentViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-assignment-owner@example.com",
            password="TestPassword123!",
        )
        cls.member = User.objects.create_user(
            email="task-assignment-member@example.com",
            password="TestPassword123!",
        )
        cls.assignee = User.objects.create_user(
            email="task-assignment-assignee@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Assignment Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Assignment Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        for user in (cls.member, cls.assignee):
            join_organization(
                organization=cls.organization,
                user=user,
            )
            join_workspace(
                workspace=cls.workspace,
                user=user,
            )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )
        self.board_list = self.board.lists.get(position=1)

        self.task = create_task(
            board_list=self.board_list,
            title="Assignment test task",
            created_by=self.member,
        )

        self.assign_url = f"/api/tasks/{self.task.pk}/assign/"
        self.unassign_url = f"/api/tasks/{self.task.pk}/unassign/"

        self.client.force_authenticate(user=self.member)

    def test_member_can_assign_active_workspace_member(self):
        response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data["assignees"]],
            [str(self.assignee.pk)],
        )

        self.assertTrue(
            TaskAssignee.objects.filter(
                task=self.task,
                user=self.assignee,
                unassigned_at__isnull=True,
            ).exists()
        )

    def test_assign_rejects_duplicate_assignment(self):
        self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_assign_rejects_inactive_organization_member(self):
        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.assignee,
        ).update(status=OrganizationMembershipStatus.SUSPENDED)

        response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_assign_rejects_inactive_workspace_member(self):
        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.assignee,
        ).update(status=WorkspaceMembershipStatus.SUSPENDED)

        response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_assign_rejects_nonexistent_user(self):
        response = self.client.post(
            self.assign_url,
            {"user_id": "00000000-0000-0000-0000-000000000000"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_member_can_unassign_user_and_preserve_history(self):
        assignment = TaskAssignee.objects.create(
            task=self.task,
            user=self.assignee,
            assigned_by=self.member,
        )

        response = self.client.post(
            self.unassign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["assignees"], [])

        assignment.refresh_from_db()

        self.assertIsNotNone(assignment.unassigned_at)
        self.assertTrue(
            TaskAssignee.objects.filter(pk=assignment.pk).exists()
        )

    def test_unassign_rejects_inactive_assignment(self):
        response = self.client.post(
            self.unassign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_member_cannot_assign_task_created_by_another_member(self):
        other_task = create_task(
            board_list=self.board_list,
            title="Another member task",
            created_by=self.owner,
        )

        response = self.client.post(
            f"/api/tasks/{other_task.pk}/assign/",
            {"user_id": str(self.assignee.pk)},
            format="json",
        )
        
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_owner_can_assign_task_created_by_another_member(self):
        other_task = create_task(
            board_list=self.board_list,
            title="Another member task",
            created_by=self.member,
        )

        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            f"/api/tasks/{other_task.pk}/assign/",
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_member_cannot_unassign_task_created_by_another_member(self):
        task = Task.objects.create(
            board_list=self.board_list,
            title="Another member's task",
            created_by=self.owner,
            position=2,
        )

        TaskAssignee.objects.create(
            task=task,
            user=self.assignee,
            assigned_by=self.owner,
        )

        response = self.client.post(
            self.unassign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )
        
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        assignment = TaskAssignee.objects.get(
            task=task,
            user=self.assignee,
            unassigned_at__isnull=True,
        )
        self.assertIsNone(assignment.unassigned_at)

    def test_user_can_be_assigned_again_after_unassignment(self):
        first_response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)

        first_assignment = TaskAssignee.objects.get(
            task=self.task,
            user=self.assignee,
            unassigned_at__isnull=True,
        )

        unassign_response = self.client.post(
            self.unassign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(unassign_response.status_code, status.HTTP_200_OK)

        first_assignment.refresh_from_db()
        self.assertIsNotNone(first_assignment.unassigned_at)

        second_response = self.client.post(
            self.assign_url,
            {"user_id": str(self.assignee.pk)},
            format="json",
        )

        self.assertEqual(second_response.status_code, status.HTTP_200_OK)

        assignments = TaskAssignee.objects.filter(
            task=self.task,
            user=self.assignee,
        ).order_by("assigned_at")

        self.assertEqual(assignments.count(), 2)
        self.assertIsNotNone(assignments[0].unassigned_at)
        self.assertIsNone(assignments[1].unassigned_at)

    def test_assign_and_unassign_invalidate_task_detail_cache(self):
        detail_url = reverse(
            "tasks:task-detail",
            kwargs={"task_id": self.task.pk},
        )

        # Prime detail cache.
        initial_response = self.client.get(detail_url)

        self.assertEqual(initial_response.status_code, status.HTTP_200_OK)
        self.assertEqual(initial_response.data["assignees"], [])

        # Assign user and execute on_commit callbacks.
        with self.captureOnCommitCallbacks(execute=True):
            assign_response = self.client.post(
                self.assign_url,
                {"user_id": str(self.assignee.pk)},
                format="json",
            )

        self.assertEqual(assign_response.status_code, status.HTTP_200_OK)

        # Read from detail endpoint after cache invalidation.
        assigned_response = self.client.get(detail_url)

        self.assertEqual(assigned_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in assigned_response.data["assignees"]],
            [str(self.assignee.pk)],
        )

        # Unassign user and execute on_commit callbacks.
        with self.captureOnCommitCallbacks(execute=True):
            unassign_response = self.client.post(
                self.unassign_url,
                {"user_id": str(self.assignee.pk)},
                format="json",
            )

        self.assertEqual(unassign_response.status_code, status.HTTP_200_OK)

        # Read again after cache invalidation.
        unassigned_response = self.client.get(detail_url)

        self.assertEqual(unassigned_response.status_code, status.HTTP_200_OK)
        self.assertEqual(unassigned_response.data["assignees"], [])
