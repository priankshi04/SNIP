"""
Redis rate limiter.

Method: **sliding window counter**. Each counter keeps two Redis keys, the
current window and the previous one::

    rl:<key>:<window id>        window id = floor(now / window)

The estimate is ``hits_now + hits_previous * (share of the previous window
still inside the sliding window)``. One Lua script does INCR + EXPIRE + the
estimate atomically, and every counter of a request is sent in one pipeline,
so a redirect costs one Redis round trip.

Keys:  ip:<addr or /64>   code:<short code>   email:<addr>   user:<id>

If Redis errors or exceeds the time budget (FR-RL4) redirects fail open and
auth endpoints fail closed. There is no Postgres fallback on purpose: a
fallback would send the full load back to the database at the worst moment.
"""
import hashlib
import ipaddress
import logging
import math
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request, Response

from app.core.config import settings
from app.core.redis_client import get_redis

logger = logging.getLogger("SNIP.ratelimit")

# KEYS[1] current window, KEYS[2] previous window
# ARGV[1] elapsed share of the current window (0..1), ARGV[2] key TTL seconds
_SLIDING_WINDOW_LUA = """
local cur = redis.call('INCR', KEYS[1]) 
if cur == 1 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
local prev = tonumber(redis.call('GET', KEYS[2]) or '0')
local estimate = cur + math.floor(prev * (1 - tonumber(ARGV[1])))
return {cur, estimate}
"""

_PEEK_LUA = """
local cur = tonumber(redis.call('GET', KEYS[1]) or '0')
local prev = tonumber(redis.call('GET', KEYS[2]) or '0')
return cur + math.floor(prev * (1 - tonumber(ARGV[1])))
"""

