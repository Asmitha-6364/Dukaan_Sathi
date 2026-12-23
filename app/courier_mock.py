"""Mock courier integration: shipment creation, AWB tracking, and pre-RTO recovery."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import normalize_indian_phone, redact_phone
from app.kipps.client import KippsClientProtocol
from app.models import AuditLog, CourierShipment, Order, OrderState, utcnow
from app.state_machine import send_and_log_template, sync_contact_to_kipps, transition_state

logger = logging.getLogger(__name__)


def generate_awb(order_id: str) -> str:
    """Generate a deterministic mock AWB number for an order."""
    digest = hashlib.sha256(order_id.encode("utf-8")).hexdigest()[:6].upper()
    suffix = "".join(ch for ch in order_id.upper() if ch.isalnum())[-4:]
    return f"DS{suffix}{digest}"


def create_shipment(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
) -> CourierShipment:
    """Step 5 (ACT): Push confirmed order to mock courier, save AWB, and send tracking."""
    existing = db.query(CourierShipment).filter_by(order_id=order.order_id).one_or_none()
    if existing is not None:
        return existing

    awb = generate_awb(order.order_id)
    shipment = CourierShipment(
        awb=awb,
        order_id=order.order_id,
        status="MANIFESTED",
        attempt_count=0,
    )
    db.add(shipment)

    order.awb = awb
    order.courier_status = "MANIFESTED"
    transition_state(db, order, OrderState.SHIPPED)

    sync_contact_to_kipps(kipps, order)
    send_and_log_template(
        db,
        kipps,
        order,
        template_name=f"dukaan_order_shipped_{order.language}",
        parameters={
            "1": order.customer_name,
            "2": order.order_id,
            "3": awb,
            "4": f"https://track.dukaansaathi.in/{awb}",
        },
    )
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="shipment_dispatched",
            actor="courier_mock",
            details={"awb": awb},
        )
    )
    db.commit()
    db.refresh(shipment)
    logger.info(
        "Dispatched order=%s awb=%s phone=%s",
        order.order_id,
        awb,
        redact_phone(order.phone_number),
    )
    return shipment


def advance_shipment_status(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    new_status: str,
    *,
    failure_reason: str | None = None,
) -> Order:
    """Step 6 (MONITOR): Handle courier tracking updates and catch failures pre-RTO."""
    status_upper = new_status.strip().upper()
    shipment = db.query(CourierShipment).filter_by(order_id=order.order_id).one_or_none()
    if shipment is None:
        shipment = create_shipment(db, kipps, order)

    shipment.status = status_upper
    order.courier_status = status_upper

    if status_upper == "OUT_FOR_DELIVERY":
        transition_state(db, order, OrderState.OUT_FOR_DELIVERY)
        sync_contact_to_kipps(kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_out_for_delivery_{order.language}",
            parameters={
                "1": order.customer_name,
                "2": order.order_id,
                "3": shipment.awb,
            },
        )
    elif status_upper == "DELIVERED":
        transition_state(db, order, OrderState.DELIVERED)
        order.delivered_at = utcnow()
        sync_contact_to_kipps(kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_order_delivered_{order.language}",
            parameters={"1": order.customer_name, "2": order.order_id},
        )
    elif status_upper == "DELIVERY_FAILED":
        shipment.attempt_count += 1
        shipment.failure_reason = failure_reason or "Customer unreachable / address incomplete"
        transition_state(db, order, OrderState.DELIVERY_FAILED)
        sync_contact_to_kipps(kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_delivery_failed_{order.language}",
            parameters={
                "1": order.customer_name,
                "2": order.order_id,
                "3": shipment.failure_reason,
            },
        )
        db.add(
            AuditLog(
                order_id=order.order_id,
                phone_number=order.phone_number,
                action="delivery_failure_alerted",
                actor="courier_mock",
                details={
                    "awb": shipment.awb,
                    "reason": shipment.failure_reason,
                    "attempt_count": shipment.attempt_count,
                },
            )
        )
    elif status_upper == "RTO":
        transition_state(db, order, OrderState.RTO)
        sync_contact_to_kipps(kipps, order)
        db.add(
            AuditLog(
                order_id=order.order_id,
                phone_number=order.phone_number,
                action="order_marked_rto",
                actor="courier_mock",
                details={"awb": shipment.awb},
            )
        )

    db.commit()
    db.refresh(order)
    return order


def parse_recovery_details(text: str) -> dict[str, str | None]:
    """Extract landmark, alternate phone, and preferred delivery slot from free text."""
    alt_phone: str | None = None
    phone_match = re.search(r"(\+?91[\s\-]?[6-9]\d{9}|[6-9]\d{9})", text)
    if phone_match:
        try:
            alt_phone = normalize_indian_phone(phone_match.group(1))
        except ValueError:
            alt_phone = None

    slot: str | None = None
    lower = text.lower()
    for candidate in ("morning", "afternoon", "evening", "tomorrow", "subah", "shaam", "kal"):
        if candidate in lower:
            slot = candidate
            break

    landmark = text.strip()
    return {
        "landmark": landmark,
        "alternate_phone": alt_phone,
        "preferred_slot": slot or "next_available_slot",
    }


def apply_delivery_recovery_details(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    landmark: str,
    alternate_phone: str | None = None,
    preferred_slot: str | None = None,
) -> Order:
    """Update courier with customer recovery details and mark order RTO_AVERTED + rto_saved."""
    shipment = db.query(CourierShipment).filter_by(order_id=order.order_id).one_or_none()
    if shipment is not None:
        shipment.landmark = landmark
        if alternate_phone:
            shipment.alternate_phone = alternate_phone
        if preferred_slot:
            shipment.preferred_slot = preferred_slot
        shipment.status = "REATTEMPT_SCHEDULED"

    order.courier_status = "REATTEMPT_SCHEDULED"
    order.last_intent = "delivery_recovery"
    transition_state(db, order, OrderState.RTO_AVERTED)

    sync_contact_to_kipps(kipps, order, extra_tags=["rto_saved"])
    send_and_log_template(
        db,
        kipps,
        order,
        template_name=f"dukaan_reattempt_confirmed_{order.language}",
        parameters={
            "1": order.customer_name,
            "2": order.order_id,
            "3": preferred_slot or "tomorrow",
        },
    )
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="rto_averted",
            actor="courier_mock",
            details={
                "landmark": landmark,
                "has_alternate_phone": bool(alternate_phone),
                "preferred_slot": preferred_slot,
            },
        )
    )
    db.commit()
    db.refresh(order)
    return order
