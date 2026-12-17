from django.urls import path

from .views import BoardListListView

app_name = "boardlists"


urlpatterns = [
    path(
        "boards/<uuid:board_id>/",
        BoardListListView.as_view(),
        name="board-list-list",
    ),
]
