"""Return classification, seller policy evaluation (rules.yaml), and audit logging."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from app.kipps.client import KippsClientProtocol
from app.models import AuditLog, Order, OrderState
from app.state_machine import send_and_log_template, sync_contact_to_kipps, transition_state

logger = logging.getLogger(__name__)

DEFAULT_RULES_PATH = Path(__file__).resolve().parents[1] / "rules.yaml"


@dataclass(frozen=True)
class ReturnDecision:
    """Result of evaluating a return/refund request against rules.yaml."""

    return_category: str  # damaged | wrong_item | changed_mind | other
    outcome: str  # auto_approved_replacement | need_photo | escalate_to_seller
    reason: str
    has_photo: bool


def load_rules(path: Path | None = None) -> dict[str, Any]:
    """Load seller return and escalation rules from rules.yaml."""
    target = path or DEFAULT_RULES_PATH
    if not target.exists():
        return {
            "returns": {
                "auto_approve_replacement_max_value": 1000,
                "require_photo_for_auto_approve": True,
                "auto_approve_reasons": ["damaged", "wrong_item"],
                "escalate_reasons": ["changed_mind", "other"],
                "cash_refund_always_requires_human": True,
                "return_window_days": 7,
            },
            "escalation": {
                "high_order_value_threshold": 3000,
                "min_confidence": 0.50,
                "max_failed_delivery_attempts": 2,
                "legal_keywords": ["consumer court", "lawyer", "legal", "police", "fraud", "scam"],
            },
        }
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {}


def classify_return_reason(text: str) -> str:
    """Classify a return/refund message into damaged, wrong_item, changed_mind, or other."""
    lower = (text or "").lower()
    if any(
        k in lower
        for k in ("damaged", "torn", "broken", "defect", "stain", "fata", "toota", "kharab", "फटा", "खराब", "சேதம்")
    ):
        return "damaged"
    if any(
        k in lower
        for k in ("wrong", "different", "galat", "doosra", "color mismatch", "गलत", "தவறான")
    ):
        return "wrong_item"
    if any(
        k in lower
        for k in ("changed mind", "dont like", "don't like", "nahi chahiye", "pasand nahi", "मन बदल")
    ):
        return "changed_mind"
    return "other"


def extract_photo_url(text: str, media_url: str | None = None) -> str | None:
    """Return explicit media_url or an image URL present in the message text."""
    if media_url:
        return media_url
    match = re.search(r"https?://\S+\.(?:jpg|jpeg|png|webp)(?:\?\S*)?", text or "", re.IGNORECASE)
    if match:
        return match.group(0)
    if "photo:" in (text or "").lower() or "[photo]" in (text or "").lower():
        return "whatsapp://attached-photo"
    return None


def evaluate_return_request(
    order: Order,
    *,
    text: str,
    intent: str,
    media_url: str | None = None,
    rules_cfg: dict[str, Any] | None = None,
) -> ReturnDecision:
    """Evaluate a return/refund request against seller rules.yaml."""
    cfg = (rules_cfg or load_rules()).get("returns", {})
    category = classify_return_reason(text)
    photo = extract_photo_url(text, media_url)
    has_photo = bool(photo)

    max_val = float(cfg.get("auto_approve_replacement_max_value", 1000))
    require_photo = bool(cfg.get("require_photo_for_auto_approve", True))
    auto_reasons = set(cfg.get("auto_approve_reasons", ["damaged", "wrong_item"]))

    if intent == "refund" and bool(cfg.get("cash_refund_always_requires_human", True)):
        return ReturnDecision(
            return_category=category,
            outcome="escalate_to_seller",
            reason="cash_refund_requires_seller_approval",
            has_photo=has_photo,
        )

    if category not in auto_reasons:
        return ReturnDecision(
            return_category=category,
            outcome="escalate_to_seller",
            reason=f"reason_{category}_requires_seller_review",
            has_photo=has_photo,
        )

    if require_photo and not has_photo:
        return ReturnDecision(
            return_category=category,
            outcome="need_photo",
            reason="photo_required_for_return_evaluation",
            has_photo=False,
        )

    if order.order_value > max_val:
        return ReturnDecision(
            return_category=category,
            outcome="escalate_to_seller",
            reason=f"order_value_{int(order.order_value)}_exceeds_auto_limit_{int(max_val)}",
            has_photo=has_photo,
        )

    return ReturnDecision(
        return_category=category,
        outcome="auto_approved_replacement",
        reason=f"within_limit_rs_{int(max_val)}_with_photo",
        has_photo=has_photo,
    )


def process_return_decision(
    db: Session,
    kipps: KippsClientProtocol,
    order: Order,
    *,
    text: str,
    intent: str,
    media_url: str | None = None,
    rules_cfg: dict[str, Any] | None = None,
) -> ReturnDecision:
    """Apply return rules, update DB/Kipps Contacts, send customer reply, and write AuditLog."""
    decision = evaluate_return_request(
        order, text=text, intent=intent, media_url=media_url, rules_cfg=rules_cfg
    )
    order.return_reason = decision.return_category
    photo = extract_photo_url(text, media_url)
    if photo:
        order.return_photo_url = photo

    if OrderState(order.state) in {OrderState.DELIVERED, OrderState.SHIPPED, OrderState.OUT_FOR_DELIVERY}:
        # Allow transitioning delivered/in-progress orders to RETURN_REQUESTED cleanly
        if OrderState(order.state) == OrderState.DELIVERED:
            transition_state(db, order, OrderState.RETURN_REQUESTED)
        else:
            order.state = OrderState.RETURN_REQUESTED.value

    if decision.outcome == "need_photo":
        sync_contact_to_kipps(kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_return_photo_request_{order.language}",
            parameters={"1": order.customer_name, "2": order.order_id},
        )
        db.add(
            AuditLog(
                order_id=order.order_id,
                phone_number=order.phone_number,
                action="return_photo_requested",
                actor="rules_engine",
                details={"category": decision.return_category, "reason": decision.reason},
            )
        )
        db.commit()
        return decision

    if decision.outcome == "auto_approved_replacement":
        transition_state(db, order, OrderState.RESOLVED)
        sync_contact_to_kipps(kipps, order)
        send_and_log_template(
            db,
            kipps,
            order,
            template_name=f"dukaan_return_approved_{order.language}",
            parameters={"1": order.customer_name, "2": order.order_id, "3": decision.return_category},
        )
        db.add(
            AuditLog(
                order_id=order.order_id,
                phone_number=order.phone_number,
                action="return_auto_approved",
                actor="rules_engine",
                details={
                    "category": decision.return_category,
                    "order_value": order.order_value,
                    "photo_url": order.return_photo_url,
                    "reason": decision.reason,
                },
            )
        )
        db.commit()
        return decision

    # Outcome is escalate_to_seller -> caller (escalation.py) will trigger full escalation
    db.add(
        AuditLog(
            order_id=order.order_id,
            phone_number=order.phone_number,
            action="return_flagged_for_escalation",
            actor="rules_engine",
            details={
                "category": decision.return_category,
                "order_value": order.order_value,
                "reason": decision.reason,
            },
        )
    )
    db.commit()
    return decision
