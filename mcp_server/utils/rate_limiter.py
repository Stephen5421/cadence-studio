import time
import functools
import logging
from typing import Any, Callable, Dict, Optional, Tuple
from googleapiclient.errors import HttpError

logger = logging.getLogger("mcp_server.rate_limiter")


class SimpleTTLCache:
    """In-memory cache with per-entry Time-To-Live (TTL) expiration in seconds."""
    def __init__(self, default_ttl_seconds: int = 900):  # 15 minutes default
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self.default_ttl = default_ttl_seconds

    def get(self, key: str) -> Optional[Any]:
        entry = self._cache.get(key)
        if entry is not None:
            expires_at, value = entry
            if time.time() < expires_at:
                return value
            del self._cache[key]
        return None

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl_seconds = ttl if ttl is not None else self.default_ttl
        self._cache[key] = (time.time() + ttl_seconds, value)

    def clear(self) -> None:
        self._cache.clear()


# Global cache instances to preserve API quotas
youtube_search_cache = SimpleTTLCache(default_ttl_seconds=900)
geocode_cache = SimpleTTLCache(default_ttl_seconds=86400)


def exponential_backoff_retry(
    max_retries: int = 3,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0
) -> Callable:
    """
    Decorator that applies exponential backoff for Google API calls that encounter
    rate limiting (HTTP 429) or transient server errors (HTTP 500, 503).
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = initial_delay
            last_exception = None
            for attempt in range(1, max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except HttpError as e:
                    last_exception = e
                    if e.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                        logger.warning(
                            f"HTTP {e.status_code} in {func.__name__} (attempt {attempt}/{max_retries}). "
                            f"Retrying in {delay:.2f}s..."
                        )
                        time.sleep(delay)
                        delay *= backoff_factor
                    else:
                        raise
                except Exception:
                    raise
            if last_exception:
                raise last_exception
        return wrapper
    return decorator
