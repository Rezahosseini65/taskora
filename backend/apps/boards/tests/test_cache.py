
from django.test import TestCase
from django.core.cache import cache

from apps.boards.cache import (
    build_board_list_cache_key,
    invalidate_board_collection,
    get_cached_boards,
    cache_boards,
)


class BoardCacheTests(TestCase):

    def setUp(self):
        cache.clear()

        self.workspace_id = "workspace-uuid-1"
        self.organization_id = "organization-uuid-1"
        self.user_id = "user-uuid-1"

    def tearDown(self):
        cache.clear()

    def _build_key(
        self,
        *,
        workspace_id=None,
        organization_id=None,
        user_id=None,
    ):
        return build_board_list_cache_key(
            workspace_id=workspace_id or self.workspace_id,
            organization_id=organization_id or self.organization_id,
            user_id=user_id or self.user_id,
        )

    # ------------------------------------------------------------------
    # Cache key tests
    # ------------------------------------------------------------------

    def test_build_cache_key_returns_string(self):
        key = self._build_key()

        self.assertIsInstance(key, str)
        self.assertTrue(key)

    def test_cache_key_is_deterministic(self):
        first_key = self._build_key()
        second_key = self._build_key()

        self.assertEqual(first_key, second_key)

    def test_different_workspaces_have_different_keys(self):
        first_key = self._build_key()

        second_key = self._build_key(
            workspace_id="workspace-uuid-2",
        )

        self.assertNotEqual(first_key, second_key)

    def test_different_organizations_have_different_keys(self):
        first_key = self._build_key()

        second_key = self._build_key(
            organization_id="organization-uuid-2",
        )

        self.assertNotEqual(first_key, second_key)

    def test_different_users_have_different_keys(self):
        first_key = self._build_key()

        second_key = self._build_key(
            user_id="user-uuid-2",
        )

        self.assertNotEqual(first_key, second_key)

    # ------------------------------------------------------------------
    # Cache read/write tests
    # ------------------------------------------------------------------

    def test_get_cached_boards_returns_none_when_cache_is_empty(self):
        key = self._build_key()

        self.assertIsNone(
            get_cached_boards(key=key)
        )

    def test_cache_boards_stores_data(self):
        key = self._build_key()
        data = [
            {
                "id": "board-1",
                "name": "Board 1",
            },
            {
                "id": "board-2",
                "name": "Board 2",
            },
        ]

        cache_boards(
            key=key,
            data=data,
        )

        self.assertEqual(
            get_cached_boards(key=key),
            data,
        )

    def test_cache_boards_stores_empty_list(self):
        key = self._build_key()

        cache_boards(
            key=key,
            data=[],
        )

        self.assertEqual(
            get_cached_boards(key=key),
            [],
        )

    def test_cache_data_is_isolated_between_users(self):
        first_key = self._build_key()

        second_key = self._build_key(
            user_id="user-uuid-2",
        )

        first_data = [{"id": "board-1"}]

        cache_boards(
            key=first_key,
            data=first_data,
        )

        self.assertEqual(
            get_cached_boards(key=first_key),
            first_data,
        )

        self.assertIsNone(
            get_cached_boards(key=second_key)
        )

    # ------------------------------------------------------------------
    # Cache invalidation tests
    # ------------------------------------------------------------------
    
    def test_invalidate_board_collection_invalidates_workspace_cache(self):
        old_key = self._build_key()
        data = [{"id": "board-1"}]

        cache_boards(key=old_key, data=data)

        self.assertEqual(get_cached_boards(key=old_key), data)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_board_collection(
                workspace_id=self.workspace_id,
            )

        new_key = self._build_key()

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(get_cached_boards(key=new_key))

    def test_invalidation_does_not_affect_another_workspace(self):
        first_old_key = self._build_key()

        second_key = self._build_key(
            workspace_id="workspace-uuid-2",
        )

        first_data = [{"id": "board-1"}]
        second_data = [{"id": "board-2"}]

        cache_boards(key=first_old_key, data=first_data)
        cache_boards(key=second_key, data=second_data)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_board_collection(
                workspace_id=self.workspace_id,
            )

        first_new_key = self._build_key(
            workspace_id=self.workspace_id,
        )

        self.assertNotEqual(first_old_key, first_new_key)
        self.assertIsNone(get_cached_boards(key=first_new_key))

        self.assertEqual(
            get_cached_boards(key=second_key),
            second_data,
        )
