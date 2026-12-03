
from typing import Any


CACHE_PREFIX = "taskora"
CACHE_VERSION = "v1"


def build_cache_key(
    *,
    app: str,
    resource: str,
    scope: str,
    scope_id: Any,
    user_id: Any | None = None,
    version: int = 1,
) -> str:
    """
    Build a standardized cache key.

    Example:
    taskora:v1:tasks:list:board-list:123:user:456:version:1
    """
    if not app or not resource or not scope:
        raise ValueError("app, resource and scope are required.")

    if scope_id is None:
        raise ValueError("scope_id cannot be None.")

    if version < 1:
        raise ValueError("version must be greater than zero.")

    parts = [
        CACHE_PREFIX,
        CACHE_VERSION,
        app,
        resource,
        scope,
        str(scope_id),
    ]

    if user_id is not None:
        parts.extend(["user", str(user_id)])

    parts.extend(["version", str(version)])

    return ":".join(parts)
