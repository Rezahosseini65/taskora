from rest_framework import serializers

from .models import Task


class TaskAssigneeReadSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    email = serializers.EmailField(read_only=True)


class TaskReadSerializer(serializers.ModelSerializer):
    board_list = serializers.UUIDField(
        source="board_list_id",
        read_only=True,
    )
    assignees = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = [
            "id",
            "board_list",
            "title",
            "description",
            "priority",
            "position",
            "start_date",
            "due_date",
            "created_by",
            "assignees",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_assignees(self, obj):
        active_user_ids = self.context.get(
            "active_assignee_user_ids",
            set(),
        )

        assignments = getattr(
            obj,
            "active_assignee_records",
            None,
        )

        if assignments is None:
            assignments = obj.assignee_records.filter(
                unassigned_at__isnull=True
            ).select_related("user")

        users = [
            assignment.user
            for assignment in assignments
            if assignment.user_id in active_user_ids
        ]

        return TaskAssigneeReadSerializer(
            users,
            many=True,
        ).data


class TaskCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
    priority = serializers.ChoiceField(
        choices=Task.Priority.choices,
        required=False,
        default=Task.Priority.MEDIUM,
    )
    start_date = serializers.DateField(
        required=False,
        allow_null=True,
        default=None,
    )
    due_date = serializers.DateField(
        required=False,
        allow_null=True,
        default=None,
    )
    assignee_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
        write_only=True,
    )

    def validate_title(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Task title cannot be empty."
            )

        return value

    def validate_assignee_ids(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError(
                "Duplicate assignee IDs are not allowed."
            )

        return value


class TaskUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(
        max_length=255,
        required=False,
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    priority = serializers.ChoiceField(
        choices=Task.Priority.choices,
        required=False,
    )
    start_date = serializers.DateField(
        required=False,
        allow_null=True,
    )
    due_date = serializers.DateField(
        required=False,
        allow_null=True,
    )

    def validate_title(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Task title cannot be empty."
            )

        return value


class TaskMoveSerializer(serializers.Serializer):
    target_board_list_id = serializers.UUIDField()
    position = serializers.IntegerField(min_value=1)


class TaskAssigneeCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()


__all__ = [
    "TaskAssigneeReadSerializer",
    "TaskReadSerializer",
    "TaskCreateSerializer",
    "TaskUpdateSerializer",
    "TaskMoveSerializer",
    "TaskAssigneeCreateSerializer",
]