"""Milestone 6 tests: language packs, 7-day feedback re-engagement, and weekly report."""

from __future__ import annotations

from datetime import timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, load_locale, render_localized
from app.kipps.mock_client import MockKippsClient
from app.main import create_app
from app.models import AuditLog, Order, OrderState
from app.state_machine import process_feedback_sweep


def _make_client(tmp_path: Path) -> tuple[TestClient, MockKippsClient]:
    cfg = Settings(
        _env_file=None,
        mock_kipps=True,
        database_url=f"sqlite:///{tmp_path / 'm6.db'}",
        webhook_secret="m6_secret",
        seller_phone="+919829012345",
    )
    kipps = MockKippsClient()
    app = create_app(settings=cfg, kipps_client=kipps, start_scheduler=False)
    return TestClient(app), kipps


def test_all_four_language_packs_load_and_render() -> None:
    expected_keys = {
        "order_confirm",
        "confirm_nudge",
        "prepaid_offer",
        "prepaid_confirmed",
        "order_shipped",
        "out_for_delivery",
        "delivery_failed",
        "reattempt_confirmed",
        "order_status",
        "order_cancelled",
        "ask_new_address",
        "return_photo_request",
        "return_approved",
        "escalation_customer_ack",
        "feedback_request",
        "reorder_offer",
    }
    for lang in ("en", "hi", "hinglish", "ta"):
        bundle = load_locale(lang)
        assert expected_keys.issubset(bundle.keys()), f"Missing keys in {lang}.yaml"
        rendered = render_localized(lang, "feedback_request", customer_name="Asha", order_id="ORD-1")
        assert "ORD-1" in rendered


def test_7_day_feedback_positive_reorder_and_negative_escalation(tmp_path: Path) -> None:
    client, kipps = _make_client(tmp_path)
    headers = {"X-Webhook-Secret": "m6_secret"}

    # Order 1: Positive feedback -> feedback_positive tag + reorder link
    p1 = "+919829077701"
    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-FB-1",
            "customer_name": "Divya Rao",
            "phone_number": p1,
            "address": "Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Kanjivaram Saree",
            "order_value": 2500,
            "payment_mode": "COD",
            "language": "ta",
        },
    )
    kipps.simulate_inbound_reply(p1, "1 confirm", message_id="fb1-c")
    client.post("/inbound/poll", headers=headers)
    client.post("/courier/event", headers=headers, json={"order_id": "ORD-FB-1", "status": "DELIVERED"})

    # Order 2: Negative feedback -> escalation to seller
    p2 = "+919829077702"
    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-FB-2",
            "customer_name": "Kiran Bedi",
            "phone_number": p2,
            "address": "Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Georgette Saree",
            "order_value": 1600,
            "payment_mode": "COD",
            "language": "en",
        },
    )
    kipps.simulate_inbound_reply(p2, "1 confirm", message_id="fb2-c")
    client.post("/inbound/poll", headers=headers)
    client.post("/courier/event", headers=headers, json={"order_id": "ORD-FB-2", "status": "DELIVERED"})

    # Fast-forward 7 days and run feedback sweep
    with client.app.state.session_factory() as db:
        o1 = db.query(Order).filter_by(order_id="ORD-FB-1").one()
        assert process_feedback_sweep(db, kipps, now=o1.delivered_at.replace(tzinfo=timezone.utc) + timedelta(days=2)) == []
        sent = process_feedback_sweep(db, kipps, now=o1.delivered_at.replace(tzinfo=timezone.utc) + timedelta(days=7, hours=1))
        assert set(sent) == {"ORD-FB-1", "ORD-FB-2"}

    # Positive 5-star reply on ORD-FB-1
    kipps.simulate_inbound_reply(p1, "5 சூப்பர்", message_id="fb1-reply")
    # Negative 2-star reply on ORD-FB-2
    kipps.simulate_inbound_reply(p2, "2 bad fabric", message_id="fb2-reply")
    client.post("/inbound/poll", headers=headers)

    c1 = kipps.find_contact_by_phone(p1)
    assert "feedback_positive" in c1["tag_names"]
    assert client.get("/orders/ORD-FB-1").json()["state"] == OrderState.RESOLVED.value
    assert any(m["template_name"] == "dukaan_reorder_offer_ta" for m in kipps.sent_templates)

    c2 = kipps.find_contact_by_phone(p2)
    assert "escalated" in c2["tag_names"]
    assert client.get("/orders/ORD-FB-2").json()["state"] == OrderState.ESCALATED.value


def test_weekly_report_metrics_aggregation_and_delivery(tmp_path: Path) -> None:
    client, kipps = _make_client(tmp_path)
    headers = {"X-Webhook-Secret": "m6_secret"}

    # Create 1 prepaid-converted order and 1 RTO-averted order
    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-W-1",
            "customer_name": "Anjali Sen",
            "phone_number": "+919829088801",
            "address": "Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Bandhani Saree",
            "order_value": 2000,
            "payment_mode": "COD",
        },
    )
    client.post(
        "/payments/mock/callback",
        headers=headers,
        json={"order_id": "ORD-W-1", "payment_id": "pay_w1", "status": "paid"},
    )

    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-W-2",
            "customer_name": "Bhavna Roy",
            "phone_number": "+919829088802",
            "address": "Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Leheriya Saree",
            "order_value": 1500,
            "payment_mode": "COD",
        },
    )
    kipps.simulate_inbound_reply("+919829088802", "1 confirm", message_id="w2-c")
    client.post("/inbound/poll", headers=headers)
    client.post(
        "/courier/event",
        headers=headers,
        json={"order_id": "ORD-W-2", "status": "DELIVERY_FAILED", "failure_reason": "Address"},
    )
    kipps.simulate_inbound_reply(
        "+919829088802", "Near Clock Tower, evening", message_id="w2-rec"
    )
    client.post("/inbound/poll", headers=headers)

    report = client.post("/reports/weekly", headers=headers).json()
    assert report["confirmed"] == 2
    assert report["cod_to_prepaid_converted"] == 1
    assert report["rto_averted"] == 1
    assert report["estimated_money_saved_inr"] == 1650.0  # 1500 order + 150 shipping
    assert report["auto_resolved"] >= 3

    seller_reports = [m for m in kipps.sent_templates if m["template_name"] == "dukaan_weekly_report"]
    assert len(seller_reports) == 1
    assert seller_reports[0]["to"] == "+919829012345"

    with client.app.state.session_factory() as db:
        assert db.query(AuditLog).filter_by(action="weekly_report_sent").count() == 1
