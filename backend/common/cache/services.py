from functools import partial
from typing import Any

from django.core.cache import cache
from django.db import transaction

from .keys import build_cache_key
from .versions import bump_version, get_version


DEFAULT_CACHE_TIMEOUT = 300


def build_versioned_cache_key(
    *,
    app: str,
    resource: str,
    scope: str,
    scope_id: Any,
    user_id: Any | None = None,
    access_scopes: tuple[tuple[str, str], ...] = (),
    global_access_scopes: tuple[tuple[str, str], ...] = (),
) -> str:
    """
    Build a cache key using resource, global access, and user access versions.

    global_access_scopes:
        Scopes whose changes invalidate cache entries for all users.

    access_scopes:
        Scopes whose changes invalidate cache entries for a specific user.
        Requires user_id.
    """
    if access_scopes and user_id is None:
        raise ValueError(
            "user_id is required when access_scopes are provided."
        )

    resource_version = get_version(
        namespace=app,
        scope=scope,
        scope_id=str(scope_id),
    )

    key = build_cache_key(
        app=app,
        resource=resource,
        scope=scope,
        scope_id=str(scope_id),
        user_id=str(user_id) if user_id is not None else None,
        version=resource_version,
    )

    access_parts = []

    normalized_global_scopes = sorted(
        (access_scope, str(access_scope_id))
        for access_scope, access_scope_id in global_access_scopes
    )

    for access_scope, access_scope_id in normalized_global_scopes:
        access_version = get_version(
            namespace="access",
            scope=access_scope,
            scope_id=access_scope_id,
        )

        access_parts.extend([
            "global",
            access_scope,
            access_scope_id,
            "version",
            str(access_version),
        ])

    normalized_user_scopes = sorted(
        (access_scope, str(access_scope_id))
        for access_scope, access_scope_id in access_scopes
    )

    for access_scope, access_scope_id in normalized_user_scopes:
        access_version = get_version(
            namespace="access",
            scope=access_scope,
            scope_id=access_scope_id,
            user_id=str(user_id),
        )

        access_parts.extend([
            "access",
            access_scope,
            access_scope_id,
            "version",
            str(access_version),
        ])

    if access_parts:
        key = f"{key}:{':'.join(access_parts)}"

    return key


def get_cached_value(key: str, default: Any = None) -> Any:
    return cache.get(key, default)


def set_cached_value(
    key: str,
    value: Any,
    timeout: int | None = DEFAULT_CACHE_TIMEOUT,
) -> None:
    cache.set(key, value, timeout=timeout)


def delete_cached_value(key: str) -> None:
    cache.delete(key)


def invalidate_scope(
    *,
    namespace: str,
    scope: str,
    scope_id: str,
    user_id: str | None = None,
) -> None:
    """
    Invalidate a cache scope after the surrounding transaction commits.
    """
    callback = partial(
        bump_version,
        namespace=namespace,
        scope=scope,
        scope_id=str(scope_id),
        user_id=str(user_id) if user_id is not None else None,
    )

    transaction.on_commit(callback)
