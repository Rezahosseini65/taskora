from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model

from apps.organizations.models import (
    MembershipPolicy,
    MembershipStatus as OrganizationMembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationRole,
)

from .cache import invalidate_workspace_collection
from .models import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)


User = get_user_model()


# ---------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------


def _get_active_organization(organization_id):
    organization = (
        Organization.objects
        .select_for_update()
        .filter(pk=organization_id)
        .first()
    )

    if organization is None:
        raise ValidationError(
            "The parent organization does not exist or is deleted."
        )

    return organization


def _get_locked_workspace(workspace, *, include_deleted=False):
    """
    Lock the parent organization before locking its workspace.

    The input may be a Workspace instance or a workspace ID.
    """
    workspace_id = getattr(workspace, "pk", workspace)

    queryset = (
        Workspace.all_objects
        if include_deleted
        else Workspace.objects
    )

    workspace_reference = (
        queryset
        .select_related("organization")
        .select_for_update(of=("organization",))
        .filter(pk=workspace_id)
        .first()
    )

    if workspace_reference is None:
        raise ValidationError(
            "The workspace does not exist or is deleted."
        )

    organization = workspace_reference.organization

    if organization.deleted_at is not None:
        raise ValidationError(
            "The organization does not exist or is deleted."
        )

    locked_workspace = (
        queryset
        .select_for_update()
        .filter(
            pk=workspace_id,
            organization=organization,
        )
        .first()
    )

    if locked_workspace is None:
        raise ValidationError(
            "The workspace does not exist or is deleted."
        )

    return organization, locked_workspace


def _get_organization_membership(*, organization, user):
    return (
        OrganizationMembership.objects
        .select_for_update()
        .filter(
            organization=organization,
            user=user,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        .first()
    )


def _require_active_organization_membership(*, organization, user):
    membership = _get_organization_membership(
        organization=organization,
        user=user,
    )

    if membership is None:
        raise ValidationError(
            "User must be an active member of the parent organization."
        )

    return membership


def _get_workspace_membership(*, workspace, user):
    return (
        WorkspaceMembership.objects
        .select_for_update()
        .filter(
            workspace=workspace,
            user=user,
        )
        .first()
    )


def _require_workspace_role(*, workspace, user, roles):
    membership = (
        WorkspaceMembership.objects
        .select_for_update()
        .filter(
            workspace=workspace,
            user=user,
            status=MembershipStatus.ACTIVE,
            role__in=roles,
        )
        .first()
    )

    if membership is None:
        raise ValidationError(
            "You do not have permission to perform this operation."
        )

    return membership


def _invalidate_workspace_collection(*, organization):
    """
    Invalidate the organization workspace collection after commit.
    """
    organization_id = organization.pk

    transaction.on_commit(
        lambda: invalidate_workspace_collection(
            organization_id=organization_id,
        )
    )


# ---------------------------------------------------------------------
# Workspace read
# ---------------------------------------------------------------------


def get_workspaces_for_read(*, organization_id, actor):
    organization = (
        Organization.objects
        .filter(pk=organization_id)
        .first()
    )

    if organization is None:
        raise ValidationError(
            "The organization does not exist or is deleted."
        )

    is_active_member = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembershipStatus.ACTIVE,
    ).exists()

    if not is_active_member:
        raise ValidationError(
            "User must be an active member of the organization."
        )

    return (
        Workspace.objects
        .filter(organization=organization)
        .order_by("created_at")
    )


def get_workspace_detail(*, workspace_id, actor):
    workspace = (
        Workspace.objects
        .select_related("organization")
        .filter(pk=workspace_id)
        .first()
    )

    if workspace is None:
        raise ValidationError(
            "The workspace does not exist or is deleted."
        )

    if workspace.organization.deleted_at is not None:
        raise ValidationError(
            "The organization does not exist or is deleted."
        )

    is_active_member = OrganizationMembership.objects.filter(
        organization=workspace.organization,
        user=actor,
        status=OrganizationMembershipStatus.ACTIVE,
    ).exists()

    if not is_active_member:
        raise ValidationError(
            "User must be an active member of the organization."
        )

    return workspace


