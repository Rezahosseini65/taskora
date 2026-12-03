
from django.test import TestCase
from django.utils import timezone

from apps.boards.services import create_board
from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.organizations.services import create_organization, join_organization
from apps.tasks.models import Task
from apps.tasks.serializers import (
    TaskAssigneeCreateSerializer,
    TaskCreateSerializer,
    TaskMoveSerializer,
    TaskReadSerializer,
    TaskUpdateSerializer,
)
from apps.tasks.services import create_task
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
)
from apps.workspaces.services import create_workspace, join_workspace


class TaskSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="serializer-owner@example.com",
            password="TestPassword123!",
        )
        cls.assignee = User.objects.create_user(
            email="serializer-assignee@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Serializer Test Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Serializer Test Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        join_organization(
            organization=cls.organization,
            user=cls.assignee,
        )
        join_workspace(
            workspace=cls.workspace,
            user=cls.assignee,
        )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )
        self.board_list = self.board.lists.get(position=1)

    def test_task_read_serializer_returns_task_fields_and_active_assignees(self):
        task = create_task(
            board_list=self.board_list,
            title="Implement task API",
            created_by=self.owner,
            assignees=[self.assignee],
        )

        data = TaskReadSerializer(
            task,
            context={
                "active_assignee_user_ids": {self.assignee.pk},
            },
        ).data

        self.assertEqual(data["id"], str(task.id))
        self.assertEqual(data["board_list"], str(self.board_list.id))
        self.assertEqual(data["title"], "Implement task API")
        self.assertEqual(data["priority"], Task.Priority.MEDIUM)
        self.assertEqual(
            data["assignees"],
            [
                {
                    "id": str(self.assignee.id),
                    "email": self.assignee.email,
                }
            ],
        )

    def test_task_read_serializer_excludes_unassigned_users(self):
        task = create_task(
            board_list=self.board_list,
            title="Task with assignment history",
            created_by=self.owner,
            assignees=[self.assignee],
        )

        assignment = task.assignee_records.get(
            user=self.assignee,
            unassigned_at__isnull=True,
        )
        assignment.unassigned_at = timezone.now()
        assignment.save(update_fields=["unassigned_at"])

        data = TaskReadSerializer(
            task,
            context={
                "active_assignee_user_ids": {self.assignee.pk},
            },
        ).data

        self.assertEqual(data["assignees"], [])

    def test_task_create_serializer_validates_valid_data(self):
        data = {
            "title": "  New task  ",
            "description": "Task description",
            "priority": Task.Priority.HIGH,
            "assignee_ids": [str(self.assignee.id)],
        }

        serializer = TaskCreateSerializer(data=data)

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["title"], "New task")
        self.assertEqual(
            serializer.validated_data["priority"],
            Task.Priority.HIGH,
        )
        self.assertEqual(
            serializer.validated_data["assignee_ids"],
            [self.assignee.id],
        )

    def test_task_create_serializer_rejects_blank_title(self):
        serializer = TaskCreateSerializer(
            data={"title": "   "},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("title", serializer.errors)

    def test_task_create_serializer_rejects_invalid_priority(self):
        serializer = TaskCreateSerializer(
            data={
                "title": "New task",
                "priority": "invalid",
            },
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("priority", serializer.errors)

    def test_task_create_serializer_rejects_duplicate_assignee_ids(self):
        serializer = TaskCreateSerializer(
            data={
                "title": "New task",
                "assignee_ids": [
                    str(self.assignee.id),
                    str(self.assignee.id),
                ],
            },
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("assignee_ids", serializer.errors)

    def test_task_create_serializer_rejects_invalid_assignee_uuid(self):
        serializer = TaskCreateSerializer(
            data={
                "title": "New task",
                "assignee_ids": ["not-a-uuid"],
            },
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("assignee_ids", serializer.errors)

    def test_task_update_serializer_validates_partial_data(self):
        serializer = TaskUpdateSerializer(
            data={
                "title": "  Updated title  ",
                "priority": Task.Priority.URGENT,
            },
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["title"], "Updated title")
        self.assertEqual(
            serializer.validated_data["priority"],
            Task.Priority.URGENT,
        )

    def test_task_update_serializer_rejects_blank_title(self):
        serializer = TaskUpdateSerializer(
            data={"title": "   "},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("title", serializer.errors)

    def test_task_move_serializer_validates_data(self):
        serializer = TaskMoveSerializer(
            data={
                "target_board_list_id": str(self.board_list.id),
                "position": 2,
            },
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["position"], 2)

    def test_task_move_serializer_rejects_non_positive_position(self):
        serializer = TaskMoveSerializer(
            data={
                "target_board_list_id": str(self.board_list.id),
                "position": 0,
            },
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("position", serializer.errors)

    def test_task_assignee_create_serializer_validates_user_id(self):
        serializer = TaskAssigneeCreateSerializer(
            data={"user_id": str(self.assignee.id)},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["user_id"],
            self.assignee.id,
        )

    def test_task_assignee_create_serializer_rejects_invalid_user_id(self):
        serializer = TaskAssigneeCreateSerializer(
            data={"user_id": "invalid-uuid"},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("user_id", serializer.errors)

    def test_task_read_serializer_excludes_assignee_with_inactive_organization_membership(self):
        task = create_task(
            board_list=self.board_list,
            title="Task with inactive organization member",
            created_by=self.owner,
            assignees=[self.assignee],
        )

        OrganizationMembership.objects.filter(
            organization=self.organization,
            user=self.assignee,
        ).update(
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        data = TaskReadSerializer(
            task,
            context={
                "active_assignee_user_ids": set(),
            },
        ).data

        self.assertEqual(data["assignees"], [])

    def test_task_read_serializer_excludes_assignee_with_inactive_workspace_membership(self):
        task = create_task(
            board_list=self.board_list,
            title="Task with inactive workspace member",
            created_by=self.owner,
            assignees=[self.assignee],
        )

        WorkspaceMembership.objects.filter(
            workspace=self.workspace,
            user=self.assignee,
        ).update(
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        data = TaskReadSerializer(
            task,
            context={
                "active_assignee_user_ids": set(),
            },
        ).data

        self.assertEqual(data["assignees"], [])
