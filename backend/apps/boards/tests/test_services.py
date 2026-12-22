from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.boards.models import Board
from apps.boards.services import (
    create_board,
    update_board,
    archive_board,
    unarchive_board,
    delete_board,
    restore_board,
)
from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
    OrganizationRole,
)
from apps.organizations.services import create_organization
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.workspaces.services import create_workspace
from django.core.cache import cache

from apps.boards.cache import (
    build_board_list_cache_key,
    get_cached_boards,
    cache_boards,
)

class BoardServiceTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="owner@example.com",
            password="test-password",
        )
        cls.admin = User.objects.create_user(
            email="admin@example.com",
            password="test-password",
        )
        cls.member = User.objects.create_user(
            email="member@example.com",
            password="test-password",
        )
        cls.non_member = User.objects.create_user(
            email="nonmember@example.com",
            password="test-password",
        )

        cls.organization = create_organization(
            name="Test Organization",
            created_by=cls.owner,
        )

        OrganizationMembership.objects.create(
            organization=cls.organization,
            user=cls.admin,
            role=OrganizationRole.ADMIN,
        )
        OrganizationMembership.objects.create(
            organization=cls.organization,
            user=cls.member,
            role=OrganizationRole.MEMBER,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Test Workspace",
            created_by=cls.owner,
        )

        WorkspaceMembership.objects.create(
            workspace=cls.workspace,
            user=cls.admin,
            role=WorkspaceRole.ADMIN,
        )
        WorkspaceMembership.objects.create(
            workspace=cls.workspace,
            user=cls.member,
            role=WorkspaceRole.MEMBER,
        )

    def create_board(self, name="Development"):
        return create_board(
            workspace=self.workspace,
            name=name,
            created_by=self.owner,
        )

    def create_lifecycle_boards(self):
        active_board = self.create_board("Active Board")

        archived_board = self.create_board("Archived Board")
        archived_board.is_archived = True
        archived_board.save(
            update_fields=["is_archived", "updated_at"]
        )

        deleted_board = self.create_board("Deleted Board")
        deleted_board.soft_delete()

        return active_board, archived_board, deleted_board

    def assert_all_operations_rejected(
        self,
        *,
        actor,
        active_board,
        archived_board,
        deleted_board,
    ):
        operations = [
            (
                "create",
                lambda: create_board(
                    workspace=self.workspace,
                    name="Unauthorized Board",
                    created_by=actor,
                ),
            ),
            (
                "update",
                lambda: update_board(
                    board=active_board,
                    actor=actor,
                    name="Unauthorized Update",
                ),
            ),
            (
                "archive",
                lambda: archive_board(
                    board=active_board,
                    actor=actor,
                ),
            ),
            (
                "unarchive",
                lambda: unarchive_board(
                    board=archived_board,
                    actor=actor,
                ),
            ),
            (
                "delete",
                lambda: delete_board(
                    board=active_board,
                    actor=actor,
                ),
            ),
            (
                "restore",
                lambda: restore_board(
                    board=deleted_board,
                    actor=actor,
                ),
            ),
        ]

        for operation_name, operation in operations:
            with self.subTest(operation=operation_name):
                with self.assertRaises(ValidationError):
                    operation()


# ---------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------


class CreateBoardTests(BoardServiceTestCase):

    def test_owner_can_create_board(self):
        board = self.create_board()

        self.assertEqual(board.workspace, self.workspace)
        self.assertEqual(board.created_by, self.owner)
        self.assertEqual(board.name, "Development")
        self.assertEqual(board.slug, "development")
        self.assertEqual(board.settings, {})
        self.assertFalse(board.is_archived)
        self.assertIsNone(board.deleted_at)

    def test_admin_can_create_board(self):
        board = create_board(
            workspace=self.workspace,
            name="Marketing",
            created_by=self.admin,
        )

        self.assertEqual(board.created_by, self.admin)
        self.assertEqual(board.name, "Marketing")

    def test_created_board_is_saved_in_database(self):
        board = self.create_board()

        self.assertTrue(
            Board.objects.filter(pk=board.pk).exists()
        )

    def test_create_board_with_custom_values(self):
        board = create_board(
            workspace=self.workspace,
            name="Operations",
            slug="operations-custom",
            description="Operations board",
            settings={"color": "blue"},
            created_by=self.owner,
        )

        self.assertEqual(board.slug, "operations-custom")
        self.assertEqual(board.description, "Operations board")
        self.assertEqual(board.settings, {"color": "blue"})

    def test_none_settings_are_saved_as_empty_dict(self):
        board = create_board(
            workspace=self.workspace,
            name="Empty Settings",
            settings=None,
            created_by=self.owner,
        )

        self.assertEqual(board.settings, {})

    def test_creating_board_creates_three_default_lists(self):
        board = self.create_board()

        lists = list(board.lists.order_by("position"))

        self.assertEqual(len(lists), 3)

        self.assertEqual(
            [(item.name, item.position) for item in lists],
            [
                ("To Do", 1),
                ("In Progress", 2),
                ("Done", 3),
            ],
        )

    def test_default_lists_are_active(self):
        board = self.create_board()

        for board_list in board.lists.all():
            self.assertFalse(board_list.is_archived)
            self.assertIsNone(board_list.deleted_at)

    def test_member_cannot_create_board(self):
        with self.assertRaises(ValidationError):
            create_board(
                workspace=self.workspace,
                name="Support",
                created_by=self.member,
            )

    def test_non_member_cannot_create_board(self):
        with self.assertRaises(ValidationError):
            create_board(
                workspace=self.workspace,
                name="Private Board",
                created_by=self.non_member,
            )

    def test_cannot_create_board_in_deleted_workspace(self):
        self.workspace.soft_delete()

        with self.assertRaises(ValidationError):
            self.create_board()


