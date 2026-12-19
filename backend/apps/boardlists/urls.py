from django.urls import path

from .views import (
    BoardListListView,
    BoardListDetailView,
    BoardListReorderView,
    BoardListArchiveView,
)

app_name = "boardlists"


urlpatterns = [
    path(
        "boards/<uuid:board_id>/",
        BoardListListView.as_view(),
        name="board-list-list",
    ),
    path(
        "<uuid:board_list_id>/",
        BoardListDetailView.as_view(),
        name="board-list-detail",
    ),
    path(
        "boards/<uuid:board_id>/reorder/",
        BoardListReorderView.as_view(),
        name="board-list-reorder",
    ),
    path(
        "<uuid:board_list_id>/archive/",
        BoardListArchiveView.as_view(),
        name="board-list-archive",
    ),
]
