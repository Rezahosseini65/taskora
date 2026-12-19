from django.contrib.postgres.aggregates import ArrayAgg
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max, Q

from apps.boards.models import Board
from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    OrganizationMembership,
)
from apps.workspaces.models import (
    MembershipStatus,
    WorkspaceMembership,
    WorkspaceRole,
)

from .cache import invalidate_board_list_collection
from .models import BoardList


# ---------------------------------------------------------------------
# Board and membership helpers
# ---------------------------------------------------------------------

def _get_active_board(board_id):
    """
    Lock the board and its parent hierarchy.

    Lock order:
        Board -> Workspace -> Organization
    """
    board = (
        Board.objects
        .select_related("workspace__organization")
        .select_for_update(
            of=("self", "workspace", "workspace__organization")
        )
        .filter(pk=board_id)
        .first()
    )

    if board is None:
        raise ValidationError(
            "Board does not exist or is deleted."
        )

    if board.is_archived:
        raise ValidationError(
            "Archived boards cannot be modified."
        )

    workspace = board.workspace

    if workspace.deleted_at is not None:
        raise ValidationError(
            "Workspace does not exist or is deleted."
        )

    organization = workspace.organization

    if organization.deleted_at is not None:
        raise ValidationError(
            "Parent organization does not exist or is deleted."
        )

    return board, workspace


