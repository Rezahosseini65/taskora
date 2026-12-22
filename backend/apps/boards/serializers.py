from rest_framework import serializers

from .models import Board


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


class BoardCreateSerializer(serializers.Serializer):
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

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Board name cannot be empty."
            )

        return value


class BoardUpdateSerializer(serializers.Serializer):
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

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Board name cannot be empty."
            )

        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "At least one field must be provided."
            )

        return attrs


__all__ = [
    "BoardReadSerializer",
    "BoardCreateSerializer",
    "BoardUpdateSerializer",
]
