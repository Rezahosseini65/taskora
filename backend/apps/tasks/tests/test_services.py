from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.organizations.models import MembershipPolicy
from apps.organizations.services import (
    create_organization,
    join_organization,
)
from apps.workspaces.services import (
    create_workspace,
    join_workspace,
)
from apps.workspaces.models import MembershipStatus, WorkspaceMembership
from apps.tasks.models import TaskAssignee
from apps.boards.services import create_board
from apps.tasks.models import Task, TaskAssignee
from apps.tasks.services import (
    create_task,
    update_task,
    move_task,
    delete_task,
    restore_task,
    assign_task,
    unassign_task,
)
from apps.users.models import User


class CreateTaskServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="task-owner@example.com",
            password="TestPassword123!",
        )

        cls.assignee = User.objects.create_user(
            email="task-assignee@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Task Test Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Task Test Workspace",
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

    def test_create_task_without_assignees(self):
        task = create_task(
            board_list=self.board_list,
            title="Prepare project plan",
            created_by=self.owner,
        )

        self.assertEqual(task.title, "Prepare project plan")
        self.assertEqual(task.position, 1)
        self.assertEqual(task.priority, Task.Priority.MEDIUM)
        self.assertEqual(task.created_by, self.owner)
        self.assertEqual(task.assignee_records.count(), 0)

    def test_create_task_with_assignee(self):
        task = create_task(
            board_list=self.board_list,
            title="Prepare project plan",
            created_by=self.owner,
            assignees=[self.assignee],
        )

        assignment = TaskAssignee.objects.get(
            task=task,
            user=self.assignee,
            unassigned_at__isnull=True,
        )

        self.assertEqual(assignment.assigned_by, self.owner)

    def test_create_task_strips_title(self):
        task = create_task(
            board_list=self.board_list,
            title="  Prepare project plan  ",
            created_by=self.owner,
        )

        self.assertEqual(task.title, "Prepare project plan")

    def test_create_task_rejects_invalid_dates(self):
        with self.assertRaises(ValidationError):
            create_task(
                board_list=self.board_list,
                title="Invalid task",
                created_by=self.owner,
                start_date=timezone.localdate(),
                due_date=timezone.localdate() - timedelta(days=1),
            )

        self.assertEqual(Task.objects.count(), 0)

    def test_create_task_rejects_duplicate_assignees(self):
        with self.assertRaises(ValidationError):
            create_task(
                board_list=self.board_list,
                title="Duplicate assignees",
                created_by=self.owner,
                assignees=[self.assignee, self.assignee],
            )

        self.assertEqual(Task.objects.count(), 0)
        self.assertEqual(TaskAssignee.objects.count(), 0)


class UpdateTaskServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="update-owner@example.com",
            password="test-password",
        )
        cls.member = User.objects.create_user(
            email="update-member@example.com",
            password="test-password",
        )

        cls.organization = create_organization(
            name="Update Test Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Update Test Workspace",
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

    def create_test_task(self, **kwargs):
        defaults = {
            "board_list": self.board_list,
            "title": "Original task",
            "created_by": self.owner,
        }
        defaults.update(kwargs)
        return create_task(**defaults)

    # --------------------------------------------------
    # Successful updates
    # --------------------------------------------------

    def test_owner_can_update_task_title(self):
        task = self.create_test_task()

        updated_task = update_task(
            task=task,
            actor=self.owner,
            title="Updated task",
        )

        task.refresh_from_db()

        self.assertEqual(updated_task.pk, task.pk)
        self.assertEqual(task.title, "Updated task")

    def test_owner_can_update_multiple_fields(self):
        task = self.create_test_task()

        updated_task = update_task(
            task=task,
            actor=self.owner,
            title="Updated title",
            description="Updated description",
            priority=Task.Priority.HIGH,
        )

        task.refresh_from_db()

        self.assertEqual(updated_task.pk, task.pk)
        self.assertEqual(task.title, "Updated title")
        self.assertEqual(task.description, "Updated description")
        self.assertEqual(task.priority, Task.Priority.HIGH)

    def test_update_only_changes_submitted_fields(self):
        task = self.create_test_task(
            title="Original title",
            description="Original description",
            priority=Task.Priority.LOW,
        )

        update_task(
            task=task,
            actor=self.owner,
            title="New title",
        )

        task.refresh_from_db()

        self.assertEqual(task.title, "New title")
        self.assertEqual(task.description, "Original description")
        self.assertEqual(task.priority, Task.Priority.LOW)

    def test_update_can_clear_due_date(self):
        due_date = timezone.localdate() + timedelta(days=5)

        task = self.create_test_task(
            start_date=timezone.localdate(),
            due_date=due_date,
        )

        update_task(
            task=task,
            actor=self.owner,
            due_date=None,
        )

        task.refresh_from_db()

        self.assertIsNone(task.due_date)

    def test_update_can_clear_start_date_when_due_date_is_empty(self):
        task = self.create_test_task(
            start_date=timezone.localdate(),
        )

        update_task(
            task=task,
            actor=self.owner,
            start_date=None,
        )

        task.refresh_from_db()

        self.assertIsNone(task.start_date)

    def test_omitted_due_date_remains_unchanged(self):
        start_date = timezone.localdate()
        due_date = start_date + timedelta(days=5)

        task = self.create_test_task(
            start_date=start_date,
            due_date=due_date,
        )

        update_task(
            task=task,
            actor=self.owner,
            title="Changed title",
        )

        task.refresh_from_db()

        self.assertEqual(task.title, "Changed title")
        self.assertEqual(task.start_date, start_date)
        self.assertEqual(task.due_date, due_date)

    def test_empty_update_returns_task_without_changes(self):
        task = self.create_test_task()

        original_title = task.title
        original_description = task.description

        updated_task = update_task(
            task=task,
            actor=self.owner,
        )

        task.refresh_from_db()

        self.assertEqual(updated_task.pk, task.pk)
        self.assertEqual(task.title, original_title)
        self.assertEqual(task.description, original_description)

    # --------------------------------------------------
    # Date validation
    # --------------------------------------------------

    def test_update_rejects_start_date_after_due_date(self):
        task = self.create_test_task(
            start_date=timezone.localdate(),
            due_date=timezone.localdate() + timedelta(days=5),
        )

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                start_date=timezone.localdate() + timedelta(days=10),
            )

        task.refresh_from_db()

        self.assertEqual(
            task.start_date,
            timezone.localdate(),
        )

    def test_update_rejects_due_date_without_start_date(self):
        task = self.create_test_task()

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                due_date=timezone.localdate() + timedelta(days=5),
            )

        task.refresh_from_db()

        self.assertIsNone(task.due_date)

    def test_update_rejects_start_date_after_existing_due_date(self):
        due_date = timezone.localdate() + timedelta(days=5)

        task = self.create_test_task(
            start_date=timezone.localdate(),
            due_date=due_date,
        )

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                start_date=due_date + timedelta(days=1),
            )

        task.refresh_from_db()

        self.assertEqual(task.due_date, due_date)
        self.assertEqual(task.start_date, timezone.localdate())

    # --------------------------------------------------
    # Field validation
    # --------------------------------------------------

    def test_update_rejects_empty_title(self):
        task = self.create_test_task()

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="",
            )

        task.refresh_from_db()

        self.assertEqual(task.title, "Original task")

    def test_update_rejects_whitespace_only_title(self):
        task = self.create_test_task()

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="   ",
            )

        task.refresh_from_db()

        self.assertEqual(task.title, "Original task")

    def test_update_rejects_invalid_priority(self):
        task = self.create_test_task()

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                priority="invalid-priority",
            )

        task.refresh_from_db()

        self.assertEqual(task.priority, Task.Priority.MEDIUM)

    # --------------------------------------------------
    # Permissions
    # --------------------------------------------------

    def test_member_can_update_own_task(self):
        task = self.create_test_task(
            created_by=self.member,
        )

        update_task(
            task=task,
            actor=self.member,
            title="Member updated task",
        )

        task.refresh_from_db()

        self.assertEqual(task.title, "Member updated task")

    def test_member_cannot_update_another_members_task(self):
        task = self.create_test_task()

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.member,
                title="Unauthorized update",
            )

        task.refresh_from_db()

        self.assertEqual(task.title, "Original task")

    def test_workspace_owner_can_update_member_task(self):
        task = self.create_test_task(
            created_by=self.member,
        )

        update_task(
            task=task,
            actor=self.owner,
            title="Owner updated member task",
        )

        task.refresh_from_db()

        self.assertEqual(task.title, "Owner updated member task")

    # --------------------------------------------------
    # Task lifecycle
    # --------------------------------------------------

    def test_update_rejects_soft_deleted_task(self):
        task = self.create_test_task()

        task.deleted_at = timezone.now()
        task.save(update_fields=["deleted_at"])

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="Updated title",
            )

    def test_update_rejects_task_in_archived_board_list(self):
        task = self.create_test_task()

        self.board_list.is_archived = True
        self.board_list.save(update_fields=["is_archived"])

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="Updated title",
            )

    def test_update_rejects_task_in_archived_board(self):
        task = self.create_test_task()

        self.board.is_archived = True
        self.board.save(update_fields=["is_archived"])

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="Updated title",
            )

    def test_update_rejects_task_in_deleted_workspace(self):
        task = self.create_test_task()

        self.workspace.deleted_at = timezone.now()
        self.workspace.save(update_fields=["deleted_at"])

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="Updated title",
            )

    def test_update_rejects_task_in_deleted_organization(self):
        task = self.create_test_task()

        self.organization.deleted_at = timezone.now()
        self.organization.save(update_fields=["deleted_at"])

        with self.assertRaises(ValidationError):
            update_task(
                task=task,
                actor=self.owner,
                title="Updated title",
            )

    def test_move_task_within_same_list(self):
        task_a = self.create_test_task(title="Task A")
        task_b = self.create_test_task(title="Task B")
        task_c = self.create_test_task(title="Task C")

        moved_task = move_task(
            task=task_a,
            actor=self.owner,
            target_board_list=self.board_list,
            position=3,
        )

        task_b.refresh_from_db()
        task_c.refresh_from_db()
        moved_task.refresh_from_db()

        self.assertEqual(moved_task.position, 3)
        self.assertEqual(task_b.position, 1)
        self.assertEqual(task_c.position, 2)

    def test_move_task_to_another_list(self):
        task_a = self.create_test_task(title="Task A")
        task_b = self.create_test_task(title="Task B")
        task_c = self.create_test_task(title="Task C")

        target_list = self.board.lists.get(position=2)

        target_a = create_task(
            board_list=target_list,
            title="Target A",
            created_by=self.owner,
        )
        target_b = create_task(
            board_list=target_list,
            title="Target B",
            created_by=self.owner,
        )

        moved_task = move_task(
            task=task_b,
            actor=self.owner,
            target_board_list=target_list,
            position=2,
        )

        moved_task.refresh_from_db()
        task_a.refresh_from_db()
        task_c.refresh_from_db()
        target_a.refresh_from_db()
        target_b.refresh_from_db()

        self.assertEqual(moved_task.board_list, target_list)
        self.assertEqual(moved_task.position, 2)

        self.assertEqual(task_a.position, 1)
        self.assertEqual(task_c.position, 2)

        self.assertEqual(target_a.position, 1)
        self.assertEqual(target_b.position, 3)

    def test_move_task_preserves_assignees(self):
        task = create_task(
            board_list=self.board_list,
            title="Assigned task",
            created_by=self.owner,
            assignees=[self.member],
        )

        target_list = self.board.lists.get(position=2)

        moved_task = move_task(
            task=task,
            actor=self.owner,
            target_board_list=target_list,
            position=1,
        )

        self.assertTrue(
            TaskAssignee.objects.filter(
                task=moved_task,
                user=self.member,
                unassigned_at__isnull=True,
            ).exists()
        )

    def test_member_cannot_move_another_users_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Owner task",
            created_by=self.owner,
        )

        target_list = self.board.lists.get(position=2)

        with self.assertRaises(ValidationError):
            move_task(
                task=task,
                actor=self.member,
                target_board_list=target_list,
                position=1,
            )

    def test_move_task_rejects_archived_target_list(self):
        task = self.create_test_task(title="Task to move")
        target_list = self.board.lists.get(position=2)

        target_list.is_archived = True
        target_list.save(update_fields=["is_archived"])

        with self.assertRaises(ValidationError):
            move_task(
                task=task,
                actor=self.owner,
                target_board_list=target_list,
                position=1,
            )

    def test_move_task_preserves_deleted_task_position(self):
        task_a = self.create_test_task(title="Task A")
        deleted_task = self.create_test_task(title="Deleted task")
        task_c = self.create_test_task(title="Task C")

        deleted_task.deleted_at = timezone.now()
        deleted_task.save(update_fields=["deleted_at"])

        moved_task = move_task(
            task=task_c,
            actor=self.owner,
            target_board_list=self.board_list,
            position=1,
        )

        task_a.refresh_from_db()
        deleted_task.refresh_from_db()
        moved_task.refresh_from_db()

        self.assertEqual(moved_task.position, 1)
        self.assertEqual(deleted_task.position, 2)
        self.assertEqual(task_a.position, 3)

    def test_owner_can_delete_task(self):
        task = self.create_test_task(title="Task to delete")

        deleted_task = delete_task(
            task=task,
            actor=self.owner,
        )

        self.assertIsNotNone(deleted_task.deleted_at)
        self.assertFalse(
            Task.objects.filter(pk=task.pk).exists()
        )
        self.assertTrue(
            Task.all_objects.filter(pk=task.pk).exists()
        )

    def test_member_can_delete_own_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Member task",
            created_by=self.member,
        )

        deleted_task = delete_task(
            task=task,
            actor=self.member,
        )

        self.assertIsNotNone(deleted_task.deleted_at)

    def test_member_cannot_delete_another_users_task(self):
        task = self.create_test_task(title="Owner task")

        with self.assertRaises(ValidationError):
            delete_task(
                task=task,
                actor=self.member,
            )

    def test_cannot_delete_already_deleted_task(self):
        task = self.create_test_task(title="Deleted task")

        delete_task(task=task, actor=self.owner)

        with self.assertRaises(ValidationError):
            delete_task(task=task, actor=self.owner)

    def test_owner_can_restore_deleted_task(self):
        task = self.create_test_task(title="Task to restore")

        delete_task(task=task, actor=self.owner)

        restored_task = restore_task(
            task=task,
            actor=self.owner,
        )

        self.assertIsNone(restored_task.deleted_at)
        self.assertTrue(
            Task.objects.filter(pk=task.pk).exists()
        )

    def test_member_can_restore_own_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Member task",
            created_by=self.member,
        )

        delete_task(task=task, actor=self.member)

        restored_task = restore_task(
            task=task,
            actor=self.member,
        )

        self.assertIsNone(restored_task.deleted_at)

    def test_member_cannot_restore_another_users_task(self):
        task = self.create_test_task(title="Owner task")

        delete_task(task=task, actor=self.owner)

        with self.assertRaises(ValidationError):
            restore_task(
                task=task,
                actor=self.member,
            )

    def test_cannot_restore_active_task(self):
        task = self.create_test_task(title="Active task")

        with self.assertRaises(ValidationError):
            restore_task(
                task=task,
                actor=self.owner,
            )

    def test_restore_preserves_task_position(self):
        task_a = self.create_test_task(title="Task A")
        task_b = self.create_test_task(title="Task B")

        original_position = task_b.position

        delete_task(task=task_b, actor=self.owner)

        restored_task = restore_task(
            task=task_b,
            actor=self.owner,
        )

        self.assertEqual(restored_task.position, original_position)

        task_a.refresh_from_db()
        self.assertEqual(task_a.position, 1)

    def test_delete_preserves_assignee_history(self):
        task = create_task(
            board_list=self.board_list,
            title="Assigned task",
            created_by=self.owner,
            assignees=[self.member],
        )

        delete_task(task=task, actor=self.owner)

        self.assertTrue(
            TaskAssignee.objects.filter(
                task=task,
                user=self.member,
            ).exists()
        )

    def test_owner_can_assign_user_to_task(self):
        task = self.create_test_task(title="Task A")

        assignment = assign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        self.assertEqual(assignment.task, task)
        self.assertEqual(assignment.user, self.member)
        self.assertEqual(assignment.assigned_by, self.owner)
        self.assertIsNone(assignment.unassigned_at)

    def test_member_can_assign_user_to_own_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Member task",
            created_by=self.member,
        )

        assignment = assign_task(
            task=task,
            user=self.owner,
            actor=self.member,
        )

        self.assertEqual(assignment.user, self.owner)

    def test_member_cannot_assign_user_to_another_users_task(self):
        task = self.create_test_task(title="Owner task")

        with self.assertRaises(ValidationError):
            assign_task(
                task=task,
                user=self.member,
                actor=self.member,
            )

    def test_cannot_assign_user_twice(self):
        task = self.create_test_task(title="Task A")

        assign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        with self.assertRaises(ValidationError):
            assign_task(
                task=task,
                user=self.member,
                actor=self.owner,
            )

    def test_cannot_assign_inactive_workspace_member(self):
        task = self.create_test_task(title="Task A")

        membership = WorkspaceMembership.objects.get(
            workspace=self.workspace,
            user=self.member,
        )
        membership.status = MembershipStatus.SUSPENDED
        membership.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            assign_task(
                task=task,
                user=self.member,
                actor=self.owner,
            )

    def test_assign_creates_new_history_after_unassign(self):
        task = self.create_test_task(title="Task A")

        first_assignment = assign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        unassign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        second_assignment = assign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        self.assertNotEqual(first_assignment.pk, second_assignment.pk)

        self.assertEqual(
            TaskAssignee.objects.filter(
                task=task,
                user=self.member,
            ).count(),
            2,
        )

    def test_owner_can_unassign_user(self):
        task = self.create_test_task(title="Task A")

        assignment = assign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        result = unassign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        result.refresh_from_db()

        self.assertEqual(result.pk, assignment.pk)
        self.assertIsNotNone(result.unassigned_at)

    def test_member_can_unassign_from_own_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Member task",
            created_by=self.member,
            assignees=[self.owner],
        )

        result = unassign_task(
            task=task,
            user=self.owner,
            actor=self.member,
        )

        self.assertIsNotNone(result.unassigned_at)

    def test_member_cannot_unassign_from_another_users_task(self):
        task = create_task(
            board_list=self.board_list,
            title="Owner task",
            created_by=self.owner,
            assignees=[self.member],
        )

        with self.assertRaises(ValidationError):
            unassign_task(
                task=task,
                user=self.member,
                actor=self.member,
            )

    def test_cannot_unassign_user_without_active_assignment(self):
        task = self.create_test_task(title="Task A")

        with self.assertRaises(ValidationError):
            unassign_task(
                task=task,
                user=self.member,
                actor=self.owner,
            )

    def test_unassign_preserves_assignment_history(self):
        task = create_task(
            board_list=self.board_list,
            title="Task A",
            created_by=self.owner,
            assignees=[self.member],
        )

        unassign_task(
            task=task,
            user=self.member,
            actor=self.owner,
        )

        assignment = TaskAssignee.objects.get(
            task=task,
            user=self.member,
        )

        self.assertIsNotNone(assignment.unassigned_at)
        self.assertEqual(assignment.assigned_by, self.owner)
