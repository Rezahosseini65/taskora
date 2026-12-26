from django.urls import path

from .views import (
    WorkspaceListCreateView,
    WorkspaceDetailView,
    WorkspaceMembersView,
    WorkspaceMemberRoleUpdateView,
    WorkspaceMemberSuspendView,
    WorkspaceMemberReactivateView,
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
    path(
        "<uuid:workspace_id>/members/<uuid:user_id>/role/",
        WorkspaceMemberRoleUpdateView.as_view(),
        name="workspace-member-role-update",
    ),
    path(
        "<uuid:workspace_id>/members/<uuid:user_id>/suspend/",
        WorkspaceMemberSuspendView.as_view(),
        name="workspace-member-suspend",
    ),
    path(
        "<uuid:workspace_id>/members/<uuid:user_id>/reactivate/",
        WorkspaceMemberReactivateView.as_view(),
        name="workspace-member-reactivate",
    ),
]
