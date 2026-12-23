"""Isolated inbound WhatsApp reply poller and message router.

Polls Kipps /integrations/whatsapp-conversation-by-number/ idempotently so a
direct inbound webhook can replace this module without changing downstream logic.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.config import Settings, normalize_indian_phone, redact_phone
from app.courier_mock import (
    apply_delivery_recovery_details,
    create_shipment,
    parse_recovery_details,
)
from app.intents import IntentResult, classify_message
from app.kipps.client import KippsClientProtocol
from app.models import MessageLog, Order, OrderState, ProcessedMessage
from app.state_machine import (
    cancel_order,
    confirm_order,
    handle_positive_feedback,
    is_customer_paused,
    send_and_log_template,
    sync_contact_to_kipps,
    update_order_address,
)

logger = logging.getLogger(__name__)

# Optional hooks populated in Milestone 5 (returns/escalation/resume)
SellerResumeHook = Callable[[Session, KippsClientProtocol, str, str], bool]
EscalationOrReturnHook = Callable[[Session, KippsClientProtocol, Order, str, IntentResult, str | None], bool]


def _make_message_key(phone: str, msg: dict[str, Any]) -> str:
    msg_id = msg.get("id") or msg.get("message_id")
    if msg_id:
        return f"{phone}:{msg_id}"
    raw = f"{phone}|{msg.get('timestamp', '')}|{msg.get('text', '')}|{msg.get('media_url', '')}"
    return f"{phone}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _extract_inbound_messages(convo_response: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Normalize Kipps conversation response entries into (phone, msg_dict) pairs."""
    items = convo_response.get("results") or convo_response.get("conversations") or []
    extracted: list[tuple[str, dict[str, Any]]] = []
    for thread in items:
        if not isinstance(thread, dict):
            continue
        raw_phone = (
            thread.get("phone_number")
            or thread.get("phone")
            or thread.get("customer_number")
            or ""
        )
        if not raw_phone:
            continue
        try:
            phone = normalize_indian_phone(str(raw_phone))
        except ValueError:
            continue

        messages = thread.get("messages") or thread.get("conversation") or []
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role") or msg.get("sender") or "").lower()
            if role in {"user", "customer", "inbound"}:
                extracted.append((phone, msg))
    return extracted


