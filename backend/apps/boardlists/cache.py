from common.cache.services import (
    DEFAULT_CACHE_TIMEOUT,
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
)


def build_board_list_cache_key(
    *,
    board_id,
    user_id,
    organization_id,
    workspace_id,
) -> str:
    return build_versioned_cache_key(
        app="boardlists",
        resource="list",
        scope="board",
        scope_id=str(board_id),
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


def invalidate_board_list_collection(*, board_id) -> None:
    """
    Invalidate the cached BoardList collection for a Board.
    """
    invalidate_scope(
        namespace="boardlists",
        scope="board",
        scope_id=str(board_id),
    )


def get_cached_board_lists(*, key):
    return get_cached_value(key)


def cache_board_lists(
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
