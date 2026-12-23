"""Order state machine and core Kipps Contacts + WhatsApp orchestration."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import normalize_indian_phone, redact_phone, render_localized
from app.kipps.client import KippsClientProtocol
from app.models import AuditLog, CustomerPause, MessageLog, Order, OrderState, PaymentMode, utcnow
from app.payments_mock import create_mock_payment_link
from app.risk import HIGH_RISK_THRESHOLD, score_order_risk

logger = logging.getLogger(__name__)


class InvalidTransitionError(ValueError):
    """Raised when an order attempts an illegal state machine transition."""


ALLOWED_TRANSITIONS: dict[OrderState, set[OrderState]] = {
    OrderState.NEW: {
        OrderState.AWAITING_CONFIRMATION,
        OrderState.CONFIRMED,
        OrderState.HIGH_RISK,
        OrderState.CANCELLED,
        OrderState.ESCALATED,
    },
    OrderState.AWAITING_CONFIRMATION: {
        OrderState.CONFIRMED,
        OrderState.ADDRESS_CHANGE,
        OrderState.CANCELLED,
        OrderState.HIGH_RISK,
        OrderState.ESCALATED,
    },
    OrderState.ADDRESS_CHANGE: {
        OrderState.CONFIRMED,
        OrderState.AWAITING_CONFIRMATION,
        OrderState.CANCELLED,
        OrderState.ESCALATED,
    },
    OrderState.HIGH_RISK: {
        OrderState.CONFIRMED,
        OrderState.CANCELLED,
        OrderState.ESCALATED,
    },
    OrderState.CONFIRMED: {
        OrderState.SHIPPED,
        OrderState.CANCELLED,
        OrderState.ESCALATED,
    },
    OrderState.SHIPPED: {
        OrderState.OUT_FOR_DELIVERY,
        OrderState.DELIVERY_FAILED,
        OrderState.DELIVERED,
        OrderState.ESCALATED,
    },
    OrderState.OUT_FOR_DELIVERY: {
        OrderState.DELIVERED,
        OrderState.DELIVERY_FAILED,
        OrderState.ESCALATED,
    },
    OrderState.DELIVERY_FAILED: {
        OrderState.RTO_AVERTED,
        OrderState.OUT_FOR_DELIVERY,
        OrderState.RTO,
        OrderState.ESCALATED,
    },
    OrderState.RTO_AVERTED: {
        OrderState.OUT_FOR_DELIVERY,
        OrderState.DELIVERED,
        OrderState.RTO,
        OrderState.ESCALATED,
    },
    OrderState.DELIVERED: {
        OrderState.RETURN_REQUESTED,
        OrderState.RESOLVED,
        OrderState.ESCALATED,
    },
    OrderState.RETURN_REQUESTED: {
        OrderState.RESOLVED,
        OrderState.ESCALATED,
    },
    OrderState.RTO: {OrderState.RESOLVED, OrderState.ESCALATED},
    OrderState.CANCELLED: {OrderState.RESOLVED},
    OrderState.RESOLVED: {OrderState.ESCALATED},
    OrderState.ESCALATED: {
        OrderState.AWAITING_CONFIRMATION,
        OrderState.CONFIRMED,
        OrderState.DELIVERY_FAILED,
        OrderState.RETURN_REQUESTED,
        OrderState.RESOLVED,
    },
}


class OrderIn(BaseModel):
    """Inbound order payload from webhook or Google Sheet/CSV store."""

    order_id: str = Field(min_length=1, max_length=64)
    customer_name: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=10, max_length=32)
    email: str | None = None
    address: str = Field(min_length=1)
    city: str = ""
    pincode: str = Field(min_length=4, max_length=16)
    item_name: str = Field(min_length=1, max_length=255)
    order_value: float = Field(gt=0)
    payment_mode: str = Field(default="COD")
    language: str = Field(default="en")
    is_first_time_buyer: bool = True
    has_prior_rto: bool = False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def is_customer_paused(db: Session, phone_number: str) -> bool:
    """Return True if human-in-control pause is active for this phone number."""
    pause = db.query(CustomerPause).filter_by(phone_number=phone_number).one_or_none()
    return bool(pause and pause.is_paused)


def transition_state(db: Session, order: Order, target: OrderState) -> None:
    """Validate and apply an order state transition."""
    current = OrderState(order.state)
    if current == target:
        return
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise InvalidTransitionError(f"Illegal transition {current.value} -> {target.value}")
    order.state = target.value


def sync_contact_to_kipps(
    kipps: KippsClientProtocol,
    order: Order,
    *,
    extra_tags: list[str] | None = None,
) -> dict[str, Any]:
    """SAVE layer: upsert customer order context and tags in Kipps Contacts."""
    name_parts = order.customer_name.strip().split(" ", 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else None

    tags = list(extra_tags or [])
    if order.risk_score >= HIGH_RISK_THRESHOLD and "cod_high_risk" not in tags:
        tags.append("cod_high_risk")

    custom_fields: dict[str, Any] = {
        "order_id": order.order_id,
        "order_value": round(order.order_value, 2),
        "payment_mode": order.payment_mode,
        "risk_score": round(order.risk_score, 1),
        "order_status": order.state,
        "awb": order.awb or "",
        "language": order.language,
        "last_intent": order.last_intent or "",
    }
    contact = kipps.upsert_contact(
        phone_number=order.phone_number,
        first_name=first_name,
        last_name=last_name,
        email=order.email,
        tags=tags if tags else None,
        custom_fields=custom_fields,
        source="WHATSAPP",
    )
    if isinstance(contact, dict) and contact.get("id"):
        order.kipps_contact_id = str(contact["id"])
    return contact


def send_and_log_template(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    template_name: str,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    """ACTION layer: send an approved WhatsApp template via Kipps and record MessageLog."""
    res = kipps.send_template(
        to=order.phone_number,
        template_name=template_name,
        parameters=parameters,
    )
    msg_ids = res.get("message_ids") if isinstance(res, dict) else None
    msg_id = str(msg_ids[0]) if isinstance(msg_ids, list) and msg_ids else None
    db.add(
        MessageLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            direction="outbound",
            channel="whatsapp_template",
            template_name=template_name,
            content=f"{template_name}: {parameters}",
            language=order.language,
            kipps_message_id=msg_id,
        )
    )
    return res


def ingest_order(
    db: Session,
    kipps: KippsClientProtocol,
    payload: OrderIn,
) -> tuple[Order, bool]:
    """Step 1-3: Trigger, Save to Kipps Contacts, Score Risk, and Send Confirmation Template.

    Returns (order, created_flag). Idempotent on existing order_id.
    """
    normalized_phone = normalize_indian_phone(payload.phone_number)
    existing = db.query(Order).filter_by(order_id=payload.order_id).one_or_none()
    if existing is not None:
        return existing, False

    prior_rto_in_db = (
        db.query(Order)
        .filter(Order.phone_number == normalized_phone, Order.state == OrderState.RTO.value)
        .count()
        > 0
    )
    has_prior_rto = payload.has_prior_rto or prior_rto_in_db
    mode = (payload.payment_mode or "COD").strip().upper()
    if mode not in {PaymentMode.COD.value, PaymentMode.PREPAID.value}:
        mode = PaymentMode.COD.value

    risk = score_order_risk(
        payment_mode=mode,
        order_value=payload.order_value,
        pincode=payload.pincode,
        is_first_time_buyer=payload.is_first_time_buyer,
        has_prior_rto=has_prior_rto,
    )

    order = Order(
        order_id=payload.order_id,
        customer_name=payload.customer_name.strip(),
        phone_number=normalized_phone,
        email=payload.email,
        address=payload.address.strip(),
        city=payload.city.strip(),
        pincode=payload.pincode.strip(),
        item_name=payload.item_name.strip(),
        order_value=float(payload.order_value),
        payment_mode=mode,
        state=OrderState.NEW.value,
        risk_score=risk.score,
        risk_reasons=risk.reasons,
        language=(payload.language or "en").strip().lower(),
        is_first_time_buyer=payload.is_first_time_buyer,
        has_prior_rto=has_prior_rto,
        payment_status="PAID" if mode == PaymentMode.PREPAID.value else "PENDING",
    )
    db.add(order)
    db.flush()

    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="order_ingested",
            actor="orchestrator",
            details={
                "payment_mode": mode,
                "risk_score": risk.score,
                "risk_level": risk.level,
                "risk_reasons": risk.reasons,
            },
        )
    )

    # Transition to AWAITING_CONFIRMATION and send confirmation template unless customer is paused
    transition_state(db, order, OrderState.AWAITING_CONFIRMATION)
    sync_contact_to_kipps(kipps, order)

    if not is_customer_paused(db, order.phone_number):
        tpl_name = f"dukaan_order_confirm_{order.language}"
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=tpl_name,
            parameters={
                "1": order.customer_name,
                "2": order.order_id,
                "3": order.item_name,
                "4": f"Rs {int(order.order_value)}",
                "5": order.payment_mode,
            },
        )
    else:
        logger.info(
            "Skipped outbound confirmation for paused customer %s",
            redact_phone(order.phone_number),
        )

    db.commit()
    db.refresh(order)
    return order, True


def confirm_order(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    intent: str = "confirm",
) -> Order:
    """Confirm an order and persist updated status to Kipps Contacts."""
    transition_state(db, order, OrderState.CONFIRMED)
    order.last_intent = intent
    sync_contact_to_kipps(kipps, order)
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="order_confirmed",
            actor="customer",
            details={"intent": intent},
        )
    )
    db.commit()
    db.refresh(order)
    return order


def cancel_order(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    reason: str = "customer_cancelled",
) -> Order:
    """Cancel an order and persist updated status to Kipps Contacts."""
    transition_state(db, order, OrderState.CANCELLED)
    order.last_intent = "cancel"
    sync_contact_to_kipps(kipps, order)
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="order_cancelled",
            actor="customer",
            details={"reason": reason},
        )
    )
    db.commit()
    db.refresh(order)
    return order


def update_order_address(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    new_address: str | None = None,
    new_pincode: str | None = None,
) -> Order:
    """Handle address change request: move to ADDRESS_CHANGE, or update & confirm if provided."""
    if new_address:
        order.address = new_address.strip()
        if new_pincode:
            order.pincode = new_pincode.strip()
        transition_state(db, order, OrderState.CONFIRMED)
    else:
        transition_state(db, order, OrderState.ADDRESS_CHANGE)
    order.last_intent = "change_address"
    sync_contact_to_kipps(kipps, order)
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="address_updated" if new_address else "address_change_requested",
            actor="customer",
            details={"has_new_address": bool(new_address)},
        )
    )
    db.commit()
    db.refresh(order)
    return order


def convert_order_to_prepaid(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    payment_id: str = "pay_mock_upi_001",
) -> Order:
    """Convert a COD order to PREPAID after payment link confirmation."""
    order.payment_mode = PaymentMode.PREPAID.value
    order.payment_status = "PAID"
    if OrderState(order.state) in {
        OrderState.NEW,
        OrderState.AWAITING_CONFIRMATION,
        OrderState.HIGH_RISK,
    }:
        transition_state(db, order, OrderState.CONFIRMED)
    order.last_intent = "prepaid_paid"

    sync_contact_to_kipps(kipps, order, extra_tags=["prepaid_converted"])
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="prepaid_converted",
            actor="payments_mock",
            details={"payment_id": payment_id, "order_value": order.order_value},
        )
    )
    send_and_log_template(
        db,
        kipps,
        order,
        template_name=f"dukaan_prepaid_confirmed_{order.language}",
        parameters={
            "1": order.customer_name,
            "2": order.order_id,
            "3": payment_id,
        },
    )
    db.commit()
    db.refresh(order)
    return order


def process_nudge_sweep(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    now: datetime | None = None,
    nudge_after_hours: float = 4.0,
    high_risk_after_hours: float = 6.0,
) -> dict[str, list[str]]:
    """Step 4: Send 4h reminder nudge, then escalate to HIGH_RISK + prepaid offer link."""
    current_time = now or datetime.now(timezone.utc)
    nudged_orders: list[str] = []
    high_risk_orders: list[str] = []

    awaiting = (
        db.query(Order)
        .filter(Order.state == OrderState.AWAITING_CONFIRMATION.value)
        .all()
    )
    for order in awaiting:
        if is_customer_paused(db, order.phone_number):
            continue

        created_at = _ensure_utc(order.created_at)
        elapsed = current_time - created_at

        # Stage 2: Still no reply after high_risk_after_hours -> HIGH_RISK + prepaid link
        if order.nudge_count >= 1 and elapsed >= timedelta(hours=high_risk_after_hours):
            updated_risk = score_order_risk(
                payment_mode=order.payment_mode,
                order_value=order.order_value,
                pincode=order.pincode,
                is_first_time_buyer=order.is_first_time_buyer,
                has_prior_rto=order.has_prior_rto,
                no_reply=True,
            )
            order.risk_score = updated_risk.score
            order.risk_reasons = updated_risk.reasons
            transition_state(db, order, OrderState.HIGH_RISK)

            offer = create_mock_payment_link(order.order_id, order.order_value)
            order.payment_link = offer.payment_link

            sync_contact_to_kipps(kipps, order, extra_tags=["cod_high_risk"])
            send_and_log_template(
                db,
                kipps,
                order,
                template_name=f"dukaan_prepaid_offer_{order.language}",
                parameters={
                    "1": order.customer_name,
                    "2": order.order_id,
                    "3": f"Rs {int(offer.discount_amount)}",
                    "4": f"Rs {int(offer.payable_amount)}",
                    "5": offer.payment_link,
                },
            )
            db.add(
                AuditLog(
                    order_id=order.order_id,
                    phone_number=order.phone_number,
                    action="marked_high_risk_prepaid_sent",
                    actor="scheduler",
                    details={
                        "risk_score": order.risk_score,
                        "payment_link": offer.payment_link,
                        "discount_amount": offer.discount_amount,
                    },
                )
            )
            # Step 12 (VOICE bonus): Hindi voicebot reconfirmation for HIGH_RISK COD orders
            if order.payment_mode == PaymentMode.COD.value:
                try:
                    v_res = kipps.trigger_voicebot_call(
                        phone_number=order.phone_number,
                        order_id=order.order_id,
                        customer_name=order.customer_name,
                        order_value=order.order_value,
                        language="hi",
                    )
                    db.add(
                        MessageLog(
                            order_id=order.order_id,
                            phone_number=order.phone_number,
                            direction="outbound",
                            channel="voicebot",
                            content=f"Hindi COD reconfirmation call for {order.order_id}",
                            language="hi",
                            kipps_message_id=str(v_res.get("call_id") or v_res.get("voicebot_id") or ""),
                        )
                    )
                    db.add(
                        AuditLog(
                            order_id=order.order_id,
                            phone_number=order.phone_number,
                            action="voicebot_reconfirmation_triggered",
                            actor="voicebot",
                            details=v_res,
                        )
                    )
                except Exception as exc:
                    logger.warning("Voicebot trigger skipped for %s: %s", order.order_id, exc)
            high_risk_orders.append(order.order_id)

        # Stage 1: No reply after nudge_after_hours -> Send 4h reminder nudge
        elif order.nudge_count == 0 and elapsed >= timedelta(hours=nudge_after_hours):
            order.nudge_count += 1
            order.nudge_sent_at = current_time
            send_and_log_template(
                db,
                kipps,
                order,
                template_name=f"dukaan_confirm_nudge_{order.language}",
                parameters={
                    "1": order.customer_name,
                    "2": order.order_id,
                    "3": order.item_name,
                },
            )
            db.add(
                AuditLog(
                    order_id=order.order_id,
                    phone_number=order.phone_number,
                    action="confirmation_nudge_sent",
                    actor="scheduler",
                    details={"nudge_count": order.nudge_count},
                )
            )
            nudged_orders.append(order.order_id)

    db.commit()
    return {"nudged": nudged_orders, "high_risk": high_risk_orders}


def process_feedback_sweep(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    now: datetime | None = None,
    feedback_after_days: float = 7.0,
) -> list[str]:
    """Step 10 (RE-ENGAGE): Send feedback request 7 days after order delivery."""
    current_time = now or datetime.now(timezone.utc)
    sent_orders: list[str] = []

    delivered_orders = (
        db.query(Order)
        .filter(
            Order.state == OrderState.DELIVERED.value,
            Order.delivered_at.is_not(None),
            Order.feedback_sent_at.is_(None),
        )
        .all()
    )
    for order in delivered_orders:
        if is_customer_paused(db, order.phone_number):
            continue
        delivered_at = _ensure_utc(order.delivered_at)
        if current_time - delivered_at >= timedelta(days=feedback_after_days):
            order.feedback_sent_at = current_time
            send_and_log_template(
                db,
                kipps,
                order,
                template_name=f"dukaan_feedback_request_{order.language}",
                parameters={"1": order.customer_name, "2": order.order_id},
            )
            db.add(
                AuditLog(
                    order_id=order.order_id,
                    phone_number=order.phone_number,
                    action="feedback_request_sent",
                    actor="scheduler",
                    details={"days_since_delivery": feedback_after_days},
                )
            )
            sent_orders.append(order.order_id)

    db.commit()
    return sent_orders


def handle_positive_feedback(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    score: int = 5,
) -> Order:
    """Tag customer feedback_positive, resolve order, and send personalized reorder link."""
    order.feedback_score = score
    order.last_intent = "feedback_positive"
    transition_state(db, order, OrderState.RESOLVED)

    reorder_link = f"https://jaipursareemahal.in/reorder/{order.order_id}?ref=loyal10"
    sync_contact_to_kipps(kipps, order, extra_tags=["feedback_positive"])
    send_and_log_template(
        db,
        kipps,
        order,
        template_name=f"dukaan_reorder_offer_{order.language}",
        parameters={"1": order.customer_name, "2": reorder_link},
    )
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="feedback_positive_reorder_sent",
            actor="orchestrator",
            details={"score": score, "reorder_link": reorder_link},
        )
    )
    db.commit()
    db.refresh(order)
    return order


def generate_weekly_report(
    db: Session,
    *,
    now: datetime | None = None,
    days: int = 7,
) -> dict[str, Any]:
    """Step 11 (WEEKLY REPORT): Aggregate seller metrics over the reporting window."""
    current_time = now or datetime.now(timezone.utc)
    since = current_time - timedelta(days=days)

    recent_orders = [
        o for o in db.query(Order).all() if _ensure_utc(o.created_at) >= since
    ]
    recent_audits = [
        a for a in db.query(AuditLog).all() if _ensure_utc(a.created_at) >= since
    ]

    confirmed_states = {
        OrderState.CONFIRMED.value,
        OrderState.SHIPPED.value,
        OrderState.OUT_FOR_DELIVERY.value,
        OrderState.DELIVERED.value,
        OrderState.RTO_AVERTED.value,
        OrderState.RESOLVED.value,
    }
    confirmed_count = sum(1 for o in recent_orders if o.state in confirmed_states)
    prepaid_converted_count = sum(1 for a in recent_audits if a.action == "prepaid_converted")
    rto_averted_logs = [a for a in recent_audits if a.action == "rto_averted"]
    rto_averted_count = len(rto_averted_logs)

    averted_order_ids = {a.order_id for a in rto_averted_logs if a.order_id}
    averted_value = sum(o.order_value for o in recent_orders if o.order_id in averted_order_ids)
    # Estimated savings: averted COD order value + Rs 150 reverse/forward shipping per RTO
    estimated_money_saved = round(averted_value + (rto_averted_count * 150.0), 2)

    auto_resolved_actions = {
        "order_confirmed",
        "prepaid_converted",
        "rto_averted",
        "return_auto_approved",
        "feedback_positive_reorder_sent",
    }
    auto_resolved_count = sum(1 for a in recent_audits if a.action in auto_resolved_actions)
    escalated_count = sum(1 for a in recent_audits if a.action == "escalation_triggered")

    return {
        "period": f"Last {days} days",
        "total_orders": len(recent_orders),
        "confirmed": confirmed_count,
        "cod_to_prepaid_converted": prepaid_converted_count,
        "rto_averted": rto_averted_count,
        "estimated_money_saved_inr": estimated_money_saved,
        "auto_resolved": auto_resolved_count,
        "escalated": escalated_count,
    }


def send_weekly_report(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    seller_phone: str,
    now: datetime | None = None,
    days: int = 7,
) -> dict[str, Any]:
    """Generate and send the weekly summary WhatsApp template to the seller."""
    report = generate_weekly_report(db, now=now, days=days)
    normalized_seller = normalize_indian_phone(seller_phone)
    res = kipps.send_template(
        to=normalized_seller,
        template_name="dukaan_weekly_report",
        parameters={
            "1": report["period"],
            "2": str(report["confirmed"]),
            "3": str(report["cod_to_prepaid_converted"]),
            "4": str(report["rto_averted"]),
            "5": f"Rs {int(report['estimated_money_saved_inr'])}",
            "6": str(report["auto_resolved"]),
            "7": str(report["escalated"]),
        },
    )
    msg_ids = res.get("message_ids") if isinstance(res, dict) else None
    db.add(
        MessageLog(
            order_id=None,
            phone_number=normalized_seller,
            direction="outbound",
            channel="whatsapp_template",
            template_name="dukaan_weekly_report",
            content=str(report),
            language="en",
            kipps_message_id=str(msg_ids[0]) if isinstance(msg_ids, list) and msg_ids else None,
        )
    )
    db.add(
        AuditLog(
            order_id=None,
            phone_number=normalized_seller,
            action="weekly_report_sent",
            actor="scheduler",
            details=report,
        )
    )
    db.commit()
    return report
