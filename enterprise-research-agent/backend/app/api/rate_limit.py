from __future__ import annotations

import logging
import time
from collections.abc import Callable

from fastapi import Depends, Request
from redis.exceptions import RedisError

from app.api.deps import get_current_user
from app.api.errors import ApiError
from app.core.config import get_settings
from app.models import User
from workers.queue import get_redis

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60
RATE_LIMITED = "Too many requests, try again later"


def _hit(scope: str, identity: str, limit: int) -> None:
    now = time.time()
    key = f"ratelimit:{scope}:{identity}:{int(now // WINDOW_SECONDS)}"
    try:
        with get_redis().pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, WINDOW_SECONDS)
            count = pipe.execute()[0]
    except RedisError:
        logger.warning("Rate limiter unavailable; request allowed", extra={"step": scope})
        return
    if count > limit:
        retry_after = WINDOW_SECONDS - int(now) % WINDOW_SECONDS
        raise ApiError(429, RATE_LIMITED, headers={"Retry-After": str(retry_after)})


def limit_by_client(scope: str) -> Callable[[Request], None]:
    def dependency(request: Request) -> None:
        settings = get_settings()
        if settings.rate_limit_enabled:
            host = request.client.host if request.client else "unknown"
            _hit(scope, host, settings.rate_limit_auth_per_minute)

    return dependency


def limit_by_user(scope: str) -> Callable[[User], None]:
    def dependency(user: User = Depends(get_current_user)) -> None:
        settings = get_settings()
        if settings.rate_limit_enabled:
            _hit(scope, str(user.id), settings.rate_limit_write_per_minute)

    return dependency
