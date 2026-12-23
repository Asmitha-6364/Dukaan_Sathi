"""SQLAlchemy ORM models and 15-state order lifecycle enum."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class OrderState(str, Enum):
    """Canonical post-purchase states for every Dukaan Saathi order."""

    NEW = "NEW"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    ADDRESS_CHANGE = "ADDRESS_CHANGE"
    CANCELLED = "CANCELLED"
    HIGH_RISK = "HIGH_RISK"
    SHIPPED = "SHIPPED"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    RTO_AVERTED = "RTO_AVERTED"
    RTO = "RTO"
    RETURN_REQUESTED = "RETURN_REQUESTED"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class PaymentMode(str, Enum):
    """Supported order payment modes."""

    COD = "COD"
    PREPAID = "PREPAID"


class Base(DeclarativeBase):
    """Base declarative class for all ORM tables."""


class Order(Base):
    """Local state and metadata for an ingested D2C order."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(255))
    phone_number: Mapped[str] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)

    address: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(String(128), default="")
    pincode: Mapped[str] = mapped_column(String(16), index=True)
    item_name: Mapped[str] = mapped_column(String(255))
    order_value: Mapped[float] = mapped_column(Float)
    payment_mode: Mapped[str] = mapped_column(String(16), default=PaymentMode.COD.value)

    state: Mapped[str] = mapped_column(String(32), default=OrderState.NEW.value, index=True)
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    risk_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)

    awb: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    courier_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str] = mapped_column(String(16), default="en")
    last_intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kipps_contact_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    is_first_time_buyer: Mapped[bool] = mapped_column(Boolean, default=True)
    has_prior_rto: Mapped[bool] = mapped_column(Boolean, default=False)

    nudge_count: Mapped[int] = mapped_column(Integer, default=0)
    nudge_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_link: Mapped[str | None] = mapped_column(String(512), nullable=True)
    payment_status: Mapped[str] = mapped_column(String(32), default="PENDING")

    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    feedback_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    feedback_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    return_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    return_photo_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    escalation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class MessageLog(Base):
    """Outbound and inbound WhatsApp / Voicebot message history."""

    __tablename__ = "message_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    phone_number: Mapped[str] = mapped_column(String(32), index=True)
    direction: Mapped[str] = mapped_column(String(16))  # outbound | inbound
    channel: Mapped[str] = mapped_column(String(32))  # whatsapp_template | whatsapp_agent | voicebot
    template_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sentiment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kipps_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """Immutable audit trail for automated approvals, escalations, and overrides."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CustomerPause(Base):
    """Per-customer automation pause flag ('human in control' mode)."""

    __tablename__ = "customer_pauses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paused_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcessedMessage(Base):
    """Idempotency ledger for polled inbound WhatsApp messages."""

    __tablename__ = "processed_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    phone_number: Mapped[str] = mapped_column(String(32), index=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CourierShipment(Base):
    """Mock courier shipment record tracked by AWB."""

    __tablename__ = "courier_shipments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    awb: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(64), default="MANIFESTED")
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alternate_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    preferred_slot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine with SQLite-safe connection args when applicable."""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_engine(database_url, connect_args=connect_args, future=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a configured SQLAlchemy sessionmaker bound to the engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create all database tables if they do not already exist."""
    Base.metadata.create_all(bind=engine)
