from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Prefetch

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import extend_schema, OpenApiResponse

from apps.boardlists.models import BoardList
from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.tasks.models import Task, TaskAssignee
from apps.tasks.serializers import (
    TaskCreateSerializer,
    TaskReadSerializer,
    TaskUpdateSerializer,
    TaskMoveSerializer,
    TaskAssigneeCreateSerializer,
)
from apps.tasks.services import (
    create_task,
    get_board_list_for_task_read,
    update_task,
    delete_task,
    restore_task,
    move_task,
    assign_task,
    unassign_task,
)
from apps.users.models import User
from apps.workspaces.models import (
    MembershipStatus as WorkspaceMembershipStatus,
    WorkspaceMembership,
)
from apps.tasks.cache import (
    build_task_list_cache_key,
    get_cached_task_list,
    cache_task_list,
    get_task_hierarchy,
    build_task_detail_cache_key,
    get_cached_task_detail,
    cache_task_detail,
)
from common.authentication.jwt import CookieJWTAuthentication


class TaskListCreateView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    def _get_task_with_assignees(self, task_id):
        return (
            Task.objects
            .filter(pk=task_id)
            .select_related(
                "created_by",
                "board_list__board__workspace__organization",
            )
            .prefetch_related(
                Prefetch(
                    "assignee_records",
                    queryset=(
                        TaskAssignee.objects
                        .filter(unassigned_at__isnull=True)
                        .select_related("user")
                    ),
                    to_attr="active_assignee_records",
                )
            )
            .get()
        )

    @extend_schema(
        operation_id="task_list",
        summary="List tasks in a board list",
        description=(
            "Retrieve all non-deleted tasks belonging to the specified board list. "
            "The actor must be an active member of both the parent organization "
            "and workspace. Tasks are returned in position order. "
            "Assignees with inactive organization or workspace memberships "
            "are excluded from the response."
        ),
        responses={
            200: TaskReadSerializer(many=True),
            400: OpenApiResponse(
                description="The board list or its parent resource is unavailable, "
                "or the actor does not have the required membership.",
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid.",
            ),
        },
    )
    def get(self, request, board_list_id):
        try:
            board_list = get_board_list_for_task_read(
                board_list_id=board_list_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        workspace = board_list.board.workspace
        organization = workspace.organization

        cache_key = build_task_list_cache_key(
            board_list_id=board_list.pk,
            user_id=request.user.pk,
            organization_id=organization.pk,
            workspace_id=workspace.pk,
        )

        cached_data = get_cached_task_list(key=cache_key)

        if cached_data is None:
            tasks = list(
                Task.objects
                .filter(board_list=board_list)
                .select_related(
                    "created_by",
                    "board_list__board__workspace__organization",
                )
                .prefetch_related(
                    Prefetch(
                        "assignee_records",
                        queryset=(
                            TaskAssignee.objects
                            .filter(unassigned_at__isnull=True)
                            .select_related("user")
                        ),
                        to_attr="active_assignee_records",
                    )
                )
                .order_by("position")
            )

            assigned_user_ids = {
                assignment.user_id
                for task in tasks
                for assignment in task.active_assignee_records
            }

            serializer = TaskReadSerializer(
                tasks,
                many=True,
                context={
                    "request": request,
                    "active_assignee_user_ids": assigned_user_ids,
                },
            )

            cached_data = list(serializer.data)

            cache_task_list(
                key=cache_key,
                data=cached_data,
            )

        assigned_user_ids = {
            assignee["id"]
            for task_data in cached_data
            for assignee in task_data["assignees"]
        }

        active_assignee_user_ids = set()

        if assigned_user_ids:
            active_org_user_ids = set(
                OrganizationMembership.objects.filter(
                    organization=organization,
                    user_id__in=assigned_user_ids,
                    status=OrganizationMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_workspace_user_ids = set(
                WorkspaceMembership.objects.filter(
                    workspace=workspace,
                    user_id__in=assigned_user_ids,
                    status=WorkspaceMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_assignee_user_ids = (
                active_org_user_ids & active_workspace_user_ids
            )

        active_assignee_user_ids = {
            str(user_id)
            for user_id in active_assignee_user_ids
        }

        response_data = [
            {
                **task_data,
                "assignees": [
                    assignee
                    for assignee in task_data["assignees"]
                    if assignee["id"] in active_assignee_user_ids
                ],
            }
            for task_data in cached_data
        ]

        return Response(response_data)

    @extend_schema(
        operation_id="task_create",
        summary="Create a task",
        description=(
            "Create a task in the specified board list. "
            "The actor must be an active member of the parent organization "
            "and workspace. The board list and its parent resources must be active. "
            "Tasks can be created with or without assignees. "
            "Every assignee must have active organization and workspace memberships."
        ),
        request=TaskCreateSerializer,
        responses={
            201: TaskReadSerializer,
            400: OpenApiResponse(
                description=(
                    "Invalid task data, invalid assignees, unavailable board list, "
                    "or insufficient membership."
                ),
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid.",
            ),
        },
    )
    def post(self, request, board_list_id):
        serializer = TaskCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        validated_data = serializer.validated_data
        assignee_ids = validated_data.pop("assignee_ids", [])

        assignees = User.objects.filter(pk__in=assignee_ids)

        if assignees.count() != len(assignee_ids):
            raise ValidationError({
                "assignee_ids": "One or more users do not exist."
            })

        try:
            task = create_task(
                board_list=BoardList(pk=board_list_id),
                created_by=request.user,
                assignees=assignees,
                **validated_data,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task = self._get_task_with_assignees(task.pk)

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": set(assignee_ids),
            },
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )


class TaskDetailView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    def _load_task_for_response(self, task_id):
        task = (
            Task.objects
            .filter(pk=task_id)
            .select_related(
                "created_by",
                "board_list__board__workspace__organization",
            )
            .prefetch_related(
                Prefetch(
                    "assignee_records",
                    queryset=(
                        TaskAssignee.objects
                        .filter(unassigned_at__isnull=True)
                        .select_related("user")
                    ),
                    to_attr="active_assignee_records",
                )
            )
            .first()
        )

        if task is None:
            raise ValidationError("Task does not exist or is deleted.")

        workspace = task.board_list.board.workspace
        organization = workspace.organization

        assigned_user_ids = {
            assignment.user_id
            for assignment in task.active_assignee_records
        }

        active_assignee_user_ids = set()

        if assigned_user_ids:
            active_org_user_ids = set(
                OrganizationMembership.objects.filter(
                    organization=organization,
                    user_id__in=assigned_user_ids,
                    status=OrganizationMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_workspace_user_ids = set(
                WorkspaceMembership.objects.filter(
                    workspace=workspace,
                    user_id__in=assigned_user_ids,
                    status=WorkspaceMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_assignee_user_ids = (
                active_org_user_ids & active_workspace_user_ids
            )

        return task, active_assignee_user_ids

    def _get_task_for_read(self, task_id, actor):
        hierarchy = get_task_hierarchy(task_id=task_id)

        if hierarchy is None or hierarchy["task_deleted"]:
            raise ValidationError("Task does not exist or is deleted.")

        if (
            hierarchy["board_list_deleted"]
            or hierarchy["board_deleted"]
            or hierarchy["workspace_deleted"]
            or hierarchy["organization_deleted"]
        ):
            raise ValidationError("Task or its parent resource is unavailable.")

        task = (
            Task.objects
            .filter(pk=task_id)
            .select_related(
                "created_by",
                "board_list__board__workspace__organization",
            )
            .prefetch_related(
                Prefetch(
                    "assignee_records",
                    queryset=(
                        TaskAssignee.objects
                        .filter(unassigned_at__isnull=True)
                        .select_related("user")
                    ),
                    to_attr="active_assignee_records",
                )
            )
            .first()
        )

        if task is None:
            raise ValidationError("Task does not exist or is deleted.")

        workspace = task.board_list.board.workspace
        organization = workspace.organization

        if not OrganizationMembership.objects.filter(
            organization=organization,
            user=actor,
            status=OrganizationMembershipStatus.ACTIVE,
        ).exists():
            raise ValidationError("Active organization membership is required.")

        if not WorkspaceMembership.objects.filter(
            workspace=workspace,
            user=actor,
            status=WorkspaceMembershipStatus.ACTIVE,
        ).exists():
            raise ValidationError("Active workspace membership is required.")

        assigned_user_ids = {
            assignment.user_id
            for assignment in task.active_assignee_records
        }

        active_assignee_user_ids = set()

        if assigned_user_ids:
            active_org_user_ids = set(
                OrganizationMembership.objects.filter(
                    organization=organization,
                    user_id__in=assigned_user_ids,
                    status=OrganizationMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_workspace_user_ids = set(
                WorkspaceMembership.objects.filter(
                    workspace=workspace,
                    user_id__in=assigned_user_ids,
                    status=WorkspaceMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_assignee_user_ids = (
                active_org_user_ids & active_workspace_user_ids
            )

        return task, active_assignee_user_ids

    @extend_schema(
        operation_id="task_retrieve",
        summary="Retrieve a task",
        description=(
            "Retrieve a non-deleted task. The actor must have active "
            "memberships in the parent organization and workspace. "
            "Only assignees with active memberships are included."
        ),
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(
                description="Task unavailable or required membership is inactive."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def get(self, request, task_id):
        # 1. Validate task hierarchy using hierarchy cache.
        hierarchy = get_task_hierarchy(task_id=task_id)

        if hierarchy is None or hierarchy["task_deleted"]:
            raise ValidationError("Task does not exist or is deleted.")

        if (
            hierarchy["board_list_deleted"]
            or hierarchy["board_deleted"]
            or hierarchy["workspace_deleted"]
            or hierarchy["organization_deleted"]
        ):
            raise ValidationError("Task or its parent resource is unavailable.")

        organization_id = hierarchy["organization_id"]
        workspace_id = hierarchy["workspace_id"]

        # 2. Check actor memberships before accessing response cache.
        if not OrganizationMembership.objects.filter(
            organization_id=organization_id,
            user=request.user,
            status=OrganizationMembershipStatus.ACTIVE,
        ).exists():
            raise ValidationError("Active organization membership is required.")

        if not WorkspaceMembership.objects.filter(
            workspace_id=workspace_id,
            user=request.user,
            status=WorkspaceMembershipStatus.ACTIVE,
        ).exists():
            raise ValidationError("Active workspace membership is required.")

        # 3. Build user-specific detail cache key.
        cache_key = build_task_detail_cache_key(
            task_id=task_id,
            user_id=request.user.pk,
            organization_id=organization_id,
            workspace_id=workspace_id,
        )

        cached_data = get_cached_task_detail(key=cache_key)

        # 4. Load and cache serialized task only on cache miss.
        if cached_data is None:
            task = (
                Task.objects
                .filter(pk=task_id)
                .select_related(
                    "created_by",
                    "board_list__board__workspace__organization",
                )
                .prefetch_related(
                    Prefetch(
                        "assignee_records",
                        queryset=(
                            TaskAssignee.objects
                            .filter(unassigned_at__isnull=True)
                            .select_related("user")
                        ),
                        to_attr="active_assignee_records",
                    )
                )
                .first()
            )

            if task is None:
                raise ValidationError("Task does not exist or is deleted.")

            assigned_user_ids = {
                assignment.user_id
                for assignment in task.active_assignee_records
            }

            serializer = TaskReadSerializer(
                task,
                context={
                    "request": request,
                    "active_assignee_user_ids": assigned_user_ids,
                },
            )

            cached_data = dict(serializer.data)

            cache_task_detail(
                key=cache_key,
                data=cached_data,
            )

        # 5. Revalidate assignee memberships on every request.
        assigned_user_ids = {
            assignee["id"]
            for assignee in cached_data["assignees"]
        }

        active_assignee_user_ids = set()

        if assigned_user_ids:
            active_org_user_ids = set(
                OrganizationMembership.objects.filter(
                    organization_id=organization_id,
                    user_id__in=assigned_user_ids,
                    status=OrganizationMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_workspace_user_ids = set(
                WorkspaceMembership.objects.filter(
                    workspace_id=workspace_id,
                    user_id__in=assigned_user_ids,
                    status=WorkspaceMembershipStatus.ACTIVE,
                ).values_list("user_id", flat=True)
            )

            active_assignee_user_ids = (
                active_org_user_ids & active_workspace_user_ids
            )

        active_assignee_user_ids = {
            str(user_id)
            for user_id in active_assignee_user_ids
        }

        response_data = {
            **cached_data,
            "assignees": [
                assignee
                for assignee in cached_data["assignees"]
                if assignee["id"] in active_assignee_user_ids
            ],
        }

        return Response(response_data)

    @extend_schema(
        operation_id="task_update",
        summary="Update a task",
        description=(
            "Partially update a task. Workspace OWNER and ADMIN can update "
            "all tasks. Workspace MEMBER can update only tasks they created."
        ),
        request=TaskUpdateSerializer,
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(description="Invalid data or insufficient permissions."),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def patch(self, request, task_id):
        serializer = TaskUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            task = update_task(
                task=Task(pk=task_id),
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task, active_assignee_user_ids = self._load_task_for_response(
            task_id=task.pk,
        )

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": active_assignee_user_ids,
            },
        )

        return Response(response_serializer.data)

    @extend_schema(
        operation_id="task_delete",
        summary="Delete a task",
        description=(
            "Soft-delete a task. Workspace OWNER and ADMIN can delete "
            "all tasks. Workspace MEMBER can delete only tasks they created."
        ),
        request=None,
        responses={
            204: OpenApiResponse(description="Task successfully deleted."),
            400: OpenApiResponse(description="Task unavailable or insufficient permissions."),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def delete(self, request, task_id):
        try:
            delete_task(
                task=Task(pk=task_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(status=status.HTTP_204_NO_CONTENT)


class TaskMoveView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    @extend_schema(
        operation_id="task_move",
        summary="Move a task",
        description=(
            "Move a task to another position in the same board, "
            "either within its current list or to another list. "
            "The actor must have permission to edit the task."
        ),
        request=TaskMoveSerializer,
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(
                description="Invalid target list, position, or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def post(self, request, task_id):
        serializer = TaskMoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            task = move_task(
                task=Task(pk=task_id),
                actor=request.user,
                target_board_list=BoardList(
                    pk=serializer.validated_data["target_board_list_id"]
                ),
                position=serializer.validated_data["position"],
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task, active_assignee_user_ids = TaskDetailView()._load_task_for_response(
            task_id=task.pk,
        )

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": active_assignee_user_ids,
            },
        )

        return Response(response_serializer.data)


class TaskRestoreView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    @extend_schema(
        operation_id="task_restore",
        summary="Restore a task",
        description=(
            "Restore a soft-deleted task. "
            "The parent resources must be active, and the actor "
            "must have permission to edit the task."
        ),
        request=None,
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(
                description="Task cannot be restored or the actor lacks permission."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def post(self, request, task_id):
        try:
            task = restore_task(
                task=Task(pk=task_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task, active_assignee_user_ids = TaskDetailView()._load_task_for_response(
            task_id=task.pk,
        )

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": active_assignee_user_ids,
            },
        )

        return Response(response_serializer.data)



class TaskAssignView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    @extend_schema(
        operation_id="task_assign",
        summary="Assign a user to a task",
        description=(
            "Assign an active workspace member to a task. "
            "The actor must have permission to edit the task."
        ),
        request=TaskAssigneeCreateSerializer,
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(
                description="Invalid user, existing assignment, or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def post(self, request, task_id):
        serializer = TaskAssigneeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = User.objects.filter(
            pk=serializer.validated_data["user_id"]
        ).first()

        if user is None:
            raise ValidationError({
                "user_id": "User does not exist."
            })

        try:
            assign_task(
                task=Task(pk=task_id),
                user=user,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task, active_assignee_user_ids = (
            TaskDetailView()._load_task_for_response(
                task_id=task_id,
            )
        )

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": active_assignee_user_ids,
            },
        )

        return Response(response_serializer.data)


class TaskUnassignView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [CookieJWTAuthentication]

    @extend_schema(
        operation_id="task_unassign",
        summary="Unassign a user from a task",
        description=(
            "Remove an active assignment while preserving assignment history. "
            "The actor must have permission to edit the task."
        ),
        request=TaskAssigneeCreateSerializer,
        responses={
            200: TaskReadSerializer,
            400: OpenApiResponse(
                description="Invalid user, inactive assignment, or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
    )
    def post(self, request, task_id):
        serializer = TaskAssigneeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = User.objects.filter(
            pk=serializer.validated_data["user_id"]
        ).first()

        if user is None:
            raise ValidationError({
                "user_id": "User does not exist."
            })

        try:
            unassign_task(
                task=Task(pk=task_id),
                user=user,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        task, active_assignee_user_ids = (
            TaskDetailView()._load_task_for_response(
                task_id=task_id,
            )
        )

        response_serializer = TaskReadSerializer(
            task,
            context={
                "request": request,
                "active_assignee_user_ids": active_assignee_user_ids,
            },
        )

        return Response(response_serializer.data)