def get_workspace_members_for_read(*, workspace_id, actor):
    workspace = (
        Workspace.objects
        .select_related("organization")
        .filter(pk=workspace_id)
        .first()
    )

    if workspace is None:
        raise ValidationError(
            "The workspace does not exist or is deleted."
        )

    if workspace.organization.deleted_at is not None:
        raise ValidationError(
            "The organization does not exist or is deleted."
        )

    is_active_organization_member = OrganizationMembership.objects.filter(
        organization=workspace.organization,
        user=actor,
        status=OrganizationMembershipStatus.ACTIVE,
    ).exists()

    if not is_active_organization_member:
        raise ValidationError(
            "User must be an active member of the organization."
        )

    is_active_workspace_member = WorkspaceMembership.objects.filter(
        workspace=workspace,
        user=actor,
        status=MembershipStatus.ACTIVE,
    ).exists()

    if not is_active_workspace_member:
        raise ValidationError(
            "User must be an active member of the workspace."
        )

    return (
        WorkspaceMembership.objects
        .filter(
            workspace=workspace,
            status=MembershipStatus.ACTIVE,
        )
        .select_related("user")
        .order_by("joined_at")
    )


# ---------------------------------------------------------------------
# Workspace creation
# ---------------------------------------------------------------------


@transaction.atomic
def create_workspace(*, organization, name, created_by, **extra_fields):
    """
    Create a workspace and assign its creator as the initial owner.

    Only active organization owners and admins can create workspaces.
    """
    organization = _get_active_organization(organization.pk)

    organization_membership = _require_active_organization_membership(
        organization=organization,
        user=created_by,
    )

    if organization_membership.role not in (
        OrganizationRole.OWNER,
        OrganizationRole.ADMIN,
    ):
        raise ValidationError(
            "Only organization owners and admins can create workspaces."
        )

    workspace = Workspace(
        organization=organization,
        name=name,
        created_by=created_by,
        **extra_fields,
    )
    workspace.save()

    WorkspaceMembership.objects.create(
        workspace=workspace,
        user=created_by,
        role=WorkspaceRole.OWNER,
        status=MembershipStatus.ACTIVE,
    )

    _invalidate_workspace_collection(
        organization=organization,
    )

    return workspace


# ---------------------------------------------------------------------
# Workspace update
# ---------------------------------------------------------------------

@transaction.atomic
def update_workspace(*, workspace_id, actor, **validated_data):
    """
    Update workspace fields.

    Only active workspace owners and admins can update a workspace.
    Both roles have equal permissions over the editable fields.
    """
    organization, workspace = _get_locked_workspace(
        workspace_id,
    )

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
        ),
    )

    for field, value in validated_data.items():
        setattr(workspace, field, value)

    # Update only changed fields, plus updated_at.
    update_fields = set(validated_data)
    update_fields.add("updated_at")

    workspace.save(update_fields=update_fields)

    _invalidate_workspace_collection(
        organization=organization,
    )

    return workspace


# ---------------------------------------------------------------------
# Workspace membership
# ---------------------------------------------------------------------


@transaction.atomic
def add_workspace_member(*, workspace, actor, user_id):
    """
    Add a user to a workspace as a regular member.

    Only active workspace owners and admins can add members.
    Existing LEFT and SUSPENDED memberships are reactivated.
    """
    organization, workspace = _get_locked_workspace(workspace)

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=[
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
        ],
    )

    organization_membership = (
        OrganizationMembership.objects
        .select_for_update()
        .select_related("user")
        .filter(
            organization=organization,
            user_id=user_id,
            status=OrganizationMembershipStatus.ACTIVE,
            user__deleted_at__isnull=True,
        )
        .first()
    )

    if organization_membership is None:
        raise ValidationError(
            "User must be an active member of the parent organization."
        )

    user = organization_membership.user

    membership = _get_workspace_membership(
        workspace=workspace,
        user=user,
    )

    if membership is not None:
        if membership.status == MembershipStatus.ACTIVE:
            raise ValidationError(
                "User is already an active member of this workspace."
            )

        membership.status = MembershipStatus.ACTIVE
        membership.role = WorkspaceRole.MEMBER
        membership.joined_at = timezone.now()

        membership.save(
            update_fields=[
                "status",
                "role",
                "joined_at",
            ],
        )
    else:
        membership = WorkspaceMembership.objects.create(
            workspace=workspace,
            user=user,
            role=WorkspaceRole.MEMBER,
            status=MembershipStatus.ACTIVE,
        )

    _invalidate_workspace_collection(
        organization=organization,
    )

    return membership


