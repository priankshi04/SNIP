"""
Redis cache for the public link lookup.

One JSON value per short code, ``link:<code>``, kept for LINK_CACHE_SECONDS.

Dual write: Postgres is the source of truth and is committed FIRST; only then
``write_through`` puts the fresh copy in Redis. This happens on create, edit,
delete (the copy carries ``deleted_at``, so a 410 is cheap) and restore.
Reads try Redis and fall back to Postgres on a miss (and then refill Redis),
so Postgres is always the fallback and Redis only makes reads fast. Unknown
codes are never cached. "The very next request uses the new destination"
 holds because the edit overwrites the cached copy.

A second, longer-lived copy ``link:stale:<code>`` (LINK_STALE_SECONDS) is written alongside. It is read ONLY when Postgres cannot be
reached, so a Postgres outage does not turn every expired cache entry into an error page. Trade-off: during such an outage a link that
was edited or deleted since its last lookup can still be served from its last-known copy; once Postgres is back the fresh copy rules.

The cache is an optimisation only: any Redis error is treated as a miss.
keeps a copy of each short link's redirect details in Redis, so a click usually doesn't need to ask Postgres
"""
import json
import logging

from app.core.config import settings
from app.core.redis_client import get_redis

logger = logging.getLogger("SNIP.linkcache")

_FIELDS = ("id", "short_code", "destination_url", "deleted_at", "company_name", "email_domain", "tenant_id")


def _key(code: str) -> str:
    return f"link:{code}"


def _stale_key(code: str) -> str:
    return f"link:stale:{code}"


def get_cached(code: str) -> dict | None: #Returns the dict, or None on a miss.
    try:
        raw = get_redis().get(_key(code))
        return json.loads(raw) if raw else None
    except Exception:
        logger.warning("link cache read failed for %s", code)
        return None


def put_cached(code: str, row) -> None:  # Writes two copies
    try:
        payload = {f: (str(row[f]) if row[f] is not None else None) for f in _FIELDS}
        value = json.dumps(payload)
        r = get_redis()
        r.set(_key(code), value, ex=settings.LINK_CACHE_SECONDS)
        r.set(_stale_key(code), value, ex=settings.LINK_STALE_SECONDS)
    except Exception:
        logger.warning("link cache write failed for %s", code)


def get_stale(code: str) -> dict | None:
    #The last-known copy; for use only when Postgres cannot be reached.
    try:
        raw = get_redis().get(_stale_key(code))
        return json.loads(raw) if raw else None
    except Exception:
        logger.warning("stale link read failed for %s", code)
        return None


def write_through(db, link) -> None:
    #Call AFTER the Postgres commit. A Redis failure only costs a cache miss.
    try:
        from sqlalchemy import text

        tenant = db.execute(
            text("SELECT name, email_domain FROM public.tenants WHERE id = :id"),
            {"id": link.tenant_id},
        ).first()
        if tenant is None:
            return
        put_cached(link.short_code, {
            "id": link.id,
            "short_code": link.short_code,
            "destination_url": link.destination_url,
            "deleted_at": link.deleted_at,
            "company_name": tenant[0],
            "email_domain": tenant[1],
            "tenant_id": link.tenant_id,
        })
    except Exception:
        logger.warning("link cache write-through failed for %s", getattr(link, "short_code", "?"))
        invalidate(getattr(link, "short_code", ""))


def invalidate(code: str) -> None: # Deletes both copies
    try:
        get_redis().delete(_key(code), _stale_key(code))
    except Exception:
        logger.warning("link cache invalidate failed for %s", code)
