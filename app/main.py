"""FastAPI application entrypoint, security middleware, and webhook endpoints."""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings, redact_phone
from app.courier_mock import advance_shipment_status, create_shipment
from app.escalation import resume_customer_automation
from app.inbound import poll_inbound_replies
from app.kipps.bootstrap import ensure_kipps_schema
from app.kipps.client import KippsClientProtocol, build_kipps_client
from app.models import Order, create_db_engine, create_session_factory, init_db
from app.scheduler import DukaanScheduler
from app.state_machine import (
    OrderIn,
    convert_order_to_prepaid,
    generate_weekly_report,
    ingest_order,
    process_feedback_sweep,
    process_nudge_sweep,
    send_weekly_report,
)
from app.store_sheet import load_orders_from_source

logger = logging.getLogger(__name__)


class SlidingWindowRateLimiter:
    """Thread-safe sliding window rate limiter keyed by client IP."""

    def __init__(self, limit_per_minute: int = 60) -> None:
        self.limit = limit_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Try again shortly.",
                )
            bucket.append(now)


class PaymentCallbackIn(BaseModel):
    """Mock Razorpay/UPI payment confirmation payload."""

    order_id: str = Field(min_length=1)
    payment_id: str = Field(default="pay_mock_upi_001")
    status: str = Field(default="paid")


class SheetSyncIn(BaseModel):
    """Optional override path/URL for CSV/Google Sheet sync."""

    source: str | None = None


class CourierEventIn(BaseModel):
    """Simulated courier tracking event payload."""

    order_id: str = Field(min_length=1)
    status: str = Field(min_length=1)
    failure_reason: str | None = None


class ResumeIn(BaseModel):
    """Seller resume payload to re-enable automation after escalation."""

    phone_number: str | None = None
    order_id: str | None = None


