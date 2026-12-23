"""Escalation engine, seller WhatsApp summary alerts, and human-in-control pause/resume."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings, normalize_indian_phone, redact_phone
from app.intents import IntentResult
from app.kipps.client import KippsClientProtocol
from app.models import (
    AuditLog,
    CourierShipment,
    CustomerPause,
    MessageLog,
    Order,
    OrderState,
    utcnow,
)
from app.rules import load_rules, process_return_decision
from app.state_machine import send_and_log_template, sync_contact_to_kipps, transition_state

logger = logging.getLogger(__name__)


def detect_escalation_triggers(
    db: Session,
    order: Order,
    text: str,
    classification: IntentResult,
    *,
    extra_reason: str | None = None,
    rules_cfg: dict[str, Any] | None = None,
) -> list[str]:
    """Evaluate all documented escalation triggers for an order & inbound message."""
    cfg = (rules_cfg or load_rules()).get("escalation", {})
    reasons: list[str] = []
    lower = (text or "").lower()

    if classification.sentiment == "angry":
        reasons.append("angry_sentiment")

    high_val = float(cfg.get("high_order_value_threshold", 3000))
    if order.order_value >= high_val and classification.intent in {
        "return",
        "refund",
        "complaint",
    }:
        reasons.append(f"high_order_value_gte_{int(high_val)}")

    legal_keywords = cfg.get(
        "legal_keywords",
        ["consumer court", "ncdrc", "lawyer", "legal", "police", "fraud", "scam"],
    )
    if any(kw.lower() in lower for kw in legal_keywords):
        reasons.append("legal_or_consumer_court_threat")

    min_conf = float(cfg.get("min_confidence", 0.50))
    if classification.prompt_injection_detected:
        reasons.append("prompt_injection_attempt")
    elif classification.confidence < min_conf and classification.intent in {
        "return",
        "refund",
        "complaint",
        "other",
    }:
        reasons.append(f"low_confidence_{classification.confidence:.2f}")

    max_attempts = int(cfg.get("max_failed_delivery_attempts", 2))
    shipment = db.query(CourierShipment).filter_by(order_id=order.order_id).one_or_none()
    if shipment is not None and shipment.attempt_count >= max_attempts:
        reasons.append(f"repeated_delivery_failures_{shipment.attempt_count}")

    if extra_reason:
        reasons.append(extra_reason)

    return reasons


def build_seller_escalation_summary(
    order: Order,
    *,
    text: str,
    sentiment: str,
    triggers: list[str],
) -> tuple[str, str]:
    """Build a concise 1-paragraph seller summary and a suggested reply."""
    summary = (
        f"Customer {order.customer_name} ({redact_phone(order.phone_number)}) on order "
        f"{order.order_id} ({order.item_name}, Rs {int(order.order_value)}, {order.payment_mode}, "
        f"status {order.state}) sent: '{text[:180]}'. Sentiment: {sentiment}. "
        f"Escalated due to: {', '.join(triggers)}."
    )
    suggested_reply = (
        f"Namaste {order.customer_name} ji, I am Meena from Jaipur Saree Mahal. "
        f"I have personally reviewed your order {order.order_id} and will resolve this on priority today."
    )
    return summary, suggested_reply


def escalate_order(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    text: str,
    sentiment: str,
    triggers: list[str],
    seller_phone: str,
) -> Order:
    """Escalate an order to the seller, alert via WhatsApp, tag Kipps, and pause automation."""
    reason_str = ", ".join(triggers)
    order.escalation_reason = reason_str
    transition_state(db, order, OrderState.ESCALATED)

    # SAVE: tag contact `escalated` and update order_status
    sync_contact_to_kipps(kipps, order, extra_tags=["escalated"])

    # PAUSE: put customer into human-in-control mode
    pause = db.query(CustomerPause).filter_by(phone_number=order.phone_number).one_or_none()
    if pause is None:
        pause = CustomerPause(
            phone_number=order.phone_number,
            is_paused=True,
            reason=reason_str,
            order_id=order.order_id,
        )
        db.add(pause)
    else:
        pause.is_paused = True
        pause.reason = reason_str
        pause.order_id = order.order_id
        pause.paused_at = utcnow()
        pause.resumed_at = None

    summary, suggested_reply = build_seller_escalation_summary(
        order, text=text, sentiment=sentiment, triggers=triggers
    )

    # ACTION 1: Send WhatsApp alert to seller (Meena)
    normalized_seller = normalize_indian_phone(seller_phone)
    seller_res = kipps.send_template(
        to=normalized_seller,
        template_name="dukaan_seller_escalation",
        parameters={
            "1": order.order_id,
            "2": sentiment,
            "3": summary,
            "4": suggested_reply,
        },
    )
    msg_ids = seller_res.get("message_ids") if isinstance(seller_res, dict) else None
    db.add(
        MessageLog(
            order_id=order.order_id,
            phone_number=normalized_seller,
            direction="outbound",
            channel="whatsapp_template",
            template_name="dukaan_seller_escalation",
            content=f"{summary} | Suggested: {suggested_reply}",
            sentiment=sentiment,
            language="en",
            kipps_message_id=str(msg_ids[0]) if isinstance(msg_ids, list) and msg_ids else None,
        )
    )

    # ACTION 2: Acknowledge to customer that Meena is stepping in
    send_and_log_template(
        db,
        kipps,
        order,
        template_name=f"dukaan_escalation_customer_ack_{order.language}",
        parameters={"1": order.customer_name, "2": order.order_id},
    )

    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="escalation_triggered",
            actor="escalation_engine",
            details={
                "triggers": triggers,
                "sentiment": sentiment,
                "summary": summary,
                "suggested_reply": suggested_reply,
            },
        )
    )
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="automation_paused",
            actor="escalation_engine",
            details={"reason": reason_str},
        )
    )
    db.commit()
    db.refresh(order)
    logger.info(
        "Escalated order=%s phone=%s triggers=%s",
        order.order_id,
        redact_phone(order.phone_number),
        reason_str,
    )
    return order


def resume_customer_automation(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    phone_number: str | None = None,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Resume automation for a paused customer after human seller intervention."""
    pause: CustomerPause | None = None
    if phone_number:
        norm = normalize_indian_phone(phone_number)
        pause = db.query(CustomerPause).filter_by(phone_number=norm, is_paused=True).one_or_none()
    elif order_id:
        pause = db.query(CustomerPause).filter_by(order_id=order_id, is_paused=True).one_or_none()
    else:
        pause = (
            db.query(CustomerPause)
            .filter_by(is_paused=True)
            .order_by(CustomerPause.paused_at.desc())
            .first()
        )

    if pause is None:
        return {"resumed": False, "reason": "no_paused_customer_found"}

    pause.is_paused = False
    pause.resumed_at = utcnow()

    order = (
        db.query(Order)
        .filter(Order.phone_number == pause.phone_number)
        .order_by(Order.id.desc())
        .first()
    )
    if order is not None and OrderState(order.state) == OrderState.ESCALATED:
        transition_state(db, order, OrderState.RESOLVED)
        sync_contact_to_kipps(kipps, order)

    db.add(
        AuditLog(
            order_id=order.order_id if order else pause.order_id,
            phone_number=pause.phone_number,
            action="automation_resumed",
            actor="seller",
            details={"resumed_by": "seller_command"},
        )
    )
    db.commit()
    logger.info("Resumed automation for %s", redact_phone(pause.phone_number))
    return {
        "resumed": True,
        "phone_masked": redact_phone(pause.phone_number),
        "order_id": order.order_id if order else pause.order_id,
        "state": order.state if order else None,
    }


