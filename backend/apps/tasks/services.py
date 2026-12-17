from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.boardlists.models import BoardList
from apps.boards.models import Board
from apps.organizations.models import (
    MembershipStatus as OrganizationMembershipStatus,
    Organization,
    OrganizationMembership,
)
from apps.workspaces.models import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)
from apps.tasks.cache import (
    invalidate_task_list,
    invalidate_task_change,
)
from .models import Task, TaskAssignee


_UNSET = object()


def _get_active_board_list(board_list_id):
    board_list = (
        BoardList.objects
        .select_related(
            "board__workspace__organization"
        )
        .select_for_update(
            of=(
                "self",
                "board",
                "board__workspace",
                "board__workspace__organization",
            )
        )
        .filter(pk=board_list_id)
        .first()
    )

    if board_list is None:
        raise ValidationError(
            "Board list does not exist or is deleted."
        )

    if board_list.is_archived:
        raise ValidationError(
            "Archived board lists cannot be modified."
        )

    board = board_list.board

    if board.deleted_at is not None:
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

    return board_list, board, workspace


def _get_active_board_lists_for_move(*, source_id, target_id):
    """
    Lock both board lists and their shared parent hierarchy
    in a single database query.
    """
    board_lists = {
        board_list.pk: board_list
        for board_list in (
            BoardList.objects
            .select_related(
                "board__workspace__organization"
            )
            .select_for_update(
                of=(
                    "self",
                    "board",
                    "board__workspace",
                    "board__workspace__organization",
                )
            )
            .filter(
                pk__in={source_id, target_id}
            )
            .order_by("pk")
        )
    }

    source_board_list = board_lists.get(source_id)
    target_board_list = board_lists.get(target_id)

    if source_board_list is None:
        raise ValidationError(
            "Source board list does not exist or is deleted."
        )

    if target_board_list is None:
        raise ValidationError(
            "Target board list does not exist or is deleted."
        )

    for board_list in (source_board_list, target_board_list):
        if board_list.is_archived:
            raise ValidationError(
                "Archived board lists cannot be modified."
            )

    board = source_board_list.board

    if board.deleted_at is not None:
        raise ValidationError(
            "Board does not exist or is deleted."
        )

    if board.is_archived:
        raise ValidationError(
            "Archived boards cannot be modified."
        )

    if target_board_list.board_id != board.pk:
        raise ValidationError(
            "A task can only be moved between lists of the same board."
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

    return (
        source_board_list,
        target_board_list,
        board,
        workspace,
    )


def _get_task_membership(*, workspace, actor):
    organization_membership = (
        OrganizationMembership.objects.select_for_update()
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

    membership = (
        WorkspaceMembership.objects.select_for_update()
        .filter(
            workspace=workspace,
            user=actor,
            status=MembershipStatus.ACTIVE,
        )
        .first()
    )

    if membership is None:
        raise ValidationError(
            "You must be an active member of this workspace."
        )

    return membership


def _require_task_editor(*, workspace, task, actor):
    membership = _get_task_membership(
        workspace=workspace,
        actor=actor,
    )

    if membership.role in (
        WorkspaceRole.OWNER,
        WorkspaceRole.ADMIN,
    ):
        return membership

    if task.created_by_id != actor.pk:
        raise ValidationError(
            "You can only manage tasks created by you."
        )

    return membership


def _get_next_task_position(*, board_list):
    max_position = (
        Task.all_objects
        .filter(board_list=board_list)
        .aggregate(max_position=Max("position"))["max_position"]
    )

    return (max_position or 0) + 1


def _get_active_workspace_member(*, workspace, user):
    organization_membership = (
        OrganizationMembership.objects.select_for_update()
        .filter(
            organization_id=workspace.organization_id,
            user=user,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        .first()
    )

    if organization_membership is None:
        raise ValidationError(
            "Assignee must be an active member of the parent organization."
        )

    workspace_membership = (
        WorkspaceMembership.objects.select_for_update()
        .filter(
            workspace=workspace,
            user=user,
            status=MembershipStatus.ACTIVE,
        )
        .first()
    )

    if workspace_membership is None:
        raise ValidationError(
            "Assignee must be an active member of this workspace."
        )

    return workspace_membership


def _resequence_active_tasks(
    *,
    board_list,
    ordered_tasks,
    position_rows=None,
):
    """
    Reassign positions to active tasks while preserving positions
    reserved by soft-deleted tasks.
    """
    if position_rows is None:
        position_rows = list(
            Task.all_objects.filter(
                board_list=board_list,
            ).values_list("position", "deleted_at")
        )

    all_positions = {
        position
        for position, _ in position_rows
    }

    reserved_positions = {
        position
        for position, deleted_at in position_rows
        if deleted_at is not None
    }

    max_position = max(all_positions, default=0)

    now = timezone.now()

    for index, task in enumerate(ordered_tasks, start=1):
        task.position = max_position + index
        task.updated_at = now

    if ordered_tasks:
        Task.objects.bulk_update(
            ordered_tasks,
            ["position", "updated_at"],
        )

    next_position = 1
    now = timezone.now()

    for task in ordered_tasks:
        while next_position in reserved_positions:
            next_position += 1

        task.position = next_position
        task.updated_at = now
        next_position += 1

    if ordered_tasks:
        Task.objects.bulk_update(
            ordered_tasks,
            ["position", "updated_at"],
        )


@transaction.atomic
def create_task(
    *,
    board_list,
    title,
    created_by,
    description="",
    priority=Task.Priority.MEDIUM,
    start_date=None,
    due_date=None,
    assignees=None,
):
    board_list, board, workspace = _get_active_board_list(
        board_list.pk
    )

    _get_task_membership(
        workspace=workspace,
        actor=created_by,
    )

    position = _get_next_task_position(
        board_list=board_list,
    )

    task = Task(
        board_list=board_list,
        title=title,
        description=description,
        priority=priority,
        position=position,
        start_date=start_date,
        due_date=due_date,
        created_by=created_by,
    )

    task.full_clean()
    task.save()

    assigned_users = set()

    for user in assignees or []:
        if user.pk in assigned_users:
            raise ValidationError(
                "Duplicate assignees are not allowed."
            )

        _get_active_workspace_member(
            workspace=workspace,
            user=user,
        )

        TaskAssignee.objects.create(
            task=task,
            user=user,
            assigned_by=created_by,
        )

        assigned_users.add(user.pk)

    invalidate_task_list(board_list_id=board_list.pk)

    return task


@transaction.atomic
def update_task(
    *,
    task,
    actor,
    title=_UNSET,
    description=_UNSET,
    priority=_UNSET,
    start_date=_UNSET,
    due_date=_UNSET,
):
    task = (
        Task.objects.select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None:
        raise ValidationError("Task does not exist or is deleted.")

    _, _, workspace = _get_active_board_list(task.board_list_id)

    board_list_id = task.board_list_id

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    fields_to_update = []

    values = {
        "title": title,
        "description": description,
        "priority": priority,
        "start_date": start_date,
        "due_date": due_date,
    }

    for field, value in values.items():
        if value is _UNSET:
            continue

        setattr(task, field, value)
        fields_to_update.append(field)

    if not fields_to_update:
        return task

    task.full_clean(
        exclude=["board_list", "created_by"],
        validate_unique=False,
    )
    task.save(update_fields=[*fields_to_update, "updated_at"])

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[board_list_id],
    )

    return task


@transaction.atomic
def move_task(
    *,
    task,
    actor,
    target_board_list,
    position,
):
    if isinstance(position, bool) or not isinstance(position, int):
        raise ValidationError("Position must be an integer.")

    if position < 1:
        raise ValidationError("Position must be greater than zero.")

    task = (
        Task.objects.select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None:
        raise ValidationError("Task does not exist or is deleted.")

    source_board_list_id = task.board_list_id

    (
        source_board_list,
        target_board_list,
        source_board,
        workspace,
    ) = _get_active_board_lists_for_move(
        source_id=source_board_list_id,
        target_id=target_board_list.pk,
    )

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    # Read all tasks and position metadata for both lists in one query.
    list_rows = list(
        Task.all_objects.filter(
            board_list_id__in=[
                source_board_list.pk,
                target_board_list.pk,
            ]
        )
        .only(
            "id",
            "board_list",
            "position",
            "deleted_at",
        )
        .order_by("board_list_id", "position", "pk")
    )

    source_rows = [
        row
        for row in list_rows
        if row.board_list_id == source_board_list.pk
    ]

    target_rows = [
        row
        for row in list_rows
        if row.board_list_id == target_board_list.pk
    ]

    # Active tasks used for ordering.
    source_tasks = [
        row for row in source_rows
        if row.deleted_at is None
    ]

    # Position metadata includes soft-deleted tasks.
    source_position_rows = [
        (row.position, row.deleted_at)
        for row in source_rows
    ]

    # Move within the same BoardList.
    if source_board_list.pk == target_board_list.pk:
        if position > len(source_tasks):
            raise ValidationError(
                "Position exceeds the number of tasks in this list."
            )

        source_tasks.remove(task)
        source_tasks.insert(position - 1, task)

        _resequence_active_tasks(
            board_list=source_board_list,
            ordered_tasks=source_tasks,
            position_rows=source_position_rows,
        )

        invalidate_task_change(
            task_id=task.pk,
            board_list_ids=[source_board_list_id],
        )

        return task

    # Move between two BoardLists.
    target_tasks = [
        row for row in target_rows
        if row.deleted_at is None
    ]

    target_position_rows = [
        (row.position, row.deleted_at)
        for row in target_rows
    ]

    if position > len(target_tasks) + 1:
        raise ValidationError(
            "Position exceeds the available positions in the target list."
        )

    max_target_position = max(
        (
            task_position
            for task_position, _ in target_position_rows
        ),
        default=0,
    )

    # Temporarily move the task to a free position in the target list.
    task.board_list = target_board_list
    task.position = max_target_position + 1
    task.save(
        update_fields=[
            "board_list",
            "position",
            "updated_at",
        ]
    )

    # Include the moved task's temporary position in target metadata.
    target_position_rows.append((task.position, None))

    # The moved task no longer belongs to the source list.
    source_tasks.remove(task)

    source_position_rows = [
        (row.position, row.deleted_at)
        for row in source_rows
        if row.pk != task.pk
    ]

    _resequence_active_tasks(
        board_list=source_board_list,
        ordered_tasks=source_tasks,
        position_rows=source_position_rows,
    )

    # Insert the moved task at the requested target position.
    target_tasks.insert(position - 1, task)

    _resequence_active_tasks(
        board_list=target_board_list,
        ordered_tasks=target_tasks,
        position_rows=target_position_rows,
    )

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[
            source_board_list_id,
            target_board_list.pk,
        ],
    )

    return task


@transaction.atomic
def delete_task(*, task, actor):
    task = (
        Task.objects
        .select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None:
        raise ValidationError("Task does not exist.")

    board_list, board, workspace = _get_active_board_list(
        task.board_list_id
    )

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    task.deleted_at = timezone.now()
    task.save(update_fields=["deleted_at", "updated_at"])

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[board_list.pk],
    )

    return task


@transaction.atomic
def restore_task(*, task, actor):
    task = (
        Task.all_objects
        .select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None or task.deleted_at is None:
        raise ValidationError("Deleted task does not exist.")

    board_list, board, workspace = _get_active_board_list(
        task.board_list_id
    )

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    task.deleted_at = None
    task.save(update_fields=["deleted_at", "updated_at"])

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[board_list.pk],
    )

    return task


@transaction.atomic
def assign_task(*, task, user, actor):
    task = (
        Task.objects
        .select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None:
        raise ValidationError("Task does not exist.")

    board_list, board, workspace = _get_active_board_list(
        task.board_list_id
    )

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    _get_active_workspace_member(
        workspace=workspace,
        user=user,
    )

    active_assignment = TaskAssignee.objects.filter(
        task=task,
        user=user,
        unassigned_at__isnull=True,
    ).first()

    if active_assignment:
        raise ValidationError("User is already assigned to this task.")

    assignment = TaskAssignee.objects.create(
        task=task,
        user=user,
        assigned_by=actor,
    )

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[board_list.pk],
    )

    return assignment


@transaction.atomic
def unassign_task(*, task, user, actor):
    task = (
        Task.objects
        .select_for_update()
        .filter(pk=task.pk)
        .first()
    )

    if task is None:
        raise ValidationError("Task does not exist.")

    board_list, board, workspace = _get_active_board_list(
        task.board_list_id
    )

    _require_task_editor(
        workspace=workspace,
        task=task,
        actor=actor,
    )

    assignment = (
        TaskAssignee.objects
        .select_for_update()
        .filter(
            task=task,
            user=user,
            unassigned_at__isnull=True,
        )
        .first()
    )

    if assignment is None:
        raise ValidationError("Active assignment does not exist.")

    assignment.unassigned_at = timezone.now()
    assignment.save(update_fields=["unassigned_at"])

    invalidate_task_change(
        task_id=task.pk,
        board_list_ids=[board_list.pk],
    )

    return assignment


def get_board_list_for_task_read(*, board_list_id, actor):
    board_list = (
        BoardList.objects
        .select_related("board__workspace__organization")
        .filter(pk=board_list_id)
        .first()
    )

    if board_list is None:
        raise ValidationError(
            "Board list does not exist or is deleted."
        )

    board = board_list.board
    workspace = board.workspace
    organization = workspace.organization

    if board.deleted_at is not None:
        raise ValidationError("Board does not exist or is deleted.")

    if workspace.deleted_at is not None:
        raise ValidationError("Workspace does not exist or is deleted.")

    if organization.deleted_at is not None:
        raise ValidationError(
            "Parent organization does not exist or is deleted."
        )

    organization_membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembershipStatus.ACTIVE,
    ).first()

    if organization_membership is None:
        raise ValidationError(
            "You must be an active member of the parent organization."
        )

    workspace_membership = WorkspaceMembership.objects.filter(
        workspace=workspace,
        user=actor,
        status=MembershipStatus.ACTIVE,
    ).first()

    if workspace_membership is None:
        raise ValidationError(
            "You must be an active member of this workspace."
        )

    return board_list
