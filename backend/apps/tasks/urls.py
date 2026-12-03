from django.urls import path

from .views import (
    TaskListCreateView,
    TaskDetailView,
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
]