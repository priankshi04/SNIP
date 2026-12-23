"""
Delayed messages with plain RabbitMQ ( Trash erase, share notice,  "Delayed jobs (instead of cron)").

The problem: a TTL queue only releases the message at its FRONT, so messages with different waits in one queue can be
held up behind a longer one. The fix is one queue per wait length ("buckets"). Every message in a bucket has the same
wait, so the front of the queue is always the next to expire:

    delay.share.1d   waits 1 day        \\
    delay.share.6h   waits 6 hours       }-- when the wait ends the message is dead-lettered into ``delay.relay``
    delay.share.1h   waits 1 hour       /

The delay worker (``delay_worker.py``) reads ``delay.relay``. A message says WHEN it is due (``due_at``); the worker puts it
back into the biggest bucket that still fits in the time left, and when less than an hour is left it fires. So a notice
arrives at most about an hour EARLY, never late, and never behind another message.

    due in 30 days:  1d x 29 -> 6h -> 1h x 5 -> fire        (each hop is one tiny message)
THE RELAY AND DELAY WORKER BOTH USES IT
"""
from app.core.config import settings
from app.messaging.publisher import publish_to_queue

DELAY_TASK = "snip.delay.relay"
DELAY_RELAY_QUEUE = "delay.relay"
DELAY_TIERS = [("delay.share.1d", 86_400), ("delay.share.6h", 21_600), ("delay.share.1h", 3_600)]   # (queue, seconds)


def next_hop(due_at: float, now: float, never_early: bool = False) -> tuple[str, float] | None:
    """
    (bucket queue, wait in seconds) for the biggest bucket that fits in the time left, or None when it is time to fire.

    ``never_early`` is for work that must not run before its time (the Trash erase): when less than the smallest
    bucket is left it waits one more smallest bucket, so it fires up to an hour LATE instead of up to an hour early.
    """
    remaining = due_at - now
    for queue, seconds in DELAY_TIERS:
        wait = seconds * settings.DELAY_SCALE
        if remaining >= wait:
            return queue, wait
    if never_early and remaining > 0:
        queue, seconds = DELAY_TIERS[-1]
        return queue, seconds * settings.DELAY_SCALE
    return None


def publish_hop(envelope: dict, now: float, never_early: bool = False) -> bool:
    """Put the message into its next bucket. Returns False if it is due (the caller fires it)."""
    hop = next_hop(envelope["payload"]["due_at"], now, never_early)
    if hop is None:
        return False
    queue, wait = hop
    # the bucket's own TTL is the real length; a shorter per-message expiry is only used when the scale is shrunk for tests
    publish_to_queue(DELAY_TASK, queue, envelope, expiration=wait if settings.DELAY_SCALE != 1 else None)
    return True


def schedule(envelope: dict, now: float) -> None:
    """First step of a delayed message (called by the outbox relay)."""
    if not publish_hop(envelope, now, never_early=envelope.get("type") == "trash.delay"):
        publish_to_queue(DELAY_TASK, DELAY_RELAY_QUEUE, envelope)
