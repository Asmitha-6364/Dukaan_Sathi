"""Milestone 5 tests: rules.yaml return auto-approval, audit log, escalation, pause & resume."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.intents import IntentResult
from app.kipps.mock_client import MockKippsClient
from app.main import create_app
from app.models import AuditLog, CustomerPause, Order, OrderState


def _make_client(tmp_path: Path) -> tuple[TestClient, MockKippsClient]:
    cfg = Settings(
        _env_file=None,
        mock_kipps=True,
        database_url=f"sqlite:///{tmp_path / 'm5.db'}",
        webhook_secret="m5_secret",
        seller_phone="+919829012345",
    )
    kipps = MockKippsClient()
    app = create_app(settings=cfg, kipps_client=kipps, start_scheduler=False)
    return TestClient(app), kipps


def _create_delivered_order(
    client: TestClient, kipps: MockKippsClient, *, order_id: str, phone: str, value: float
) -> None:
    headers = {"X-Webhook-Secret": "m5_secret"}
    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": order_id,
            "customer_name": "Meera Nair",
            "phone_number": phone,
            "address": "C-Scheme, Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Cotton Printed Saree",
            "order_value": value,
            "payment_mode": "PREPAID",
        },
    )
    kipps.simulate_inbound_reply(phone, "1 confirm", message_id=f"confirm-{order_id}")
    client.post("/inbound/poll", headers=headers)
    client.post(
        "/courier/event",
        headers=headers,
        json={"order_id": order_id, "status": "DELIVERED"},
    )


def test_return_under_1000_requests_photo_then_auto_approves_with_audit(tmp_path: Path) -> None:
    client, kipps = _make_client(tmp_path)
    headers = {"X-Webhook-Secret": "m5_secret"}
    phone = "+919829044401"
    _create_delivered_order(client, kipps, order_id="ORD-RET-1", phone=phone, value=850.0)

    # Step 1: Return without photo -> asks for photo
    kipps.simulate_inbound_reply(
        phone,
        "The saree arrived damaged and torn, please replace",
        message_id="ret-msg-1",
    )
    p1 = client.post("/inbound/poll", headers=headers).json()
    assert p1["results"][0]["state"] == OrderState.RETURN_REQUESTED.value
    assert kipps.sent_templates[-1]["template_name"] == "dukaan_return_photo_request_en"

    # Step 2: Customer sends photo -> auto-approved replacement under Rs 1000
    kipps.simulate_inbound_reply(
        phone,
        "Here is the photo https://cdn.example.com/damaged-saree.jpg",
        media_url="https://cdn.example.com/damaged-saree.jpg",
        message_id="ret-msg-2",
    )
    p2 = client.post("/inbound/poll", headers=headers).json()
    assert p2["results"][0]["state"] == OrderState.RESOLVED.value
    assert kipps.sent_templates[-1]["template_name"] == "dukaan_return_approved_en"

    with client.app.state.session_factory() as db:
        actions = [a.action for a in db.query(AuditLog).filter_by(order_id="ORD-RET-1").all()]
        assert "return_photo_requested" in actions
        assert "return_auto_approved" in actions


def test_angry_customer_escalation_pauses_automation_until_seller_resumes(tmp_path: Path) -> None:
    client, kipps = _make_client(tmp_path)
    headers = {"X-Webhook-Secret": "m5_secret"}
    phone = "+919829055501"
    _create_delivered_order(client, kipps, order_id="ORD-C-1", phone=phone, value=2400.0)

    # Angry + legal threat + damaged item with photo -> triggers immediate escalation
    kipps.simulate_inbound_reply(
        phone,
        "This saree is damaged and worst quality!! I will file a consumer court case!",
        media_url="https://cdn.example.com/torn.jpg",
        message_id="esc-msg-1",
    )
    res = client.post("/inbound/poll", headers=headers).json()
    assert res["results"][0]["state"] == OrderState.ESCALATED.value

    # Verify Kipps contact tagged `escalated`
    contact = kipps.find_contact_by_phone(phone)
    assert "escalated" in contact["tag_names"]

    # Verify seller received WhatsApp alert with summary + suggested reply
    seller_msgs = [m for m in kipps.sent_templates if m["to"] == "+919829012345"]
    assert len(seller_msgs) == 1
    assert seller_msgs[0]["template_name"] == "dukaan_seller_escalation"
    assert "ORD-C-1" in seller_msgs[0]["parameters"]["1"]
    assert "angry" in seller_msgs[0]["parameters"]["2"]
    assert "Meena" in seller_msgs[0]["parameters"]["4"]

    # Verify CustomerPause active
    with client.app.state.session_factory() as db:
        pause = db.query(CustomerPause).filter_by(phone_number=phone).one()
        assert pause.is_paused is True

    # Subsequent customer message while paused must NOT trigger automated replies
    sent_count_before = len(kipps.sent_templates)
    kipps.simulate_inbound_reply(phone, "Hello anyone there?", message_id="esc-msg-2")
    paused_poll = client.post("/inbound/poll", headers=headers).json()
    assert paused_poll["results"][0]["status"] == "paused_human_in_control"
    assert len(kipps.sent_templates) == sent_count_before

    # Seller sends "resume ORD-C-1" via WhatsApp -> unpauses and resolves
    kipps.simulate_inbound_reply("+919829012345", "resume ORD-C-1", message_id="seller-res-1")
    resume_poll = client.post("/inbound/poll", headers=headers).json()
    assert resume_poll["results"][0]["status"] == "seller_command_handled"

    with client.app.state.session_factory() as db:
        pause = db.query(CustomerPause).filter_by(phone_number=phone).one()
        assert pause.is_paused is False
        order = db.query(Order).filter_by(order_id="ORD-C-1").one()
        assert order.state == OrderState.RESOLVED.value
        actions = [a.action for a in db.query(AuditLog).filter_by(order_id="ORD-C-1").all()]
        assert "escalation_triggered" in actions
        assert "automation_paused" in actions
        assert "automation_resumed" in actions


def test_repeated_delivery_failure_and_low_confidence_triggers_escalation(tmp_path: Path) -> None:
    client, kipps = _make_client(tmp_path)
    headers = {"X-Webhook-Secret": "m5_secret"}
    phone = "+919829066601"

    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-ESC-2",
            "customer_name": "Rekha Das",
            "phone_number": phone,
            "address": "MI Road, Jaipur",
            "city": "Jaipur",
            "pincode": "302001",
            "item_name": "Patola Saree",
            "order_value": 1500,
            "payment_mode": "COD",
        },
    )
    kipps.simulate_inbound_reply(phone, "1 confirm", message_id="c-esc-2")
    client.post("/inbound/poll", headers=headers)

    # Two consecutive delivery failures
    client.post(
        "/courier/event",
        headers=headers,
        json={"order_id": "ORD-ESC-2", "status": "DELIVERY_FAILED", "failure_reason": "Door locked"},
    )
    client.post(
        "/courier/event",
        headers=headers,
        json={"order_id": "ORD-ESC-2", "status": "DELIVERY_FAILED", "failure_reason": "Phone off"},
    )

    from app.escalation import detect_escalation_triggers

    with client.app.state.session_factory() as db:
        order = db.query(Order).filter_by(order_id="ORD-ESC-2").one()
        triggers = detect_escalation_triggers(
            db,
            order,
            "ambiguous unclear note",
            IntentResult(intent="other", confidence=0.30, sentiment="neutral", language="en"),
        )
        assert "low_confidence_0.30" in triggers
        assert "repeated_delivery_failures_2" in triggers
