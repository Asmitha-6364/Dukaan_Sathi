"""APScheduler background job runner for nudges, polling, and reports."""

from __future__ import annotations

import logging
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.inbound import poll_inbound_replies
from app.kipps.client import KippsClientProtocol
from app.state_machine import (
    OrderIn,
    ingest_order,
    process_feedback_sweep,
    process_nudge_sweep,
    send_weekly_report,
)
from app.store_sheet import load_orders_from_source

logger = logging.getLogger(__name__)


class DukaanScheduler:
    """Manages periodic background orchestration tasks via APScheduler."""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        kipps: KippsClientProtocol,
        extra_jobs: list[tuple[str, Callable[[], None], int]] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.kipps = kipps
        self.scheduler = BackgroundScheduler(timezone="UTC")
        self._extra_jobs = extra_jobs or []

    def run_inbound_poll_job(self) -> list[dict]:
        """Poll Kipps for new customer WhatsApp replies."""
        with self.session_factory() as db:
            return poll_inbound_replies(db, self.kipps, settings=self.settings)

    def run_nudge_job(self) -> dict[str, list[str]]:
        """Run a nudge and high-risk conversion sweep."""
        with self.session_factory() as db:
            return process_nudge_sweep(db, self.kipps)

    def run_feedback_job(self) -> list[str]:
        """Run 7-day post-delivery feedback sweep."""
        with self.session_factory() as db:
            return process_feedback_sweep(db, self.kipps)

    def run_weekly_report_job(self) -> dict:
        """Send weekly seller summary report."""
        with self.session_factory() as db:
            return send_weekly_report(db, self.kipps, seller_phone=self.settings.seller_phone)

    def run_sheet_poll_job(self) -> int:
        """Poll configured CSV/Google Sheet source and ingest any new orders."""
        if not self.settings.store_sheet_csv_path:
            return 0
        rows = load_orders_from_source(self.settings.store_sheet_csv_path)
        ingested = 0
        with self.session_factory() as db:
            for row in rows:
                try:
                    _, created = ingest_order(db, self.kipps, OrderIn(**row))
                    if created:
                        ingested += 1
                except Exception as exc:
                    logger.warning("Skipping invalid sheet row %s: %s", row.get("order_id"), exc)
        return ingested

    def start(self) -> None:
        """Register intervals and start APScheduler if not already running."""
        if self.scheduler.running:
            return
        self.scheduler.add_job(
            self.run_inbound_poll_job,
            "interval",
            seconds=self.settings.poll_interval_seconds,
            id="inbound_reply_poll",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self.run_nudge_job,
            "interval",
            seconds=max(60, self.settings.poll_interval_seconds * 2),
            id="nudge_sweep",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self.run_feedback_job,
            "interval",
            hours=6,
            id="feedback_sweep",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self.run_weekly_report_job,
            "cron",
            day_of_week="sun",
            hour=9,
            minute=0,
            id="weekly_report",
            replace_existing=True,
        )
        if self.settings.store_sheet_csv_path:
            self.scheduler.add_job(
                self.run_sheet_poll_job,
                "interval",
                seconds=self.settings.poll_interval_seconds,
                id="store_sheet_poll",
                replace_existing=True,
            )
        for job_id, fn, interval_seconds in self._extra_jobs:
            self.scheduler.add_job(
                fn,
                "interval",
                seconds=interval_seconds,
                id=job_id,
                replace_existing=True,
            )
        self.scheduler.start()
        logger.info("DukaanScheduler started")

    def shutdown(self) -> None:
        """Stop APScheduler cleanly."""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            logger.info("DukaanScheduler stopped")
