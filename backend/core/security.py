"""Reusable security guards for uploads, rate limiting, logging, and AI prompts."""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Protocol

_PATH_LEAK_PATTERN = re.compile(
    r"(?:(?<![A-Za-z0-9_.-])/(?:Users|home|app|var|opt|tmp)/[^\s'\"]+|[A-Za-z]:\\[^\s'\"]+)"
)
_URL_KEY_PATTERN = re.compile(r"([?&]key=)[^&\s'\"]+", re.IGNORECASE)
_HEADER_KEY_PATTERN = re.compile(
    r"(?i)(?:authorization\s*[:=]\s*bearer\s+|(?:x-goog-api-key|api[_-]?key|authorization)\s*[:=]\s*|bearer\s+)[^\s,;'\"]+"
)


class SecurityError(Exception):
    """Base exception for security guardrail rejections."""


class PayloadTooLargeError(SecurityError):
    """Raised when a streamed upload exceeds the configured byte limit."""


class RateLimitExceededError(SecurityError):
    """Raised when a client exceeds the configured request rate limit."""


class AsyncChunkReadable(Protocol):
    """Minimal async stream protocol compatible with FastAPI UploadFile."""

    async def read(self, size: int = -1) -> bytes: ...


async def read_limited_bytes(
    stream: AsyncChunkReadable,
    *,
    max_bytes: int,
    chunk_size: int = 65_536,
) -> bytes:
    """Read an async byte stream incrementally and abort immediately past max_bytes."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer.")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer.")

    chunks: list[bytes] = []
    total_read = 0

    while True:
        chunk = await stream.read(chunk_size)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_bytes:
            raise PayloadTooLargeError(
                f"Upload exceeds maximum allowed size of {max_bytes} bytes."
            )
        chunks.append(chunk)

    return b"".join(chunks)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-key sliding-window rate limiter."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        cleanup_interval: int = 128,
    ) -> None:
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests <= 0:
            raise ValueError("max_requests must be a positive integer.")
        if isinstance(window_seconds, bool) or window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        if isinstance(cleanup_interval, bool) or not isinstance(cleanup_interval, int) or cleanup_interval <= 0:
            raise ValueError("cleanup_interval must be a positive integer.")

        self._max_requests = max_requests
        self._window_seconds = float(window_seconds)
        self._clock = clock
        self._cleanup_interval = cleanup_interval
        self._checks_since_cleanup = 0
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    @property
    def active_bucket_count(self) -> int:
        """Return the number of client keys currently tracked in memory."""
        with self._lock:
            return len(self._buckets)

    def _prune_expired_unlocked(self, cutoff: float) -> int:
        stale_keys = [
            key
            for key, bucket in self._buckets.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for stale_key in stale_keys:
            del self._buckets[stale_key]
        return len(stale_keys)

    def prune_expired(self) -> int:
        """Remove all idle client buckets whose timestamps have expired."""
        cutoff = self._clock() - self._window_seconds
        with self._lock:
            return self._prune_expired_unlocked(cutoff)

    def check(self, client_key: str) -> None:
        """Record a request for client_key or raise RateLimitExceededError."""
        key = client_key.strip() if isinstance(client_key, str) and client_key.strip() else "anonymous"
        now = self._clock()
        cutoff = now - self._window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                raise RateLimitExceededError("Rate limit exceeded. Please retry later.")
            bucket.append(now)

            self._checks_since_cleanup += 1
            if self._checks_since_cleanup >= self._cleanup_interval:
                self._prune_expired_unlocked(cutoff)
                self._checks_since_cleanup = 0


def sanitize_error_message(exc: Exception, *, fallback: str = "Request processing failed.") -> str:
    """Return a safe, path-free error message suitable for external API responses."""
    raw = str(exc).strip()
    if not raw:
        return fallback
    sanitized = _PATH_LEAK_PATTERN.sub("[path]", raw)
    sanitized = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[REDACTED]", sanitized)
    sanitized = _URL_KEY_PATTERN.sub(r"\1[REDACTED]", sanitized)
    sanitized = _HEADER_KEY_PATTERN.sub("[REDACTED]", sanitized)
    return sanitized[:300]


def wrap_untrusted_text(source: str, content: str) -> str:
    """Delimit untrusted image-derived text to mitigate prompt injection."""
    safe_source = re.sub(r"[^A-Za-z0-9_.-]", "_", source)[:64] or "untrusted"
    escaped = content.replace("</untrusted_data>", "&lt;/untrusted_data&gt;")
    return f'<untrusted_data source="{safe_source}">\n{escaped}\n</untrusted_data>'
