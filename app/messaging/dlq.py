"""Small helper to take messages out of a dead-letter queue after they were retried."""
import json
import logging

from app.messaging.celery_app import celery_app

logger = logging.getLogger("SNIP.dlq")


def drop_from_dlq(queue: str, event_ids: set[str], limit: int = 5000) -> int:
    """Acknowledge (remove) the messages of ``queue`` whose event_id is in ``event_ids``;
    everything else is put back. Best effort: a failure only leaves a stale copy in the DLQ."""
    removed = 0
    try:
        with celery_app.connection_for_write() as conn, conn.channel() as ch:
            keep, seen = [], 0
            while seen < limit and event_ids:
                msg = ch.basic_get(queue, no_ack=False)
                if msg is None:
                    break
                seen += 1
                try:
                    event_id = json.loads(msg.body)[0][0]["event_id"]
                except Exception:
                    event_id = None
                if event_id in event_ids:
                    ch.basic_ack(msg.delivery_tag)
                    removed += 1
                else:
                    keep.append(msg.delivery_tag)
            for tag in keep:
                ch.basic_reject(tag, requeue=True)
    except Exception:
        logger.warning("could not clean %s", queue, exc_info=True)
    return removed
