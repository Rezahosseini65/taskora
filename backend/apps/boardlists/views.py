from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
)

from apps.boards.models import Board
from common.authentication.jwt import CookieJWTAuthentication
from .cache import (
    build_board_list_cache_key,
    cache_board_lists,
    get_cached_board_lists,
)
from .models import BoardList
from .serializers import (
    BoardListReadSerializer,
    BoardListCreateSerializer,
    BoardListUpdateSerializer,
    BoardListReorderSerializer,
)
from .services import (
    create_board_list,
    update_board_list,
    get_board_for_board_list_read,
    reorder_board_lists,
    delete_board_list,
    archive_board_list,
    unarchive_board_list,
    restore_board_list,
)


class BoardListListView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List board lists",
        description=(
            "Returns all non-deleted board lists for a board, "
            "including archived lists."
        ),
        responses={
            200: BoardListReadSerializer(many=True),
            400: OpenApiResponse(description="Invalid request."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Access denied."),
            404: OpenApiResponse(description="Board not found."),
        },
        tags=["Board Lists"],
    )
    def get(self, request, board_id):
        try:
            board = get_board_for_board_list_read(
                board_id=board_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        cache_key = build_board_list_cache_key(
            board_id=board.pk,
            user_id=request.user.pk,
            organization_id=board.workspace.organization_id,
            workspace_id=board.workspace_id,
        )

        cached_data = get_cached_board_lists(key=cache_key)

        if cached_data is not None:
            return Response(cached_data, status=status.HTTP_200_OK)

        board_lists = (
            BoardList.objects
            .filter(board_id=board.pk)
            .order_by("position", "created_at")
        )

        serializer = BoardListReadSerializer(
            board_lists,
            many=True,
        )
        response_data = list(serializer.data)

        cache_board_lists(
            key=cache_key,
            data=response_data,
        )

        return Response(response_data, status=status.HTTP_200_OK)

    @extend_schema(
        operation_id="board_list_create",
        summary="Create a board list",
        description=(
            "Create a board list in the specified board. "
            "The actor must be an active organization and workspace member "
            "with OWNER or ADMIN workspace role. "
            "The position is assigned automatically."
        ),
        request=BoardListCreateSerializer,
        responses={
            201: BoardListReadSerializer,
            400: OpenApiResponse(
                description=(
                    "Invalid board list data, unavailable board, "
                    "or insufficient permissions."
                ),
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid.",
            ),
        },
        tags=["Board Lists"],
    )
    def post(self, request, board_id):
        serializer = BoardListCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            board_list = create_board_list(
                board=Board(pk=board_id),
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        response_serializer = BoardListReadSerializer(board_list)

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )


class BoardListDetailView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="board_list_update",
        summary="Update a board list",
        description=(
            "Update a board list. "
            "The actor must be an active organization and workspace member "
            "with OWNER or ADMIN workspace role. "
            "Archived board lists cannot be modified."
        ),
        request=BoardListUpdateSerializer,
        responses={
            200: BoardListReadSerializer,
            400: OpenApiResponse(
                description=(
                    "Invalid board list data, unavailable board list, "
                    "or insufficient permissions."
                ),
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid.",
            ),
        },
        tags=["Board Lists"],
    )
    def patch(self, request, board_list_id):
        serializer = BoardListUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            board_list = update_board_list(
                board_list=BoardList(pk=board_list_id),
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        response_serializer = BoardListReadSerializer(board_list)

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="board_list_delete",
        summary="Delete a board list",
        description=(
            "Soft delete a board list. "
            "The actor must be an active organization and workspace "
            "member with OWNER or ADMIN workspace role. "
            "A board must retain at least 3 non-archived lists."
        ),
        responses={
            204: OpenApiResponse(description="Board list deleted successfully."),
            400: OpenApiResponse(
                description="Unavailable board list or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
        tags=["Board Lists"],
    )
    def delete(self, request, board_list_id):
        try:
            delete_board_list(
                board_list=BoardList(pk=board_list_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(status=status.HTTP_204_NO_CONTENT)


class BoardListReorderView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="board_list_reorder",
        summary="Reorder board lists",
        description=(
            "Reorder all active board lists in a board. "
            "The actor must be an active organization and workspace "
            "member with OWNER or ADMIN workspace role. "
            "All active board list IDs must be provided exactly once."
        ),
        request=BoardListReorderSerializer,
        responses={
            200: BoardListReadSerializer(many=True),
            400: OpenApiResponse(
                description=(
                    "Invalid list IDs, unavailable board, "
                    "or insufficient permissions."
                ),
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid.",
            ),
        },
        tags=["Board Lists"],
    )
    def post(self, request, board_id):
        serializer = BoardListReorderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            board_lists = reorder_board_lists(
                board=Board(pk=board_id),
                actor=request.user,
                ordered_list_ids=serializer.validated_data[
                    "ordered_list_ids"
                ],
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        response_serializer = BoardListReadSerializer(
            board_lists,
            many=True,
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK,
        )


class BoardListArchiveView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="board_list_archive",
        summary="Archive a board list",
        description=(
            "Archive a board list. "
            "The actor must be an active organization and workspace "
            "member with OWNER or ADMIN workspace role. "
            "A board must retain at least 3 non-archived lists."
        ),
        responses={
            200: BoardListReadSerializer,
            400: OpenApiResponse(
                description="Unavailable board list or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided or are invalid."
            ),
        },
        tags=["Board Lists"],
    )
    def post(self, request, board_list_id):
        try:
            board_list = archive_board_list(
                board_list=BoardList(pk=board_list_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        serializer = BoardListReadSerializer(board_list)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


class BoardListUnarchiveView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="board_list_unarchive",
        summary="Unarchive a board list",
        description=(
            "Unarchive a board list. Only active Workspace OWNER "
            "or ADMIN members with active parent Organization "
            "membership can perform this action."
        ),
        responses={
            200: BoardListReadSerializer,
            400: OpenApiResponse(description="Validation or access error"),
            401: OpenApiResponse(description="Authentication required"),
        },
    )
    def post(self, request, board_list_id):
        try:
            board_list = unarchive_board_list(
                board_list=BoardList(pk=board_list_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc
            
            raise ValidationError(exc.messages) from exc

        serializer = BoardListReadSerializer(board_list)
        return Response(serializer.data, status=status.HTTP_200_OK)


class BoardListRestoreView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="board_list_restore",
        summary="Restore a deleted board list",
        description=(
            "Restore a soft-deleted board list. Only active Workspace "
            "OWNER or ADMIN members with active parent Organization "
            "membership can perform this action."
        ),
        responses={
            200: BoardListReadSerializer,
            400: OpenApiResponse(
                description="Validation or access error"
            ),
            401: OpenApiResponse(
                description="Authentication required"
            ),
        },
    )
    def post(self, request, board_list_id):
        try:
            board_list = restore_board_list(
                board_list=BoardList(pk=board_list_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc
                        
            raise ValidationError(exc.messages) from exc

        serializer = BoardListReadSerializer(board_list)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )
