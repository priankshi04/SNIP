"""
link.spike detection (PRD section 16; section 7 "Same short code, all IPs: 5,000 / min -> Coordinator sees an alert").

Nothing here runs inside a redirect except one Redis ``SADD`` when the per-code limit blocks someone. The rest is
counted by the click writer (per link, per minute, in Redis) and evaluated by the monitor job.

    normal rate   = average clicks per minute over the previous 60 minutes
    a spike       = the last full minute has >= 100 clicks AND >= 5 x the normal rate (never below 1 / minute)
    5,000/min     = the per-code rate limit blocked a visitor: always an alert

One alert per link per hour (a Redis ``SET NX`` with an expiry), so a long campaign does not flood anyone.
"""
import logging
import time
from collections import Counter

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redis_client import get_redis
from app.messaging.events import record_event

logger = logging.getLogger("SNIP.spike")

LIMITED_SET = "spike:limited"


def _minute(ts: float) -> int:
    return int(ts // 60)


def _ttl() -> int:
    return (settings.LINK_SPIKE_BASELINE_MINUTES + 15) * 60


def count_clicks(items: list[tuple[str, str, float]]) -> None:
    """items: (link_id, tenant_id, epoch seconds of the click). Called by the click writer after a batch is stored."""
    if not items:
        return
    counts = Counter((link, tenant, _minute(ts)) for link, tenant, ts in items if link)
    pipe = get_redis().pipeline()
    for (link, tenant, minute), n in counts.items():
        pipe.incrby(f"spike:n:{link}:{minute}", n)
        pipe.expire(f"spike:n:{link}:{minute}", _ttl())
        pipe.sadd(f"spike:active:{minute}", f"{link}|{tenant}")
        pipe.expire(f"spike:active:{minute}", _ttl())
    pipe.execute()


def note_code_limited(link_id, tenant_id) -> None:
    """The redirect calls this when the per-code limit blocks a visitor. One Redis write; never raises."""
    try:
        r = get_redis()
        r.sadd(LIMITED_SET, f"{link_id}|{tenant_id}")
        r.expire(LIMITED_SET, 3600)
    except Exception:
        logger.debug("could not note a rate-limited code")


def detect(db: Session, now: float | None = None) -> list[dict]:
    """Look at the last FULL minute. Writes one ``link.spike`` event per new spike; returns their payloads."""
    now = now if now is not None else time.time()
    minute = _minute(now) - 1
    r = get_redis()
    found: list[dict] = []
    base = settings.LINK_SPIKE_BASELINE_MINUTES
    for member in r.smembers(f"spike:active:{minute}"):
        link_id, tenant_id = member.split("|", 1)
        current = int(r.get(f"spike:n:{link_id}:{minute}") or 0)
        if current < settings.LINK_SPIKE_MIN_PER_MIN:
            continue
        previous = [int(v or 0) for v in r.mget([f"spike:n:{link_id}:{minute - i}" for i in range(1, base + 1)])]
        normal = sum(previous) / base
        if current < settings.LINK_SPIKE_FACTOR * max(normal, 1.0):
            continue
        if not r.set(f"spike:cool:{link_id}", 1, nx=True, ex=settings.LINK_SPIKE_COOLDOWN_SECONDS):
            continue
        payload = {"link_id": link_id, "reason": "spike", "per_minute": current,
                   "normal_per_minute": round(normal, 1), "times_normal": round(current / max(normal, 1.0), 1)}
        record_event(db, "link.spike", tenant_id, payload)
        found.append(payload)
    if found:
        db.commit()
    return found


def collect_limited(db: Session) -> list[dict]:
    """Turn 'the per-code limit blocked someone' marks into link.spike events (one per link per hour)."""
    r = get_redis()
    found: list[dict] = []
    for member in r.smembers(LIMITED_SET):
        r.srem(LIMITED_SET, member)
        link_id, tenant_id = member.split("|", 1)
        if not r.set(f"spike:cool:{link_id}", 1, nx=True, ex=settings.LINK_SPIKE_COOLDOWN_SECONDS):
            continue
        payload = {"link_id": link_id, "reason": "limit", "per_minute": settings.RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN,
                   "normal_per_minute": None, "times_normal": None}
        record_event(db, "link.spike", tenant_id, payload)
        found.append(payload)
    if found:
        db.commit()
    return found
