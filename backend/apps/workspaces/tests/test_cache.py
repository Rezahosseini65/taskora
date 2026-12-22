
from django.core.cache import cache
from django.test import TestCase

from apps.workspaces.cache import (
    build_workspace_list_cache_key,
    invalidate_workspace_collection,
    get_cached_workspaces,
    cache_workspaces,
)


class WorkspaceCacheTests(TestCase):

    def setUp(self):
        cache.clear()

        self.organization_id = "organization-uuid-1"
        self.user_id = "user-uuid-1"

    def tearDown(self):
        cache.clear()

    def _build_key(
        self,
        *,
        organization_id=None,
        user_id=None,
    ):
        return build_workspace_list_cache_key(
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

    def test_get_cached_workspaces_returns_none_when_cache_is_empty(self):
        key = self._build_key()

        self.assertIsNone(
            get_cached_workspaces(key=key)
        )

    def test_cache_workspaces_stores_data(self):
        key = self._build_key()
        data = [
            {
                "id": "workspace-1",
                "name": "Workspace 1",
            },
            {
                "id": "workspace-2",
                "name": "Workspace 2",
            },
        ]

        cache_workspaces(
            key=key,
            data=data,
        )

        self.assertEqual(
            get_cached_workspaces(key=key),
            data,
        )

    def test_cache_workspaces_stores_empty_list(self):
        key = self._build_key()

        cache_workspaces(
            key=key,
            data=[],
        )

        self.assertEqual(
            get_cached_workspaces(key=key),
            [],
        )

    def test_cache_data_is_isolated_between_users(self):
        first_key = self._build_key()

        second_key = self._build_key(
            user_id="user-uuid-2",
        )

        first_data = [{"id": "workspace-1"}]

        cache_workspaces(
            key=first_key,
            data=first_data,
        )

        self.assertEqual(
            get_cached_workspaces(key=first_key),
            first_data,
        )

        self.assertIsNone(
            get_cached_workspaces(key=second_key)
        )

    # ------------------------------------------------------------------
    # Cache invalidation tests
    # ------------------------------------------------------------------

    def test_invalidate_workspace_collection_invalidates_organization_cache(self):
        old_key = self._build_key()
        data = [{"id": "workspace-1"}]

        cache_workspaces(
            key=old_key,
            data=data,
        )

        self.assertEqual(
            get_cached_workspaces(key=old_key),
            data,
        )

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_workspace_collection(
                organization_id=self.organization_id,
            )

        new_key = self._build_key()

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(
            get_cached_workspaces(key=new_key)
        )

    def test_invalidation_does_not_affect_another_organization(self):
        first_old_key = self._build_key()

        second_key = self._build_key(
            organization_id="organization-uuid-2",
        )

        first_data = [{"id": "workspace-1"}]
        second_data = [{"id": "workspace-2"}]

        cache_workspaces(
            key=first_old_key,
            data=first_data,
        )
        cache_workspaces(
            key=second_key,
            data=second_data,
        )

        with self.captureOnCommitCallbacks(execute=True):
            invalidate_workspace_collection(
                organization_id=self.organization_id,
            )

        first_new_key = self._build_key(
            organization_id=self.organization_id,
        )

        self.assertNotEqual(first_old_key, first_new_key)
        self.assertIsNone(
            get_cached_workspaces(key=first_new_key)
        )

        self.assertEqual(
            get_cached_workspaces(key=second_key),
            second_data,
        )
