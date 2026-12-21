from django.test import SimpleTestCase, TestCase

from apps.boards.serializers import (
    BoardCreateSerializer,
    BoardUpdateSerializer,
    BoardReadSerializer,
)
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.boards.services import create_board
from apps.users.models import User


class BoardCreateSerializerTests(SimpleTestCase):

    def test_valid_data(self):
        serializer = BoardCreateSerializer(
            data={
                "name": "Product Roadmap",
                "slug": "product-roadmap",
                "description": "Roadmap board",
                "settings": {"color": "blue"},
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Product Roadmap",
        )
        self.assertEqual(
            serializer.validated_data["slug"],
            "product-roadmap",
        )
        self.assertEqual(
            serializer.validated_data["description"],
            "Roadmap board",
        )
        self.assertEqual(
            serializer.validated_data["settings"],
            {"color": "blue"},
        )

    def test_name_is_trimmed(self):
        serializer = BoardCreateSerializer(
            data={"name": "  Product Roadmap  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Product Roadmap",
        )

    def test_empty_name_is_invalid(self):
        serializer = BoardCreateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_is_required(self):
        serializer = BoardCreateSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_max_length(self):
        serializer = BoardCreateSerializer(
            data={"name": "A" * 161}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_optional_fields_have_defaults(self):
        serializer = BoardCreateSerializer(
            data={"name": "Product Roadmap"}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["slug"],
            "",
        )
        self.assertEqual(
            serializer.validated_data["description"],
            "",
        )
        self.assertEqual(
            serializer.validated_data["settings"],
            {},
        )

    def test_custom_slug_is_accepted(self):
        serializer = BoardCreateSerializer(
            data={
                "name": "Product Roadmap",
                "slug": "custom-roadmap",
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["slug"],
            "custom-roadmap",
        )

    def test_invalid_slug_is_rejected(self):
        serializer = BoardCreateSerializer(
            data={
                "name": "Product Roadmap",
                "slug": "invalid slug",
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)


class BoardUpdateSerializerTests(SimpleTestCase):

    def test_valid_partial_update(self):
        serializer = BoardUpdateSerializer(
            data={"name": "  Updated Board  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Updated Board",
        )

    def test_empty_data_is_invalid(self):
        serializer = BoardUpdateSerializer(data={})

        self.assertFalse(serializer.is_valid())

    def test_empty_name_is_invalid(self):
        serializer = BoardUpdateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_max_length(self):
        serializer = BoardUpdateSerializer(
            data={"name": "A" * 161}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_slug_can_be_updated(self):
        serializer = BoardUpdateSerializer(
            data={"slug": "updated-roadmap"}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["slug"],
            "updated-roadmap",
        )

    def test_empty_slug_is_allowed(self):
        serializer = BoardUpdateSerializer(
            data={"slug": ""}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["slug"], "")

    def test_invalid_slug_is_rejected(self):
        serializer = BoardUpdateSerializer(
            data={"slug": "invalid slug"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)

    def test_description_can_be_empty(self):
        serializer = BoardUpdateSerializer(
            data={"description": ""}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["description"],
            "",
        )

    def test_settings_can_be_updated(self):
        serializer = BoardUpdateSerializer(
            data={"settings": {"color": "red"}}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["settings"],
            {"color": "red"},
        )

    def test_multiple_fields_can_be_updated(self):
        data = {
            "name": "Updated Board",
            "slug": "updated-board",
            "description": "Updated description",
            "settings": {"color": "green"},
        }

        serializer = BoardUpdateSerializer(data=data)

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data, data)


class BoardReadSerializerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="board-read-owner@example.com",
            password="test-password",
        )

        cls.organization = create_organization(
            name="Board Read Test Organization",
            created_by=cls.owner,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Board Read Test Workspace",
            created_by=cls.owner,
        )

        cls.board = create_board(
            workspace=cls.workspace,
            name="Board Read Test",
            created_by=cls.owner,
        )

        cls.board.description = "Product roadmap"
        cls.board.settings = {"color": "blue"}
        cls.board.save(update_fields=["description", "settings"])

    def test_serialized_data_contains_expected_fields(self):
        serializer = BoardReadSerializer(self.board)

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

        self.assertEqual(set(serializer.data.keys()), expected_fields)

    def test_serialized_data_contains_correct_values(self):
        serializer = BoardReadSerializer(self.board)
        data = serializer.data

        self.assertEqual(data["id"], str(self.board.id))
        self.assertEqual(data["workspace"], self.workspace.id)
        self.assertEqual(data["name"], "Board Read Test")
        self.assertEqual(data["slug"], "board-read-test")
        self.assertEqual(data["description"], "Product roadmap")
        self.assertEqual(data["created_by"], self.owner.id)
        self.assertEqual(data["settings"], {"color": "blue"})
        self.assertFalse(data["is_archived"])

    def test_all_fields_are_read_only(self):
        serializer = BoardReadSerializer()

        self.assertEqual(
            set(serializer.fields.keys()),
            set(serializer.Meta.read_only_fields),
        )

        for field in serializer.fields.values():
            self.assertTrue(field.read_only)
