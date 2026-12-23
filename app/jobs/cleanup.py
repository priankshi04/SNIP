"""
Housekeeping job: erase links that were in Trash for more than 30 days. Run it every minute or two from cron / Task Scheduler / a container:

    python -m app.jobs.cleanup            # once
    python -m app.jobs.cleanup --loop 60  # forever, every 60 seconds

Rate-limit counters live in Redis and expire by themselves, so they need no
clean-up.
"""
import argparse
import logging
import time

from app.services.link_service import purge_expired_trash
from app.services.report_service import purge_expired_files

logger = logging.getLogger("SNIP.cleanup")


def run_once() -> int:
    # FRL5: links that spent more than 30 days in Trash are erased for good.
    purged = purge_expired_trash()
    if purged:
        logger.info("trash clean-up erased %s links", purged)
    # FR-RP3: report files are deleted once their 7 days are up
    files = purge_expired_files()
    if files:
        logger.info("deleted %s expired report files", files)
    return purged


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="SNIP housekeeping")
    parser.add_argument("--loop", type=int, default=0, metavar="SECONDS",
                        help="repeat forever with this pause between runs")
    args = parser.parse_args()

    if not args.loop:
        print(f"erased {run_once()} links")
        return

    while True:
        try:
            run_once()
        except Exception:
            logger.exception("clean-up run failed")
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
