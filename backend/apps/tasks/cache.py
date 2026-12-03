from common.cache.services import invalidate_scope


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
