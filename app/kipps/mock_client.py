"""In-memory mock Kipps.AI client for offline testing and demos."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import redact_phone

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MockKippsClient:
    """Simulated Kipps.AI client matching the OpenAPI shapes for Contacts & WhatsApp."""

    def __init__(self, agent_uuid: str = "mock-agent-0001") -> None:
        self.agent_uuid = agent_uuid
        self._access_token = "mock-jwt-access-token"
        self.custom_fields: dict[str, dict[str, Any]] = {}
        self.tags: dict[str, dict[str, Any]] = {}
        self.contacts_by_phone: dict[str, dict[str, Any]] = {}
        self.sent_templates: list[dict[str, Any]] = []
        self.conversations: dict[str, list[dict[str, Any]]] = {}
        self.voice_calls: list[dict[str, Any]] = []
        self.request_log: list[dict[str, Any]] = []

    def login(self) -> str:
        self.request_log.append({"method": "POST", "path": "/api/login/"})
        return self._access_token

    def list_custom_fields(self) -> list[dict[str, Any]]:
        self.request_log.append({"method": "GET", "path": "/api/v1/contacts/custom-fields/"})
        return list(self.custom_fields.values())

    def create_custom_field(
        self, name: str, field_type: str, options: list[str] | None = None
    ) -> dict[str, Any]:
        self.request_log.append(
            {"method": "POST", "path": "/api/v1/contacts/custom-fields/", "name": name}
        )
        if name in self.custom_fields:
            return self.custom_fields[name]
        now = _now_iso()
        field = {
            "id": str(uuid.uuid4()),
            "name": name,
            "type": field_type,
            "options": options,
            "created_at": now,
            "updated_at": now,
        }
        self.custom_fields[name] = field
        return field

    def list_tags(self) -> list[dict[str, Any]]:
        self.request_log.append({"method": "GET", "path": "/api/v1/contacts/tags/"})
        return list(self.tags.values())

    def create_tag(self, name: str) -> dict[str, Any]:
        self.request_log.append({"method": "POST", "path": "/api/v1/contacts/tags/", "name": name})
        if name in self.tags:
            return self.tags[name]
        now = _now_iso()
        tag = {
            "id": str(uuid.uuid4()),
            "name": name,
            "created_at": now,
            "updated_at": now,
        }
        self.tags[name] = tag
        return tag

    def find_contact_by_phone(self, phone_number: str) -> dict[str, Any] | None:
        self.request_log.append(
            {
                "method": "GET",
                "path": "/api/v1/contacts/contacts/",
                "search": redact_phone(phone_number),
            }
        )
        return self.contacts_by_phone.get(phone_number)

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
        now = _now_iso()
        existing = self.contacts_by_phone.get(phone_number)
        if existing is None:
            contact_id = str(uuid.uuid4())
            merged_tags = sorted(set(tags or []))
            merged_cf = dict(custom_fields or {})
            contact = {
                "id": contact_id,
                "first_name": first_name,
                "last_name": last_name,
                "phone_number": phone_number,
                "email": email,
                "tags": [{"id": str(uuid.uuid4()), "name": t} for t in merged_tags],
                "tag_names": merged_tags,
                "custom_fields": merged_cf,
                "source": source,
                "assignee": None,
                "assignee_name": None,
                "created_at": now,
                "updated_at": now,
            }
            self.contacts_by_phone[phone_number] = contact
            self.request_log.append(
                {
                    "method": "POST",
                    "path": "/api/v1/contacts/contacts/",
                    "phone": redact_phone(phone_number),
                }
            )
            logger.info("[MOCK_KIPPS] Created contact %s", redact_phone(phone_number))
            return contact

        if first_name is not None:
            existing["first_name"] = first_name
        if last_name is not None:
            existing["last_name"] = last_name
        if email is not None:
            existing["email"] = email
        if source is not None:
            existing["source"] = source

        if tags is not None:
            merged_tags = sorted(set(existing.get("tag_names", [])) | set(tags))
            existing["tag_names"] = merged_tags
            existing["tags"] = [{"id": str(uuid.uuid4()), "name": t} for t in merged_tags]

        if custom_fields is not None:
            existing_cf = dict(existing.get("custom_fields") or {})
            existing_cf.update(custom_fields)
            existing["custom_fields"] = existing_cf

        existing["updated_at"] = now
        self.request_log.append(
            {
                "method": "PATCH",
                "path": f"/api/v1/contacts/contacts/{existing['id']}/",
                "phone": redact_phone(phone_number),
            }
        )
        logger.info("[MOCK_KIPPS] Updated contact %s", redact_phone(phone_number))
        return existing

    def list_whatsapp_agents(self) -> list[dict[str, Any]]:
        self.request_log.append({"method": "GET", "path": "/integrations/external/whatsapp/agents/"})
        return [{"id": self.agent_uuid, "name": "Dukaan Saathi WhatsApp Agent", "template_count": 10}]

    def list_whatsapp_templates(self, agent_uuid: str | None = None) -> list[dict[str, Any]]:
        self.request_log.append(
            {"method": "GET", "path": "/integrations/external/whatsapp/templates/"}
        )
        return [
            {
                "id": "tpl_order_confirm",
                "name": "dukaan_order_confirm",
                "language": "en",
                "category": "UTILITY",
            },
            {
                "id": "tpl_cod_nudge",
                "name": "dukaan_cod_nudge",
                "language": "en",
                "category": "UTILITY",
            },
            {
                "id": "tpl_prepaid_offer",
                "name": "dukaan_prepaid_offer",
                "language": "en",
                "category": "MARKETING",
            },
        ]

    def send_template(
        self,
        to: str | list[str],
        template_name: str,
        parameters: dict[str, Any] | list[Any] | None = None,
        agent_uuid: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        recipients = [to] if isinstance(to, str) else list(to)
        message_ids: list[str] = []
        for recipient in recipients:
            msg_id = f"wamid.mock.{uuid.uuid4().hex[:12]}"
            message_ids.append(msg_id)
            record = {
                "message_id": msg_id,
                "to": recipient,
                "template_name": template_name,
                "parameters": parameters or {},
                "agent_uuid": agent_uuid or self.agent_uuid,
                "conversation_id": conversation_id,
                "sent_at": _now_iso(),
            }
            self.sent_templates.append(record)
            self.conversations.setdefault(recipient, []).append(
                {
                    "id": msg_id,
                    "role": "assistant",
                    "type": "template",
                    "template_name": template_name,
                    "text": f"[TEMPLATE:{template_name}] {parameters or {}}",
                    "timestamp": record["sent_at"],
                }
            )
            logger.info(
                "[MOCK_KIPPS] Sent template=%s to=%s",
                template_name,
                redact_phone(recipient),
            )
        self.request_log.append(
            {
                "method": "POST",
                "path": "/integrations/external/whatsapp/send-template/",
                "template_name": template_name,
                "recipients": [redact_phone(r) for r in recipients],
            }
        )
        return {"status": "sent", "message_ids": message_ids}

    def simulate_inbound_reply(
        self,
        phone_number: str,
        text: str,
        media_url: str | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        """Inject a simulated customer or seller WhatsApp message for tests/demo."""
        msg_id = message_id or f"wamid.in.{uuid.uuid4().hex[:12]}"
        msg = {
            "id": msg_id,
            "role": "user",
            "type": "image" if media_url else "text",
            "text": text,
            "media_url": media_url,
            "timestamp": _now_iso(),
        }
        self.conversations.setdefault(phone_number, []).append(msg)
        return msg

    def get_conversations_by_number(
        self,
        search: str | None = None,
        has_user_replied: bool | None = None,
        agent: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        self.request_log.append(
            {
                "method": "GET",
                "path": "/integrations/whatsapp-conversation-by-number/",
                "search": redact_phone(search) if search else None,
            }
        )
        results: list[dict[str, Any]] = []
        for phone, messages in self.conversations.items():
            if search and search not in phone:
                continue
            user_msgs = [m for m in messages if m.get("role") == "user"]
            if has_user_replied is True and not user_msgs:
                continue
            results.append(
                {
                    "phone_number": phone,
                    "has_user_replied": bool(user_msgs),
                    "messages": list(messages),
                }
            )
        return {"count": len(results), "page": page, "page_size": page_size, "results": results}

    def trigger_voicebot_call(
        self,
        phone_number: str,
        order_id: str,
        customer_name: str,
        order_value: float,
        language: str = "hi",
    ) -> dict[str, Any]:
        call_id = f"vcall.{uuid.uuid4().hex[:10]}"
        call = {
            "call_id": call_id,
            "phone_number": phone_number,
            "order_id": order_id,
            "customer_name": customer_name,
            "order_value": order_value,
            "language": language,
            "status": "initiated",
            "created_at": _now_iso(),
        }
        self.voice_calls.append(call)
        self.request_log.append(
            {
                "method": "POST",
                "path": "/speech/voicebot/",
                "phone": redact_phone(phone_number),
                "order_id": order_id,
            }
        )
        logger.info(
            "[MOCK_KIPPS] Triggered voicebot call_id=%s order=%s to=%s",
            call_id,
            order_id,
            redact_phone(phone_number),
        )
        return call