def _get_board_list_membership(*, workspace, actor):
    """
    Lock and validate both membership records.

    Lock order:
        OrganizationMembership -> WorkspaceMembership
    """
    organization_membership = (
        OrganizationMembership.objects
        .select_for_update()
        .filter(
            organization_id=workspace.organization_id,
            user=actor,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        .first()
    )

    if organization_membership is None:
        raise ValidationError(
            "You must be an active member of the parent organization."
        )

    workspace_membership = (
        WorkspaceMembership.objects
        .select_for_update()
        .filter(
            workspace=workspace,
            user=actor,
            status=MembershipStatus.ACTIVE,
        )
        .first()
    )

    if workspace_membership is None:
        raise ValidationError(
            "You must be an active member of this workspace."
        )

    return workspace_membership


def _require_board_list_manager(*, workspace, actor):
    membership = _get_board_list_membership(
        workspace=workspace,
        actor=actor,
    )

    if membership.role not in (
        WorkspaceRole.OWNER,
        WorkspaceRole.ADMIN,
    ):
        raise ValidationError(
            "Only workspace owners and admins can manage board lists."
        )

    return membership


def _get_board_id_for_board_list(board_list_id):
    """
    Read board_id without locking the BoardList.

    The Board is locked before the BoardList in every write operation.
    """
    board_id = (
        BoardList.all_objects
        .filter(pk=board_list_id)
        .values_list("board_id", flat=True)
        .first()
    )

    if board_id is None:
        raise ValidationError(
            "Board list does not exist or is deleted."
        )

    return board_id


def _get_active_board_list_for_manager(*, board_list_id, actor):
    """
    Resolve and lock an active BoardList using the common lock order.

    Lock order:
        Board hierarchy
        -> OrganizationMembership
        -> WorkspaceMembership
        -> BoardList
    """
    board_id = _get_board_id_for_board_list(board_list_id)

    board, workspace = _get_active_board(board_id)

    _require_board_list_manager(
        workspace=workspace,
        actor=actor,
    )

    board_list = (
        BoardList.objects
        .select_for_update()
        .filter(
            pk=board_list_id,
            board_id=board.pk,
        )
        .first()
    )

    if board_list is None:
        raise ValidationError(
            "Board list does not exist or is deleted."
        )

    return board_list, board, workspace


def _get_next_position(*, board):
    max_position = (
        BoardList.all_objects
        .filter(board=board)
        .aggregate(max_position=Max("position"))["max_position"]
    )

    return (max_position or 0) + 1


def _require_minimum_active_lists(*, board):
    active_count = (
        BoardList.objects
        .filter(
            board=board,
            is_archived=False,
        )
        .count()
    )

    if active_count <= 3:
        raise ValidationError(
            "A board must have at least 3 active lists."
        )


# ---------------------------------------------------------------------
# Read access
# ---------------------------------------------------------------------

def get_board_for_board_list_read(*, board_id, actor):
    """
    Validate read access without acquiring write locks.
    """
    board = (
        Board.objects
        .select_related("workspace__organization")
        .filter(pk=board_id)
        .first()
    )

    if board is None:
        raise ValidationError(
            "Board does not exist or is deleted."
        )

    workspace = board.workspace
    organization = workspace.organization

    if board.is_archived:
        raise ValidationError(
            "Archived boards are unavailable."
        )

    if workspace.deleted_at is not None:
        raise ValidationError(
            "Workspace does not exist or is deleted."
        )

    if organization.deleted_at is not None:
        raise ValidationError(
            "Parent organization does not exist or is deleted."
        )

    has_active_organization_membership = (
        OrganizationMembership.objects
        .filter(
            organization=organization,
            user=actor,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        .exists()
    )

    if not has_active_organization_membership:
        raise ValidationError(
            "You must be an active member of the parent organization."
        )

    has_active_workspace_membership = (
        WorkspaceMembership.objects
        .filter(
            workspace=workspace,
            user=actor,
            status=MembershipStatus.ACTIVE,
        )
        .exists()
    )

    if not has_active_workspace_membership:
        raise ValidationError(
            "You must be an active member of this workspace."
        )

    return board


# ---------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------

@transaction.atomic
def create_board_list(
    *,
    board,
    actor,
    name,
    description="",
    settings=None,
):
    board, workspace = _get_active_board(board.pk)

    _require_board_list_manager(
        workspace=workspace,
        actor=actor,
    )

    name = name.strip()

    if not name:
        raise ValidationError(
            {"name": "Board list name cannot be empty."}
        )

    if len(name) > 160:
        raise ValidationError(
            {"name": "Board list name cannot exceed 160 characters."}
        )

    position = _get_next_position(board=board)

    board_list = BoardList(
        board=board,
        name=name,
        position=position,
        description=description,
        settings={} if settings is None else settings,
    )

    try:
        with transaction.atomic():
            board_list.save()
    except IntegrityError as exc:
        cause = exc.__cause__

        constraint_name = getattr(
            getattr(cause, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_boardlist_board_name_ci":
            raise ValidationError(
                {"name": "A board list with this name already exists."}
            ) from exc

        raise

    invalidate_board_list_collection(board_id=board.pk)

    return board_list


# ---------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------

@transaction.atomic
def update_board_list(
    *,
    board_list,
    actor,
    name=None,
    description=None,
    settings=None,
):
    if name is None and description is None and settings is None:
        raise ValidationError(
            "At least one field must be provided."
        )

    board_list, board, workspace = (
        _get_active_board_list_for_manager(
            board_list_id=board_list.pk,
            actor=actor,
        )
    )

    if board_list.is_archived:
        raise ValidationError(
            "Archived board lists cannot be modified."
        )

    if name is not None:
        name = name.strip()

        if not name:
            raise ValidationError(
                {"name": "Board list name cannot be empty."}
            )

        board_list.name = name

    if description is not None:
        board_list.description = description

    if settings is not None:
        board_list.settings = settings

    try:
        with transaction.atomic():
            board_list.save()
    except IntegrityError as exc:
        cause = exc.__cause__

        constraint_name = getattr(
            getattr(cause, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_boardlist_board_name_ci":
            raise ValidationError(
                {"name": "A board list with this name already exists."}
            ) from exc

        raise

    invalidate_board_list_collection(board_id=board.pk)

    return board_list


# ---------------------------------------------------------------------
# Reorder
# ---------------------------------------------------------------------

@transaction.atomic
def reorder_board_lists(*, board, actor, ordered_list_ids):
    board, workspace = _get_active_board(board.pk)

    _require_board_list_manager(
        workspace=workspace,
        actor=actor,
    )

    if not ordered_list_ids:
        raise ValidationError(
            "The ordered list of board lists cannot be empty."
        )

    if len(ordered_list_ids) != len(set(ordered_list_ids)):
        raise ValidationError(
            "Duplicate board list IDs are not allowed."
        )

    board_lists = list(
        BoardList.objects
        .select_for_update()
        .filter(board=board)
        .order_by("position")
    )

    current_ids = {item.pk for item in board_lists}
    requested_ids = set(ordered_list_ids)

    if current_ids != requested_ids:
        raise ValidationError(
            "The ordered list must contain all active board lists exactly once."
        )

    position_data = (
        BoardList.all_objects
        .filter(board=board)
        .aggregate(
            max_position=Max("position"),
            reserved_positions=ArrayAgg(
                "position",
                filter=Q(deleted_at__isnull=False),
            ),
        )
    )

    max_position = position_data["max_position"] or 0

    reserved_positions = set(
        position_data["reserved_positions"] or []
    )

    # Move active lists temporarily above every used position.
    position_offset = max_position + len(board_lists) + 1

    for index, board_list in enumerate(board_lists, start=1):
        board_list.position = position_offset + index

    BoardList.objects.bulk_update(
        board_lists,
        ["position"],
    )

    board_lists_by_id = {
        item.pk: item
        for item in board_lists
    }

    reordered_lists = []
    next_position = 1

    # Preserve positions reserved by soft-deleted lists.
    for board_list_id in ordered_list_ids:
        while next_position in reserved_positions:
            next_position += 1

        board_list = board_lists_by_id[board_list_id]
        board_list.position = next_position

        reordered_lists.append(board_list)
        next_position += 1

    BoardList.objects.bulk_update(
        reordered_lists,
        ["position"],
    )

    invalidate_board_list_collection(board_id=board.pk)

    return reordered_lists


# ---------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------

@transaction.atomic
def archive_board_list(*, board_list, actor):
    board_list, board, workspace = (
        _get_active_board_list_for_manager(
            board_list_id=board_list.pk,
            actor=actor,
        )
    )

    if board_list.is_archived:
        raise ValidationError(
            "Board list is already archived."
        )

    _require_minimum_active_lists(board=board)

    board_list.is_archived = True
    board_list.save(
        update_fields=["is_archived", "updated_at"]
    )

    invalidate_board_list_collection(board_id=board.pk)

    return board_list


# ---------------------------------------------------------------------
# Unarchive
# ---------------------------------------------------------------------

@transaction.atomic
def unarchive_board_list(*, board_list, actor):
    board_list, board, workspace = (
        _get_active_board_list_for_manager(
            board_list_id=board_list.pk,
            actor=actor,
        )
    )

    if not board_list.is_archived:
        raise ValidationError(
            "Board list is not archived."
        )

    board_list.is_archived = False
    board_list.save(
        update_fields=["is_archived", "updated_at"]
    )

    invalidate_board_list_collection(board_id=board.pk)

    return board_list


# ---------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------

@transaction.atomic
def delete_board_list(*, board_list, actor):
    board_list, board, workspace = (
        _get_active_board_list_for_manager(
            board_list_id=board_list.pk,
            actor=actor,
        )
    )

    if not board_list.is_archived:
        _require_minimum_active_lists(board=board)

    board_list.soft_delete()

    invalidate_board_list_collection(board_id=board.pk)

    return board_list


# ---------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------

@transaction.atomic
def restore_board_list(*, board_list, actor):
    board_list_id = board_list.pk

    # Read board_id without locking the deleted BoardList.
    board_id = _get_board_id_for_board_list(board_list_id)

    # Acquire parent locks first.
    board, workspace = _get_active_board(board_id)

    _require_board_list_manager(
        workspace=workspace,
        actor=actor,
    )

    # Lock the deleted BoardList only after parent and membership locks.
    board_list = (
        BoardList.all_objects
        .select_for_update()
        .filter(
            pk=board_list_id,
            board_id=board.pk,
            deleted_at__isnull=False,
        )
        .first()
    )

    if board_list is None:
        raise ValidationError(
            "Board list does not exist or is not deleted."
        )

    board_list.deleted_at = None

    try:
        with transaction.atomic():
            board_list.save(
                update_fields=["deleted_at", "updated_at"]
            )
    except IntegrityError as exc:
        cause = exc.__cause__

        if (
            getattr(
                getattr(cause, "diag", None),
                "constraint_name",
                None,
            )
            == "uq_boardlist_board_name_ci"
        ):
            raise ValidationError({
                "name": "A board list with this name already exists."
            }) from exc

        raise

    invalidate_board_list_collection(board_id=board.pk)

    return board_list
