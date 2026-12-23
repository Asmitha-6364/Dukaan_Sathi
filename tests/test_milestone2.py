"""Milestone 2 unit tests: RealKippsClient HTTP behavior via httpx.MockTransport."""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.kipps.bootstrap import CUSTOM_FIELDS_SPEC, TAGS_SPEC, ensure_kipps_schema
from app.kipps.client import KippsAPIError, RealKippsClient, build_kipps_client
from app.kipps.mock_client import MockKippsClient


def _make_jwt(exp_offset_seconds: int = 3600) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload_bytes = json.dumps({"exp": int(time.time()) + exp_offset_seconds}).encode()
    payload = base64.urlsafe_b64encode(payload_bytes).rstrip(b"=").decode()
    return f"{header}.{payload}.sig"


def test_build_kipps_client_switches_on_mock_flag() -> None:
    mock_client = build_kipps_client(Settings(_env_file=None, mock_kipps=True))
    assert isinstance(mock_client, MockKippsClient)

    real_client = build_kipps_client(
        Settings(_env_file=None, mock_kipps=False, kipps_email="a@b.com", kipps_password="pw")
    )
    assert isinstance(real_client, RealKippsClient)
    real_client.close()


def test_real_client_login_org_resolution_and_upsert_merge() -> None:
    requests_seen: list[tuple[str, str, dict[str, Any]]] = []
    contacts_db: dict[str, dict[str, Any]] = {}
    token = _make_jwt(3600)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else {}
        requests_seen.append((request.method, request.url.path, body))

        if request.url.path == "/api/login/":
            assert body == {"username": "meena@example.com", "password": "secret"}
            return httpx.Response(200, json={"access": token, "refresh": "ref-1"})

        assert request.headers.get("Authorization") == f"Bearer {token}"

        if request.url.path == "/tenant/organizations/":
            return httpx.Response(200, json=[{"id": "org-uuid-1", "name": "Jaipur Sarees"}])

        assert request.headers.get("X-Organization-ID") == "org-uuid-1"

        if request.url.path == "/api/v1/contacts/contacts/" and request.method == "GET":
            search = request.url.params.get("search", "")
            matches = [c for c in contacts_db.values() if search in c["phone_number"]]
            return httpx.Response(200, json={"count": len(matches), "results": matches})

        if request.url.path == "/api/v1/contacts/contacts/" and request.method == "POST":
            contact = {
                "id": "contact-uuid-1",
                "phone_number": body["phone_number"],
                "first_name": body.get("first_name"),
                "tags": [{"id": "t1", "name": t} for t in body.get("tags", [])],
                "custom_fields": body.get("custom_fields", {}),
                "source": body.get("source"),
            }
            contacts_db[contact["id"]] = contact
            return httpx.Response(201, json=body)

        if request.url.path == "/api/v1/contacts/contacts/contact-uuid-1/" and request.method == "PATCH":
            existing = contacts_db["contact-uuid-1"]
            if "tags" in body:
                existing["tags"] = [{"id": "t", "name": t} for t in body["tags"]]
            if "custom_fields" in body:
                existing["custom_fields"] = body["custom_fields"]
            return httpx.Response(200, json=body)

        if request.url.path == "/integrations/external/whatsapp/send-template/":
            return httpx.Response(200, json={"status": "queued", "id": "msg-999"})

        return httpx.Response(404, json={"detail": "Not found"})

    client = RealKippsClient(
        base_url="https://backend.kipps.ai",
        email="meena@example.com",
        password="secret",
        backoff_base=0.0,
        transport=httpx.MockTransport(handler),
    )

    try:
        # 1. Create new contact (triggers login + org lookup + search + POST + re-fetch)
        created = client.upsert_contact(
            phone_number="+919876543210",
            first_name="Priya",
            tags=["cod_high_risk"],
            custom_fields={"order_id": "ORD-501", "risk_score": 70},
        )
        assert created["id"] == "contact-uuid-1"
        assert client.org_id == "org-uuid-1"

        # 2. Update existing contact merges tags and custom fields
        updated = client.upsert_contact(
            phone_number="+919876543210",
            tags=["prepaid_converted"],
            custom_fields={"payment_mode": "PREPAID"},
        )
        assert set(updated["tags"]) == {"cod_high_risk", "prepaid_converted"}
        assert updated["custom_fields"] == {
            "order_id": "ORD-501",
            "risk_score": 70,
            "payment_mode": "PREPAID",
        }

        # 3. Send template
        res = client.send_template(
            to="+919876543210",
            template_name="dukaan_order_confirm",
            parameters={"1": "Priya", "2": "ORD-501"},
            agent_uuid="agent-uuid-1",
        )
        assert res["status"] == "queued"
    finally:
        client.close()


