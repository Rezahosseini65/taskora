from unittest.mock import patch
from types import SimpleNamespace

from django.test import TestCase

from rest_framework.exceptions import ValidationError

from apps.boards.models import Board
from apps.boards.serializers import (
    BoardCreateSerializer,
    BoardReadSerializer,
    BoardUpdateSerializer,
)
from apps.workspaces.models import Workspace
from .test_services import BoardServiceTestCase


class BoardCreateSerializerTests(BoardServiceTestCase):

    def get_request(self, user):
        return SimpleNamespace(user=user)

    def test_valid_data_creates_board(self):
        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "Product Roadmap",
                "description": "Roadmap board",
                "settings": {"color": "blue"},
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.name, "Product Roadmap")
        self.assertEqual(board.description, "Roadmap board")
        self.assertEqual(board.settings, {"color": "blue"})
        self.assertEqual(board.created_by, self.owner)
        self.assertTrue(
            Board.objects.filter(pk=board.pk).exists()
        )

    def test_create_generates_slug_when_not_provided(self):
        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "Product Roadmap",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.slug, "product-roadmap")

    def test_create_accepts_custom_slug(self):
        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "Product Roadmap",
                "slug": "custom-roadmap",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.slug, "custom-roadmap")

    def test_create_defaults_settings_to_empty_dict(self):
        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "Product Roadmap",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.settings, {})

    def test_create_rejects_empty_name(self):
        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "   ",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_create_rejects_duplicate_name(self):
        Board.objects.create(
            workspace=self.workspace,
            name="Existing Board",
            created_by=self.owner,
        )

        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": " existing board ",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_create_rejects_duplicate_slug(self):
        Board.objects.create(
            workspace=self.workspace,
            name="Existing Board",
            slug="existing-board",
            created_by=self.owner,
        )

        serializer = BoardCreateSerializer(
            data={
                "workspace": str(self.workspace.pk),
                "name": "Another Board",
                "slug": "existing-board",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)

    def test_create_rejects_unknown_workspace(self):
        import uuid

        serializer = BoardCreateSerializer(
            data={
                "workspace": str(uuid.uuid4()),
                "name": "Product Roadmap",
            },
            context={"request": self.get_request(self.owner)},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("workspace", serializer.errors)

    def test_create_uses_service(self):
        with patch(
            "apps.boards.serializers.create_board"
        ) as mocked_create:
            serializer = BoardCreateSerializer(
                data={
                    "workspace": str(self.workspace.pk),
                    "name": "Product Roadmap",
                },
                context={"request": self.get_request(self.owner)},
            )

            self.assertTrue(serializer.is_valid(), serializer.errors)
            serializer.save()

            mocked_create.assert_called_once()


class BoardUpdateSerializerTests(BoardServiceTestCase):
    def setUp(self):
        super().setUp()
        self.board = self.create_board()

    def get_serializer(self, data, partial=True):
        return BoardUpdateSerializer(
            instance=self.board,
            data=data,
            partial=partial,
            context={"request": self.get_request(self.owner)},
        )

    def get_request(self, user):
        return SimpleNamespace(user=user)

    def test_update_name(self):
        serializer = self.get_serializer({"name": "Updated Board"})

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.name, "Updated Board")

    def test_update_slug(self):
        serializer = self.get_serializer({"slug": "updated-board"})

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.slug, "updated-board")

    def test_update_description(self):
        serializer = self.get_serializer({
            "description": "Updated description",
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.description, "Updated description")

    def test_update_settings(self):
        serializer = self.get_serializer({
            "settings": {"color": "red"},
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.settings, {"color": "red"})

    def test_update_multiple_fields(self):
        serializer = self.get_serializer({
            "name": "Updated Board",
            "slug": "updated-board",
            "description": "Updated description",
            "settings": {"color": "green"},
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.name, "Updated Board")
        self.assertEqual(board.slug, "updated-board")
        self.assertEqual(board.description, "Updated description")
        self.assertEqual(board.settings, {"color": "green"})

    def test_update_preserves_unspecified_fields(self):
        self.board.description = "Original description"
        self.board.settings = {"color": "blue"}
        self.board.save()

        serializer = self.get_serializer({
            "name": "Updated Board",
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)

        board = serializer.save()

        self.assertEqual(board.name, "Updated Board")
        self.assertEqual(board.description, "Original description")
        self.assertEqual(board.settings, {"color": "blue"})

    def test_update_rejects_empty_name(self):
        serializer = self.get_serializer({"name": "   "})

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_update_rejects_duplicate_name(self):
        Board.objects.create(
            workspace=self.workspace,
            name="Another Board",
            slug="another-board",
            created_by=self.owner,
        )

        serializer = self.get_serializer({
            "name": "Another Board",
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_update_rejects_duplicate_slug(self):
        Board.objects.create(
            workspace=self.workspace,
            name="Another Board",
            slug="another-board",
            created_by=self.owner,
        )

        serializer = self.get_serializer({
            "slug": "another-board",
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)

    def test_update_rejects_workspace_change(self):
        another_workspace = Workspace.objects.create(
            organization=self.organization,
            name="Another Workspace",
            slug="another-workspace",
            created_by=self.owner,
        )

        serializer = self.get_serializer({
            "workspace": str(another_workspace.pk),
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn("workspace", serializer.errors)

    def test_update_rejects_created_by_change(self):
        serializer = self.get_serializer({
            "created_by": str(self.admin.pk),
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn("created_by", serializer.errors)

    def test_update_uses_service(self):
        with patch("apps.boards.serializers.update_board") as mocked_update:
            mocked_update.return_value = self.board

            serializer = self.get_serializer({
                "name": "Updated Board",
            })

            self.assertTrue(serializer.is_valid(), serializer.errors)
            serializer.save()

            mocked_update.assert_called_once()


class BoardReadSerializerTests(BoardServiceTestCase):
    def setUp(self):
        super().setUp()
        self.board = self.create_board()

    def test_returns_expected_fields(self):
        data = BoardReadSerializer(self.board).data

        expected_fields = {
            "id",
            "workspace",
            "name",
            "slug",
            "description",
            "created_by",
            "settings",
            "is_archived",
            "created_at",
            "updated_at",
        }

        self.assertEqual(set(data.keys()), expected_fields)

    def test_returns_correct_board_data(self):
        self.board.description = "Product roadmap"
        self.board.settings = {"color": "blue"}
        self.board.save()

        data = BoardReadSerializer(self.board).data

        self.assertEqual(data["id"], str(self.board.pk))
        self.assertEqual(data["workspace"], self.workspace.pk)
        self.assertEqual(data["name"], self.board.name)
        self.assertEqual(data["slug"], self.board.slug)
        self.assertEqual(data["description"], "Product roadmap")
        self.assertEqual(data["created_by"], self.owner.pk)
        self.assertEqual(data["settings"], {"color": "blue"})
        self.assertFalse(data["is_archived"])

    def test_all_fields_are_read_only(self):
        serializer = BoardReadSerializer()

        self.assertEqual(
            set(serializer.fields.keys()),
            set(serializer.Meta.read_only_fields),
        )

        self.assertTrue(
            all(field.read_only for field in serializer.fields.values())
        )
