from django.urls import path

from .views import (
    TaskListCreateView,
    TaskDetailView,
    TaskMoveView,
    TaskRestoreView,
)


app_name = "tasks"

urlpatterns = [
    path(
        "board-lists/<uuid:board_list_id>/tasks/",
        TaskListCreateView.as_view(),
        name="task-list-create",
    ),
    path(
        "<uuid:task_id>/",
        TaskDetailView.as_view(),
        name="task-detail",
    ),
    path(
        "<uuid:task_id>/move/",
        TaskMoveView.as_view(),
        name="task-move",
    ),
    path(
        "<uuid:task_id>/restore/",
        TaskRestoreView.as_view(),
        name="task-restore",
    ),
]
