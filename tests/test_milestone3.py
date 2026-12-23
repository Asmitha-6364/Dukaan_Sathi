"""Milestone 3 tests: webhook auth/rate-limit, risk scoring, nudge, and prepaid conversion."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.kipps.mock_client import MockKippsClient
from app.main import create_app
from app.models import AuditLog, Order, OrderState
from app.risk import HIGH_RISK_THRESHOLD, score_order_risk
from app.state_machine import (
    InvalidTransitionError,
    confirm_order,
    process_nudge_sweep,
    transition_state,
)


def _make_test_client(tmp_path: Path, *, rate_limit: int = 60) -> tuple[TestClient, MockKippsClient]:
    db_file = tmp_path / "test_m3.db"
    cfg = Settings(
        _env_file=None,
        mock_kipps=True,
        database_url=f"sqlite:///{db_file}",
        webhook_secret="super_secret_test",
        rate_limit_per_minute=rate_limit,
    )
    kipps = MockKippsClient()
    app = create_app(settings=cfg, kipps_client=kipps, start_scheduler=False)
    return TestClient(app), kipps


def test_risk_scoring_rules() -> None:
    low = score_order_risk(
        payment_mode="PREPAID",
        order_value=999,
        pincode="302003",
        is_first_time_buyer=False,
        has_prior_rto=False,
    )
    assert low.score == 0.0
    assert low.level == "LOW"

    high = score_order_risk(
        payment_mode="COD",
        order_value=3200,
        pincode="110094",
        is_first_time_buyer=True,
        has_prior_rto=False,
    )
    # 30 (COD) + 20 (>=3000) + 15 (first_time) + 15 (pincode) = 80
    assert high.score == 80.0
    assert high.score >= HIGH_RISK_THRESHOLD
    assert high.level == "HIGH"

    capped = score_order_risk(
        payment_mode="COD",
        order_value=5000,
        pincode="110094",
        is_first_time_buyer=True,
        has_prior_rto=True,
        no_reply=True,
    )
    assert capped.score == 100.0


def test_webhook_auth_hmac_phone_validation_and_rate_limit(tmp_path: Path) -> None:
    client, _ = _make_test_client(tmp_path, rate_limit=3)
    payload = {
        "order_id": "ORD-SEC-1",
        "customer_name": "Ritu Sharma",
        "phone_number": "9876543210",
        "address": "45 MI Road, Jaipur",
        "city": "Jaipur",
        "pincode": "302001",
        "item_name": "Kota Doria Saree",
        "order_value": 1800,
        "payment_mode": "COD",
    }

    # 1. Missing auth -> 401
    r1 = client.post("/orders/webhook", json=payload)
    assert r1.status_code == 401

    # 2. Valid HMAC signature -> 200
    raw = json.dumps(payload).encode("utf-8")
    sig = hmac.new(b"super_secret_test", raw, hashlib.sha256).hexdigest()
    r2 = client.post(
        "/orders/webhook",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": f"sha256={sig}",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["state"] == OrderState.AWAITING_CONFIRMATION.value

    # 3. Invalid phone number -> 422
    bad_payload = {**payload, "order_id": "ORD-SEC-2", "phone_number": "12345"}
    r3 = client.post(
        "/orders/webhook",
        json=bad_payload,
        headers={"X-Webhook-Secret": "super_secret_test"},
    )
    assert r3.status_code == 422

    # 4. 4th request within 60s exceeds rate_limit=3 -> 429
    r4 = client.post(
        "/orders/webhook",
        json=payload,
        headers={"X-Webhook-Secret": "super_secret_test"},
    )
    assert r4.status_code == 429


def test_nudge_high_risk_and_prepaid_conversion_flow(tmp_path: Path) -> None:
    client, kipps = _make_test_client(tmp_path)
    headers = {"X-Webhook-Secret": "super_secret_test"}

    # Ingest COD order
    resp = client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-B-101",
            "customer_name": "Neha Gupta",
            "phone_number": "+919829098765",
            "address": "Bapu Nagar, Jaipur",
            "city": "Jaipur",
            "pincode": "302015",
            "item_name": "Banarasi Silk Saree",
            "order_value": 2600,
            "payment_mode": "COD",
            "language": "hi",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["created"] is True
    assert data["state"] == "AWAITING_CONFIRMATION"
    assert data["risk_score"] == 55.0  # 30 COD + 10 >=1500 + 15 first_time

    # Verify Kipps contact SAVE + confirmation ACTION
    contact = kipps.find_contact_by_phone("+919829098765")
    assert contact is not None
    assert contact["custom_fields"]["order_id"] == "ORD-B-101"
    assert len(kipps.sent_templates) == 1
    assert kipps.sent_templates[0]["template_name"] == "dukaan_order_confirm_hi"

    # Simulate +4.5 hours elapsed -> 4h reminder nudge
    session_factory = client.app.state.session_factory
    with session_factory() as db:
        order = db.query(Order).filter_by(order_id="ORD-B-101").one()
        t_4h = order.created_at.replace(tzinfo=timezone.utc) + timedelta(hours=4, minutes=30)
        sweep1 = process_nudge_sweep(db, kipps, now=t_4h)
        assert sweep1["nudged"] == ["ORD-B-101"]
        assert sweep1["high_risk"] == []
        assert len(kipps.sent_templates) == 2
        assert kipps.sent_templates[1]["template_name"] == "dukaan_confirm_nudge_hi"

        # Simulate +6.5 hours elapsed -> HIGH_RISK + tag + prepaid offer link
        t_6h = order.created_at.replace(tzinfo=timezone.utc) + timedelta(hours=6, minutes=30)
        sweep2 = process_nudge_sweep(db, kipps, now=t_6h)
        assert sweep2["high_risk"] == ["ORD-B-101"]

    order_view = client.get("/orders/ORD-B-101").json()
    assert order_view["state"] == "HIGH_RISK"
    assert order_view["risk_score"] == 70.0  # +15 no_reply
    assert order_view["payment_link"].startswith("https://rzp.io/i/ds-ord-b-101-")

    contact = kipps.find_contact_by_phone("+919829098765")
    assert "cod_high_risk" in contact["tag_names"]
    assert kipps.sent_templates[2]["template_name"] == "dukaan_prepaid_offer_hi"

    # Simulate mock Razorpay payment callback -> converts to PREPAID + CONFIRMED
    pay_resp = client.post(
        "/payments/mock/callback",
        headers=headers,
        json={"order_id": "ORD-B-101", "payment_id": "pay_rzp_777", "status": "paid"},
    )
    assert pay_resp.status_code == 200
    assert pay_resp.json()["converted"] is True
    assert pay_resp.json()["state"] == "CONFIRMED"
    assert pay_resp.json()["payment_mode"] == "PREPAID"

    contact = kipps.find_contact_by_phone("+919829098765")
    assert "prepaid_converted" in contact["tag_names"]
    assert contact["custom_fields"]["payment_mode"] == "PREPAID"

    with session_factory() as db:
        actions = [a.action for a in db.query(AuditLog).filter_by(order_id="ORD-B-101").all()]
        assert "prepaid_converted" in actions


def test_invalid_transition_rejected_and_csv_sync_idempotent(tmp_path: Path) -> None:
    client, kipps = _make_test_client(tmp_path)
    csv_path = tmp_path / "orders.csv"
    csv_path.write_text(
        "order_id,customer_name,phone_number,address,city,pincode,item_name,order_value,payment_mode,language\n"
        "ORD-CSV-1,Sita Devi,9829011122,Tonk Road,Jaipur,302018,Leheriya Saree,1200,COD,hi\n",
        encoding="utf-8",
    )

    headers = {"X-Webhook-Secret": "super_secret_test"}
    s1 = client.post("/orders/sync-sheet", headers=headers, json={"source": str(csv_path)})
    assert s1.status_code == 200
    assert s1.json() == {"ingested": ["ORD-CSV-1"], "skipped": []}

    s2 = client.post("/orders/sync-sheet", headers=headers, json={"source": str(csv_path)})
    assert s2.status_code == 200
    assert s2.json() == {"ingested": [], "skipped": ["ORD-CSV-1"]}

    session_factory = client.app.state.session_factory
    with session_factory() as db:
        order = db.query(Order).filter_by(order_id="ORD-CSV-1").one()
        with pytest.raises(InvalidTransitionError):
            transition_state(db, order, OrderState.DELIVERED)
        confirm_order(db, kipps, order)
        assert order.state == OrderState.CONFIRMED.value