def handle_seller_resume_message(
    db: Session,
    kipps: KippsClientProtocol,
    seller_phone: str,
    text: str,
) -> bool:
    """Handle seller WhatsApp messages starting with 'resume'."""
    cleaned = (text or "").strip()
    if not cleaned.lower().startswith("resume"):
        return False

    parts = cleaned.split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if arg.startswith("+") or (arg.isdigit() and len(arg) >= 10):
        res = resume_customer_automation(db, kipps, phone_number=arg)
    elif arg:
        res = resume_customer_automation(db, kipps, order_id=arg)
    else:
        res = resume_customer_automation(db, kipps)

    kipps.send_template(
        to=seller_phone,
        template_name="dukaan_seller_resume_ack",
        parameters={"1": res.get("order_id") or "N/A", "2": str(res.get("resumed", False))},
    )
    return True


def handle_escalation_or_return(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    text: str,
    classification: IntentResult,
    media_url: str | None,
    *,
    settings: Settings | None = None,
) -> bool:
    """Unified hook called by inbound.py to check escalation triggers & return rules."""
    seller_phone = settings.seller_phone if settings else "+919829012345"

    # 1. Always check direct escalation triggers first (angry, legal, high-value, low-conf, injection)
    triggers = detect_escalation_triggers(db, order, text, classification)
    if triggers:
        escalate_order(
            db,
            kipps,
            order,
            text=text,
            sentiment=classification.sentiment,
            triggers=triggers,
            seller_phone=seller_phone,
        )
        return True

    # 2. If intent is return or refund (or order is already RETURN_REQUESTED with a photo reply), apply rules.yaml
    if classification.intent in {"return", "refund"} or (
        OrderState(order.state) == OrderState.RETURN_REQUESTED and media_url is not None
    ):
        decision = process_return_decision(
            db,
            kipps,
            order,
            text=text,
            intent=classification.intent,
            media_url=media_url,
        )
        if decision.outcome == "escalate_to_seller":
            escalate_order(
                db,
                kipps,
                order,
                text=text,
                sentiment=classification.sentiment,
                triggers=[decision.reason],
                seller_phone=seller_phone,
            )
        return True

    return False
