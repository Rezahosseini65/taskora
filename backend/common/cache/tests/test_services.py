from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

from common.cache.services import (
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
)
from common.cache.versions import get_version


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


    def test_global_invalidation_does_not_change_user_version(self):
        global_kwargs = {
            "namespace": "access",
            "scope": "organization",
            "scope_id": "org-123",
        }
        user_kwargs = {
            **global_kwargs,
            "user_id": "user-123",
        }

        global_version_before = get_version(**global_kwargs)
        user_version_before = get_version(**user_kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_scope(**global_kwargs)

        global_version_after = get_version(**global_kwargs)
        user_version_after = get_version(**user_kwargs)

        self.assertEqual(
            global_version_after,
            global_version_before + 1,
        )
        self.assertEqual(
            user_version_after,
            user_version_before,
        )

    def test_user_invalidation_does_not_change_global_version(self):
        global_kwargs = {
            "namespace": "access",
            "scope": "organization",
            "scope_id": "org-123",
        }
        user_kwargs = {
            **global_kwargs,
            "user_id": "user-123",
        }

        global_version_before = get_version(**global_kwargs)
        user_version_before = get_version(**user_kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_scope(**user_kwargs)

        global_version_after = get_version(**global_kwargs)
        user_version_after = get_version(**user_kwargs)

        self.assertEqual(
            global_version_after,
            global_version_before,
        )
        self.assertEqual(
            user_version_after,
            user_version_before + 1,
        )

    def test_key_includes_global_access_versions(self):
        with patch(
            "common.cache.services.get_version",
            return_value=7,
        ):
            key = build_versioned_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                user_id="user-123",
                global_access_scopes=(
                    ("organization", "org-123"),
                ),
            )

        self.assertIn(
            "global:organization:org-123:version:7",
            key,
        )

    def test_global_access_version_changes_key(self):
        with patch(
            "common.cache.services.get_version"
        ) as mocked_get_version:
            mocked_get_version.side_effect = [1, 1, 1, 2]

            first_key = build_versioned_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                user_id="user-123",
                global_access_scopes=(
                    ("organization", "org-123"),
                ),
            )

            second_key = build_versioned_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                user_id="user-123",
                global_access_scopes=(
                    ("organization", "org-123"),
                ),
            )

        self.assertNotEqual(first_key, second_key)

    def test_global_and_user_access_versions_are_separate(self):
        with patch(
            "common.cache.services.get_version",
            return_value=7,
        ):
            key = build_versioned_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                user_id="user-123",
                global_access_scopes=(
                    ("organization", "org-123"),
                ),
                access_scopes=(
                    ("organization", "org-123"),
                ),
            )

        self.assertIn(
            "global:organization:org-123:version:7",
            key,
        )
        self.assertIn(
            "access:organization:org-123:version:7",
            key,
        )

    def test_access_scope_order_does_not_change_key(self):
        common = {
            "app": "tasks",
            "resource": "list",
            "scope": "board-list",
            "scope_id": "list-123",
            "user_id": "user-123",
        }

        first_key = build_versioned_cache_key(
            **common,
            global_access_scopes=(
                ("organization", "org-123"),
                ("workspace", "workspace-123"),
            ),
            access_scopes=(
                ("organization", "org-123"),
                ("workspace", "workspace-123"),
            ),
        )

        second_key = build_versioned_cache_key(
            **common,
            global_access_scopes=(
                ("workspace", "workspace-123"),
                ("organization", "org-123"),
            ),
            access_scopes=(
                ("workspace", "workspace-123"),
                ("organization", "org-123"),
            ),
        )

        self.assertEqual(first_key, second_key)