@transaction.atomic
def join_workspace(*, workspace, user):
    """
    Join a public workspace as a regular member.

    Existing LEFT memberships are reactivated.
    """
    organization, workspace = _get_locked_workspace(workspace)

    if workspace.membership_policy != MembershipPolicy.PUBLIC:
        raise ValidationError(
            "Direct membership is not allowed for this workspace."
        )

    _require_active_organization_membership(
        organization=organization,
        user=user,
    )

    membership = _get_workspace_membership(
        workspace=workspace,
        user=user,
    )

    if membership is not None:
        if membership.status == MembershipStatus.ACTIVE:
            raise ValidationError(
                "You are already an active member of this workspace."
            )

        if membership.status == MembershipStatus.SUSPENDED:
            raise ValidationError(
                "Your workspace membership is suspended."
            )

        membership.status = MembershipStatus.ACTIVE
        membership.role = WorkspaceRole.MEMBER
        membership.joined_at = timezone.now()

        membership.save(
            update_fields=[
                "status",
                "role",
                "joined_at",
            ],
        )
    else:
        membership = WorkspaceMembership.objects.create(
            workspace=workspace,
            user=user,
            role=WorkspaceRole.MEMBER,
            status=MembershipStatus.ACTIVE,
        )

    _invalidate_workspace_collection(
        organization=organization,
    )

    return membership


@transaction.atomic
def leave_workspace(*, workspace, user):
    """
    Allow an active non-owner member to leave the workspace.

    Membership records are retained with LEFT status.
    """
    organization, workspace = _get_locked_workspace(workspace)

    membership = _get_workspace_membership(
        workspace=workspace,
        user=user,
    )

    if membership is None:
        raise ValidationError(
            "You are not a member of this workspace."
        )

    if membership.status != MembershipStatus.ACTIVE:
        raise ValidationError(
            "Only active members can leave the workspace."
        )

    if membership.role == WorkspaceRole.OWNER:
        raise ValidationError(
            "Workspace owners must transfer ownership before leaving."
        )

    membership.status = MembershipStatus.LEFT
    membership.save(update_fields=["status"])

    _invalidate_workspace_collection(
        organization=organization,
    )

    return membership


# ---------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------


@transaction.atomic
def transfer_workspace_ownership(workspace, current_owner, new_owner):
    """
    Transfer workspace ownership to another active workspace member.
    """
    organization, workspace = _get_locked_workspace(workspace)

    if current_owner.pk == new_owner.pk:
        raise ValidationError(
            "Cannot transfer ownership to yourself."
        )

    _require_active_organization_membership(
        organization=organization,
        user=current_owner,
    )

    _require_active_organization_membership(
        organization=organization,
        user=new_owner,
    )

    current_membership = _require_workspace_role(
        workspace=workspace,
        user=current_owner,
        roles=(WorkspaceRole.OWNER,),
    )

    new_membership = _require_workspace_role(
        workspace=workspace,
        user=new_owner,
        roles=(
            WorkspaceRole.ADMIN,
            WorkspaceRole.MEMBER,
        ),
    )

    # Demote the current owner before promoting the new owner
    # to satisfy the conditional unique constraint.
    current_membership.role = WorkspaceRole.ADMIN
    current_membership.save(update_fields=["role"])

    new_membership.role = WorkspaceRole.OWNER
    new_membership.save(update_fields=["role"])

    _invalidate_workspace_collection(
        organization=organization,
    )

    return new_membership


# ---------------------------------------------------------------------
# Membership administration
# ---------------------------------------------------------------------


@transaction.atomic
def suspend_workspace_membership(*, workspace, actor, user):
    organization, workspace = _get_locked_workspace(workspace)

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    actor_membership = _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
        ),
    )

    if actor.pk == user.pk:
        raise ValidationError(
            "You cannot suspend your own workspace membership."
        )

    membership = _get_workspace_membership(
        workspace=workspace,
        user=user,
    )

    if membership is None:
        raise ValidationError(
            "Workspace membership does not exist."
        )

    if membership.status != MembershipStatus.ACTIVE:
        raise ValidationError(
            "Only active memberships can be suspended."
        )

    if membership.role == WorkspaceRole.OWNER:
        raise ValidationError(
            "Workspace ownership must be transferred before suspending the owner."
        )

    if (
        actor_membership.role == WorkspaceRole.ADMIN
        and membership.role != WorkspaceRole.MEMBER
    ):
        raise ValidationError(
            "Workspace admins can only suspend regular members."
        )

    membership.status = MembershipStatus.SUSPENDED
    membership.save(update_fields=["status"])

    _invalidate_workspace_collection(
        organization=organization,
    )

    return membership


