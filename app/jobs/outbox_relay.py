"""
Outbox relay (FR-MQ6): publishes events and emails that were stored in the ``outbox`` table, either because they
had to commit together with a database change or because RabbitMQ was unreachable when they were created.

    python -m app.jobs.outbox_relay            # once
    python -m app.jobs.outbox_relay --loop 5   # forever, every 5 seconds
"""
import argparse
import logging
import time

from app.messaging.outbox import relay_once

logger = logging.getLogger("SNIP.outbox")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="SNIP outbox relay")
    parser.add_argument("--loop", type=int, default=0, metavar="SECONDS")
    args = parser.parse_args()
    if not args.loop:
        print(f"published {relay_once()} stored messages")
        return
    while True:
        try:
            sent = relay_once()
            if sent:
                logger.info("relay published %s stored messages", sent)
        except Exception:
            logger.warning("relay could not publish (broker down?); will retry")
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
