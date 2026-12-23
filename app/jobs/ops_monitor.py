"""
The operations monitor: keeps queue-depth samples for the System health chart, warns Admins about dead letters and
queues that only grow, and raises ``link.spike`` alerts (traffic at 5x normal, or the 5,000 clicks per minute
per-code limit). Run it next to the workers:

    python -m app.jobs.ops_monitor            # once
    python -m app.jobs.ops_monitor --loop 15  # forever, every 15 seconds

It only reads RabbitMQ's management API and Redis, and writes events through the outbox, so it is safe to run twice.
"""
import argparse
import logging
import time

from sqlalchemy import text

from app.core.config import settings
from app.core.redis_client import get_redis
from app.database.connection import SessionLocal
from app.messaging.events import record_event
from app.services import health_service, spike_service

logger = logging.getLogger("SNIP.opsmonitor")


def _system_session():
    s = SessionLocal()
    s.info["user_role"] = "SYSTEM"
    return s


def alert_admins(db, alerts: list[dict]) -> int:
    """One in-app notification per warning per Admin, at most once per hour per (queue, kind)."""
    fresh = [a for a in alerts
             if get_redis().set(f"health:alert:{a['kind']}:{a['queue']}", 1, nx=True,
                                ex=settings.HEALTH_ALERT_COOLDOWN_SECONDS)]
    if not fresh:
        return 0
    admins: dict[str, list[str]] = {}
    for tenant_id, user_id in db.execute(
            text("SELECT tenant_id, id FROM public.users WHERE role = 'ADMIN' AND status = 'ACTIVE'")).all():
        admins.setdefault(str(tenant_id), []).append(str(user_id))
    for alert in fresh:
        for tenant_id, ids in admins.items():
            record_event(db, "system.alert", tenant_id, {**alert, "notify_user_ids": ids})
    db.commit()
    return len(fresh)


def run_once(now: float | None = None) -> dict:
    result = {"sampled": False, "alerts": 0, "spikes": 0, "limited": 0}
    db = _system_session()
    try:
        try:
            snap = health_service.snapshot(now)
            result["sampled"] = True
            result["alerts"] = alert_admins(db, snap["warnings"])
        except health_service.HealthUnavailable:
            logger.warning("RabbitMQ management API not reachable; skipping the queue check")
        try:
            result["spikes"] = len(spike_service.detect(db, now))
            result["limited"] = len(spike_service.collect_limited(db))
        except Exception:
            logger.exception("spike detection failed; trying again next round")
            db.rollback()
    finally:
        db.close()
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="SNIP operations monitor")
    parser.add_argument("--loop", type=int, default=0, metavar="SECONDS", help="repeat forever with this pause")
    args = parser.parse_args()
    if not args.loop:
        print(run_once())
        return
    while True:
        try:
            r = run_once()
            if r["alerts"] or r["spikes"] or r["limited"]:
                logger.info("monitor: %s", r)
        except Exception:
            logger.exception("monitor round failed; trying again")
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
