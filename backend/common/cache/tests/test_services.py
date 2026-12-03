from django.core.cache import cache
from django.test import TestCase

from common.cache.services import (
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
)


class CacheServicesTests(TestCase):

    def setUp(self):
        cache.clear()

    def test_builds_versioned_key(self):
        key = build_versioned_cache_key(
            app="tasks",
            resource="list",
            scope="board-list",
            scope_id="list-123",
        )

        self.assertIn("tasks:list:board-list:list-123", key)
        self.assertTrue(key.endswith("version:1"))

    def test_key_includes_access_versions(self):
        key = build_versioned_cache_key(
            app="tasks",
            resource="list",
            scope="board-list",
            scope_id="list-123",
            user_id="user-123",
            access_scopes=(
                ("workspace", "workspace-123"),
                ("organization", "org-123"),
            ),
        )

        self.assertIn("user:user-123", key)
        self.assertIn("access:organization:org-123:version:1", key)
        self.assertIn("access:workspace:workspace-123:version:1", key)

    def test_access_scopes_require_user(self):
        with self.assertRaises(ValueError):
            build_versioned_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                access_scopes=(("workspace", "workspace-123"),),
            )

    def test_set_and_get_cached_value(self):
        set_cached_value("test:key", {"title": "Task"})

        self.assertEqual(
            get_cached_value("test:key"),
            {"title": "Task"},
        )

    def test_returns_default_for_missing_key(self):
        self.assertEqual(
            get_cached_value("missing:key", default="not-found"),
            "not-found",
        )

    def test_invalidate_scope_increments_version(self):
        kwargs = {
            "app": "tasks",
            "resource": "list",
            "scope": "board-list",
            "scope_id": "list-123",
        }

        old_key = build_versioned_cache_key(**kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_scope(
                namespace="tasks",
                scope="board-list",
                scope_id="list-123",
            )

        new_key = build_versioned_cache_key(**kwargs)

        self.assertNotEqual(old_key, new_key)