def _redis_keys(key: str, window: int, now: float) -> tuple[str, str, float]:
    window_id = int(now // window)
    elapsed = (now % window) / window # how far in the minute we are
    return f"rl:{key}:{window_id}", f"rl:{key}:{window_id - 1}", elapsed


@dataclass
class Limit:
    key: str
    limit: int
    window_seconds: int = 60


@dataclass
class LimitResult:
    allowed: bool
    limit: int
    remaining: int
    hits: int
    retry_after: int  # seconds until the window that blocked us ends
    reset: int        # seconds until the tightest window resets
    errored: bool = False



# client IP

def _trusted_proxies() -> set[str]:
    return {p.strip() for p in settings.TRUSTED_PROXIES.split(",") if p.strip()}


def normalize_ip(raw: str) -> str:
    """IPv6 addresses are limited per /64 block (many hosts share a prefix)."""
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


def get_client_ip(request: Request) -> str:
    """
    X-Forwarded-For is only believed when the TCP peer is one of our own
    proxies; otherwise a client could pick its own rate-limit key.
    The right-most address that is not itself a trusted proxy is the client.
    """
    peer = request.client.host if request.client else "unknown"
    trusted = _trusted_proxies()

    if peer in trusted:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        for hop in reversed(hops):
            if hop not in trusted:
                return normalize_ip(hop)
        if hops:
            return normalize_ip(hops[0])

    return normalize_ip(peer)


def hash_ip(ip: str) -> str:
    """Click records store a salted hash, never the raw address."""
    salt = settings.IP_HASH_SALT or settings.SECRET_KEY
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()



# core

def check_limits(limits: list[Limit], *, fail_open: bool) -> LimitResult:
    """
    Count one hit on every limit in ``limits`` and report the first one
    exceeded (or the tightest remaining allowance when none is). On a Redis
    error, redirects fail open and auth endpoints fail closed (FR-RL4).
    """
    if not settings.RATE_LIMIT_ENABLED or not limits:
        first = limits[0] if limits else Limit("none", 0)
        return LimitResult(True, first.limit, first.limit, 0, 0, 0)

    now = time.time()

    try:
        client = get_redis()
        pipe = client.pipeline(transaction=False)
        for lim in limits:
            cur_key, prev_key, elapsed = _redis_keys(lim.key, lim.window_seconds, now)
            pipe.eval(_SLIDING_WINDOW_LUA, 2, cur_key, prev_key, f"{elapsed:.6f}", lim.window_seconds * 2)
        replies = pipe.execute()

        worst: LimitResult | None = None
        for lim, (_, estimate) in zip(limits, replies):
            hits = int(estimate)
            reset = max(1, math.ceil(lim.window_seconds - (now % lim.window_seconds)))
            allowed = hits <= lim.limit
            result = LimitResult(
                allowed=allowed,
                limit=lim.limit,
                remaining=max(0, lim.limit - hits),
                hits=hits,
                retry_after=reset if not allowed else 0,
                reset=reset,
            )
            if worst is None:
                worst = result
            elif (not result.allowed and worst.allowed) or (
                result.allowed == worst.allowed and result.remaining < worst.remaining
            ):
                worst = result
        return worst  # type: ignore[return-value]

    except Exception:
        logger.exception("rate limiter (Redis) failed (fail_%s)", "open" if fail_open else "closed")
        first = limits[0]
        return LimitResult(
            allowed=fail_open,
            limit=first.limit,
            remaining=first.limit if fail_open else 0,
            hits=0,
            retry_after=0 if fail_open else 5,
            reset=first.window_seconds,
            errored=True,
        )


def peek_hits(key: str, window_seconds: int = 60) -> int:
    """Read a counter without counting a hit (used by "Test the redirect")."""
    try:
        cur_key, prev_key, elapsed = _redis_keys(key, window_seconds, time.time())
        return int(get_redis().eval(_PEEK_LUA, 2, cur_key, prev_key, f"{elapsed:.6f}"))
    except Exception:
        logger.exception("rate limiter peek failed for %s", key)
        return 0


def set_headers(response: Response, result: LimitResult) -> None:
    """RFC 9110 / draft RateLimit headers; Retry-After only on 429."""
    response.headers["RateLimit-Limit"] = str(result.limit)
    response.headers["RateLimit-Remaining"] = str(result.remaining)
    response.headers["RateLimit-Reset"] = str(result.reset)
    if not result.allowed:
        response.headers["Retry-After"] = str(max(1, result.retry_after))


def raise_if_limited(result: LimitResult, detail: str = "Too many requests. Please try again later.") -> None:
    if result.allowed:
        return
    status_code = 503 if result.errored else 429
    raise HTTPException(
        status_code=status_code,
        detail=detail if status_code == 429 else "Service is busy. Please try again shortly.",
        headers={
            "Retry-After": str(max(1, result.retry_after)),
            "RateLimit-Limit": str(result.limit),
            "RateLimit-Remaining": "0",
        },
    )



# policies

def enforce_auth_rate_limit(request: Request, email: str | None, scope: str = "auth") -> None:
    """
    Sign-in, OTP request, forgot password: 5 / 15 min per e-mail and 20 / 15 min
    per IP. Always the same generic message; fails closed.

    ``scope`` keeps sign-up / resend-verification in their own bucket so they do
    not eat into a person's sign-in allowance; the three endpoints named in the
    PRD share the default ``auth`` scope.
    """
    window = settings.RATE_LIMIT_AUTH_WINDOW_SECONDS
    limits = [Limit(f"{scope}-ip:{get_client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_IP, window)]
    if email:
        limits.append(
            Limit(f"{scope}-email:{email.strip().lower()}", settings.RATE_LIMIT_AUTH_PER_EMAIL, window)
        )
    raise_if_limited(
        check_limits(limits, fail_open=False),
        detail="Too many attempts. Please wait a few minutes and try again.",
    )


def redirect_limits(request: Request, code: str) -> list[Limit]:
    return [
        Limit(f"ip:{get_client_ip(request)}", settings.RATE_LIMIT_REDIRECT_PER_IP_PER_MIN, 60),
        Limit(f"code:{code}", settings.RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN, 60),
    ]


def enforce_user_rate_limit(user_id, response: Response | None = None) -> None:
    """Authenticated API: 120 / min per user id."""
    result = check_limits(
        [Limit(f"user:{user_id}", settings.RATE_LIMIT_API_PER_USER_PER_MIN, 60)],
        fail_open=True,
    )
    if response is not None:
        set_headers(response, result)
    raise_if_limited(result)
