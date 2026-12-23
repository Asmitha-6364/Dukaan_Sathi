"""Rules-based COD RTO risk scoring engine."""

from __future__ import annotations

from dataclasses import dataclass

HIGH_RISK_THRESHOLD = 60.0
MEDIUM_RISK_THRESHOLD = 35.0

# Sample high-RTO pincodes / remote prefixes for Jaipur D2C saree logistics
HIGH_RISK_PINCODES: set[str] = {
    "110094",
    "201301",
    "226010",
    "282001",
    "400043",
    "800001",
}
HIGH_RISK_PINCODE_PREFIXES: tuple[str, ...] = ("79", "85", "19")


@dataclass(frozen=True)
class RiskAssessment:
    """Computed RTO risk score and human-readable factor breakdown."""

    score: float
    level: str  # LOW | MEDIUM | HIGH
    reasons: list[str]


def score_order_risk(
    *,
    payment_mode: str,
    order_value: float,
    pincode: str,
    is_first_time_buyer: bool = True,
    has_prior_rto: bool = False,
    no_reply: bool = False,
) -> RiskAssessment:
    """Compute a deterministic COD RTO risk score (0-100) from documented rules.

    Rules:
    - COD payment mode: +30
    - Order value >= Rs 3000: +20; >= Rs 1500: +10
    - First-time buyer: +15
    - Prior RTO history/tag: +25
    - High-risk pincode or remote prefix: +15
    - No reply to confirmation/nudge: +15
    """
    score = 0.0
    reasons: list[str] = []

    mode = (payment_mode or "COD").strip().upper()
    if mode == "COD":
        score += 30.0
        reasons.append("cod_payment_mode(+30)")

    if order_value >= 3000:
        score += 20.0
        reasons.append("high_order_value_gte_3000(+20)")
    elif order_value >= 1500:
        score += 10.0
        reasons.append("elevated_order_value_gte_1500(+10)")

    if is_first_time_buyer:
        score += 15.0
        reasons.append("first_time_buyer(+15)")

    if has_prior_rto:
        score += 25.0
        reasons.append("prior_rto_history(+25)")

    clean_pin = (pincode or "").strip()
    if clean_pin in HIGH_RISK_PINCODES or clean_pin.startswith(HIGH_RISK_PINCODE_PREFIXES):
        score += 15.0
        reasons.append("high_risk_pincode(+15)")

    if no_reply:
        score += 15.0
        reasons.append("no_confirmation_reply(+15)")

    bounded = max(0.0, min(100.0, score))
    if bounded >= HIGH_RISK_THRESHOLD:
        level = "HIGH"
    elif bounded >= MEDIUM_RISK_THRESHOLD:
        level = "MEDIUM"
    else:
        level = "LOW"

    return RiskAssessment(score=bounded, level=level, reasons=reasons)
