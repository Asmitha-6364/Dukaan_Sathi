"""Accelerated end-to-end demo simulator for Dukaan Saathi (Scenarios A, B, C, D).

Usage:
    python scripts/simulate_demo.py
"""

from __future__ import annotations

import logging
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Settings, redact_phone
from app.courier_mock import advance_shipment_status
from app.inbound import poll_inbound_replies
from app.kipps.bootstrap import ensure_kipps_schema
from app.kipps.mock_client import MockKippsClient
from app.models import Order, create_db_engine, create_session_factory, init_db
from app.state_machine import (
    OrderIn,
    convert_order_to_prepaid,
    ingest_order,
    process_feedback_sweep,
    process_nudge_sweep,
    send_weekly_report,
)


def _log(sim_time: datetime, label: str, message: str) -> None:
    ts = sim_time.strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"[{ts}] [{label:<9}] {message}")


def run_demo() -> dict[str, Any]:
    """Run all 4 hackathon demo scenarios with accelerated time and return summary metrics."""
    logging.basicConfig(level=logging.WARNING)
    base_time = datetime(2026, 12, 18, 9, 0, 0, tzinfo=timezone.utc)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "demo.db"
        cfg = Settings(
            _env_file=None,
            mock_kipps=True,
            database_url=f"sqlite:///{db_path}",
            seller_phone="+919829012345",
            seller_name="Meena",
            store_name="Jaipur Saree Mahal",
        )
        engine = create_db_engine(cfg.database_url)
        try:
            init_db(engine)
            session_factory = create_session_factory(engine)
            kipps = MockKippsClient()

            print("=" * 76)
            print("DUKAAN SAATHI — AUTONOMOUS POST-PURCHASE WHATSAPP DEMO (JAIPUR SAREE MAHAL)")
            print("=" * 76)

            ensure_kipps_schema(kipps)
            _log(base_time, "SAVE", "Bootstrapped 8 Kipps custom fields & 5 lifecycle tags")

            # ------------------------------------------------------------------
            # SCENARIO A: Smooth Order -> Ship -> Deliver -> Feedback -> Reorder
            # ------------------------------------------------------------------
            print("\n--- SCENARIO A: Smooth COD Order -> Deliver -> 7-Day Feedback -> Reorder ---")
            t = base_time
            with session_factory() as db:
                order_a, _ = ingest_order(
                    db,
                    kipps,
                    OrderIn(
                        order_id="ORD-A-101",
                        customer_name="Ananya Verma",
                        phone_number="+919829011101",
                        address="14 Johari Bazar, Jaipur",
                        city="Jaipur",
                        pincode="302003",
                        item_name="Bandhani Georgette Saree",
                        order_value=1450.0,
                        payment_mode="COD",
                        language="hinglish",
                        is_first_time_buyer=False,
                    ),
                )
                _log(t, "DECIDE", f"ORD-A-101 initial risk_score={order_a.risk_score} reasons={order_a.risk_reasons}")
                _log(t, "SAVE", f"Upserted Kipps contact {redact_phone(order_a.phone_number)} (order_status={order_a.state})")
                _log(t, "ACTION", "Sent dukaan_order_confirm_hinglish via Kipps send-template")

                t += timedelta(minutes=10)
                kipps.simulate_inbound_reply(order_a.phone_number, "Haan 1 confirm", message_id="demo-a-1")
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_a)
                _log(t, "ACTION", f"Customer confirmed -> Pushed to courier -> AWB={order_a.awb}, state={order_a.state}")

                t += timedelta(days=2)
                advance_shipment_status(db, kipps, order_a, "DELIVERED")
                _log(t, "SAVE", f"ORD-A-101 marked {order_a.state} in DB & Kipps Contacts")

                t += timedelta(days=7, hours=1)
                sent_fb = process_feedback_sweep(db, kipps, now=t)
                _log(t, "FOLLOW-UP", f"7-day feedback request sent for {sent_fb}")

                t += timedelta(minutes=15)
                kipps.simulate_inbound_reply(order_a.phone_number, "5 mast saree hai!", message_id="demo-a-2")
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_a)
                _log(t, "SAVE", "Tagged contact `feedback_positive` & updated order_status=RESOLVED")
                _log(t, "ACTION", "Sent personalized 10% loyalty reorder link")

            # ------------------------------------------------------------------
            # SCENARIO B: Risky COD -> No Reply -> 4h Nudge -> HIGH_RISK + Prepaid Link -> Paid
            # ------------------------------------------------------------------
            print("\n--- SCENARIO B: Risky COD -> 4h Nudge -> HIGH_RISK + Voicebot + Prepaid Paid ---")
            t = base_time + timedelta(minutes=5)
            with session_factory() as db:
                order_b, _ = ingest_order(
                    db,
                    kipps,
                    OrderIn(
                        order_id="ORD-B-202",
                        customer_name="Riya Kapoor",
                        phone_number="+919829022202",
                        address="Sector 18, Noida",
                        city="Noida",
                        pincode="201301",
                        item_name="Banarasi Zari Saree",
                        order_value=3200.0,
                        payment_mode="COD",
                        language="hi",
                        is_first_time_buyer=True,
                    ),
                )
                order_b.created_at = t
                db.commit()
                _log(t, "DECIDE", f"ORD-B-202 initial risk_score={order_b.risk_score} (high-risk pincode + >=3000)")
                _log(t, "SAVE", f"Upserted Kipps contact {redact_phone(order_b.phone_number)} with tag `cod_high_risk`")
                _log(t, "ACTION", "Sent dukaan_order_confirm_hi template")

                t += timedelta(hours=4, minutes=15)
                sweep_1 = process_nudge_sweep(db, kipps, now=t)
                _log(t, "FOLLOW-UP", f"No reply in 4h -> Sent reminder nudge to {sweep_1['nudged']}")

                t += timedelta(hours=2, minutes=15)
                sweep_2 = process_nudge_sweep(db, kipps, now=t)
                db.refresh(order_b)
                _log(t, "DECIDE", f"Still no reply at 6.5h -> Marked {order_b.state} (score={order_b.risk_score}) for {sweep_2['high_risk']}")
                _log(t, "ACTION", f"Sent prepaid discount link ({order_b.payment_link}) + triggered Hindi Voicebot call")

                t += timedelta(minutes=20)
                convert_order_to_prepaid(db, kipps, order_b, payment_id="pay_rzp_demo_b202")
                _log(t, "SAVE", "Payment verified -> payment_mode=PREPAID, tagged `prepaid_converted`, state=CONFIRMED")
                _log(t, "ACTION", "Sent dukaan_prepaid_confirmed_hi template")

            # ------------------------------------------------------------------
            # SCENARIO C: Damaged Item & Angry Customer -> Escalate -> Pause -> Seller Resume
            # ------------------------------------------------------------------
            print("\n--- SCENARIO C: Damaged Item & Angry Customer -> Escalate & Pause Automation ---")
            t = base_time + timedelta(hours=1)
            with session_factory() as db:
                order_c, _ = ingest_order(
                    db,
                    kipps,
                    OrderIn(
                        order_id="ORD-C-303",
                        customer_name="Kavita Sharma",
                        phone_number="+919829033303",
                        address="C-Scheme, Jaipur",
                        city="Jaipur",
                        pincode="302001",
                        item_name="Patola Silk Saree",
                        order_value=3600.0,
                        payment_mode="PREPAID",
                        language="en",
                        is_first_time_buyer=False,
                    ),
                )
                kipps.simulate_inbound_reply(order_c.phone_number, "1 confirm", message_id="demo-c-1")
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_c)
                advance_shipment_status(db, kipps, order_c, "DELIVERED")
                _log(t, "ACTION", "ORD-C-303 confirmed, shipped, and delivered")

                t += timedelta(hours=3)
                kipps.simulate_inbound_reply(
                    order_c.phone_number,
                    "This saree is damaged and worst quality!! I will go to consumer court!",
                    media_url="https://cdn.example.com/damaged-patola.jpg",
                    message_id="demo-c-2",
                )
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_c)
                _log(t, "ESCALATE", f"ORD-C-303 escalated ({order_c.escalation_reason}) -> Alerted Meena ({redact_phone(cfg.seller_phone)})")
                _log(t, "SAVE", "Tagged Kipps contact `escalated` and enabled CustomerPause (human in control)")

                t += timedelta(minutes=10)
                kipps.simulate_inbound_reply(order_c.phone_number, "Are you replying?", message_id="demo-c-3")
                paused_res = poll_inbound_replies(db, kipps, settings=cfg)
                _log(t, "DECIDE", f"Automation suppressed while paused: {paused_res[0]['status']}")

                t += timedelta(minutes=15)
                kipps.simulate_inbound_reply(cfg.seller_phone, "resume ORD-C-303", message_id="demo-c-resume")
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_c)
                _log(t, "SAVE", f"Seller sent `resume ORD-C-303` -> Unpaused automation, state={order_c.state}")

            # ------------------------------------------------------------------
            # SCENARIO D: Delivery Failure Recovered Before RTO
            # ------------------------------------------------------------------
            print("\n--- SCENARIO D: Delivery Failure Caught Early & Recovered Before RTO ---")
            t = base_time + timedelta(hours=2)
            with session_factory() as db:
                order_d, _ = ingest_order(
                    db,
                    kipps,
                    OrderIn(
                        order_id="ORD-D-404",
                        customer_name="Sunita Joshi",
                        phone_number="+919829044404",
                        address="Malviya Nagar, Jaipur",
                        city="Jaipur",
                        pincode="302017",
                        item_name="Kota Doria Saree",
                        order_value=1950.0,
                        payment_mode="COD",
                        language="en",
                    ),
                )
                kipps.simulate_inbound_reply(order_d.phone_number, "1 confirm", message_id="demo-d-1")
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_d)
                advance_shipment_status(
                    db,
                    kipps,
                    order_d,
                    "DELIVERY_FAILED",
                    failure_reason="Incomplete landmark / phone unreachable",
                )
                _log(t, "ACTION", f"Courier reported DELIVERY_FAILED for {order_d.order_id} -> Sent pre-RTO WhatsApp alert")

                t += timedelta(minutes=25)
                kipps.simulate_inbound_reply(
                    order_d.phone_number,
                    "Opposite Jain Mandir, alternate 9829055505, evening slot",
                    message_id="demo-d-2",
                )
                poll_inbound_replies(db, kipps, settings=cfg)
                db.refresh(order_d)
                _log(t, "SAVE", f"Updated courier re-attempt, state={order_d.state}, tagged Kipps contact `rto_saved`")

            # ------------------------------------------------------------------
            # WEEKLY SELLER REPORT
            # ------------------------------------------------------------------
            print("\n--- WEEKLY SELLER SUMMARY REPORT ---")
            with session_factory() as db:
                report = send_weekly_report(db, kipps, seller_phone=cfg.seller_phone)
                _log(t, "ACTION", f"Sent weekly report to Meena: {report}")

            print("\n" + "=" * 76)
            print(
                f"Demo finished: contacts_synced={len(kipps.contacts_by_phone)}, "
                f"templates_sent={len(kipps.sent_templates)}, "
                f"voicebot_calls={len(kipps.voice_calls)}"
            )
            print("=" * 76)
            return {
                "report": report,
                "contacts_synced": len(kipps.contacts_by_phone),
                "templates_sent": len(kipps.sent_templates),
                "voicebot_calls": len(kipps.voice_calls),
            }
        finally:
            engine.dispose()


if __name__ == "__main__":
    run_demo()
