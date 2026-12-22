from django.urls import path

from .views import (
    BoardListCreateView,
    BoardDetailView,
    BoardArchiveView,
    BoardUnarchiveView,
    BoardRestoreView,
)

app_name = "boards"

urlpatterns = [
    path(
        "workspaces/<uuid:workspace_id>/",
        BoardListCreateView.as_view(),
        name="board-list-create",
    ),
    path(
        "<uuid:board_id>/",
        BoardDetailView.as_view(),
        name="board-detail",
    ),
    path(
        "<uuid:board_id>/archive/",
        BoardArchiveView.as_view(),
        name="board-archive",
    ),
    path(
        "<uuid:board_id>/unarchive/",
        BoardUnarchiveView.as_view(),
        name="board-unarchive",
    ),
    path(
        "<uuid:board_id>/restore/",
        BoardRestoreView.as_view(),
        name="board-restore",
    ),
]
