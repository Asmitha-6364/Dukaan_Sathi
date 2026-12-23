"""Application configuration, E.164 phone validation, and log redaction."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCALES_DIR = Path(__file__).resolve().parents[1] / "locales"

INDIAN_E164_RE = re.compile(r"^\+91[6-9]\d{9}$")
ANY_PHONE_RE = re.compile(r"(\+?\d[\d\-\s]{7,14}\d)")


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    kipps_base_url: str = Field(default="https://backend.kipps.ai")
    kipps_api_key: str = Field(default="")
    kipps_api_key_scheme: str = Field(default="Api-Key")
    kipps_email: str = Field(default="")
    kipps_password: str = Field(default="")
    kipps_org_id: str = Field(default="")
    kipps_agent_uuid: str = Field(default="")
    kipps_whatsapp_number: str = Field(default="")

    seller_phone: str = Field(default="+919829012345")
    seller_name: str = Field(default="Meena")
    store_name: str = Field(default="Jaipur Saree Mahal")
    store_sheet_csv_path: str = Field(default="")

    mock_kipps: bool = Field(default=True)
    database_url: str = Field(default="sqlite:///./dukaan_saathi.db")
    poll_interval_seconds: int = Field(default=30, ge=5)

    llm_api_key: str = Field(default="")
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_model: str = Field(default="gpt-4o-mini")

    webhook_secret: str = Field(default="dev_shared_secret_change_me")
    rate_limit_per_minute: int = Field(default=60, ge=1)
    log_level: str = Field(default="INFO")


def normalize_indian_phone(raw_phone: str) -> str:
    """Validate and normalize an Indian mobile number to E.164 (+91XXXXXXXXXX)."""
    if not raw_phone or not isinstance(raw_phone, str):
        raise ValueError("Phone number must be a non-empty string.")

    cleaned = re.sub(r"[\s\-\(\)]", "", raw_phone.strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]

    if cleaned.startswith("+91"):
        candidate = cleaned
    elif cleaned.startswith("91") and len(cleaned) == 12:
        candidate = "+" + cleaned
    elif cleaned.startswith("0") and len(cleaned) == 11:
        candidate = "+91" + cleaned[1:]
    elif len(cleaned) == 10 and cleaned.isdigit():
        candidate = "+91" + cleaned
    else:
        candidate = cleaned

    if not INDIAN_E164_RE.match(candidate):
        raise ValueError(
            "Invalid Indian mobile number. Expected +91 followed by 10 digits starting with 6-9."
        )
    return candidate


def redact_phone(phone: str | None) -> str:
    """Mask middle digits of a phone number for safe logging."""
    if not phone:
        return "<unknown>"
    digits = re.sub(r"\s+", "", phone)
    if len(digits) <= 6:
        return "***"
    return f"{digits[:3]}{'*' * (len(digits) - 7)}{digits[-4:]}"


def redact_phones_in_text(text: str) -> str:
    """Redact phone-like digit sequences inside arbitrary log messages."""
    if not text:
        return text

    def _mask(match: re.Match[str]) -> str:
        raw = match.group(1)
        compact = re.sub(r"[\s\-]", "", raw)
        if len(compact) < 10:
            return raw
        return redact_phone(compact)

    return ANY_PHONE_RE.sub(_mask, text)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


@lru_cache(maxsize=8)
def load_locale(language: str) -> dict[str, Any]:
    """Load copy strings from locales/{lang}.yaml with fallback to English."""
    lang = (language or "en").strip().lower()
    if lang not in {"en", "hi", "hinglish", "ta"}:
        lang = "en"
    target = LOCALES_DIR / f"{lang}.yaml"
    if not target.exists():
        target = LOCALES_DIR / "en.yaml"
    if not target.exists():
        return {}
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {}


def render_localized(language: str, key: str, **kwargs: Any) -> str:
    """Render a localized copy string from locales/{language}.yaml."""
    bundle = load_locale(language)
    template = bundle.get(key) or load_locale("en").get(key) or ""
    try:
        return str(template).format(**kwargs)
    except KeyError:
        return str(template)
