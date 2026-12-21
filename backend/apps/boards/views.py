from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import OpenApiResponse, extend_schema

from apps.workspaces.models import Workspace
from common.authentication.jwt import CookieJWTAuthentication

from .cache import (
    build_board_list_cache_key,
    get_cached_boards,
    cache_boards,
)
from .models import Board
from .serializers import (
    BoardReadSerializer,
    BoardCreateSerializer,
    BoardUpdateSerializer,
)
from .services import (
    create_board,
    get_board_for_read,
    get_workspace_for_board_read,
    update_board,
    archive_board,
    unarchive_board,
    delete_board,
    restore_board,
)


class BoardListCreateView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List workspace boards",
        description=(
            "Returns all non-deleted boards in a workspace. "
            "The actor must be an active organization and workspace member."
        ),
        responses={
            200: BoardReadSerializer(many=True),
            400: OpenApiResponse(description="Invalid workspace."),
            401: OpenApiResponse(description="Authentication required."),
        },
        tags=["Boards"],
    )
    def get(self, request, workspace_id):
        try:
            workspace = get_workspace_for_board_read(
                workspace_id=workspace_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        cache_key = build_board_list_cache_key(
            workspace_id=workspace.pk,
            organization_id=workspace.organization_id,
            user_id=request.user.pk,
        )

        cached_data = get_cached_boards(key=cache_key)

        if cached_data is not None:
            return Response(
                cached_data,
                status=status.HTTP_200_OK,
            )

        boards = (
            Board.objects
            .filter(workspace_id=workspace.pk)
            .order_by("created_at")
        )

        data = BoardReadSerializer(
            boards,
            many=True,
        ).data

        cache_boards(
            key=cache_key,
            data=data,
        )

        return Response(
            data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="board_create",
        summary="Create a board",
        description=(
            "Creates a board in the specified workspace. "
            "The actor must be an active organization and workspace member "
            "with OWNER or ADMIN workspace role."
        ),
        request=BoardCreateSerializer,
        responses={
            201: BoardReadSerializer,
            400: OpenApiResponse(
                description="Invalid board data or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Boards"],
    )
    def post(self, request, workspace_id):
        serializer = BoardCreateSerializer(
            data=request.data,
            context={"workspace_id": workspace_id},
        )
        serializer.is_valid(raise_exception=True)

        try:
            board = create_board(
                workspace=Workspace(pk=workspace_id),
                created_by=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_201_CREATED,
        )


class BoardDetailView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Retrieve board details",
        description=(
            "Returns a board's details. "
            "The actor must be an active organization and workspace member."
        ),
        responses={
            200: BoardReadSerializer,
            400: OpenApiResponse(
                description="Invalid board or insufficient permissions."
            ),
            401: OpenApiResponse(description="Authentication required."),
        },
        tags=["Boards"],
    )
    def get(self, request, board_id):
        try:
            board = get_board_for_read(
                board_id=board_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        summary="Update board",
        description=(
            "Updates a board. "
            "The actor must have OWNER or ADMIN workspace role. "
            "Archived boards cannot be modified."
        ),
        request=BoardUpdateSerializer,
        responses={
            200: BoardReadSerializer,
            400: OpenApiResponse(
                description="Invalid data or insufficient permissions."
            ),
            401: OpenApiResponse(description="Authentication required."),
        },
        tags=["Boards"],
    )
    def patch(self, request, board_id):
        serializer = BoardUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            board = update_board(
                board=Board(pk=board_id),
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Boards"],
        summary="Delete a board",
        description=(
            "Soft-delete a board. Only workspace owners and admins "
            "can delete boards."
        ),
        responses={
            200: BoardReadSerializer,
            400: OpenApiResponse(
                description="Invalid board state or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided."
            ),
        },
    )
    def delete(self, request, board_id):
        try:
            board = delete_board(
                board=Board(pk=board_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )


class BoardArchiveView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Archive board",
        responses={200: BoardReadSerializer},
        tags=["Boards"],
    )
    def post(self, request, board_id):
        try:
            board = archive_board(
                board=Board(pk=board_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )


class BoardUnarchiveView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Unarchive board",
        responses={200: BoardReadSerializer},
        tags=["Boards"],
    )
    def post(self, request, board_id):
        try:
            board = unarchive_board(
                board=Board(pk=board_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )


class BoardRestoreView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Boards"],
        summary="Restore a deleted board",
        description=(
            "Restore a soft-deleted board. Only workspace owners "
            "and admins can restore boards."
        ),
        responses={
            200: BoardReadSerializer,
            400: OpenApiResponse(
                description="Invalid board state or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication credentials were not provided."
            ),
        },
    )
    def post(self, request, board_id):
        try:
            board = restore_board(
                board=Board(pk=board_id),
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            BoardReadSerializer(board).data,
            status=status.HTTP_200_OK,
        )
