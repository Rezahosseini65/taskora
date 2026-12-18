from django.urls import path

from .views import (
    BoardListListView,
    BoardListDetailView,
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
]
