from django.test import TestCase

from apps.boardlists.cache import (
    build_board_list_cache_key,
    cache_board_lists,
    get_cached_board_lists,
    invalidate_board_list_collection,
)
from common.cache.services import build_versioned_cache_key
from common.cache.versions import bump_version, get_version


class BoardListCacheTests(TestCase):

    def test_invalidates_board_list_collection(self):
        kwargs = {
            "app": "boardlists",
            "resource": "list",
            "scope": "board",
            "scope_id": "board-123",
        }

        old_key = build_versioned_cache_key(**kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_board_list_collection(board_id="board-123")

        new_key = build_versioned_cache_key(**kwargs)

        self.assertNotEqual(old_key, new_key)

    def test_invalidation_does_not_affect_another_board(self):
        first_kwargs = {
            "namespace": "boardlists",
            "scope": "board",
            "scope_id": "board-123",
        }
        second_kwargs = {
            "namespace": "boardlists",
            "scope": "board",
            "scope_id": "board-456",
        }

        first_version = get_version(**first_kwargs)
        second_version = get_version(**second_kwargs)

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_board_list_collection(board_id="board-123")

        self.assertEqual(
            get_version(**first_kwargs),
            first_version + 1,
        )
        self.assertEqual(
            get_version(**second_kwargs),
            second_version,
        )

    def test_board_list_cache_key_is_user_specific(self):
        common_data = {
            "board_id": "board-123",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_board_list_cache_key(
            user_id="user-1",
            **common_data,
        )

        second_key = build_board_list_cache_key(
            user_id="user-2",
            **common_data,
        )

        self.assertNotEqual(first_key, second_key)

    def test_cache_key_changes_when_organization_version_changes(self):
        common_data = {
            "board_id": "board-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_board_list_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="organization",
            scope_id="org-123",
        )

        second_key = build_board_list_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)

    def test_cache_key_changes_when_workspace_version_changes(self):
        common_data = {
            "board_id": "board-123",
            "user_id": "user-1",
            "organization_id": "org-123",
            "workspace_id": "workspace-123",
        }

        first_key = build_board_list_cache_key(**common_data)

        bump_version(
            namespace="access",
            scope="workspace",
            scope_id="workspace-123",
        )

        second_key = build_board_list_cache_key(**common_data)

        self.assertNotEqual(first_key, second_key)


    def test_cache_board_lists_stores_data(self):
        key = "boardlists:test:board-123"

        data = [
            {
                "id": "list-123",
                "name": "To Do",
                "position": 1,
            }
        ]

        cache_board_lists(key=key, data=data)

        self.assertEqual(get_cached_board_lists(key=key), data)

    def test_get_cached_board_lists_returns_none_for_missing_key(self):
        result = get_cached_board_lists(
            key="boardlists:missing:board-123",
        )

        self.assertIsNone(result)