def test_real_client_retries_5xx_and_refreshes_on_401(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    login_count = 0
    tag_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count, tag_attempts
        if request.url.path == "/api/login/":
            login_count += 1
            return httpx.Response(200, json={"access": _make_jwt(3600), "refresh": "r"})
        if request.url.path == "/tenant/organizations/":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/contacts/tags/":
            tag_attempts += 1
            if tag_attempts == 1:
                return httpx.Response(401, json={"detail": "Token expired"})
            if tag_attempts == 2:
                return httpx.Response(503, json={"detail": "Temporary unavailable"})
            return httpx.Response(200, json=[{"id": "1", "name": "cod_high_risk"}])
        return httpx.Response(404)

    client = RealKippsClient(
        base_url="https://backend.kipps.ai",
        email="meena@example.com",
        password="secret",
        org_id="org-1",
        max_retries=3,
        backoff_base=0.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        tags = client.list_tags()
        assert len(tags) == 1
        assert login_count == 2  # initial login + 401 re-login
        assert tag_attempts == 3  # 401 -> re-login -> 503 retry -> 200

        # Ensure send_template redacts phone numbers in logs
        with pytest.raises(KippsAPIError):
            client.send_template(to="+919876543210", template_name="missing_tpl")
        assert "9876543210" not in caplog.text
    finally:
        client.close()


def test_real_client_bootstrap_idempotent() -> None:
    created_cf: list[dict[str, Any]] = []
    created_tags: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else {}
        if request.url.path == "/api/login/":
            return httpx.Response(200, json={"access": _make_jwt(3600), "refresh": "r"})
        if request.url.path == "/api/v1/contacts/custom-fields/":
            if request.method == "GET":
                return httpx.Response(200, json=created_cf)
            item = {"id": f"cf-{len(created_cf)+1}", **body}
            created_cf.append(item)
            return httpx.Response(201, json=item)
        if request.url.path == "/api/v1/contacts/tags/":
            if request.method == "GET":
                return httpx.Response(200, json=created_tags)
            item = {"id": f"tag-{len(created_tags)+1}", **body}
            created_tags.append(item)
            return httpx.Response(201, json=item)
        return httpx.Response(404)

    client = RealKippsClient(
        base_url="https://backend.kipps.ai",
        email="meena@example.com",
        password="secret",
        org_id="org-1",
        backoff_base=0.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        first = ensure_kipps_schema(client)
        assert len(first["created_fields"]) == len(CUSTOM_FIELDS_SPEC)
        assert len(first["created_tags"]) == len(TAGS_SPEC)

        second = ensure_kipps_schema(client)
        assert second["created_fields"] == []
        assert second["created_tags"] == []
        assert len(second["skipped_fields"]) == len(CUSTOM_FIELDS_SPEC)
        assert len(second["skipped_tags"]) == len(TAGS_SPEC)
    finally:
        client.close()


def test_real_client_uses_api_key_without_login() -> None:
    seen_paths: list[str] = []
    seen_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        seen_auth.append(request.headers.get("Authorization"))
        if request.url.path == "/tenant/organizations/":
            return httpx.Response(200, json=[{"id": "org-1", "name": "Demo"}])
        if request.url.path == "/api/v1/contacts/tags/":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    client = RealKippsClient(
        base_url="https://backend.kipps.ai",
        api_key="prefix12.secretvalue",
        api_key_scheme="Api-Key",
        backoff_base=0.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert client.login() == "prefix12.secretvalue"
        assert client.list_tags() == []
        assert "/api/login/" not in seen_paths
        assert all(a == "Api-Key prefix12.secretvalue" for a in seen_auth)
    finally:
        client.close()
