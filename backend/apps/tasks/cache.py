from apps.tasks.models import Task
from common.cache.services import (
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
    DEFAULT_CACHE_TIMEOUT,
)


def invalidate_task_list(*, board_list_id) -> None:
    """
    Invalidate cached task lists for a BoardList.
    """
    invalidate_scope(
        namespace="tasks",
        scope="board-list",
        scope_id=str(board_list_id),
    )


def invalidate_task_detail(*, task_id) -> None:
    """
    Invalidate cached task details.
    """
    invalidate_scope(
        namespace="tasks",
        scope="task",
        scope_id=str(task_id),
    )


def invalidate_task_change(
    *,
    task_id,
    board_list_ids,
) -> None:
    """
    Invalidate task detail and all affected BoardList task lists.
    """
    invalidate_task_detail(task_id=task_id)

    for board_list_id in set(board_list_ids):
        invalidate_task_list(board_list_id=board_list_id)


def build_task_list_cache_key(
    *,
    board_list_id,
    user_id,
    organization_id,
    workspace_id,
) -> str:
    return build_versioned_cache_key(
        app="tasks",
        resource="list",
        scope="board-list",
        scope_id=str(board_list_id),
        user_id=str(user_id),
        global_access_scopes=(
            ("organization", str(organization_id)),
            ("workspace", str(workspace_id)),
        ),
        access_scopes=(
            ("organization", str(organization_id)),
            ("workspace", str(workspace_id)),
        ),
    )


def build_task_detail_cache_key(
    *,
    task_id,
    user_id,
    organization_id,
    workspace_id,
) -> str:
    return build_versioned_cache_key(
        app="tasks",
        resource="detail",
        scope="task",
        scope_id=str(task_id),
        user_id=str(user_id),
        global_access_scopes=(
            ("organization", str(organization_id)),
            ("workspace", str(workspace_id)),
        ),
        access_scopes=(
            ("organization", str(organization_id)),
            ("workspace", str(workspace_id)),
        ),
    )


def build_task_hierarchy_cache_key(*, task_id) -> str:
    return build_versioned_cache_key(
        app="tasks",
        resource="hierarchy",
        scope="task",
        scope_id=str(task_id),
    )


def get_cached_task_hierarchy(*, key):
    return get_cached_value(key)


def cache_task_hierarchy(
    *,
    key,
    data,
    timeout=DEFAULT_CACHE_TIMEOUT,
) -> None:
    set_cached_value(
        key,
        data,
        timeout=timeout,
    )


def get_cached_task_list(*, key):
    return get_cached_value(key)


def cache_task_list(*, key, data, timeout=DEFAULT_CACHE_TIMEOUT):
    set_cached_value(
        key,
        data,
        timeout=timeout,
    )


def get_cached_task_detail(*, key):
    return get_cached_value(key)


def cache_task_detail(*, key, data, timeout=DEFAULT_CACHE_TIMEOUT):
    set_cached_value(
        key,
        data,
        timeout=timeout,
    )


def get_task_hierarchy(*, task_id):
    """
    Return and cache the task's parent hierarchy.

    Uses all_objects so soft-deleted tasks can still be resolved.
    """
    cache_key = build_task_hierarchy_cache_key(task_id=task_id)

    cached_hierarchy = get_cached_task_hierarchy(key=cache_key)

    if cached_hierarchy is not None:
        return cached_hierarchy

    task = (
        Task.all_objects
        .select_related(
            "board_list__board__workspace__organization",
        )
        .filter(pk=task_id)
        .first()
    )

    if task is None:
        return None

    board_list = task.board_list
    board = board_list.board
    workspace = board.workspace
    organization = workspace.organization

    hierarchy = {
        "task_id": str(task.pk),
        "board_list_id": str(board_list.pk),
        "board_id": str(board.pk),
        "workspace_id": str(workspace.pk),
        "organization_id": str(organization.pk),
        "task_deleted": task.deleted_at is not None,
        "board_list_deleted": board_list.deleted_at is not None,
        "board_deleted": board.deleted_at is not None,
        "workspace_deleted": workspace.deleted_at is not None,
        "organization_deleted": organization.deleted_at is not None,
    }

    cache_task_hierarchy(
        key=cache_key,
        data=hierarchy,
    )

    return hierarchy
