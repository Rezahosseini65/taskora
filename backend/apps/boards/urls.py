from django.urls import path

from .views import BoardListCreateView

app_name = "boards"

urlpatterns = [
    path(
        "workspaces/<uuid:workspace_id>/",
        BoardListCreateView.as_view(),
        name="board-list-create",
    ),
]