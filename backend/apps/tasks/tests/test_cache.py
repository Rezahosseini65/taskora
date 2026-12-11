from django.test import TestCase
from django.utils import timezone

from apps.boards.services import create_board
from apps.organizations.models import MembershipPolicy
from apps.organizations.services import create_organization
from apps.tasks.cache import (
    build_task_detail_cache_key,
    build_task_hierarchy_cache_key,
    build_task_list_cache_key,
    get_task_hierarchy,
    invalidate_task_change,
    invalidate_task_detail,
    invalidate_task_list,
)
from apps.tasks.models import Task
from apps.users.models import User
from apps.workspaces.services import create_workspace
from common.cache.services import build_versioned_cache_key
from common.cache.versions import bump_version, get_version


class TaskCacheTests(TestCase):
    def test_invalidates_task_list(self):
        kwargs = {
            "app": "tasks",
            "resource": "list",
            "scope": "board-list",
            "scope_id": "list-123",
        }

        old_key = build_versioned_cache_key(**kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_list(board_list_id="list-123")

        new_key = build_versioned_cache_key(**kwargs)

        self.assertNotEqual(old_key, new_key)

    def test_invalidates_task_detail(self):
        kwargs = {
            "app": "tasks",
            "resource": "detail",
            "scope": "task",
            "scope_id": "task-123",
        }

        old_key = build_versioned_cache_key(**kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_detail(task_id="task-123")

        new_key = build_versioned_cache_key(**kwargs)

        self.assertNotEqual(old_key, new_key)

    def test_invalidates_source_and_target_lists(self):
        source_kwargs = {
            "app": "tasks",
            "resource": "list",
            "scope": "board-list",
            "scope_id": "list-source",
        }
        target_kwargs = {
            "app": "tasks",
            "resource": "list",
            "scope": "board-list",
            "scope_id": "list-target",
        }

        old_source = build_versioned_cache_key(**source_kwargs)
        old_target = build_versioned_cache_key(**target_kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_change(
                task_id="task-123",
                board_list_ids=["list-source", "list-target"],
            )

        new_source = build_versioned_cache_key(**source_kwargs)
        new_target = build_versioned_cache_key(**target_kwargs)

        self.assertNotEqual(old_source, new_source)
        self.assertNotEqual(old_target, new_target)

    def test_duplicate_board_lists_are_invalidated_once(self):
        kwargs = {
            "namespace": "tasks",
            "scope": "board-list",
            "scope_id": "list-123",
        }

        initial_version = get_version(**kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_change(
                task_id="task-123",
                board_list_ids=["list-123", "list-123"],
            )

        final_version = get_version(**kwargs)

        self.assertEqual(final_version, initial_version + 1)

    def test_task_list_cache_key_is_user_specific(self):
        common_data = {
            "board_list_id": "list-123",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_list_cache_key(
            user_id="user-1",
            **common_data,
        )

        second_key = build_task_list_cache_key(
            user_id="user-2",
            **common_data,
        )

        self.assertNotEqual(first_key, second_key)

    def test_task_detail_cache_key_is_user_specific(self):
        common_data = {
            "task_id": "task-123",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_detail_cache_key(
            user_id="user-1",
            **common_data,
        )

        second_key = build_task_detail_cache_key(
            user_id="user-2",
            **common_data,
        )

        self.assertNotEqual(first_key, second_key)

    def test_task_list_cache_key_changes_when_global_organization_version_changes(self):
        common_data = {
            "board_list_id": "list-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_list_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="organization",
            scope_id="org-123",
        )

        second_key = build_task_list_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)

    def test_task_list_cache_key_changes_when_global_workspace_version_changes(self):
        common_data = {
            "board_list_id": "list-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_list_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="workspace",
            scope_id="workspace-123",
        )

        second_key = build_task_list_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)

    def test_task_detail_cache_key_changes_when_global_organization_version_changes(self):
        common_data = {
            "task_id": "task-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_detail_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="organization",
            scope_id="org-123",
        )

        second_key = build_task_detail_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)

    def test_task_detail_cache_key_changes_when_global_workspace_version_changes(self):
        common_data = {
            "task_id": "task-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_task_detail_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="workspace",
            scope_id="workspace-123",
        )

        second_key = build_task_detail_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)

    def test_invalidates_task_hierarchy_with_task_detail(self):
        old_key = build_task_hierarchy_cache_key(task_id="task-123")

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_detail(task_id="task-123")

        new_key = build_task_hierarchy_cache_key(task_id="task-123")

        self.assertNotEqual(old_key, new_key)


class TaskHierarchyCacheTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="hierarchy-owner@example.com",
            password="TestPassword123!",
        )

        cls.organization = create_organization(
            name="Hierarchy Test Organization",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Hierarchy Test Workspace",
            created_by=cls.owner,
            membership_policy=MembershipPolicy.PUBLIC,
        )

    def setUp(self):
        self.board = create_board(
            workspace=self.workspace,
            name=f"Board {self._testMethodName}",
            created_by=self.owner,
        )

        self.board_list = self.board.lists.get(position=1)

        self.task = Task.objects.create(
            board_list=self.board_list,
            title="Hierarchy test task",
            position=1,
            created_by=self.owner,
        )

    def test_get_task_hierarchy_caches_result(self):
        first_result = get_task_hierarchy(task_id=self.task.pk)

        with self.assertNumQueries(0):
            second_result = get_task_hierarchy(task_id=self.task.pk)

        self.assertEqual(first_result, second_result)
        self.assertEqual(first_result["task_id"], str(self.task.pk))
        self.assertEqual(first_result["board_list_id"], str(self.board_list.pk))
        self.assertEqual(first_result["board_id"], str(self.board.pk))
        self.assertEqual(first_result["workspace_id"], str(self.workspace.pk))
        self.assertEqual(
            first_result["organization_id"],
            str(self.organization.pk),
        )

    def test_get_task_hierarchy_returns_none_for_missing_task(self):
        result = get_task_hierarchy(
            task_id="00000000-0000-0000-0000-000000000000",
        )

        self.assertIsNone(result)

    def test_get_task_hierarchy_includes_soft_deleted_task(self):
        self.task.deleted_at = timezone.now()
        self.task.save(update_fields=["deleted_at", "updated_at"])

        hierarchy = get_task_hierarchy(task_id=self.task.pk)

        self.assertIsNotNone(hierarchy)
        self.assertTrue(hierarchy["task_deleted"])

    def test_get_task_hierarchy_includes_soft_deleted_parent(self):
        self.workspace.deleted_at = timezone.now()
        self.workspace.save(update_fields=["deleted_at"])

        hierarchy = get_task_hierarchy(task_id=self.task.pk)

        self.assertIsNotNone(hierarchy)
        self.assertTrue(hierarchy["workspace_deleted"])
        self.assertFalse(hierarchy["task_deleted"])

    def test_invalidate_task_detail_invalidates_hierarchy_cache(self):
        first_result = get_task_hierarchy(task_id=self.task.pk)

        self.assertIsNotNone(first_result)
        self.assertFalse(first_result["workspace_deleted"])

        self.workspace.deleted_at = timezone.now()
        self.workspace.save(update_fields=["deleted_at"])

        cached_result = get_task_hierarchy(task_id=self.task.pk)
        self.assertFalse(cached_result["workspace_deleted"])

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_task_detail(task_id=self.task.pk)

        refreshed_result = get_task_hierarchy(task_id=self.task.pk)

        self.assertIsNotNone(refreshed_result)
        self.assertTrue(refreshed_result["workspace_deleted"])
