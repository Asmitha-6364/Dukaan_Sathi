"""Milestone 1 unit tests: config, phone validation, DB models, and MockKippsClient."""

from __future__ import annotations

import pytest

from app.config import (
    Settings,
    normalize_indian_phone,
    redact_phone,
    redact_phones_in_text,
)
from app.kipps.bootstrap import CUSTOM_FIELDS_SPEC, TAGS_SPEC, ensure_kipps_schema
from app.kipps.client import KippsClientProtocol
from app.kipps.mock_client import MockKippsClient
from app.models import (
    AuditLog,
    CourierShipment,
    CustomerPause,
    MessageLog,
    Order,
    OrderState,
    ProcessedMessage,
    create_db_engine,
    create_session_factory,
    init_db,
)


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.mock_kipps is True
    assert settings.kipps_base_url == "https://backend.kipps.ai"
    assert settings.seller_name == "Meena"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+919876543210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("9876543210", "+919876543210"),
        ("+91 98765-43210", "+919876543210"),
    ],
)
def test_normalize_indian_phone_valid(raw: str, expected: str) -> None:
    assert normalize_indian_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "12345", "+14155552671", "5123456789", "+911234567890", "not-a-phone"],
)
def test_normalize_indian_phone_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_indian_phone(raw)


def test_phone_redaction() -> None:
    redacted = redact_phone("+919876543210")
    assert redacted.startswith("+91")
    assert redacted.endswith("3210")
    assert "987654" not in redacted

    msg = "Sending WhatsApp to +919876543210 for order ORD-101"
    masked_msg = redact_phones_in_text(msg)
    assert "987654" not in masked_msg
    assert "3210" in masked_msg


def test_all_15_order_states_present() -> None:
    expected = {
        "NEW",
        "AWAITING_CONFIRMATION",
        "CONFIRMED",
        "ADDRESS_CHANGE",
        "CANCELLED",
        "HIGH_RISK",
        "SHIPPED",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
        "DELIVERY_FAILED",
        "RTO_AVERTED",
        "RTO",
        "RETURN_REQUESTED",
        "RESOLVED",
        "ESCALATED",
    }
    assert {s.value for s in OrderState} == expected


def test_sqlite_models_roundtrip() -> None:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        order = Order(
            order_id="ORD-1001",
            customer_name="Ananya Verma",
            phone_number="+919876543210",
            address="12 Johari Bazar, Jaipur",
            city="Jaipur",
            pincode="302003",
            item_name="Bandhani Silk Saree",
            order_value=2499.0,
            payment_mode="COD",
            state=OrderState.NEW.value,
        )
        db.add(order)
        db.add(
            MessageLog(
                order_id="ORD-1001",
                phone_number="+919876543210",
                direction="outbound",
                channel="whatsapp_template",
                template_name="dukaan_order_confirm",
                content="Confirm order ORD-1001",
            )
        )
        db.add(
            AuditLog(
                order_id="ORD-1001",
                phone_number="+919876543210",
                action="order_ingested",
                actor="webhook",
                details={"source": "shopify_mock"},
            )
        )
        db.add(CustomerPause(phone_number="+919876543210", is_paused=False, order_id="ORD-1001"))
        db.add(ProcessedMessage(message_key="msg-001", phone_number="+919876543210"))
        db.add(CourierShipment(awb="AWB-777", order_id="ORD-1001", status="MANIFESTED"))
        db.commit()

        loaded = db.query(Order).filter_by(order_id="ORD-1001").one()
        assert loaded.state == "NEW"
        assert loaded.order_value == 2499.0
        assert db.query(MessageLog).count() == 1
        assert db.query(AuditLog).count() == 1
        assert db.query(CustomerPause).count() == 1
        assert db.query(ProcessedMessage).count() == 1
        assert db.query(CourierShipment).count() == 1


def test_mock_kipps_client_protocol_and_bootstrap_idempotency() -> None:
    client = MockKippsClient()
    assert isinstance(client, KippsClientProtocol)
    assert client.login() == "mock-jwt-access-token"

    first = ensure_kipps_schema(client)
    assert len(first["created_fields"]) == len(CUSTOM_FIELDS_SPEC)
    assert len(first["created_tags"]) == len(TAGS_SPEC)
    assert first["skipped_fields"] == []
    assert first["skipped_tags"] == []

    second = ensure_kipps_schema(client)
    assert second["created_fields"] == []
    assert second["created_tags"] == []
    assert len(second["skipped_fields"]) == len(CUSTOM_FIELDS_SPEC)
    assert len(second["skipped_tags"]) == len(TAGS_SPEC)


def test_mock_kipps_upsert_and_messaging() -> None:
    client = MockKippsClient()
    created = client.upsert_contact(
        phone_number="+919876543210",
        first_name="Kavita",
        tags=["cod_high_risk"],
        custom_fields={"order_id": "ORD-2001", "risk_score": 75},
    )
    assert created["phone_number"] == "+919876543210"
    assert created["custom_fields"]["order_id"] == "ORD-2001"

    updated = client.upsert_contact(
        phone_number="+919876543210",
        tags=["prepaid_converted"],
        custom_fields={"payment_mode": "PREPAID"},
    )
    assert updated["id"] == created["id"]
    assert updated["custom_fields"]["order_id"] == "ORD-2001"
    assert updated["custom_fields"]["payment_mode"] == "PREPAID"
    assert set(updated["tag_names"]) == {"cod_high_risk", "prepaid_converted"}

    send_res = client.send_template(
        to="+919876543210",
        template_name="dukaan_order_confirm",
        parameters={"1": "Kavita", "2": "ORD-2001"},
    )
    assert send_res["status"] == "sent"
    assert len(send_res["message_ids"]) == 1

    client.simulate_inbound_reply("+919876543210", "1 confirm")
    convos = client.get_conversations_by_number(search="+919876543210", has_user_replied=True)
    assert convos["count"] == 1
    assert len(convos["results"][0]["messages"]) == 2

    # Ensure raw phone digits are redacted in request_log
    for entry in client.request_log:
        assert "9876543210" not in str(entry)
