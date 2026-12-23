"""CSV / Google Sheet store poller for Dukaan Saathi order ingestion."""

from __future__ import annotations

import csv
import io
import logging
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def parse_orders_csv(csv_text: str) -> list[dict[str, Any]]:
    """Parse order rows from CSV text into normalized payload dicts."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    orders: list[dict[str, Any]] = []
    for row in reader:
        if not row or not row.get("order_id"):
            continue
        orders.append(
            {
                "order_id": row["order_id"].strip(),
                "customer_name": (row.get("customer_name") or "Customer").strip(),
                "phone_number": (row.get("phone_number") or "").strip(),
                "email": (row.get("email") or "").strip() or None,
                "address": (row.get("address") or "").strip(),
                "city": (row.get("city") or "").strip(),
                "pincode": (row.get("pincode") or "").strip(),
                "item_name": (row.get("item_name") or "Saree").strip(),
                "order_value": float(row.get("order_value") or 0.0),
                "payment_mode": (row.get("payment_mode") or "COD").strip().upper(),
                "language": (row.get("language") or "en").strip().lower(),
                "is_first_time_buyer": (row.get("is_first_time_buyer") or "true").strip().lower()
                in {"true", "1", "yes"},
                "has_prior_rto": (row.get("has_prior_rto") or "false").strip().lower()
                in {"true", "1", "yes"},
            }
        )
    return orders


def load_orders_from_source(source: str, timeout_seconds: float = 10.0) -> list[dict[str, Any]]:
    """Load order rows from a local CSV path or an HTTP(S) Google Sheet CSV export URL."""
    if not source:
        return []
    if source.startswith(("http://", "https://")):
        resp = httpx.get(source, timeout=timeout_seconds, follow_redirects=True)
        resp.raise_for_status()
        return parse_orders_csv(resp.text)

    path = Path(source)
    if not path.exists():
        logger.warning("Store CSV source not found: %s", source)
        return []
    return parse_orders_csv(path.read_text(encoding="utf-8"))
