"""Milestone 7 tests: Voicebot bonus and end-to-end accelerated demo script."""

from __future__ import annotations

import json
from datetime import timedelta, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.kipps.client import RealKippsClient
from app.kipps.mock_client import MockKippsClient
from app.main import create_app
from app.models import AuditLog, Order
from app.state_machine import process_nudge_sweep
from scripts.simulate_demo import run_demo


def test_voicebot_bonus_on_high_risk_cod_and_endpoint(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        mock_kipps=True,
        database_url=f"sqlite:///{tmp_path / 'm7.db'}",
        webhook_secret="m7_secret",
    )
    kipps = MockKippsClient()
    app = create_app(settings=cfg, kipps_client=kipps, start_scheduler=False)
    client = TestClient(app)
    headers = {"X-Webhook-Secret": "m7_secret"}

    client.post(
        "/orders/webhook",
        headers=headers,
        json={
            "order_id": "ORD-V-1",
            "customer_name": "Meenakshi",
            "phone_number": "+919829099901",
            "address": "Jaipur",
            "city": "Jaipur",
            "pincode": "201301",
            "item_name": "Zari Saree",
            "order_value": 2500,
            "payment_mode": "COD",
        },
    )

    with app.state.session_factory() as db:
        order = db.query(Order).filter_by(order_id="ORD-V-1").one()
        t_4h = order.created_at.replace(tzinfo=timezone.utc) + timedelta(hours=4, minutes=10)
        process_nudge_sweep(db, kipps, now=t_4h)
        t_6h = order.created_at.replace(tzinfo=timezone.utc) + timedelta(hours=6, minutes=10)
        process_nudge_sweep(db, kipps, now=t_6h)

        assert len(kipps.voice_calls) == 1
        assert kipps.voice_calls[0]["language"] == "hi"
        assert kipps.voice_calls[0]["order_id"] == "ORD-V-1"
        assert db.query(AuditLog).filter_by(action="voicebot_reconfirmation_triggered").count() == 1

    manual = client.post("/voice/reconfirm/ORD-V-1", headers=headers)
    assert manual.status_code == 200
    assert manual.json()["status"] == "initiated"


def test_real_client_voicebot_lookup_and_creation() -> None:
    created_bots: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech/voicebot/" and request.method == "GET":
            return httpx.Response(200, json=created_bots)
        if request.url.path == "/speech/voicebot-templates/":
            return httpx.Response(200, json=[{"id": "vt-1", "name": "Order Confirm"}])
        if request.url.path == "/speech/voicebot/" and request.method == "POST":
            body = json.loads(request.content.decode())
            bot = {"id": "vb-101", **body}
            created_bots.append(bot)
            return httpx.Response(201, json=bot)
        return httpx.Response(404)

    client = RealKippsClient(
        base_url="https://backend.kipps.ai",
        api_key="testkey.secret",
        org_id="org-1",
        backoff_base=0.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        res = client.trigger_voicebot_call(
            phone_number="+919829099901",
            order_id="ORD-V-2",
            customer_name="Ritu",
            order_value=2100.0,
            language="hi",
        )
        assert res["status"] == "voicebot_triggered"
        assert res["voicebot_id"] == "vb-101"
        assert res["voicebot_templates_count"] == 1
    finally:
        client.close()


def test_simulate_demo_runs_all_four_scenarios_cleanly() -> None:
    summary = run_demo()
    assert summary["contacts_synced"] == 4
    assert summary["voicebot_calls"] >= 1
    assert summary["templates_sent"] >= 10
    report = summary["report"]
    assert report["cod_to_prepaid_converted"] == 1
    assert report["rto_averted"] == 1
    assert report["escalated"] >= 1
    assert report["confirmed"] >= 2
