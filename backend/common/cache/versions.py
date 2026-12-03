from django.core.cache import cache


VERSION_KEY_PREFIX = "taskora:cache-version:v1"
VERSION_TIMEOUT = None


def _build_version_key(
    *,
    namespace: str,
    scope: str,
    scope_id: str,
    user_id: str | None = None,
) -> str:
    if not namespace or not scope:
        raise ValueError("namespace and scope are required.")

    if not scope_id:
        raise ValueError("scope_id is required.")

    parts = [
        VERSION_KEY_PREFIX,
        namespace,
        scope,
        str(scope_id),
    ]

    if user_id is not None:
        parts.extend(["user", str(user_id)])

    return ":".join(parts)


def get_version(
    *,
    namespace: str,
    scope: str,
    scope_id: str,
    user_id: str | None = None,
) -> int:
    key = _build_version_key(
        namespace=namespace,
        scope=scope,
        scope_id=scope_id,
        user_id=user_id,
    )

    version = cache.get(key)

    if version is None:
        cache.add(key, 1, timeout=VERSION_TIMEOUT)
        version = cache.get(key)

    return int(version)


def bump_version(
    *,
    namespace: str,
    scope: str,
    scope_id: str,
    user_id: str | None = None,
) -> int:
    key = _build_version_key(
        namespace=namespace,
        scope=scope,
        scope_id=scope_id,
        user_id=user_id,
    )

    cache.add(key, 1, timeout=VERSION_TIMEOUT)
    return int(cache.incr(key))
