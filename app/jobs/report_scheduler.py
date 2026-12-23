"""
Scheduled reports (FR-RP6): "Repeat every Monday 08:00". Run it every minute:

    python -m app.jobs.report_scheduler            # once
    python -m app.jobs.report_scheduler --loop 60  # forever, every 60 seconds

A due schedule becomes an ordinary report request on the ``reports.build`` queue, so the report worker does not
know the difference. A schedule runs at most once a day (``last_run_on``). Times are UTC.
"""
import argparse
import logging
import time

from app.services.report_service import run_due_schedules

logger = logging.getLogger("SNIP.reportscheduler")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="SNIP scheduled reports")
    parser.add_argument("--loop", type=int, default=0, metavar="SECONDS", help="repeat forever with this pause")
    args = parser.parse_args()
    if not args.loop:
        print(f"queued {run_due_schedules()} scheduled reports")
        return
    while True:
        try:
            queued = run_due_schedules()
            if queued:
                logger.info("queued %s scheduled reports", queued)
        except Exception:
            logger.exception("scheduler run failed; trying again next round")
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
