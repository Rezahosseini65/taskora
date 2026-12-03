from django.test import TestCase

from common.cache.services import build_versioned_cache_key
from apps.tasks.cache import (
    invalidate_task_change,
    invalidate_task_detail,
    invalidate_task_list,
)
from common.cache.versions import get_version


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
