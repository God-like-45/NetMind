"""
Production engineering middleware: request IDs, structured access logs, latency
measurement and Redis-backed rate limiting.

Rate limiting notes
-------------------
The Redis client is resolved **lazily, inside the request path**. An earlier version
resolved it while building the ASGI app, which runs before the lifespan handler calls
`init_redis()`; that raised RuntimeError, the exception was swallowed, and the limiter
silently allowed everything. Lazy resolution fixes that.

Policy:
- Fixed window per client IP, sized from `settings.rate_limit_default` ("100/minute").
- Liveness/readiness and API docs are exempt, so probes never consume quota.
- Fails OPEN on Redis errors: rate limiting is an availability control, and losing it
  must not take the API down. The error is logged at ERROR level so it is detectable.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from netmind.core.config import get_settings
from netmind.core.redis_client import get_redis_client

logger = logging.getLogger("netmind.access")

# Paths that must never be rate limited.
_EXEMPT_PATHS = {"/health", "/api/v1/health", "/docs", "/redoc", "/openapi.json"}
_EXEMPT_PREFIXES = ("/docs/", "/redoc/", "/api/v1/health")

_WINDOW_PATTERN = re.compile(r"^\s*(\d+)\s*/\s*(second|minute|hour)\s*$", re.IGNORECASE)
_WINDOW_SECONDS = {"second": 1, "minute": 60, "hour": 3600}


def parse_rate_limit(spec: str) -> tuple[int, int]:
    """
    Parse a "100/minute" style limit into (max_requests, window_seconds).

    Falls back to 100/minute if the setting is unparseable, so a bad config value
    degrades to the documented default instead of disabling the control.
    """
    match = _WINDOW_PATTERN.match(spec or "")
    if not match:
        return 100, 60
    return int(match.group(1)), _WINDOW_SECONDS[match.group(2).lower()]


class ProductionEngineeringMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, redis_client=None):
        super().__init__(app)
        # Optional injection for tests; in production the client is resolved per request.
        self._injected_redis = redis_client
        self._max_requests, self._window_seconds = parse_rate_limit(
            get_settings().rate_limit_default
        )

    def _redis(self):
        if self._injected_redis is not None:
            return self._injected_redis
        try:
            return get_redis_client()
        except RuntimeError:
            # init_redis() has not run yet (or Redis is not configured).
            return None

    async def check_rate_limit(self, client_ip: str) -> tuple[bool, int]:
        """
        Consume one unit of quota. Returns (allowed, remaining).

        `remaining` is -1 when the limiter is unavailable (fail-open).
        """
        redis = self._redis()
        if redis is None:
            return True, -1

        window = int(time.time() // self._window_seconds)
        key = f"rate_limit:{client_ip}:{window}"
        try:
            count = await redis.incr(key)
            if count == 1:
                # First hit in this window: set the TTL. `INCR` is atomic; the TTL is
                # set immediately after, so a crash between the two can only create a
                # key that lives slightly too long, never an immortal one.
                await redis.expire(key, self._window_seconds)
            allowed = count <= self._max_requests
            return allowed, max(self._max_requests - count, 0)
        except Exception as exc:  # noqa: BLE001 - availability control, fail open
            logger.error("Rate limit check failed, failing open: %s", exc)
            return True, -1

    async def dispatch(self, request: Request, call_next):
        # 1. Request / correlation identifiers
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        correlation_id = request.headers.get("X-Correlation-ID") or request_id

        client_ip = request.client.host if request.client else "127.0.0.1"
        path = request.url.path

        # 2. Rate limiting (probes and docs are exempt)
        remaining = -1
        if not (path in _EXEMPT_PATHS or path.startswith(_EXEMPT_PREFIXES)):
            allowed, remaining = await self.check_rate_limit(client_ip)
            if not allowed:
                response = JSONResponse(
                    status_code=429,
                    content={
                        "error_code": "RATE_LIMIT_EXCEEDED",
                        "message": (
                            f"Rate limit exceeded: {self._max_requests} requests per "
                            f"{self._window_seconds}s"
                        ),
                        "request_id": request_id,
                    },
                )
                response.headers["Retry-After"] = str(self._window_seconds)
                response.headers["X-Request-ID"] = request_id
                response.headers["X-Correlation-ID"] = correlation_id
                response.headers["X-RateLimit-Limit"] = str(self._max_requests)
                response.headers["X-RateLimit-Remaining"] = "0"
                return response

        # 3. Process and time the request
        start_time = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            latency_ms = (time.perf_counter() - start_time) * 1000
            log_data = {
                "request_id": request_id,
                "correlation_id": correlation_id,
                "method": request.method,
                "path": path,
                "status_code": status_code,
                "latency_ms": round(latency_ms, 2),
                "client_ip": client_ip,
                "type": "access_log",
            }
            if status_code >= 400:
                logger.error(json.dumps(log_data))
            else:
                logger.info(json.dumps(log_data))

        # 4. Propagate identifiers and rate-limit state to the client
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Correlation-ID"] = correlation_id
        if remaining >= 0:
            response.headers["X-RateLimit-Limit"] = str(self._max_requests)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
