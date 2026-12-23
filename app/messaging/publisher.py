"""
Publishing helpers. Every message is a Celery task message whose single
argument is the JSON envelope; the broker confirms it before ``publish_*``
returns.

Why one generic task name: a topic exchange delivers ONE message to several
queues (email, in-app, audit). Each of those queues has its own worker role
that registers its own handler under the same task name ``snip.event``, so
adding a listener later is a new queue + a new worker role, with no change to
the code that publishes.
"""
import logging

from app.messaging.celery_app import celery_app
from app.messaging.envelope import make_envelope
from app.messaging.topology import (
    CLICKS_EXCHANGE,
    DEFAULT_EXCHANGE,
    DLX_EXCHANGE,
    EVENTS_EXCHANGE,
    dlq_for,
)

logger = logging.getLogger("SNIP.messaging")

EVENT_TASK = "snip.event"
CLICK_TASK = "snip.click"
REPORT_TASK = "snip.report.build"
EMAIL_TASK = "snip.email.send"


def publish_event(envelope: dict, priority: int | None = None) -> None:
    #Publish a domain event to the topic exchange; routing key = event type. to exchange snip.events
    celery_app.send_task(
        EVENT_TASK, args=[envelope], task_id=envelope["event_id"],
        exchange=EVENTS_EXCHANGE, routing_key=envelope["type"], priority=priority,
    )


def emit(event_type: str, company_id, payload: dict | None = None, priority: int | None = None) -> dict:
    envelope = make_envelope(event_type, company_id, payload)
    publish_event(envelope, priority=priority)
    return envelope # makes the envelope and publishes at once, with no outbox


def publish_click(envelope: dict) -> None:
    celery_app.send_task(
        CLICK_TASK, args=[envelope], task_id=envelope["event_id"],
        exchange=CLICKS_EXCHANGE, routing_key="click.recorded",
    )


def publish_to_queue(task: str, queue: str, envelope: dict, priority: int | None = None,
                     expiration: float | None = None, **headers) -> None:
    #Direct publish through the default exchange (reports, email retries).
    celery_app.send_task(
        task, args=[envelope], task_id=envelope["event_id"],
        # ``queue=`` is what makes Celery route through the default exchange to THIS queue; with only
        # exchange="" it would fall back to task_default_queue.
        queue=queue, exchange=DEFAULT_EXCHANGE, routing_key=queue, priority=priority,
        headers=headers or None, expiration=expiration,
    )


def publish_to_dlq(task: str, queue: str, envelope: dict, reason: str) -> None:
    #Park a message that ran out of retries in ``<queue>.dlq`` with the reason in a header.
    celery_app.send_task(
        task, args=[envelope], task_id=envelope["event_id"],
        exchange=DLX_EXCHANGE, routing_key=dlq_for(queue),
        headers={"x-failure-reason": reason[:500]},
    )
