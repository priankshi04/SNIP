"""
The one Celery application. API and every worker import it.

Celery is only the task framework here: broker = RabbitMQ, no result backend
(job state lives in Postgres), tasks are acknowledged AFTER they finish
(``acks_late``) so a worker killed mid-task has its messages redelivered, and
published with confirms so an event is never silently dropped by the broker.
"""
from celery import Celery
from celery.signals import worker_init

from app.core.config import settings
from app.messaging.topology import build_topology, declare_topology


def broker_url() -> str:
    from urllib.parse import quote

    vhost = settings.RABBITMQ_VHOST
    return (
        f"amqp://{quote(settings.RABBITMQ_USER, safe='')}:{quote(settings.RABBITMQ_PASSWORD, safe='')}"
        f"@{settings.RABBITMQ_HOST}:{settings.RABBITMQ_PORT}/{quote(vhost.lstrip('/'), safe='') if vhost != '/' else ''}"
    )


celery_app = Celery("snip", include=["app.messaging.click_writer", "app.messaging.email_worker",
                                  "app.messaging.event_workers",
                                  "app.messaging.report_worker",
                                  "app.messaging.delay_worker"])
celery_app.conf.update(
    broker_url=broker_url(),
    broker_connection_retry_on_startup=True,
    broker_transport_options={"confirm_publish": True}, # publisher confirms RabbitMQ confirms every publish, so a message isn't silently lost
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,  # nothing is stored as a result; job state lives in Postgres
    task_acks_late=True, # the ack comes after the work, so a killed worker's message is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1, # one message at a time
    # Celery's prefetch is concurrency x multiplier, and without this the "solo" pool counts the machine's CPU cores:
    # on a 16-core laptop the email worker held 16 messages, so a sign-in code queued behind 15 digests.
    worker_concurrency=1,
    task_default_queue="reports.build",                     # only used when a send names no exchange; ours always do
    task_create_missing_queues=False,                       # topology.py is the only place queues come from
    task_queues=build_topology().queues,
    task_default_delivery_mode="persistent",                # durable queues + persistent messages
    task_track_started=False,
    enable_utc=True,
    timezone="UTC",
    broker_connection_timeout=2,
    # a publish that cannot reach the broker must fail fast, not hold a redirect for seconds
    task_publish_retry=True,
    task_publish_retry_policy={"max_retries": 1, "interval_start": 0, "interval_step": 0.1, "interval_max": 0.2},
)


def declare_all() -> None:
    """Idempotent declare of the whole topology; safe to call on every start-up."""
    with celery_app.connection_for_write() as conn:
        declare_topology(conn)


@worker_init.connect
def _declare_on_worker_start(**_):
    declare_all()
