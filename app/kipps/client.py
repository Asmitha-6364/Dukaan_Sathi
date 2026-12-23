"""Kipps.AI API client protocol, factory, and live HTTP client."""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any, Protocol, runtime_checkable

import httpx

from app.config import Settings, redact_phone, redact_phones_in_text

logger = logging.getLogger(__name__)


class KippsAPIError(RuntimeError):
    """Raised when the Kipps.AI API returns an unexpected error response."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(redact_phones_in_text(message))
        self.status_code = status_code
        self.payload = payload


@runtime_checkable
class KippsClientProtocol(Protocol):
    """Shared interface implemented by both RealKippsClient and MockKippsClient."""

    def login(self) -> str:
        """Authenticate and return an active access token."""

    def list_custom_fields(self) -> list[dict[str, Any]]:
        """List all contact custom fields in the organization."""

    def create_custom_field(
        self, name: str, field_type: str, options: list[str] | None = None
    ) -> dict[str, Any]:
        """Create a contact custom field."""

    def list_tags(self) -> list[dict[str, Any]]:
        """List all contact tags in the organization."""

    def create_tag(self, name: str) -> dict[str, Any]:
        """Create a contact tag."""

    def find_contact_by_phone(self, phone_number: str) -> dict[str, Any] | None:
        """Return contact object matching phone_number, or None."""

    def upsert_contact(
        self,
        phone_number: str,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        tags: list[str] | None = None,
        custom_fields: dict[str, Any] | None = None,
        source: str = "WHATSAPP",
    ) -> dict[str, Any]:
        """Create or update a contact with tags and custom field values."""

    def list_whatsapp_agents(self) -> list[dict[str, Any]]:
        """List configured WhatsApp agents."""

    def list_whatsapp_templates(self, agent_uuid: str | None = None) -> list[dict[str, Any]]:
        """List approved WhatsApp templates."""

    def send_template(
        self,
        to: str | list[str],
        template_name: str,
        parameters: dict[str, Any] | list[Any] | None = None,
        agent_uuid: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Send an outbound WhatsApp template message."""

    def get_conversations_by_number(
        self,
        search: str | None = None,
        has_user_replied: bool | None = None,
        agent: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Retrieve WhatsApp conversation threads filtered by phone number."""

    def trigger_voicebot_call(
        self,
        phone_number: str,
        order_id: str,
        customer_name: str,
        order_value: float,
        language: str = "hi",
    ) -> dict[str, Any]:
        """Trigger a Hindi voicebot reconfirmation call for high-risk COD orders."""


def _extract_jwt_exp(token: str) -> float | None:
    """Decode JWT payload without verification to inspect the `exp` timestamp."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_b64 + padding)
        data = json.loads(decoded.decode("utf-8"))
        exp = data.get("exp")
        return float(exp) if exp is not None else None
    except Exception:
        return None


def _phone_digits(phone: str) -> str:
    return "".join(ch for ch in phone if ch.isdigit())


def _extract_tag_names(raw_tags: Any) -> list[str]:
    names: list[str] = []
    if not isinstance(raw_tags, list):
        return names
    for item in raw_tags:
        if isinstance(item, str) and item:
            names.append(item)
        elif isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
    return names


class RealKippsClient:
    """Live Kipps.AI HTTP client backed by httpx with retries and JWT refresh."""

    RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

    def __init__(
        self,
        base_url: str,
        email: str = "",
        password: str = "",
        api_key: str = "",
        api_key_scheme: str = "Api-Key",
        org_id: str = "",
        agent_uuid: str = "",
        whatsapp_number: str = "",
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.password = password
        self.api_key = api_key.strip()
        self.api_key_scheme = api_key_scheme.strip()
        self.org_id = org_id
        self.agent_uuid = agent_uuid
        self.whatsapp_number = whatsapp_number
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base = backoff_base

        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_exp: float | None = None
        self._org_resolved: bool = bool(org_id)

        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying httpx client."""
        self._client.close()

    def __enter__(self) -> RealKippsClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _is_token_expired(self) -> bool:
        if self.api_key:
            return False
        if not self._access_token:
            return True
        if self._token_exp is None:
            return False
        return time.time() >= (self._token_exp - 30.0)

    def login(self) -> str:
        """Authenticate using configured API key or POST /api/login/ JWT pair."""
        if self.api_key:
            if not self._org_resolved:
                self._resolve_default_org()
            return self.api_key

        if not self.email or not self.password:
            raise KippsAPIError("KIPPS_API_KEY or KIPPS_EMAIL/KIPPS_PASSWORD must be configured.")

        resp = self._send_with_retries(
            "POST",
            "/api/login/",
            json={"username": self.email, "password": self.password},
            authenticated=False,
        )
        data = resp.json()
        access = data.get("access")
        if not access:
            raise KippsAPIError("Login response missing 'access' token.", resp.status_code, data)

        self._access_token = str(access)
        self._refresh_token = data.get("refresh")
        self._token_exp = _extract_jwt_exp(self._access_token)
        logger.info("Authenticated with Kipps.AI API")

        if not self._org_resolved:
            self._resolve_default_org()
        return self._access_token

    def _resolve_default_org(self) -> None:
        """Fetch organizations and pick the first org ID if KIPPS_ORG_ID is unset."""
        self._org_resolved = True
        try:
            orgs = self._request_json("GET", "/tenant/organizations/")
            if isinstance(orgs, list) and orgs and isinstance(orgs[0], dict) and orgs[0].get("id"):
                self.org_id = str(orgs[0]["id"])
                logger.info("Resolved default Kipps organization ID")
        except KippsAPIError as exc:
            logger.warning("Could not resolve default organization ID: %s", exc)

    def _build_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = (
                f"{self.api_key_scheme} {self.api_key}" if self.api_key_scheme else self.api_key
            )
        elif self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        if self.org_id:
            headers["X-Organization-ID"] = self.org_id
        return headers

    def _send_with_retries(
        self,
        method: str,
        path: str,
        *,
        authenticated: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            headers = dict(kwargs.pop("headers", {}) or {})
            if authenticated:
                headers = {**self._build_headers(), **headers}
            try:
                resp = self._client.request(method, path, headers=headers, **kwargs)
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    if self.backoff_base > 0:
                        time.sleep(self.backoff_base * (2**attempt))
                    continue
                raise KippsAPIError(f"Network error calling {method} {path}: {exc}") from exc

            if resp.status_code in self.RETRYABLE_STATUS_CODES and attempt < self.max_retries - 1:
                if self.backoff_base > 0:
                    time.sleep(self.backoff_base * (2**attempt))
                continue

            if resp.status_code >= 400:
                try:
                    err_payload = resp.json()
                except Exception:
                    err_payload = resp.text
                raise KippsAPIError(
                    f"Kipps API error {resp.status_code} on {method} {path}: {err_payload}",
                    status_code=resp.status_code,
                    payload=err_payload,
                )
            return resp

        raise KippsAPIError(f"Failed calling {method} {path}: {last_exc}")

    def _request_json(self, method: str, path: str, **kwargs: Any) -> Any:
        if self._is_token_expired():
            self.login()

        try:
            resp = self._send_with_retries(method, path, authenticated=True, **kwargs)
        except KippsAPIError as exc:
            if exc.status_code == 401 and not self.api_key:
                logger.info("Kipps access token rejected (401); re-authenticating")
                self._access_token = None
                self.login()
                resp = self._send_with_retries(method, path, authenticated=True, **kwargs)
            else:
                raise

        if not resp.content:
            return {}
        return resp.json()

    def list_custom_fields(self) -> list[dict[str, Any]]:
        data = self._request_json("GET", "/api/v1/contacts/custom-fields/")
        return data if isinstance(data, list) else data.get("results", [])

    def create_custom_field(
        self, name: str, field_type: str, options: list[str] | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name, "type": field_type}
        if options is not None:
            payload["options"] = options
        return self._request_json("POST", "/api/v1/contacts/custom-fields/", json=payload)

    def list_tags(self) -> list[dict[str, Any]]:
        data = self._request_json("GET", "/api/v1/contacts/tags/")
        return data if isinstance(data, list) else data.get("results", [])

    def create_tag(self, name: str) -> dict[str, Any]:
        return self._request_json("POST", "/api/v1/contacts/tags/", json={"name": name})

    def find_contact_by_phone(self, phone_number: str) -> dict[str, Any] | None:
        target_digits = _phone_digits(phone_number)
        data = self._request_json(
            "GET",
            "/api/v1/contacts/contacts/",
            params={"search": phone_number, "page_size": 50},
        )
        results = data.get("results", []) if isinstance(data, dict) else []
        for contact in results:
            c_phone = str(contact.get("phone_number") or "")
            if c_phone == phone_number or (
                target_digits and _phone_digits(c_phone).endswith(target_digits[-10:])
            ):
                return contact
        return None

    def upsert_contact(
        self,
        phone_number: str,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        tags: list[str] | None = None,
        custom_fields: dict[str, Any] | None = None,
        source: str = "WHATSAPP",
    ) -> dict[str, Any]:
        existing = self.find_contact_by_phone(phone_number)
        if existing is None:
            payload: dict[str, Any] = {
                "phone_number": phone_number,
                "source": source,
            }
            if first_name is not None:
                payload["first_name"] = first_name
            if last_name is not None:
                payload["last_name"] = last_name
            if email is not None:
                payload["email"] = email
            if tags:
                payload["tags"] = sorted(set(tags))
            if custom_fields:
                payload["custom_fields"] = custom_fields

            created = self._request_json("POST", "/api/v1/contacts/contacts/", json=payload)
            logger.info("Created Kipps contact for %s", redact_phone(phone_number))
            if isinstance(created, dict) and not created.get("id"):
                fetched = self.find_contact_by_phone(phone_number)
                if fetched is not None:
                    return fetched
            return created

        patch_payload: dict[str, Any] = {}
        if first_name is not None:
            patch_payload["first_name"] = first_name
        if last_name is not None:
            patch_payload["last_name"] = last_name
        if email is not None:
            patch_payload["email"] = email
        if source is not None:
            patch_payload["source"] = source

        if tags is not None:
            existing_tags = _extract_tag_names(existing.get("tags"))
            patch_payload["tags"] = sorted(set(existing_tags) | set(tags))

        if custom_fields is not None:
            existing_cf = existing.get("custom_fields")
            merged_cf = dict(existing_cf) if isinstance(existing_cf, dict) else {}
            merged_cf.update(custom_fields)
            patch_payload["custom_fields"] = merged_cf

        contact_id = existing["id"]
        updated = self._request_json(
            "PATCH",
            f"/api/v1/contacts/contacts/{contact_id}/",
            json=patch_payload,
        )
        logger.info("Updated Kipps contact for %s", redact_phone(phone_number))
        if isinstance(updated, dict) and "id" not in updated:
            updated["id"] = contact_id
        return updated

    def list_whatsapp_agents(self) -> list[dict[str, Any]]:
        data = self._request_json("GET", "/integrations/external/whatsapp/agents/")
        return data if isinstance(data, list) else data.get("results", [])

    def list_whatsapp_templates(self, agent_uuid: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        resolved_agent = agent_uuid or self.agent_uuid
        if resolved_agent:
            params["agent_uuid"] = resolved_agent
        data = self._request_json("GET", "/integrations/external/whatsapp/templates/", params=params)
        return data if isinstance(data, list) else data.get("results", [])

    def send_template(
        self,
        to: str | list[str],
        template_name: str,
        parameters: dict[str, Any] | list[Any] | None = None,
        agent_uuid: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        resolved_agent = agent_uuid or self.agent_uuid or None
        payload: dict[str, Any] = {
            "to": to,
            "template_name": template_name,
        }
        if resolved_agent:
            payload["agent_uuid"] = resolved_agent
        if parameters is not None:
            payload["parameters"] = parameters
        if conversation_id:
            payload["conversation_id"] = conversation_id

        if self.whatsapp_number:
            payload["whatsapp_number"] = self.whatsapp_number
            path = "/integrations/whatsapp-agent/send-template/"
        else:
            path = "/integrations/external/whatsapp/send-template/"

        recipients = [to] if isinstance(to, str) else list(to)
        logger.info(
            "Sending WhatsApp template=%s to=%s",
            template_name,
            [redact_phone(r) for r in recipients],
        )
        return self._request_json("POST", path, json=payload)

    def get_conversations_by_number(
        self,
        search: str | None = None,
        has_user_replied: bool | None = None,
        agent: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        if search:
            params["search"] = search
        if has_user_replied is not None:
            params["has_user_replied"] = has_user_replied
        if agent or self.agent_uuid:
            params["agent"] = agent or self.agent_uuid
        return self._request_json(
            "GET",
            "/integrations/whatsapp-conversation-by-number/",
            params=params,
        )

    def trigger_voicebot_call(
        self,
        phone_number: str,
        order_id: str,
        customer_name: str,
        order_value: float,
        language: str = "hi",
    ) -> dict[str, Any]:
        """Ensure a Hindi COD reconfirmation voicebot exists via /speech/voicebot/ and log trigger."""
        voicebots = self._request_json("GET", "/speech/voicebot/")
        templates = self._request_json("GET", "/speech/voicebot-templates/")
        bot_list = voicebots if isinstance(voicebots, list) else []
        target_name = "Dukaan Saathi Hindi COD Reconfirm"
        matched = next(
            (b for b in bot_list if isinstance(b, dict) and b.get("name") == target_name),
            bot_list[0] if bot_list else None,
        )
        if matched is None:
            prompt = (
                "Namaste! Main Jaipur Saree Mahal se Dukaan Saathi bol rahi hoon. "
                f"Kya aapne order {order_id} (Rs {int(order_value)}) COD par place kiya hai? "
                "Confirm karne ke liye 'Haan' bolein ya cancel karne ke liye 'Nahi' bolein."
            )
            payload: dict[str, Any] = {
                "name": target_name,
                "prompt": prompt,
                "welcome_message_use_prompt": True,
                "first_message_choice": "bot",
                "user_language": language,
                "test_variables": {
                    "customer_name": customer_name,
                    "order_id": order_id,
                    "order_value": int(order_value),
                },
            }
            if self.org_id:
                payload["organization"] = self.org_id
            matched = self._request_json("POST", "/speech/voicebot/", json=payload)

        logger.info(
            "Prepared Kipps Hindi voicebot (%s) for order=%s phone=%s",
            matched.get("id") if isinstance(matched, dict) else "unknown",
            order_id,
            redact_phone(phone_number),
        )
        return {
            "status": "voicebot_triggered",
            "voicebot_id": matched.get("id") if isinstance(matched, dict) else None,
            "voicebot_templates_count": len(templates) if isinstance(templates, list) else 0,
            "order_id": order_id,
            "language": language,
        }


def build_kipps_client(settings: Settings) -> KippsClientProtocol:
    """Instantiate MockKippsClient or RealKippsClient based on settings.mock_kipps."""
    if settings.mock_kipps:
        from app.kipps.mock_client import MockKippsClient

        return MockKippsClient(agent_uuid=settings.kipps_agent_uuid or "mock-agent-0001")
    return RealKippsClient(
        base_url=settings.kipps_base_url,
        email=settings.kipps_email,
        password=settings.kipps_password,
        api_key=settings.kipps_api_key,
        api_key_scheme=settings.kipps_api_key_scheme,
        org_id=settings.kipps_org_id,
        agent_uuid=settings.kipps_agent_uuid,
        whatsapp_number=settings.kipps_whatsapp_number,
    )
