from django.core.cache import cache
from django.test import SimpleTestCase

from common.cache.versions import (
    bump_version,
    get_version,
)


class CacheVersionTests(SimpleTestCase):

    def setUp(self):
        cache.clear()

    def test_initial_version_is_one(self):
        version = get_version(
            namespace="tasks",
            scope="board-list",
            scope_id="list-123",
        )

        self.assertEqual(version, 1)

    def test_bump_increments_version(self):
        kwargs = {
            "namespace": "tasks",
            "scope": "board-list",
            "scope_id": "list-123",
        }

        self.assertEqual(get_version(**kwargs), 1)
        self.assertEqual(bump_version(**kwargs), 2)
        self.assertEqual(get_version(**kwargs), 2)

    def test_versions_are_isolated_by_scope(self):
        first = get_version(
            namespace="tasks",
            scope="board-list",
            scope_id="list-123",
        )

        second = get_version(
            namespace="tasks",
            scope="board-list",
            scope_id="list-456",
        )

        self.assertEqual(first, 1)
        self.assertEqual(second, 1)

        bump_version(
            namespace="tasks",
            scope="board-list",
            scope_id="list-123",
        )

        self.assertEqual(
            get_version(
                namespace="tasks",
                scope="board-list",
                scope_id="list-456",
            ),
            1,
        )

    def test_access_versions_are_isolated_by_user(self):
        kwargs = {
            "namespace": "access",
            "scope": "workspace",
            "scope_id": "workspace-123",
        }

        first_user = get_version(**kwargs, user_id="user-1")
        second_user = get_version(**kwargs, user_id="user-2")

        self.assertEqual(first_user, 1)
        self.assertEqual(second_user, 1)

        bump_version(**kwargs, user_id="user-1")

        self.assertEqual(
            get_version(**kwargs, user_id="user-1"),
            2,
        )
        self.assertEqual(
            get_version(**kwargs, user_id="user-2"),
            1,
        )

    def test_rejects_missing_scope_id(self):
        with self.assertRaises(ValueError):
            get_version(
                namespace="tasks",
                scope="board-list",
                scope_id="",
            )
