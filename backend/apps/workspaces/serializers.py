from rest_framework import serializers

from .models import Workspace, WorkspaceMembership, WorkspaceRole


class WorkspaceReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Workspace
        fields = [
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
        ]
        read_only_fields = fields


class WorkspaceCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    slug = serializers.SlugField(
        max_length=160,
        required=False,
        allow_blank=True,
        default="",
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
    settings = serializers.JSONField(
        required=False,
        default=dict,
    )
    membership_policy = serializers.ChoiceField(
        choices=Workspace._meta.get_field(
            "membership_policy"
        ).choices,
        required=False,
        default="private",
    )

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Workspace name cannot be empty."
            )

        return value


class WorkspaceUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=160,
        required=False,
    )
    slug = serializers.SlugField(
        max_length=160,
        required=False,
        allow_blank=True,
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    settings = serializers.JSONField(required=False)
    membership_policy = serializers.ChoiceField(
        choices=Workspace._meta.get_field(
            "membership_policy"
        ).choices,
        required=False,
    )

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Workspace name cannot be empty."
            )

        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "At least one field must be provided."
            )

        return attrs


class WorkspaceMemberAddSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()


class WorkspaceMembershipReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkspaceMembership
        fields = [
            "id",
            "workspace",
            "user",
            "role",
            "status",
            "joined_at",
            "created_at",
        ]
        read_only_fields = fields


class WorkspaceMemberRoleUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(
        choices=[
            WorkspaceRole.ADMIN,
            WorkspaceRole.MEMBER,
        ],
    )


class WorkspaceOwnershipTransferSerializer(serializers.Serializer):
    new_owner_id = serializers.UUIDField()


__all__ = [
    "WorkspaceReadSerializer",
    "WorkspaceCreateSerializer",
    "WorkspaceUpdateSerializer",
    "WorkspaceMembershipReadSerializer",
    "WorkspaceMemberRoleUpdateSerializer",
    "WorkspaceOwnershipTransferSerializer",
    "WorkspaceMemberAddSerializer",
]
