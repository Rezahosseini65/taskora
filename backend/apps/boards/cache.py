from common.cache.services import (
    DEFAULT_CACHE_TIMEOUT,
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
)


def build_board_list_cache_key(
    *,
    workspace_id,
    user_id,
    organization_id,
) -> str:
    return build_versioned_cache_key(
        app="boards",
        resource="list",
        scope="workspace",
        scope_id=str(workspace_id),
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


def invalidate_board_collection(*, workspace_id) -> None:
    """
    Invalidate the cached Board collection for a Workspace.
    """
    invalidate_scope(
        namespace="boards",
        scope="workspace",
        scope_id=str(workspace_id),
    )


def get_cached_boards(*, key):
    return get_cached_value(key)


def cache_boards(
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
