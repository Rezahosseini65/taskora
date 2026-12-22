from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.organizations.models import Organization
from apps.workspaces.models import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.workspaces.serializers import (
    WorkspaceCreateSerializer,
    WorkspaceMemberRoleUpdateSerializer,
    WorkspaceMembershipReadSerializer,
    WorkspaceOwnershipTransferSerializer,
    WorkspaceReadSerializer,
    WorkspaceUpdateSerializer,
)


User = get_user_model()


class WorkspaceReadSerializerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="workspace_owner@example.com",
            password="test-password",
        )
        self.organization = Organization.objects.create(
            name="Test Organization",
            slug="test-organization",
            created_by=self.user,
        )
        self.workspace = Workspace.objects.create(
            organization=self.organization,
            name="Test Workspace",
            created_by=self.user,
        )

    def test_serializes_expected_fields(self):
        serializer = WorkspaceReadSerializer(self.workspace)

        expected_fields = {
            "id",
            "organization",
            "name",
            "slug",
            "description",
            "created_by",
            "settings",
            "membership_policy",
            "created_at",
            "updated_at",
        }

        self.assertEqual(set(serializer.data.keys()), expected_fields)

    def test_all_fields_are_read_only(self):
        serializer = WorkspaceReadSerializer()

        self.assertEqual(
            set(serializer.Meta.read_only_fields),
            set(serializer.fields.keys()),
        )

        for field in serializer.fields.values():
            self.assertTrue(field.read_only)


class WorkspaceCreateSerializerTests(TestCase):
    def test_valid_data(self):
        serializer = WorkspaceCreateSerializer(
            data={
                "name": "Development Workspace",
                "description": "Workspace description",
                "settings": {"theme": "dark"},
                "membership_policy": "private",
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_name_is_trimmed(self):
        serializer = WorkspaceCreateSerializer(
            data={"name": "  Development Workspace  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Development Workspace",
        )

    def test_empty_name_is_invalid(self):
        serializer = WorkspaceCreateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_missing_name_is_invalid(self):
        serializer = WorkspaceCreateSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_invalid_membership_policy_is_rejected(self):
        serializer = WorkspaceCreateSerializer(
            data={
                "name": "Development Workspace",
                "membership_policy": "invalid",
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("membership_policy", serializer.errors)

    def test_slug_must_be_valid(self):
        serializer = WorkspaceCreateSerializer(
            data={
                "name": "Development Workspace",
                "slug": "Invalid Slug",
            }
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)

    def test_optional_fields_use_defaults(self):
        serializer = WorkspaceCreateSerializer(
            data={"name": "Development Workspace"}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

        self.assertEqual(serializer.validated_data["slug"], "")
        self.assertEqual(serializer.validated_data["description"], "")
        self.assertEqual(serializer.validated_data["settings"], {})
        self.assertEqual(
            serializer.validated_data["membership_policy"],
            "private",
        )


class WorkspaceUpdateSerializerTests(TestCase):
    def test_valid_partial_update(self):
        serializer = WorkspaceUpdateSerializer(
            data={
                "name": "Updated Workspace",
                "description": "Updated description",
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_name_is_trimmed(self):
        serializer = WorkspaceUpdateSerializer(
            data={"name": "  Updated Workspace  "}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["name"],
            "Updated Workspace",
        )

    def test_empty_name_is_invalid(self):
        serializer = WorkspaceUpdateSerializer(
            data={"name": "   "}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("name", serializer.errors)

    def test_empty_payload_is_invalid(self):
        serializer = WorkspaceUpdateSerializer(data={})

        self.assertFalse(serializer.is_valid())

    def test_invalid_membership_policy_is_rejected(self):
        serializer = WorkspaceUpdateSerializer(
            data={"membership_policy": "invalid"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("membership_policy", serializer.errors)

    def test_slug_must_be_valid(self):
        serializer = WorkspaceUpdateSerializer(
            data={"slug": "Invalid Slug"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("slug", serializer.errors)

    def test_settings_accepts_json_values(self):
        values = [
            {"theme": "dark"},
            ["one", "two"],
            "custom",
            10,
            True,
        ]

        for value in values:
            with self.subTest(value=value):
                serializer = WorkspaceUpdateSerializer(
                    data={"settings": value}
                )

                self.assertTrue(serializer.is_valid(), serializer.errors)


class WorkspaceMembershipReadSerializerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="workspace_member@example.com",
            password="test-password",
        )
        self.organization = Organization.objects.create(
            name="Test Organization",
            slug="test-organization",
            created_by=self.user,
        )
        self.workspace = Workspace.objects.create(
            organization=self.organization,
            name="Test Workspace",
            created_by=self.user,
        )
        self.membership = WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=self.user,
            role=WorkspaceRole.OWNER,
            status=MembershipStatus.ACTIVE,
        )

    def test_serializes_expected_fields(self):
        serializer = WorkspaceMembershipReadSerializer(
            self.membership
        )

        expected_fields = {
            "id",
            "workspace",
            "user",
            "role",
            "status",
            "joined_at",
            "created_at",
        }

        self.assertEqual(set(serializer.data.keys()), expected_fields)

    def test_all_fields_are_read_only(self):
        serializer = WorkspaceMembershipReadSerializer()

        for field in serializer.fields.values():
            self.assertTrue(field.read_only)


class WorkspaceMemberRoleUpdateSerializerTests(TestCase):
    def test_valid_admin_role(self):
        serializer = WorkspaceMemberRoleUpdateSerializer(
            data={"role": WorkspaceRole.ADMIN}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_valid_member_role(self):
        serializer = WorkspaceMemberRoleUpdateSerializer(
            data={"role": WorkspaceRole.MEMBER}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_owner_role_is_rejected(self):
        serializer = WorkspaceMemberRoleUpdateSerializer(
            data={"role": WorkspaceRole.OWNER}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("role", serializer.errors)

    def test_invalid_role_is_rejected(self):
        serializer = WorkspaceMemberRoleUpdateSerializer(
            data={"role": "INVALID"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("role", serializer.errors)

    def test_missing_role_is_rejected(self):
        serializer = WorkspaceMemberRoleUpdateSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("role", serializer.errors)


class WorkspaceOwnershipTransferSerializerTests(TestCase):
    def test_valid_user_id(self):
        user_id = uuid4()

        serializer = WorkspaceOwnershipTransferSerializer(
            data={"new_owner_id": str(user_id)}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["new_owner_id"],
            user_id,
        )

    def test_invalid_user_id_is_rejected(self):
        serializer = WorkspaceOwnershipTransferSerializer(
            data={"new_owner_id": "invalid-id"}
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("new_owner_id", serializer.errors)

    def test_missing_user_id_is_rejected(self):
        serializer = WorkspaceOwnershipTransferSerializer(data={})

        self.assertFalse(serializer.is_valid())
        self.assertIn("new_owner_id", serializer.errors)
