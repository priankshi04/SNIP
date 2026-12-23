"""
Exchanges, queues, bindings and dead-letter settings.

Everything is declared in code, idempotently, at API and worker start-up -
never by hand in the management UI. Declaring an existing object with the same
arguments is a no-op; with different arguments RabbitMQ refuses, which is the
loud failure we want if someone edits a queue by hand.

                                       +-> clicks.write  -> click writer (batch 200)
  redirect --snip.clicks (direct)------+
                                       +-> email.send (+ retry queues, priority 9/1) -> email worker
  features --snip.events (topic)-------+-> notify.inapp  -> notification worker
                                       +-> audit.write   -> audit worker
                                       +-> sessions.revoke -> session revoker
  API ------- default exchange --------> reports.build   -> report worker (prefetch 1)

Every work queue dead-letters to ``snip.dlx``; after its last retry a message is
published there with the failure reason in a header and lands in ``<name>.dlq``.
Delayed work (share notice, Trash erase) waits in the ``delay.*`` bucket queues and is relayed by ``delay.relay``.
MAP OF EXCHANGE QUEUES
"""
from dataclasses import dataclass, field

from kombu import Exchange, Queue, binding

# exchanges
CLICKS_EXCHANGE = "snip.clicks"
EVENTS_EXCHANGE = "snip.events"
DLX_EXCHANGE = "snip.dlx"
DEFAULT_EXCHANGE = ""                      # RabbitMQ's built-in direct exchange

# queues
CLICKS_QUEUE = "clicks.write"
EMAIL_QUEUE = "email.send"
NOTIFY_QUEUE = "notify.inapp"
AUDIT_QUEUE = "audit.write"
SESSIONS_QUEUE = "sessions.revoke"
REPORTS_QUEUE = "reports.build"

# email retry ladder: +10 s, +1 min, +10 min, then the DLQ
EMAIL_RETRY_QUEUES = [
    ("email.send.retry.10s", 10_000),
    ("email.send.retry.1m", 60_000),
    ("email.send.retry.10m", 600_000),
]

# report retry ladder : +30 s, +2 min, +10 min, then reports.build.dlq
REPORT_RETRY_QUEUES = [
    ("reports.build.retry.30s", 30_000),
    ("reports.build.retry.2m", 120_000),
    ("reports.build.retry.10m", 600_000),
]

# delayed messages : one waiting queue per wait length, then a relay queue the delay worker reads
DELAY_RELAY_QUEUE = "delay.relay"
DELAY_TIERS = [("delay.share.1d", 86_400_000), ("delay.share.6h", 21_600_000), ("delay.share.1h", 3_600_000)]

# dead-letter queue of each work queue
DLQ_NAMES = {
    CLICKS_QUEUE: "clicks.write.dlq",
    EMAIL_QUEUE: "email.dlq",
    NOTIFY_QUEUE: "notify.inapp.dlq",
    AUDIT_QUEUE: "audit.write.dlq",
    SESSIONS_QUEUE: "sessions.revoke.dlq",
    REPORTS_QUEUE: "reports.build.dlq",
    DELAY_RELAY_QUEUE: "delay.relay.dlq",
}

# routing keys = event types
# Mail is a COMMAND (``email.send`` on the default exchange), never a raw event: an event such as
# ``link.shared`` is heard by the notification listener, which decides per user preference whether to
# queue an email. This also keeps one-time codes and links out of the audit queue, which hears everything.
OBSOLETE_BINDINGS = [  # email.send to these events; declare_topology removes them if still there
    # which event types reach which queue ; OBSOLETE_BINDINGS cleans up an old design
    (EMAIL_QUEUE, EVENTS_EXCHANGE, key) for key in ("user.*", "password.*", "report.ready", "link.shared")
]
NOTIFY_BINDINGS = [
    "link.shared", "share.expiring", "report.ready", "link.spike",
    "link.updated", "link.deleted", "user.disabled", "system.alert",
]
AUDIT_BINDINGS = ["#"]
SESSION_BINDINGS = ["user.disabled"]

MAX_PRIORITY = 10          # email.send is a priority queue: OTP / reset = 9, digests / reports = 1


def dlq_for(queue: str) -> str:
    return DLQ_NAMES[queue]


