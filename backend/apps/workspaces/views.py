from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth import get_user_model

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import OpenApiResponse, extend_schema

from apps.organizations.models import Organization
from common.authentication.jwt import CookieJWTAuthentication

from .cache import (
    build_workspace_list_cache_key,
    get_cached_workspaces,
    cache_workspaces,
)
from .serializers import (
    WorkspaceReadSerializer,
    WorkspaceCreateSerializer,
    WorkspaceUpdateSerializer,
    WorkspaceMembershipReadSerializer,
    WorkspaceMemberAddSerializer,
    WorkspaceMemberRoleUpdateSerializer,
)
from .services import (
    get_workspaces_for_read,
    create_workspace,
    update_workspace,
    delete_workspace,
    get_workspace_detail,
    get_workspace_members_for_read,
    add_workspace_member,
    change_workspace_member_role,
    suspend_workspace_membership,
    reactivate_workspace_membership,
)


User = get_user_model()


class WorkspaceListCreateView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List organization workspaces",
        description=(
            "Returns all non-deleted workspaces in an organization. "
            "The actor must be an active organization member. "
            "Workspace membership is not required."
        ),
        responses={
            200: WorkspaceReadSerializer(many=True),
            400: OpenApiResponse(
                description="Invalid organization or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def get(self, request, organization_id):
        try:
            workspaces = get_workspaces_for_read(
                organization_id=organization_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        cache_key = build_workspace_list_cache_key(
            organization_id=organization_id,
            user_id=request.user.pk,
        )

        cached_data = get_cached_workspaces(key=cache_key)

        if cached_data is not None:
            return Response(
                cached_data,
                status=status.HTTP_200_OK,
            )

        data = WorkspaceReadSerializer(
            workspaces,
            many=True,
        ).data

        cache_workspaces(
            key=cache_key,
            data=data,
        )

        return Response(
            data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="workspace_create",
        summary="Create a workspace",
        description=(
            "Creates a workspace in the specified organization. "
            "Only active organization owners and admins can create workspaces. "
            "The creator becomes the initial active workspace owner."
        ),
        request=WorkspaceCreateSerializer,
        responses={
            201: WorkspaceReadSerializer,
            400: OpenApiResponse(
                description="Invalid workspace data or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def post(self, request, organization_id):
        serializer = WorkspaceCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        try:
            workspace = create_workspace(
                organization=Organization(pk=organization_id),
                created_by=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceReadSerializer(workspace).data,
            status=status.HTTP_201_CREATED,
        )


class WorkspaceDetailView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="workspace_retrieve",
        summary="Retrieve workspace details",
        description=(
            "Returns workspace details. "
            "The actor must be an active member of the parent organization. "
            "Workspace membership is not required."
        ),
        responses={
            200: WorkspaceReadSerializer,
            400: OpenApiResponse(
                description="Invalid workspace or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
            404: OpenApiResponse(
                description="Workspace not found."
            ),
        },
        tags=["Workspaces"],
    )
    def get(self, request, workspace_id):
        try:
            workspace = get_workspace_detail(
                workspace_id=workspace_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceReadSerializer(workspace).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="workspace_update",
        summary="Update workspace",
        description=(
            "Updates workspace fields. "
            "Only active workspace owners and admins can update it. "
            "The actor must also be an active member of the parent organization."
        ),
        request=WorkspaceUpdateSerializer,
        responses={
            200: WorkspaceReadSerializer,
            400: OpenApiResponse(
                description="Invalid data or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
            404: OpenApiResponse(
                description="Workspace not found."
            ),
        },
        tags=["Workspaces"],
    )
    def patch(self, request, workspace_id):
        serializer = WorkspaceUpdateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        try:
            workspace = update_workspace(
                workspace_id=workspace_id,
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceReadSerializer(workspace).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="workspace_delete",
        summary="Delete workspace",
        description=(
            "Soft deletes a workspace. "
            "Only active workspace owners and admins can delete it. "
            "The actor must also be an active member of the parent organization."
        ),
        responses={
            204: OpenApiResponse(
                description="Workspace successfully deleted."
            ),
            400: OpenApiResponse(
                description="Invalid workspace or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
            404: OpenApiResponse(
                description="Workspace not found."
            ),
        },
        tags=["Workspaces"],
    )
    def delete(self, request, workspace_id):
        try:
            delete_workspace(
                workspace_id=workspace_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise ValidationError(exc.message_dict) from exc

            raise ValidationError(exc.messages) from exc

        return Response(
            status=status.HTTP_204_NO_CONTENT,
        )


class WorkspaceMembersView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="workspace_members_list",
        summary="List workspace members",
        description=(
            "Returns active members of a workspace. "
            "The actor must be an active member of both "
            "the parent organization and the workspace. "
            "Suspended and left workspace memberships are excluded."
        ),
        responses={
            200: WorkspaceMembershipReadSerializer(many=True),
            400: OpenApiResponse(
                description="Invalid workspace or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def get(self, request, workspace_id):
        try:
            memberships = get_workspace_members_for_read(
                workspace_id=workspace_id,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceMembershipReadSerializer(
                memberships,
                many=True,
            ).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        operation_id="workspace_member_add",
        summary="Add a workspace member",
        description=(
            "Adds an active organization member to the workspace. "
            "Only active workspace owners and admins can add members. "
            "The new membership role is always MEMBER. "
            "Existing LEFT or SUSPENDED memberships are reactivated."
        ),
        request=WorkspaceMemberAddSerializer,
        responses={
            201: WorkspaceMembershipReadSerializer,
            400: OpenApiResponse(
                description="Invalid user or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def post(self, request, workspace_id):
        serializer = WorkspaceMemberAddSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        try:
            membership = add_workspace_member(
                workspace=workspace_id,
                actor=request.user,
                user_id=serializer.validated_data["user_id"],
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceMembershipReadSerializer(membership).data,
            status=status.HTTP_201_CREATED,
        )


class WorkspaceMemberRoleUpdateView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="workspace_member_role_update",
        summary="Update workspace member role",
        description=(
            "Updates an active workspace member's role. "
            "Only the active workspace owner can perform this action. "
            "Workspace ownership must be transferred separately."
        ),
        request=WorkspaceMemberRoleUpdateSerializer,
        responses={
            200: WorkspaceMembershipReadSerializer,
            400: OpenApiResponse(
                description="Invalid role or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
            404: OpenApiResponse(
                description="User not found."
            ),
        },
        tags=["Workspaces"],
    )
    def patch(self, request, workspace_id, user_id):
        serializer = WorkspaceMemberRoleUpdateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        try:
            membership = change_workspace_member_role(
                workspace=workspace_id,
                actor=request.user,
                user_id=user_id,
                new_role=serializer.validated_data["role"],
            )
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceMembershipReadSerializer(membership).data,
            status=status.HTTP_200_OK,
        )


class WorkspaceMemberSuspendView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="workspace_member_suspend",
        summary="Suspend workspace member",
        description=(
            "Suspends an active workspace membership. "
            "Workspace owners can suspend ADMIN and MEMBER users. "
            "Workspace admins can only suspend MEMBER users. "
            "Users cannot suspend their own membership. "
            "Workspace ownership must be transferred before suspending the owner."
        ),
        responses={
            200: WorkspaceMembershipReadSerializer,
            400: OpenApiResponse(
                description="Invalid membership or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def post(self, request, workspace_id, user_id):
        try:
            membership = suspend_workspace_membership(
                workspace=workspace_id,
                actor=request.user,
                user=User(pk=user_id),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceMembershipReadSerializer(membership).data,
            status=status.HTTP_200_OK,
        )


class WorkspaceMemberReactivateView(APIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="workspace_member_reactivate",
        summary="Reactivate workspace member",
        description=(
            "Reactivates a suspended workspace membership. "
            "The target user must be an active member of the parent organization. "
            "Workspace owners can reactivate ADMIN and MEMBER users. "
            "Workspace admins can only reactivate MEMBER users. "
            "Users cannot reactivate their own membership."
        ),
        responses={
            200: WorkspaceMembershipReadSerializer,
            400: OpenApiResponse(
                description="Invalid membership or insufficient permissions."
            ),
            401: OpenApiResponse(
                description="Authentication required."
            ),
        },
        tags=["Workspaces"],
    )
    def post(self, request, workspace_id, user_id):
        try:
            membership = reactivate_workspace_membership(
                workspace=workspace_id,
                actor=request.user,
                user=User(pk=user_id),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc

        return Response(
            WorkspaceMembershipReadSerializer(membership).data,
            status=status.HTTP_200_OK,
        )