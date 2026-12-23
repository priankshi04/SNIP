"""
System health: what the RabbitMQ management API says about every queue, a few minutes of queue
depth kept in Redis for the chart, and the rules that turn it into a warning.

    warning if   a dead-letter queue holds messages                          (something failed for good)
              or a work queue only grew for 5 minutes                         (workers are not keeping up)
              or a work queue has messages and no consumers online            (the worker is not running)

Only the first two notify Admins (FR-OPS2); the third is shown on the page.
"""
import json
import logging
import time
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.core.redis_client import get_redis
from app.messaging.topology import (
    CLICKS_QUEUE, DLQ_NAMES, REPORTS_QUEUE, EMAIL_QUEUE, NOTIFY_QUEUE, AUDIT_QUEUE, SESSIONS_QUEUE,
)

logger = logging.getLogger("SNIP.health")

WORK_QUEUES = [CLICKS_QUEUE, EMAIL_QUEUE, NOTIFY_QUEUE, AUDIT_QUEUE, SESSIONS_QUEUE, REPORTS_QUEUE]
SAMPLES_KEY = "health:samples"
MAX_SAMPLES = 720                                   # 3 hours at one sample every 15 seconds
CHART_QUEUE = CLICKS_QUEUE


class HealthUnavailable(Exception):
    """The RabbitMQ management API did not answer."""


def fetch_queues() -> list[dict]:
    base = f"http://{settings.RABBITMQ_HOST}:{settings.RABBITMQ_MGMT_PORT}/api"
    try:
        with httpx.Client(auth=(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD), timeout=3) as http:
            r = http.get(f"{base}/queues/{quote(settings.RABBITMQ_VHOST, safe='')}")
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HealthUnavailable(f"{type(exc).__name__}: {exc}") from exc


def _kind(name: str) -> str:
    if name.endswith(".dlq"):
        return "dead-letter"
    if ".retry." in name:
        return "retry"
    return "work" if name in WORK_QUEUES else "other"


def _rate(stats: dict, key: str) -> float:
    return round(float((stats.get(f"{key}_details") or {}).get("rate") or 0.0), 2)


def _rows(raw: list[dict]) -> list[dict]:
    by_name = {q["name"]: q for q in raw}
    rows = []
    for q in raw:
        stats = q.get("message_stats") or {}
        name = q["name"]
        dlq = by_name.get(DLQ_NAMES.get(name, ""), {}).get("messages", 0) if name in DLQ_NAMES else None
        rows.append({
            "name": name, "kind": _kind(name), "ready": int(q.get("messages_ready") or 0),
            "unacked": int(q.get("messages_unacknowledged") or 0), "total": int(q.get("messages") or 0),
            "consumers": int(q.get("consumers") or 0), "in_rate": _rate(stats, "publish"),
            "ack_rate": _rate(stats, "ack"), "dlq": dlq, "state": "ok", "reasons": [],
        })
    order = {"work": 0, "retry": 1, "dead-letter": 2, "other": 3}
    rows.sort(key=lambda r: (order[r["kind"]], WORK_QUEUES.index(r["name"]) if r["name"] in WORK_QUEUES else 99, r["name"]))
    return rows


# ------------------------------------------------------------------ samples for the chart and the growth rule
def record_sample(rows: list[dict], now: float | None = None, force: bool = False) -> bool:
    """Keep one sample per HEALTH_SAMPLE_SECONDS. Returns True if one was stored."""
    now = now if now is not None else time.time()
    try:
        r = get_redis()
        last = r.lindex(SAMPLES_KEY, 0)
        if last and not force and now - json.loads(last)["t"] < settings.HEALTH_SAMPLE_SECONDS * 0.9:
            return False
        r.lpush(SAMPLES_KEY, json.dumps({"t": now, "q": {x["name"]: x["ready"] for x in rows if x["kind"] == "work"}}))
        r.ltrim(SAMPLES_KEY, 0, MAX_SAMPLES - 1)
        return True
    except Exception:
        logger.debug("could not store a health sample")
        return False


def samples() -> list[dict]:
    """Oldest first."""
    try:
        return [json.loads(x) for x in reversed(get_redis().lrange(SAMPLES_KEY, 0, MAX_SAMPLES - 1))]
    except Exception:
        return []


def depth_series(history: list[dict], queue: str = CHART_QUEUE, minutes: int = 30, now: float | None = None) -> list[dict]:
    now = now if now is not None else time.time()
    return [{"t": s["t"], "ready": s["q"].get(queue, 0)} for s in history if s["t"] >= now - minutes * 60]


def is_growing(history: list[dict], queue: str, now: float | None = None) -> bool:
    """True if the queue's depth only went up (never down) over the last HEALTH_GROWTH_MINUTES minutes."""
    now = now if now is not None else time.time()
    window = settings.HEALTH_GROWTH_MINUTES * 60
    inside = [s for s in history if s["t"] >= now - window - settings.HEALTH_SAMPLE_SECONDS and queue in s["q"]]
    if len(inside) < 3 or inside[0]["t"] > now - window + settings.HEALTH_SAMPLE_SECONDS * 2:
        return False                                     # not enough history to say "for 5 minutes"
    depths = [s["q"][queue] for s in inside]
    return depths[-1] > depths[0] and all(b >= a for a, b in zip(depths, depths[1:]))


# ------------------------------------------------------------------ rules
def evaluate(rows: list[dict], history: list[dict], now: float | None = None) -> list[dict]:
    """Sets state/reasons on every row; returns the alertable warnings [{queue, kind, message}]."""
    alerts = []
    for row in rows:
        if row["kind"] == "dead-letter" and row["total"] > 0:
            row["state"] = "warning"
            row["reasons"].append("dead letters")
            alerts.append({"queue": row["name"], "kind": "dlq",
                           "message": f"{row['total']} message(s) in {row['name']}: something failed for good."})
        if row["kind"] == "work":
            if is_growing(history, row["name"], now):
                row["state"] = "warning"
                row["reasons"].append(f"growing for {settings.HEALTH_GROWTH_MINUTES} min")
                alerts.append({"queue": row["name"], "kind": "growing",
                               "message": f"{row['name']} has only grown for {settings.HEALTH_GROWTH_MINUTES} minutes "
                                          f"({row['ready']} waiting): workers are not keeping up."})
            if row["ready"] > 0 and row["consumers"] == 0:
                row["state"] = "warning"
                row["reasons"].append("no workers online")
    return alerts


def snapshot(now: float | None = None) -> dict:
    """Everything the System health page shows. Raises HealthUnavailable if RabbitMQ cannot be asked."""
    now = now if now is not None else time.time()
    rows = _rows(fetch_queues())
    record_sample(rows, now)
    history = samples()
    alerts = evaluate(rows, history, now)
    work = [r for r in rows if r["kind"] == "work"]
    return {
        "available": True, "checked_at": now,
        "totals": {
            "in_rate": round(sum(r["in_rate"] for r in work), 2), "ack_rate": round(sum(r["ack_rate"] for r in work), 2),
            "consumers": sum(r["consumers"] for r in work),
            "dead_letters": sum(r["total"] for r in rows if r["kind"] == "dead-letter"),
            "backlog": sum(r["ready"] for r in work),
        },
        "queues": rows, "warnings": alerts, "depth_queue": CHART_QUEUE,
        "depth_series": depth_series(history, CHART_QUEUE, 30, now),
    }
