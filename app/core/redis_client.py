"""
One synchronous Redis client for the whole API (rate limits, link cache,
health samples). Short timeouts: Redis must never make a redirect slow.
"""
import redis

from app.core.config import settings

_client: redis.Redis | None = None
_signature: tuple | None = None


def get_redis() -> redis.Redis:
    """Lazy client; rebuilt if the connection settings change (tests do that)."""
    global _client, _signature
    timeout = max(0.05, settings.RATE_LIMIT_QUERY_TIMEOUT_MS / 1000)
    signature = (settings.REDIS_HOST, settings.REDIS_PORT, settings.REDIS_DB, timeout)
    if _client is None or signature != _signature:
        _client = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            password=settings.REDIS_PASSWORD or None,
            socket_timeout=timeout,
            socket_connect_timeout=timeout,
            decode_responses=True,
            max_connections=50,
        )
        _signature = signature
    return _client