# ---------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------


class UpdateBoardTests(BoardServiceTestCase):

    def setUp(self):
        self.board = self.create_board()

    def test_owner_can_update_board(self):
        board = update_board(
            board=self.board,
            actor=self.owner,
            name="Updated Development",
            description="Updated description",
            settings={"color": "blue"},
        )

        self.assertEqual(board.name, "Updated Development")
        self.assertEqual(board.description, "Updated description")
        self.assertEqual(board.settings, {"color": "blue"})

    def test_admin_can_update_board(self):
        board = update_board(
            board=self.board,
            actor=self.admin,
            name="Marketing",
        )

        self.assertEqual(board.name, "Marketing")

    def test_member_cannot_update_board(self):
        with self.assertRaises(ValidationError):
            update_board(
                board=self.board,
                actor=self.member,
                name="Unauthorized Update",
            )

    def test_non_member_cannot_update_board(self):
        with self.assertRaises(ValidationError):
            update_board(
                board=self.board,
                actor=self.non_member,
                name="Unauthorized Update",
            )

    def test_archived_board_cannot_be_updated(self):
        self.board.is_archived = True
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

        with self.assertRaises(ValidationError):
            update_board(
                board=self.board,
                actor=self.owner,
                name="Updated Development",
            )

    def test_deleted_board_cannot_be_updated(self):
        self.board.soft_delete()

        with self.assertRaises(ValidationError):
            update_board(
                board=self.board,
                actor=self.owner,
                name="Updated Development",
            )

    def test_unspecified_fields_remain_unchanged(self):
        original_description = self.board.description
        original_settings = self.board.settings
        original_slug = self.board.slug

        board = update_board(
            board=self.board,
            actor=self.owner,
            name="New Development",
        )

        self.assertEqual(board.name, "New Development")
        self.assertEqual(board.description, original_description)
        self.assertEqual(board.settings, original_settings)
        self.assertEqual(board.slug, original_slug)

    def test_can_update_slug(self):
        board = update_board(
            board=self.board,
            actor=self.owner,
            slug="new-development",
        )

        self.assertEqual(board.slug, "new-development")

    def test_can_update_settings(self):
        board = update_board(
            board=self.board,
            actor=self.owner,
            settings={"color": "red", "icon": "code"},
        )

        self.assertEqual(
            board.settings,
            {"color": "red", "icon": "code"},
        )

    def test_can_update_description(self):
        board = update_board(
            board=self.board,
            actor=self.owner,
            description="New description",
        )

        self.assertEqual(board.description, "New description")


# ---------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------


class ArchiveBoardTests(BoardServiceTestCase):

    def setUp(self):
        self.board = self.create_board()

    def test_owner_can_archive_board(self):
        board = archive_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertTrue(board.is_archived)
        self.assertIsNone(board.deleted_at)

    def test_admin_can_archive_board(self):
        board = archive_board(
            board=self.board,
            actor=self.admin,
        )

        self.assertTrue(board.is_archived)

    def test_member_cannot_archive_board(self):
        with self.assertRaises(ValidationError):
            archive_board(
                board=self.board,
                actor=self.member,
            )

    def test_non_member_cannot_archive_board(self):
        with self.assertRaises(ValidationError):
            archive_board(
                board=self.board,
                actor=self.non_member,
            )

    def test_cannot_archive_already_archived_board(self):
        self.board.is_archived = True
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

        with self.assertRaises(ValidationError):
            archive_board(
                board=self.board,
                actor=self.owner,
            )

    def test_cannot_archive_deleted_board(self):
        self.board.soft_delete()

        with self.assertRaises(ValidationError):
            archive_board(
                board=self.board,
                actor=self.owner,
            )


