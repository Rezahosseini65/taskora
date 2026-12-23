from django.urls import path

from .views import (
    WorkspaceListCreateView,
    WorkspaceDetailView,
    WorkspaceMembersView,
)


app_name = "workspaces"

urlpatterns = [
    path(
        "organizations/<uuid:organization_id>/",
        WorkspaceListCreateView.as_view(),
        name="workspace-list-create",
    ),
    path(
        "<uuid:workspace_id>/members/",
        WorkspaceMembersView.as_view(),
        name="workspace-members",
    ),
    path(
        "<uuid:workspace_id>/",
        WorkspaceDetailView.as_view(),
        name="workspace-detail",
    ),
]
