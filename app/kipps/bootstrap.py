"""Idempotent Kipps Contacts schema bootstrapper (custom fields and tags)."""

from __future__ import annotations

from typing import Any

from app.kipps.client import KippsClientProtocol

CUSTOM_FIELDS_SPEC: list[dict[str, Any]] = [
    {"name": "order_id", "type": "text", "options": None},
    {"name": "order_value", "type": "number", "options": None},
    {"name": "payment_mode", "type": "text", "options": None},
    {"name": "risk_score", "type": "number", "options": None},
    {"name": "order_status", "type": "text", "options": None},
    {"name": "awb", "type": "text", "options": None},
    {"name": "language", "type": "text", "options": None},
    {"name": "last_intent", "type": "text", "options": None},
]

TAGS_SPEC: list[str] = [
    "cod_high_risk",
    "prepaid_converted",
    "rto_saved",
    "escalated",
    "feedback_positive",
]


def ensure_kipps_schema(client: KippsClientProtocol) -> dict[str, Any]:
    """Ensure all required Dukaan Saathi custom fields and tags exist in Kipps Contacts."""
    existing_fields = {
        f["name"]: f for f in client.list_custom_fields() if isinstance(f, dict) and "name" in f
    }
    created_fields: list[str] = []
    skipped_fields: list[str] = []

    for spec in CUSTOM_FIELDS_SPEC:
        if spec["name"] in existing_fields:
            skipped_fields.append(spec["name"])
        else:
            client.create_custom_field(
                name=spec["name"],
                field_type=spec["type"],
                options=spec.get("options"),
            )
            created_fields.append(spec["name"])

    existing_tags = {
        t["name"]: t for t in client.list_tags() if isinstance(t, dict) and "name" in t
    }
    created_tags: list[str] = []
    skipped_tags: list[str] = []

    for tag_name in TAGS_SPEC:
        if tag_name in existing_tags:
            skipped_tags.append(tag_name)
        else:
            client.create_tag(tag_name)
            created_tags.append(tag_name)

    return {
        "created_fields": created_fields,
        "skipped_fields": skipped_fields,
        "created_tags": created_tags,
        "skipped_tags": skipped_tags,
    }