# ---------------------------------------------------------------------
# Unarchive
# ---------------------------------------------------------------------


class UnarchiveBoardTests(BoardServiceTestCase):

    def setUp(self):
        self.board = self.create_board()
        self.board.is_archived = True
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

    def test_owner_can_unarchive_board(self):
        board = unarchive_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertFalse(board.is_archived)
        self.assertIsNone(board.deleted_at)

    def test_admin_can_unarchive_board(self):
        board = unarchive_board(
            board=self.board,
            actor=self.admin,
        )

        self.assertFalse(board.is_archived)

    def test_member_cannot_unarchive_board(self):
        with self.assertRaises(ValidationError):
            unarchive_board(
                board=self.board,
                actor=self.member,
            )

    def test_non_member_cannot_unarchive_board(self):
        with self.assertRaises(ValidationError):
            unarchive_board(
                board=self.board,
                actor=self.non_member,
            )

    def test_cannot_unarchive_active_board(self):
        self.board.is_archived = False
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

        with self.assertRaises(ValidationError):
            unarchive_board(
                board=self.board,
                actor=self.owner,
            )

    def test_cannot_unarchive_deleted_board(self):
        self.board.soft_delete()

        with self.assertRaises(ValidationError):
            unarchive_board(
                board=self.board,
                actor=self.owner,
            )


# ---------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------


class DeleteBoardTests(BoardServiceTestCase):

    def setUp(self):
        self.board = self.create_board()

    def test_owner_can_delete_board(self):
        board = delete_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertIsNotNone(board.deleted_at)

        self.assertTrue(
            Board.all_objects.filter(pk=board.pk).exists()
        )
        self.assertFalse(
            Board.objects.filter(pk=board.pk).exists()
        )

    def test_admin_can_delete_board(self):
        board = delete_board(
            board=self.board,
            actor=self.admin,
        )

        self.assertIsNotNone(board.deleted_at)

    def test_member_cannot_delete_board(self):
        with self.assertRaises(ValidationError):
            delete_board(
                board=self.board,
                actor=self.member,
            )

    def test_non_member_cannot_delete_board(self):
        with self.assertRaises(ValidationError):
            delete_board(
                board=self.board,
                actor=self.non_member,
            )

    def test_cannot_delete_already_deleted_board(self):
        self.board.soft_delete()

        with self.assertRaises(ValidationError):
            delete_board(
                board=self.board,
                actor=self.owner,
            )

    def test_can_delete_archived_board(self):
        self.board.is_archived = True
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

        board = delete_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertTrue(board.is_archived)
        self.assertIsNotNone(board.deleted_at)


# ---------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------


class RestoreBoardTests(BoardServiceTestCase):

    def setUp(self):
        self.board = self.create_board()
        self.board.soft_delete()

    def test_owner_can_restore_board(self):
        board = restore_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertIsNone(board.deleted_at)

        self.assertTrue(
            Board.objects.filter(pk=board.pk).exists()
        )

    def test_admin_can_restore_board(self):
        board = restore_board(
            board=self.board,
            actor=self.admin,
        )

        self.assertIsNone(board.deleted_at)

    def test_member_cannot_restore_board(self):
        with self.assertRaises(ValidationError):
            restore_board(
                board=self.board,
                actor=self.member,
            )

    def test_non_member_cannot_restore_board(self):
        with self.assertRaises(ValidationError):
            restore_board(
                board=self.board,
                actor=self.non_member,
            )

    def test_cannot_restore_active_board(self):
        self.board.restore()

        with self.assertRaises(ValidationError):
            restore_board(
                board=self.board,
                actor=self.owner,
            )

    def test_archive_status_is_preserved_after_restore(self):
        self.board.is_archived = True
        self.board.save(
            update_fields=["is_archived", "updated_at"]
        )

        board = restore_board(
            board=self.board,
            actor=self.owner,
        )

        self.assertTrue(board.is_archived)
        self.assertIsNone(board.deleted_at)


# ---------------------------------------------------------------------
# Organization and Workspace access
# ---------------------------------------------------------------------


