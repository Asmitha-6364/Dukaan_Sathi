"""Idempotent CLI to bootstrap Dukaan Saathi custom fields and tags in Kipps Contacts.

Usage:
    python scripts/bootstrap_kipps.py
    python scripts/bootstrap_kipps.py --verify-phone +919876543210
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import get_settings, normalize_indian_phone, redact_phone
from app.kipps.bootstrap import ensure_kipps_schema
from app.kipps.client import KippsAPIError, build_kipps_client


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Kipps Contacts schema for Dukaan Saathi.")
    parser.add_argument(
        "--verify-phone",
        default="",
        help="Optional E.164 test phone (+91...) to verify contact upsert & WhatsApp agent lookup.",
    )
    parser.add_argument(
        "--send-test-template",
        default="",
        help="Optional approved template name to send to --verify-phone.",
    )
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))

    client = build_kipps_client(settings)
    print(f"Mode: {'MOCK_KIPPS' if settings.mock_kipps else 'LIVE_KIPPS'} ({settings.kipps_base_url})")

    try:
        client.login()
        schema_result = ensure_kipps_schema(client)
        print("Bootstrap result:")
        print(json.dumps(schema_result, indent=2))

        agents = client.list_whatsapp_agents()
        print(f"WhatsApp agents found: {len(agents)}")
        for ag in agents:
            print(f"  - {ag.get('name')} ({ag.get('id')}), templates={ag.get('template_count')}")

        if args.verify_phone:
            phone = normalize_indian_phone(args.verify_phone)
            contact = client.upsert_contact(
                phone_number=phone,
                first_name="DukaanSaathi",
                last_name="Verify",
                tags=["cod_high_risk"],
                custom_fields={
                    "order_id": "ORD-VERIFY-001",
                    "order_value": 1499,
                    "payment_mode": "COD",
                    "risk_score": 65,
                    "order_status": "AWAITING_CONFIRMATION",
                    "language": "en",
                    "last_intent": "bootstrap_verify",
                },
                source="WHATSAPP",
            )
            print(f"Verified test contact upsert for {redact_phone(phone)}: id={contact.get('id')}")

            if args.send_test_template:
                send_resp = client.send_template(
                    to=phone,
                    template_name=args.send_test_template,
                    parameters={"1": "DukaanSaathi", "2": "ORD-VERIFY-001"},
                )
                print(f"Template send response: {send_resp}")

    except KippsAPIError as exc:
        print(f"Kipps API error: {exc}", file=sys.stderr)
        return 1
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            close_fn()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