def create_app(
    settings: Settings | None = None,
    kipps_client: KippsClientProtocol | None = None,
    start_scheduler: bool = True,
) -> FastAPI:
    """Create and configure the Dukaan Saathi FastAPI application."""
    cfg = settings or get_settings()
    engine = create_db_engine(cfg.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    kipps = kipps_client or build_kipps_client(cfg)
    rate_limiter = SlidingWindowRateLimiter(cfg.rate_limit_per_minute)
    scheduler = DukaanScheduler(cfg, session_factory, kipps)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if cfg.mock_kipps:
            ensure_kipps_schema(kipps)
        if start_scheduler:
            scheduler.start()
        try:
            yield
        finally:
            if start_scheduler:
                scheduler.shutdown()
            close_fn = getattr(kipps, "close", None)
            if callable(close_fn):
                close_fn()

    app = FastAPI(
        title="Dukaan Saathi",
        description="Autonomous WhatsApp post-purchase & RTO reduction agent powered by Kipps.AI",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.kipps = kipps
    app.state.session_factory = session_factory
    app.state.scheduler = scheduler

    def get_db():
        with session_factory() as db:
            yield db

    async def verify_webhook_auth(request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        rate_limiter.check(client_ip)

        secret = cfg.webhook_secret
        provided_secret = request.headers.get("X-Webhook-Secret", "")
        if provided_secret and hmac.compare_digest(provided_secret, secret):
            return

        sig_header = request.headers.get("X-Webhook-Signature", "")
        if sig_header.startswith("sha256="):
            body = await request.body()
            expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
            provided_sig = sig_header[len("sha256=") :]
            if hmac.compare_digest(provided_sig, expected):
                return

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook secret/signature.",
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mock_kipps": cfg.mock_kipps,
            "store": cfg.store_name,
        }

    @app.post("/orders/webhook", dependencies=[Depends(verify_webhook_auth)])
    def orders_webhook(payload: OrderIn, db: Session = Depends(get_db)) -> dict[str, Any]:
        try:
            order, created = ingest_order(db, kipps, payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

        logger.info(
            "Processed order webhook order_id=%s created=%s phone=%s state=%s risk=%s",
            order.order_id,
            created,
            redact_phone(order.phone_number),
            order.state,
            order.risk_score,
        )
        return {
            "order_id": order.order_id,
            "created": created,
            "state": order.state,
            "payment_mode": order.payment_mode,
            "risk_score": order.risk_score,
            "risk_reasons": order.risk_reasons,
            "kipps_contact_id": order.kipps_contact_id,
        }

    @app.post("/orders/sync-sheet", dependencies=[Depends(verify_webhook_auth)])
    def sync_sheet(body: SheetSyncIn | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
        source = (body.source if body and body.source else cfg.store_sheet_csv_path).strip()
        if not source:
            raise HTTPException(status_code=400, detail="No CSV/Sheet source configured or provided.")
        rows = load_orders_from_source(source)
        created_ids: list[str] = []
        skipped_ids: list[str] = []
        for row in rows:
            order, created = ingest_order(db, kipps, OrderIn(**row))
            if created:
                created_ids.append(order.order_id)
            else:
                skipped_ids.append(order.order_id)
        return {"ingested": created_ids, "skipped": skipped_ids}

    @app.post("/payments/mock/callback", dependencies=[Depends(verify_webhook_auth)])
    def mock_payment_callback(
        payload: PaymentCallbackIn, db: Session = Depends(get_db)
    ) -> dict[str, Any]:
        order = db.query(Order).filter_by(order_id=payload.order_id).one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        if payload.status.lower() != "paid":
            return {"order_id": order.order_id, "status": order.payment_status, "converted": False}

        updated = convert_order_to_prepaid(db, kipps, order, payment_id=payload.payment_id)
        return {
            "order_id": updated.order_id,
            "state": updated.state,
            "payment_mode": updated.payment_mode,
            "payment_status": updated.payment_status,
            "converted": True,
        }

    @app.post("/scheduler/nudge-sweep", dependencies=[Depends(verify_webhook_auth)])
    def trigger_nudge_sweep(db: Session = Depends(get_db)) -> dict[str, list[str]]:
        return process_nudge_sweep(db, kipps)

    @app.post("/scheduler/feedback-sweep", dependencies=[Depends(verify_webhook_auth)])
    def trigger_feedback_sweep(db: Session = Depends(get_db)) -> dict[str, list[str]]:
        return {"feedback_requested": process_feedback_sweep(db, kipps)}

    @app.get("/reports/weekly")
    def preview_weekly_report(db: Session = Depends(get_db)) -> dict[str, Any]:
        return generate_weekly_report(db)

    @app.post("/reports/weekly", dependencies=[Depends(verify_webhook_auth)])
    def trigger_weekly_report(db: Session = Depends(get_db)) -> dict[str, Any]:
        return send_weekly_report(db, kipps, seller_phone=cfg.seller_phone)

    @app.post("/voice/reconfirm/{order_id}", dependencies=[Depends(verify_webhook_auth)])
    def trigger_voice_reconfirm(order_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
        order = db.query(Order).filter_by(order_id=order_id).one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        return kipps.trigger_voicebot_call(
            phone_number=order.phone_number,
            order_id=order.order_id,
            customer_name=order.customer_name,
            order_value=order.order_value,
            language="hi",
        )

    @app.post("/inbound/poll", dependencies=[Depends(verify_webhook_auth)])
    def trigger_inbound_poll(db: Session = Depends(get_db)) -> dict[str, Any]:
        processed = poll_inbound_replies(db, kipps, settings=cfg)
        return {"processed_count": len(processed), "results": processed}

    @app.post("/courier/dispatch/{order_id}", dependencies=[Depends(verify_webhook_auth)])
    def dispatch_order(order_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
        order = db.query(Order).filter_by(order_id=order_id).one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        shipment = create_shipment(db, kipps, order)
        return {"order_id": order.order_id, "awb": shipment.awb, "state": order.state}

    @app.post("/courier/event", dependencies=[Depends(verify_webhook_auth)])
    def courier_event(payload: CourierEventIn, db: Session = Depends(get_db)) -> dict[str, Any]:
        order = db.query(Order).filter_by(order_id=payload.order_id).one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        updated = advance_shipment_status(
            db, kipps, order, payload.status, failure_reason=payload.failure_reason
        )
        return {
            "order_id": updated.order_id,
            "state": updated.state,
            "courier_status": updated.courier_status,
            "awb": updated.awb,
        }

    @app.post("/escalations/resume", dependencies=[Depends(verify_webhook_auth)])
    def resume_escalation(payload: ResumeIn, db: Session = Depends(get_db)) -> dict[str, Any]:
        return resume_customer_automation(
            db,
            kipps,
            phone_number=payload.phone_number,
            order_id=payload.order_id,
        )

    @app.get("/orders/{order_id}")
    def get_order(order_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
        order = db.query(Order).filter_by(order_id=order_id).one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        return {
            "order_id": order.order_id,
            "customer_name": order.customer_name,
            "phone_masked": redact_phone(order.phone_number),
            "state": order.state,
            "payment_mode": order.payment_mode,
            "payment_status": order.payment_status,
            "risk_score": order.risk_score,
            "risk_reasons": order.risk_reasons,
            "awb": order.awb,
            "language": order.language,
            "payment_link": order.payment_link,
            "nudge_count": order.nudge_count,
        }

    return app


app = create_app(start_scheduler=False)
