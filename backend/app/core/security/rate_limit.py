"""Lightweight sliding-window rate limiter middleware."""

import time
from collections import defaultdict, deque

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint


class SlidingWindowRateLimiter(BaseHTTPMiddleware):
    """Per-client sliding-window rate limiter protecting mutating and API routes."""

    def __init__(self, app, requests_per_minute: int = 120) -> None:
        super().__init__(app)
        self.requests_per_minute = max(requests_per_minute, 1)
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.url.path.startswith("/health"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        api_key_hint = (request.headers.get("X-API-Key") or "")[:14]
        bucket_key = f"{client_ip}:{api_key_hint}"

        now = time.monotonic()
        cutoff = now - 60.0
        bucket = self._buckets[bucket_key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

        if len(bucket) >= self.requests_per_minute:
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Retry after 60 seconds."},
            )

        bucket.append(now)
        return await call_next(request)