class BoardAccessControlTests(BoardServiceTestCase):

    def setUp(self):
        (
            self.active_board,
            self.archived_board,
            self.deleted_board,
        ) = self.create_lifecycle_boards()

    def test_suspended_organization_member_cannot_manage_boards(self):
        suspended_user = User.objects.create_user(
            email="suspended-org@example.com",
            password="test-password",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=suspended_user,
            role=OrganizationRole.MEMBER,
            status=OrganizationMembershipStatus.SUSPENDED,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=suspended_user,
            role=WorkspaceRole.ADMIN,
        )

        self.assert_all_operations_rejected(
            actor=suspended_user,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_suspended_workspace_member_cannot_manage_boards(self):
        suspended_user = User.objects.create_user(
            email="suspended-workspace@example.com",
            password="test-password",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=suspended_user,
            role=OrganizationRole.MEMBER,
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=suspended_user,
            role=WorkspaceRole.ADMIN,
            status=WorkspaceMembershipStatus.SUSPENDED,
        )

        self.assert_all_operations_rejected(
            actor=suspended_user,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_organization_member_without_workspace_membership_cannot_manage_boards(
        self,
    ):
        user = User.objects.create_user(
            email="organization-only@example.com",
            password="test-password",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=user,
            role=OrganizationRole.ADMIN,
        )

        self.assert_all_operations_rejected(
            actor=user,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_workspace_member_without_organization_membership_cannot_manage_boards(
        self,
    ):
        user = User.objects.create_user(
            email="workspace-only@example.com",
            password="test-password",
        )

        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=user,
            role=WorkspaceRole.ADMIN,
        )

        self.assert_all_operations_rejected(
            actor=user,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_workspace_member_role_cannot_manage_boards(self):
        self.assert_all_operations_rejected(
            actor=self.member,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_non_member_cannot_manage_boards(self):
        self.assert_all_operations_rejected(
            actor=self.non_member,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_cannot_manage_boards_when_workspace_is_deleted(self):
        self.workspace.soft_delete()

        self.assert_all_operations_rejected(
            actor=self.owner,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )

    def test_cannot_manage_boards_when_organization_is_deleted(self):
        self.organization.deleted_at = timezone.now()
        self.organization.save(
            update_fields=["deleted_at", "updated_at"]
        )

        self.assert_all_operations_rejected(
            actor=self.owner,
            active_board=self.active_board,
            archived_board=self.archived_board,
            deleted_board=self.deleted_board,
        )


# ---------------------------------------------------------------------
# Cache invalidation
# ---------------------------------------------------------------------

class BoardServiceCacheInvalidationTests(BoardServiceTestCase):

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _build_cache_key(self):
        return build_board_list_cache_key(
            workspace_id=self.workspace.pk,
            organization_id=self.organization.pk,
            user_id=self.owner.pk,
        )

    def _prime_cache(self):
        old_key = self._build_cache_key()
        data = [{"id": "cached-board", "name": "Cached Board"}]

        cache_boards(key=old_key, data=data)

        self.assertEqual(
            get_cached_boards(key=old_key),
            data,
        )

        return old_key

    def _assert_cache_invalidated(self, old_key):
        new_key = self._build_cache_key()

        self.assertNotEqual(old_key, new_key)
        self.assertIsNone(get_cached_boards(key=new_key))

    def test_create_board_invalidates_workspace_cache(self):
        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            self.create_board("New Board")

        self._assert_cache_invalidated(old_key)

    def test_update_board_invalidates_workspace_cache(self):
        board = self.create_board()
        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            update_board(
                board=board,
                actor=self.owner,
                name="Updated Board",
            )

        self._assert_cache_invalidated(old_key)

    def test_archive_board_invalidates_workspace_cache(self):
        board = self.create_board()
        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            archive_board(
                board=board,
                actor=self.owner,
            )

        self._assert_cache_invalidated(old_key)

    def test_unarchive_board_invalidates_workspace_cache(self):
        board = self.create_board()
        board.is_archived = True
        board.save(update_fields=["is_archived", "updated_at"])

        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            unarchive_board(
                board=board,
                actor=self.owner,
            )

        self._assert_cache_invalidated(old_key)

    def test_delete_board_invalidates_workspace_cache(self):
        board = self.create_board()
        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            delete_board(
                board=board,
                actor=self.owner,
            )

        self._assert_cache_invalidated(old_key)

    def test_restore_board_invalidates_workspace_cache(self):
        board = self.create_board()
        board.soft_delete()

        old_key = self._prime_cache()

        with self.captureOnCommitCallbacks(execute=True):
            restore_board(
                board=board,
                actor=self.owner,
            )

        self._assert_cache_invalidated(old_key)