@transaction.atomic
def reactivate_workspace_membership(*, workspace, actor, user):
    organization, workspace = _get_locked_workspace(workspace)

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    actor_membership = _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
        ),
    )

    if actor.pk == user.pk:
        raise ValidationError(
            "You cannot reactivate your own workspace membership."
        )

    membership = _get_workspace_membership(
        workspace=workspace,
        user=user,
    )

    if membership is None:
        raise ValidationError(
            "Workspace membership does not exist."
        )

    if membership.status != MembershipStatus.SUSPENDED:
        raise ValidationError(
            "Only suspended memberships can be reactivated."
        )

    if (
        actor_membership.role == WorkspaceRole.ADMIN
        and membership.role != WorkspaceRole.MEMBER
    ):
        raise ValidationError(
            "Workspace admins can only reactivate regular members."
        )

    _require_active_organization_membership(
        organization=organization,
        user=user,
    )

    membership.status = MembershipStatus.ACTIVE
    membership.save(update_fields=["status"])

    _invalidate_workspace_collection(
        organization=organization,
    )

    return membership


@transaction.atomic
def change_workspace_member_role(
    *,
    workspace,
    actor,
    new_role,
    user=None,
    user_id=None,
):
    if user is not None and user_id is not None:
        raise TypeError("Pass either user or user_id, not both.")

    if user is None and user_id is None:
        raise TypeError("Either user or user_id must be provided.")

    target_user_id = user.pk if user is not None else user_id

    organization, workspace = _get_locked_workspace(workspace)

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(WorkspaceRole.OWNER,),
    )

    if actor.pk == target_user_id:
        raise ValidationError(
            "Workspace owner cannot change their own role."
        )

    if new_role not in (
        WorkspaceRole.ADMIN,
        WorkspaceRole.MEMBER,
    ):
        raise ValidationError(
            "New role must be either ADMIN or MEMBER."
        )

    membership = (
        WorkspaceMembership.objects
        .select_for_update()
        .select_related("user")
        .filter(
            workspace=workspace,
            user_id=target_user_id,
        )
        .first()
    )

    if membership is None:
        if not User.objects.filter(pk=target_user_id).exists():
            raise User.DoesNotExist

        raise ValidationError(
            "Workspace membership does not exist."
        )

    if membership.status != MembershipStatus.ACTIVE:
        raise ValidationError(
            "Only active memberships can have their role changed."
        )

    if membership.role == WorkspaceRole.OWNER:
        raise ValidationError(
            "Workspace ownership must be transferred separately."
        )

    if membership.role == new_role:
        raise ValidationError(
            "Member already has the requested role."
        )

    membership.role = new_role
    membership.save(update_fields=["role"])

    _invalidate_workspace_collection(organization=organization)

    return membership


# ---------------------------------------------------------------------
# Workspace deletion and restoration
# ---------------------------------------------------------------------


@transaction.atomic
def delete_workspace(*, workspace_id, actor):
    """
    Soft delete a workspace.

    Only active workspace owners and admins can delete a workspace.
    """
    organization, workspace = _get_locked_workspace(
        workspace_id,
        include_deleted=True,
    )

    if workspace.is_deleted:
        raise ValidationError(
            "The workspace has already been deleted."
        )

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
        ),
    )

    workspace.soft_delete()

    _invalidate_workspace_collection(
        organization=organization,
    )

    return workspace


@transaction.atomic
def restore_workspace(*, workspace, actor):
    """
    Restore a previously soft-deleted workspace.

    Only the active workspace owner can restore it.
    """
    organization, workspace = _get_locked_workspace(
        workspace,
        include_deleted=True,
    )

    if not workspace.is_deleted:
        raise ValidationError(
            "Workspace is not deleted."
        )

    _require_active_organization_membership(
        organization=organization,
        user=actor,
    )

    _require_workspace_role(
        workspace=workspace,
        user=actor,
        roles=(WorkspaceRole.OWNER,),
    )

    workspace.restore()

    _invalidate_workspace_collection(
        organization=organization,
    )

    return workspace
