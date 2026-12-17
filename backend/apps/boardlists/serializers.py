
from rest_framework import serializers

from .models import BoardList


class BoardListReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = BoardList
        fields = [
            "id",
            "board",
            "name",
            "position",
            "description",
            "settings",
            "is_archived",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class BoardListCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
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
                "Board list name cannot be empty."
            )

        return value


class BoardListUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=160,
        required=False,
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
                "Board list name cannot be empty."
            )

        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "At least one field must be provided."
            )

        return attrs


class BoardListReorderSerializer(serializers.Serializer):
    ordered_list_ids = serializers.ListField(
        child=serializers.UUIDField(),
        allow_empty=False,
    )

    def validate_ordered_list_ids(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError(
                "Duplicate board list IDs are not allowed."
            )

        return value


__all__ = [
    "BoardListReadSerializer",
    "BoardListCreateSerializer",
    "BoardListUpdateSerializer",
    "BoardListReorderSerializer",
]