def handle_inbound_message(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    phone_number: str,
    text: str,
    message_key: str,
    media_url: str | None = None,
    settings: Settings | None = None,
    seller_resume_hook: SellerResumeHook | None = None,
    return_or_escalation_hook: EscalationOrReturnHook | None = None,
) -> dict[str, Any]:
    """Process one inbound WhatsApp message idempotently and route by intent."""
    if db.query(ProcessedMessage).filter_by(message_key=message_key).one_or_none() is not None:
        return {"status": "duplicate_skipped", "message_key": message_key}

    phone = normalize_indian_phone(phone_number)
    db.add(ProcessedMessage(message_key=message_key, phone_number=phone))

    # Seller "resume" command support
    if seller_resume_hook is None:
        from app.escalation import handle_seller_resume_message

        seller_resume_hook = handle_seller_resume_message

    if settings and phone == settings.seller_phone and seller_resume_hook is not None:
        if seller_resume_hook(db, kipps, phone, text):
            db.commit()
            return {"status": "seller_command_handled", "phone_masked": redact_phone(phone)}

    # Locate most recent active order for this customer
    order = (
        db.query(Order)
        .filter(Order.phone_number == phone)
        .order_by(Order.id.desc())
        .first()
    )

    classification = classify_message(
        text,
        settings=settings,
        order_state=order.state if order else "",
    )

    db.add(
        MessageLog(
            order_id=order.order_id if order else None,
            phone_number=phone,
            direction="inbound",
            channel="whatsapp_agent",
            content=text,
            intent=classification.intent,
            sentiment=classification.sentiment,
            language=classification.language,
            kipps_message_id=message_key,
        )
    )

    if order is None:
        db.commit()
        return {
            "status": "no_order_found",
            "intent": classification.intent,
            "language": classification.language,
        }

    # Update customer's detected language & last_intent on order + Kipps Contact
    order.language = classification.language
    order.last_intent = classification.intent
    sync_contact_to_kipps(kipps, order)

    # Human-in-control pause guard: suppress automated responses/actions while paused
    if is_customer_paused(db, phone):
        logger.info(
            "Automation paused for %s; logged inbound message without auto-reply",
            redact_phone(phone),
        )
        db.commit()
        return {
            "status": "paused_human_in_control",
            "order_id": order.order_id,
            "intent": classification.intent,
        }

    # Allow Milestone 5 escalation/returns hook to intercept first
    if return_or_escalation_hook is None:
        from app.escalation import handle_escalation_or_return

        def _default_hook(s, k, o, t, c, m):
            return handle_escalation_or_return(s, k, o, t, c, m, settings=settings)

        return_or_escalation_hook = _default_hook

    if return_or_escalation_hook is not None:
        if return_or_escalation_hook(db, kipps, order, text, classification, media_url):
            return {
                "status": "handled_by_escalation_or_returns",
                "order_id": order.order_id,
                "state": order.state,
                "intent": classification.intent,
            }

    state = OrderState(order.state)
    intent = classification.intent

    if intent == "confirm" and state in {OrderState.AWAITING_CONFIRMATION, OrderState.HIGH_RISK}:
        confirm_order(db, kipps, order, intent="confirm")
        create_shipment(db, kipps, order)
    elif intent == "cancel" and state in {
        OrderState.NEW,
        OrderState.AWAITING_CONFIRMATION,
        OrderState.ADDRESS_CHANGE,
        OrderState.HIGH_RISK,
        OrderState.CONFIRMED,
    }:
        cancel_order(db, kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_order_cancelled_{order.language}",
            parameters={"1": order.customer_name, "2": order.order_id},
        )
        db.commit()
    elif intent == "change_address" and state in {
        OrderState.AWAITING_CONFIRMATION,
        OrderState.ADDRESS_CHANGE,
        OrderState.HIGH_RISK,
    }:
        new_addr = text.split(":", 1)[1].strip() if ":" in text else None
        update_order_address(db, kipps, order, new_address=new_addr)
        if new_addr:
            create_shipment(db, kipps, order)
        else:
            send_and_log_template(
                db,
                kipps,
                order,
                template_name=f"dukaan_ask_new_address_{order.language}",
                parameters={"1": order.customer_name, "2": order.order_id},
            )
            db.commit()
    elif state == OrderState.ADDRESS_CHANGE and len(text.strip()) >= 8:
        update_order_address(db, kipps, order, new_address=text.strip())
        create_shipment(db, kipps, order)
    elif (intent == "delivery_recovery" or state == OrderState.DELIVERY_FAILED) and state == OrderState.DELIVERY_FAILED:
        details = parse_recovery_details(text)
        apply_delivery_recovery_details(
            db,
            kipps,
            order,
            landmark=details["landmark"] or text,
            alternate_phone=details["alternate_phone"],
            preferred_slot=details["preferred_slot"],
        )
    elif intent == "feedback_positive" and state == OrderState.DELIVERED:
        rating_m = re.search(r"\b([4-5])\b", text)
        score = int(rating_m.group(1)) if rating_m else 5
        handle_positive_feedback(db, kipps, order, score=score)
    elif intent == "feedback_negative" and state == OrderState.DELIVERED:
        from app.escalation import escalate_order

        rating_m = re.search(r"\b([1-3])\b", text)
        order.feedback_score = int(rating_m.group(1)) if rating_m else 2
        seller_phone = settings.seller_phone if settings else "+919829012345"
        escalate_order(
            db,
            kipps,
            order,
            text=text,
            sentiment=classification.sentiment,
            triggers=["negative_post_delivery_feedback"],
            seller_phone=seller_phone,
        )
    elif intent == "where_is_order":
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_order_status_{order.language}",
            parameters={
                "1": order.customer_name,
                "2": order.order_id,
                "3": order.state,
                "4": order.awb or "Pending dispatch",
            },
        )
        db.commit()
    else:
        db.commit()

    return {
        "status": "processed",
        "order_id": order.order_id,
        "state": order.state,
        "intent": classification.intent,
        "sentiment": classification.sentiment,
        "language": classification.language,
    }


def poll_inbound_replies(
    db: Session,
    kipps: KippsClientProtocol,
    *,
    settings: Settings | None = None,
    seller_resume_hook: SellerResumeHook | None = None,
    return_or_escalation_hook: EscalationOrReturnHook | None = None,
) -> list[dict[str, Any]]:
    """Poll Kipps for recent customer WhatsApp replies and process each idempotently."""
    convo_response = kipps.get_conversations_by_number(has_user_replied=True, page=1, page_size=50)
    results: list[dict[str, Any]] = []
    for phone, msg in _extract_inbound_messages(convo_response):
        text = str(msg.get("text") or msg.get("body") or msg.get("content") or "").strip()
        if not text:
            continue
        media_url = msg.get("media_url") or msg.get("image_url")
        msg_key = _make_message_key(phone, msg)
        outcome = handle_inbound_message(
            db,
            kipps,
            phone_number=phone,
            text=text,
            message_key=msg_key,
            media_url=media_url,
            settings=settings,
            seller_resume_hook=seller_resume_hook,
            return_or_escalation_hook=return_or_escalation_hook,
        )
        if outcome.get("status") != "duplicate_skipped":
            results.append(outcome)
    return results
