"""Mock Razorpay / UPI payment link generator for COD-to-prepaid conversion."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class PrepaidOffer:
    """Generated prepaid discount offer and payment URL."""

    order_id: str
    original_amount: float
    discount_amount: float
    payable_amount: float
    payment_link: str
    upi_intent: str


def calculate_prepaid_discount(order_value: float) -> float:
    """Offer 5% prepaid conversion discount (Rs 50 min for orders >= Rs 500, capped at Rs 150)."""
    if order_value < 500:
        return round(order_value * 0.05, 2)
    raw = round(order_value * 0.05, 0)
    return float(max(50.0, min(150.0, raw)))


def create_mock_payment_link(order_id: str, order_value: float) -> PrepaidOffer:
    """Create a deterministic mock Razorpay/UPI payment link for an order."""
    discount = calculate_prepaid_discount(order_value)
    payable = max(1.0, round(order_value - discount, 2))
    short_hash = hashlib.sha256(order_id.encode("utf-8")).hexdigest()[:8]
    safe_id = "".join(ch for ch in order_id.lower() if ch.isalnum() or ch == "-")
    payment_link = f"https://rzp.io/i/ds-{safe_id}-{short_hash}"
    upi_intent = f"upi://pay?pa=jaipursareemahal@okicici&pn=Jaipur%20Saree%20Mahal&am={payable:.2f}&tn={order_id}"
    return PrepaidOffer(
        order_id=order_id,
        original_amount=order_value,
        discount_amount=discount,
        payable_amount=payable,
        payment_link=payment_link,
        upi_intent=upi_intent,
    )
