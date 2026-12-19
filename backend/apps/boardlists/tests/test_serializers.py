from uuid import uuid4

from django.test import SimpleTestCase, TestCase

from apps.boardlists.models import BoardList
from apps.boards.models import Board
from apps.boards.services import create_board
from apps.boardlists.serializers import (
    BoardListCreateSerializer,
    BoardListUpdateSerializer,
    BoardListReorderSerializer,
    BoardListReadSerializer,
)
from apps.organizations.services import create_organization
from apps.workspaces.services import create_workspace
from apps.users.models import User


class BoardListCreateSerializerTests(SimpleTestCase):

    def test_valid_data(self):
        serializer = BoardListCreateSerializer(
            data={
                "name": "To Do",
                "description": "Tasks to do",
                "settings": {"color": "blue"},
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["name"], "To Do")
        self.assertEqual(
            serializer.validated_data["description"],
            "Tasks to do",
        )
        self.assertEqual(
            serializer.validated_data["settings"],
            {"color": "blue"},
        )

    def test_name_is_trimmed(self):
        serializer = BoardListCreateSerializer(
            data={"name": "  In Progress  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "In Progress",
        )

    def test_empty_name_is_invalid(self):
        serializer = BoardListCreateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_is_required(self):
        serializer = BoardListCreateSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_max_length(self):
        serializer = BoardListCreateSerializer(
            data={"name": "A" * 161}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_optional_fields_have_defaults(self):
        serializer = BoardListCreateSerializer(
            data={"name": "To Do"}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["description"],
            "",
        )
        self.assertEqual(
            serializer.validated_data["settings"],
            {},
        )


class BoardListUpdateSerializerTests(SimpleTestCase):

    def test_valid_partial_update(self):
        serializer = BoardListUpdateSerializer(
            data={"name": "  Doing  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Doing",
        )

    def test_empty_data_is_invalid(self):
        serializer = BoardListUpdateSerializer(data={})

        self.assertFalse(serializer.is_valid())

    def test_empty_name_is_invalid(self):
        serializer = BoardListUpdateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_name_max_length(self):
        serializer = BoardListUpdateSerializer(
            data={"name": "A" * 161}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_description_can_be_empty(self):
        serializer = BoardListUpdateSerializer(
            data={"description": ""}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["description"],
            "",
        )

    def test_settings_can_be_updated(self):
        serializer = BoardListUpdateSerializer(
            data={"settings": {"color": "red"}}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["settings"],
            {"color": "red"},
        )


class BoardListReorderSerializerTests(SimpleTestCase):

    def test_valid_ordered_list_ids(self):
        list_ids = [uuid4(), uuid4(), uuid4()]

        serializer = BoardListReorderSerializer(
            data={"ordered_list_ids": list_ids}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["ordered_list_ids"],
            list_ids,
        )

    def test_empty_list_is_invalid(self):
        serializer = BoardListReorderSerializer(
            data={"ordered_list_ids": []}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("ordered_list_ids", serializer.errors)

    def test_duplicate_ids_are_invalid(self):
        list_id = uuid4()

        serializer = BoardListReorderSerializer(
            data={
                "ordered_list_ids": [
                    list_id,
                    uuid4(),
                    list_id,
                ]
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("ordered_list_ids", serializer.errors)

    def test_invalid_uuid_is_rejected(self):
        serializer = BoardListReorderSerializer(
            data={
                "ordered_list_ids": [
                    "not-a-uuid",
                ]
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("ordered_list_ids", serializer.errors)

    def test_missing_ordered_list_ids_is_invalid(self):
        serializer = BoardListReorderSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("ordered_list_ids", serializer.errors)



class BoardListReadSerializerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="read-owner@example.com",
            password="test-password",
        )

        cls.organization = create_organization(
            name="Read Test Organization",
            created_by=cls.owner,
        )

        cls.workspace = create_workspace(
            organization=cls.organization,
            name="Read Test Workspace",
            created_by=cls.owner,
        )

        cls.board = create_board(
            workspace=cls.workspace,
            name="Read Test Board",
            created_by=cls.owner,
        )

        cls.board_list = BoardList.objects.get(
            board=cls.board,
            name="To Do",
        )

        cls.board_list.description = "Tasks to do"
        cls.board_list.settings = {"color": "blue"}
        cls.board_list.save(update_fields=["description", "settings"])

    def test_serialized_data_contains_expected_fields(self):
        serializer = BoardListReadSerializer(self.board_list)

        expected_fields = {
            "id",
            "board",
            "name",
            "position",
            "description",
            "settings",
            "is_archived",
            "created_at",
            "updated_at",
        }

        self.assertEqual(set(serializer.data.keys()), expected_fields)

    def test_serialized_data_contains_correct_values(self):
        serializer = BoardListReadSerializer(self.board_list)
        data = serializer.data

        self.assertEqual(data["id"], str(self.board_list.id))
        self.assertEqual(data["board"], self.board.id)
        self.assertEqual(data["name"], "To Do")
        self.assertEqual(data["position"], 1)
        self.assertEqual(data["description"], "Tasks to do")
        self.assertEqual(data["settings"], {"color": "blue"})
        self.assertFalse(data["is_archived"])

    def test_all_fields_are_read_only(self):
        serializer = BoardListReadSerializer()

        self.assertEqual(
            set(serializer.fields.keys()),
            set(serializer.Meta.read_only_fields),
        )

        for field in serializer.fields.values():
            self.assertTrue(field.read_only)
