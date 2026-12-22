from common.cache.services import (
    DEFAULT_CACHE_TIMEOUT,
    build_versioned_cache_key,
    get_cached_value,
    invalidate_scope,
    set_cached_value,
)


def build_workspace_list_cache_key(
    *,
    organization_id,
    user_id,
) -> str:
    return build_versioned_cache_key(
        app="workspaces",
        resource="list",
        scope="organization",
        scope_id=str(organization_id),
        user_id=str(user_id),
        global_access_scopes=(
            ("organization", str(organization_id)),
        ),
        access_scopes=(
            ("organization", str(organization_id)),
        ),
    )


def invalidate_workspace_collection(*, organization_id) -> None:
    """
    Invalidate the cached Workspace collection for an Organization.
    """
    invalidate_scope(
        namespace="workspaces",
        scope="organization",
        scope_id=str(organization_id),
    )


def get_cached_workspaces(*, key):
    return get_cached_value(key)


def cache_workspaces(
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