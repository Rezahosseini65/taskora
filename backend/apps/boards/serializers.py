from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.workspaces.models import Workspace

from .models import Board
from .services import create_board, update_board


class BoardReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Board
        fields = [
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
        ]
        read_only_fields = fields


class BoardCreateSerializer(serializers.ModelSerializer):
    workspace = serializers.PrimaryKeyRelatedField(
        queryset=Workspace.objects.all(),
    )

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

    class Meta:
        model = Board
        fields = [
            "workspace",
            "name",
            "slug",
            "description",
            "settings",
        ]
        validators = []

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Board name cannot be empty."
            )

        return value

    def validate(self, attrs):
        workspace = attrs["workspace"]
        name = attrs["name"]

        if Board.all_objects.filter(
            workspace=workspace,
            name__iexact=name,
        ).exists():
            raise serializers.ValidationError({
                "name": "A board with this name already exists in this workspace."
            })

        slug = attrs.get("slug", "")

        if slug and Board.all_objects.filter(
            workspace=workspace,
            slug=slug,
        ).exists():
            raise serializers.ValidationError({
                "slug": "A board with this slug already exists in this workspace."
            })

        return attrs

    def create(self, validated_data):
        request = self.context["request"]

        try:
            return create_board(
                created_by=request.user,
                **validated_data,
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                exc.message_dict
                if hasattr(exc, "message_dict")
                else exc.messages
            )


class BoardUpdateSerializer(serializers.ModelSerializer):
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

    settings = serializers.JSONField(
        required=False,
    )

    class Meta:
        model = Board
        fields = [
            "name",
            "slug",
            "description",
            "settings",
        ]

    def to_internal_value(self, data):
        if "workspace" in data:
            raise serializers.ValidationError({
                "workspace": "Workspace cannot be changed."
            })

        if "created_by" in data:
            raise serializers.ValidationError({
                "created_by": "Board creator cannot be changed."
            })

        return super().to_internal_value(data)
    
    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Board name cannot be empty."
            )

        return value

    def validate(self, attrs):
        board = self.instance

        name = attrs.get("name", board.name).strip()

        if Board.all_objects.filter(
            workspace_id=board.workspace_id,
            name__iexact=name,
        ).exclude(pk=board.pk).exists():
            raise serializers.ValidationError({
                "name": "A board with this name already exists in this workspace."
            })

        slug = attrs.get("slug", board.slug)

        if slug and Board.all_objects.filter(
            workspace_id=board.workspace_id,
            slug=slug,
        ).exclude(pk=board.pk).exists():
            raise serializers.ValidationError({
                "slug": "A board with this slug already exists in this workspace."
            })

        return attrs

    def update(self, instance, validated_data):
        request = self.context["request"]

        try:
            return update_board(
                board=instance,
                actor=request.user,
                **validated_data,
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict if hasattr(
                exc, "message_dict"
            ) else exc.messages)