def _work_args(queue: str, extra: dict | None = None) -> dict:
    args = {
        "x-dead-letter-exchange": DLX_EXCHANGE,
        "x-dead-letter-routing-key": DLQ_NAMES[queue],
    }
    args.update(extra or {})
    return args


@dataclass
class Topology:
    exchanges: list[Exchange] = field(default_factory=list)
    queues: list[Queue] = field(default_factory=list)


def build_topology() -> Topology:
    clicks = Exchange(CLICKS_EXCHANGE, type="direct", durable=True)
    events = Exchange(EVENTS_EXCHANGE, type="topic", durable=True)
    dlx = Exchange(DLX_EXCHANGE, type="direct", durable=True)
    default = Exchange(DEFAULT_EXCHANGE, type="direct")

    queues: list[Queue] = []

    def work(name, exchange, keys, extra=None):
        queues.append(Queue(
            name, exchange=exchange, routing_key=keys[0] if keys else name, durable=True,
            # kombu binds ONLY ``bindings`` when it is given, so list every key there
            bindings=[binding(exchange, routing_key=k) for k in keys] if len(keys) > 1 else None,
            queue_arguments=_work_args(name, extra),
        ))

    work(CLICKS_QUEUE, clicks, ["click.recorded"])
    queues.append(Queue(EMAIL_QUEUE, exchange=default, routing_key=EMAIL_QUEUE, durable=True,
                        queue_arguments=_work_args(EMAIL_QUEUE, {"x-max-priority": MAX_PRIORITY})))
    work(NOTIFY_QUEUE, events, NOTIFY_BINDINGS)
    work(AUDIT_QUEUE, events, AUDIT_BINDINGS)
    work(SESSIONS_QUEUE, events, SESSION_BINDINGS)
    # reports are requested through the default exchange, routed by queue name
    queues.append(Queue(REPORTS_QUEUE, exchange=default, routing_key=REPORTS_QUEUE, durable=True,
                        queue_arguments=_work_args(REPORTS_QUEUE)))

    # TTL retry queues: wait, then dead-letter back into email.send (default exchange)
    for name, ttl in EMAIL_RETRY_QUEUES:
        queues.append(Queue(name, exchange=default, routing_key=name, durable=True, queue_arguments={
            "x-message-ttl": ttl,
            "x-dead-letter-exchange": DEFAULT_EXCHANGE,
            "x-dead-letter-routing-key": EMAIL_QUEUE,
        }))

    queues.append(Queue(DELAY_RELAY_QUEUE, exchange=default, routing_key=DELAY_RELAY_QUEUE, durable=True,
                        queue_arguments=_work_args(DELAY_RELAY_QUEUE)))
    for name, ttl in DELAY_TIERS:
        queues.append(Queue(name, exchange=default, routing_key=name, durable=True, queue_arguments={
            "x-message-ttl": ttl,
            "x-dead-letter-exchange": DEFAULT_EXCHANGE,
            "x-dead-letter-routing-key": DELAY_RELAY_QUEUE,
        }))
    for name, ttl in REPORT_RETRY_QUEUES:
        queues.append(Queue(name, exchange=default, routing_key=name, durable=True, queue_arguments={
            "x-message-ttl": ttl,
            "x-dead-letter-exchange": DEFAULT_EXCHANGE,
            "x-dead-letter-routing-key": REPORTS_QUEUE,
        }))

    # dead-letter queues, bound to the DLX by their own name
    for dlq in DLQ_NAMES.values():
        queues.append(Queue(dlq, exchange=dlx, routing_key=dlq, durable=True))

    return Topology(exchanges=[clicks, events, dlx], queues=queues)


def declare_topology(connection) -> None:
#Idempotent declare of every exchange and queue.
    topology = build_topology()
    with connection.channel() as channel:
        for exchange in topology.exchanges:
            exchange(channel).declare()
        for queue in topology.queues:
            queue(channel).declare()
        for queue_name, exchange_name, key in OBSOLETE_BINDINGS:
            try:
                Queue(queue_name, exchange=Exchange(exchange_name, type="topic", durable=True),
                      routing_key=key)(channel).unbind_from(Exchange(exchange_name, type="topic", durable=True),
                                                             routing_key=key)
            except Exception:                                   # nothing to remove is fine
                pass
