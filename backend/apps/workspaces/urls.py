from django.urls import path

from .views import WorkspaceListCreateView


app_name = "workspaces"

urlpatterns = [
    path(
        "organizations/<uuid:organization_id>/",
        WorkspaceListCreateView.as_view(),
        name="workspace-list-create",
    ),
]
