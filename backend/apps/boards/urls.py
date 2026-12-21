from django.urls import path

from .views import (
    BoardListCreateView,
    BoardDetailView,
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
]