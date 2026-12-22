from django.urls import path

from .views import (
    TaskListCreateView,
    TaskDetailView,
    TaskMoveView,
    TaskRestoreView,
    TaskAssignView,
    TaskUnassignView,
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
    path(
        "<uuid:task_id>/assign/", 
        TaskAssignView.as_view(), 
        name="task-assign"
    ),
    path(
        "<uuid:task_id>/unassign/", 
        TaskUnassignView.as_view(), 
        name="task-unassign"
    ),
]
