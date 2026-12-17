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

from common.authentication.jwt import CookieJWTAuthentication

from .cache import (
    build_board_list_cache_key,
    cache_board_lists,
    get_cached_board_lists,
)
from .models import BoardList
from .serializers import BoardListReadSerializer
from .services import get_board_for_board_list_read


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
