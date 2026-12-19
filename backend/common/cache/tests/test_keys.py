from django.test import SimpleTestCase

from common.cache.keys import build_cache_key


class BuildCacheKeyTests(SimpleTestCase):

    def test_builds_key_without_user(self):
        key = build_cache_key(
            app="tasks",
            resource="detail",
            scope="task",
            scope_id="task-123",
        )

        self.assertEqual(
            key,
            "taskora:v1:tasks:detail:task:task-123:version:1",
        )

    def test_builds_key_with_user(self):
        key = build_cache_key(
            app="tasks",
            resource="list",
            scope="board-list",
            scope_id="list-123",
            user_id="user-456",
            version=2,
        )

        self.assertEqual(
            key,
            "taskora:v1:tasks:list:board-list:list-123:user:user-456:version:2",
        )

    def test_rejects_missing_scope_id(self):
        with self.assertRaises(ValueError):
            build_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id=None,
            )

    def test_rejects_invalid_version(self):
        with self.assertRaises(ValueError):
            build_cache_key(
                app="tasks",
                resource="list",
                scope="board-list",
                scope_id="list-123",
                version=0,
            )

    def test_rejects_missing_required_values(self):
        with self.assertRaises(ValueError):
            build_cache_key(
                app="",
                resource="list",
                scope="board-list",
                scope_id="list-123",
            )
