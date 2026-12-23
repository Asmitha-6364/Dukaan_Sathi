# Kipps.AI API Notes (Verified from `docs/openapi.yaml`)

- **Base URL**: `https://backend.kipps.ai`
- **OpenAPI Spec**: OpenAPI `3.0.3` (`Kipps AI API`, `1.0.0 (v1)`), saved at `docs/openapi.yaml`
- **Swagger UI**: `https://backend.kipps.ai/api/docs/`

---

## 1. Authentication & Tenant Context

### Security Scheme & Live Auth Findings
- Declared in `components.securitySchemes`:
  ```json
  {
    "ApiKey": {
      "type": "apiKey",
      "in": "header",
      "name": "Authorization"
    }
  }
  ```
- **API Key Auth (Verified Live)**:
  - Header format: `Authorization: Api-Key <KIPPS_API_KEY>` (tested live against `/tenant/organizations/`, `/api/v1/contacts/*`, and `/integrations/external/whatsapp/agents/` -> `200`/`201`).
  - Recommended for server-to-server automation because `/api/login/` is reCAPTCHA-gated.
- **Login**: `POST /api/login/` (`operationId: api_login_create`)
  - **Request** (`TokenObtainPairRequest`):
    ```json
    {
      "username": "<string, minLength: 1, required>",
      "password": "<string, minLength: 1, required>"
    }
    ```
    *Live Note*: Calling `POST /api/login/` directly without a frontend reCAPTCHA token returns `400 Bad Request: {"error": "Invalid or missing reCAPTCHA token."}` (undocumented in `docs/openapi.yaml`). Use `KIPPS_API_KEY` for headless backend integration.
  - **Response 200** (`TokenObtainPair`):
    ```json
    {
      "access": "<jwt string>",
      "refresh": "<jwt string>"
    }
    ```
- **Token Refresh**: No `/api/token/refresh/` endpoint is listed in `docs/openapi.yaml`. Our client should detect 401/expiring JWTs and re-authenticate transparently via `POST /api/login/`.
- **Tenant / Organization Endpoints**:
  - `GET /tenant/organizations/` -> `list[Organization]` (`id` UUID, `name`, `owner`, `plan_name`, `whatsapp_integration_allowed`, etc.)
  - `GET /tenant/user-profile/` -> `User` (requires header `X-Organization-ID: <uuid>`)

---

## 2. Contacts CMS Endpoints (`SAVE` Layer)

### List & Search Contacts
- `GET /api/v1/contacts/contacts/`
  - **Query params**: `page` (int), `page_size` (int, up to 1000), `search` (string — searches name, phone number, email, or tag name)
  - **Response 200** (`PaginatedContactList`):
    ```json
    {
      "count": 123,
      "next": "https://.../page=2",
      "previous": null,
      "results": [ /* Contact[] */ ]
    }
    ```

### Create Contact
- `POST /api/v1/contacts/contacts/`
  - **Request** (`ContactCreateUpdateRequest`, `phone_number` required):
    ```json
    {
      "phone_number": "+919876543210",
      "first_name": "Priya",
      "last_name": "Sharma",
      "email": "priya@example.com",
      "tags": ["cod_high_risk"],
      "custom_fields": {
        "order_id": "ORD-1001",
        "order_value": 1899
      },
      "source": "WHATSAPP",
      "assignee": null
    }
    ```
    Allowed `source` enum values: `CSV`, `META_ADS`, `GOOGLE_ADS`, `ZOHO_CRM`, `LINKEDIN_ADS`, `GOOGLE_SHEET`, `WEB_CALL`, `PHONE_CALL`, `WHATSAPP`, `WORKFLOW_WEBHOOK`, `VOICE_CALL`, `MANUAL`, `MCP`, `""`, `null`.
  - **Response 201** (`ContactCreateUpdate`): echoes `first_name`, `last_name`, `phone_number`, `email`, `tags` (`list[str]`), `custom_fields`, `source`, `assignee`. *(Note: `id` is not declared in `ContactCreateUpdate` schema, though `GET /api/v1/contacts/contacts/` and `GET .../contacts/{id}/` return `Contact` which includes `id` UUID.)*

### Retrieve / Update / Partial Update Contact
- `GET /api/v1/contacts/contacts/{id}/` (`id`: UUID) -> `Contact`:
  - `id` (UUID), `first_name`, `last_name`, `phone_number` (primary unique identifier within org), `email`, `tags` (`list[Tag]` with `id`, `name`, `created_at`, `updated_at`), `custom_fields`, `source`, `assignee`, `assignee_name`, `created_at`, `updated_at`.
- `PUT /api/v1/contacts/contacts/{id}/` -> `ContactCreateUpdateRequest` -> `ContactCreateUpdate`
- `PATCH /api/v1/contacts/contacts/{id}/` -> `PatchedContactCreateUpdateRequest` -> `ContactCreateUpdate`

### Lookup by Phone Number
- `GET /api/v1/contacts/view-details/{phone_number}/`
  - **Response 200** (`ContactMetaResponse`):
    ```json
    {
      "id": 123,
      "email": "priya@example.com",
      "tags": ["cod_high_risk"],
      "custom_fields": {},
      "source": "WHATSAPP"
    }
    ```
    *Note*: `ContactMetaResponse.id` is typed as `integer | null`, whereas `Contact.id` is typed as `string (uuid)`. Use `GET /api/v1/contacts/contacts/?search=<phone>` when the contact UUID is required for `PATCH /api/v1/contacts/contacts/{id}/`.

### Filter Contacts
- `POST /api/v1/contacts/contacts/filter/` and `POST /api/v1/contacts/filter/`
  - **Query params**: `page` (int, **required**), `page_size` (int, optional, up to 1000)
  - **Request** (`ContactFilterRequestRequest`):
    ```json
    {
      "filters": [
        {
          "field": "phone_number",
          "operator": "equals",
          "value": "+919876543210"
        }
      ],
      "filter_logic": "AND",
      "tags": ["cod_high_risk"],
      "tag_logic": "OR",
      "exclude_values": []
    }
    ```
    *Note*: `ContactFilterRuleRequest.field` accepts `first_name`, `last_name`, `phone_number`, `email`, `created_at`, `source`, `assignee`, or `custom_<custom field id>`.

### Custom Fields
- `GET /api/v1/contacts/custom-fields/` -> `list[CustomField]`
- `POST /api/v1/contacts/custom-fields/` (`CustomFieldRequest`):
  ```json
  {
    "name": "order_id",
    "type": "text",
    "options": null
  }
  ```
  Allowed `type` enum: `text`, `number`, `date`, `boolean`, `single_select`, `multi_select`.
- `GET/PUT/PATCH /api/v1/contacts/custom-fields/{id}/` (`id`: UUID)
- `GET /api/v1/contacts/fields-names/` -> `list[str]`

### Tags
- `GET /api/v1/contacts/tags/` -> `list[Tag]` (`id` UUID, `name`, `created_at`, `updated_at`)
- `POST /api/v1/contacts/tags/` (`TagRequest`): `{"name": "cod_high_risk"}` -> `201 Tag`
- `GET/PUT/PATCH /api/v1/contacts/tags/{id}/` (`id`: UUID)

### Bulk Upload
- `POST /api/v1/contacts/contacts/bulk_upload/` (`multipart/form-data`: `csv_file`, optional `column_mapping`) -> `BulkContactUploadResponse` (`total_rows`, `created`, `updated`, `failed`, `errors`)
- `POST /api/v1/contacts/contacts/bulk_upload_text/` (`{"csv_text": "..."}`) -> `BulkContactTextResponse`

---

## 3. WhatsApp Integration Endpoints (`ACTION` & Inbound Polling Layer)

- `GET /integrations/external/whatsapp/agents/` -> `list[ExternalWhatsAppAgent]` (`id` UUID, `name`, `template_count`)
- `GET /integrations/external/whatsapp/templates/` (optional query `agent_uuid`) -> `list[ExternalWhatsAppTemplate]` (`id`, `name`, `language`, `category`)
- `GET /integrations/external/whatsapp/template-fields/` (query `template_id` required, `agent_uuid` optional) -> `list[ExternalWhatsAppTemplateField]` (`name`, `label`, `type`, `required`)
- `POST /integrations/external/whatsapp/send-template/` (`ExternalWhatsAppSendTemplateRequestRequest`):
  ```json
  {
    "agent_uuid": "<uuid | null>",
    "to": "+919876543210",
    "template_name": "order_confirm_en",
    "parameters": { "1": "Priya", "2": "ORD-1001" },
    "conversation_id": null,
    "template_components": null
  }
  ```
  Required: `to` (phone number or list of phone numbers), `template_name`.
- `POST /integrations/whatsapp-agent/send-template/` (`SendAgentWhatsAppTemplateRequestRequest`):
  Same payload as above plus optional `whatsapp_number` (string).
- `GET /integrations/whatsapp-conversation-by-number/`
  - **Query params**: `agent` (UUID or `'all'`), `campaign` (UUID or `'all'`), `has_user_replied` (boolean), `page` (int), `page_size` (int, max 100), `search` (phone number or profile name).
  - **Response 200 (Verified Live)**: Paginated envelope with keys `count`, `next`, `previous`, `results`, `total_conversations`.
- `GET /integrations/whatsapp-user/` -> `list[Whatsapp]` (includes `id`, `uuid`, `whatsapp_number`, `status`, `whatsapp_agent`, `manual_reply_enabled`, `max_conversation_time_minutes`, etc.).

---

## 4. Campaign & Voicebot Endpoints (Optional Follow-Up / Bonus)

- **Campaigns**: `/campaign/campaigns/`, `/campaign/leads/`, `/campaign/whatsapp-status/{campaign_uuid}/`
  - `POST /campaign/webhook/{campaign_uuid}/inbound/` is a trigger endpoint *into* Kipps workflow builder (external CRM -> Kipps), not an outbound webhook to our backend.
- **Voicebot (Bonus)**:
  - `GET/POST /speech/voicebot/` (`VoicebotList` / `Voicebot` with `prompt`, `user_language`, `language_switch_mode`, `tts_sarvam`, `webhook_url`, etc.)
  - `GET /speech/voicebot-templates/` & `POST /speech/voicebot-templates/{id}/instantiate/`

---

## 5. Assumptions & Open Questions

### Assumptions
1. **Auth Header Format**: OpenAPI declares `Authorization` as an `apiKey` header; DRF SimpleJWT (`TokenObtainPair`) typically expects `Authorization: Bearer <access>`. We will confirm whether `Bearer ` prefix is required in Milestone 2.
2. **Inbound Reply Polling**: Because `docs/openapi.yaml` defines no outbound webhook from Kipps to our server for incoming WhatsApp replies, `app/inbound.py` will poll `GET /integrations/whatsapp-conversation-by-number/` and process messages idempotently by message ID / timestamp hash.
3. **Custom Field Keys on Write**: `ContactCreateUpdateRequest.custom_fields` accepts key-value pairs; we assume field names (`order_id`, `risk_score`, etc.) or slugs map to created `CustomField` definitions, and will confirm exact key/type behavior against the live API in Milestone 2.
4. **Template `parameters` Format**: `parameters` is untyped (`{}`) in OpenAPI (`ExternalWhatsAppSendTemplateRequestRequest`); `template-fields/` exposes expected variable names, so we will verify whether `parameters` expects a list `["val1", "val2"]` or a dict `{"1": "val1"}` in Milestone 2.
5. **Human-in-Control Pause**: Since `Whatsapp.manual_reply_enabled` is a number-level setting and no per-contact bot-pause endpoint exists in OpenAPI, our backend implements per-customer pause via a local `customer_pauses` DB table + Kipps Contact tag `escalated` (suppressing all outbound templates/automation for that customer until the seller sends `resume`).

### Open Questions (for Live Verification in Milestone 2 — No Blocker for Milestone 1)
1. Does `POST /api/login/` accept your Kipps login email in the `username` field, or a separate username?
2. Does your Kipps account belong to multiple organizations (requiring `X-Organization-ID`), and is a WhatsApp Agent + approved templates already connected so we can test `send-template` in Milestone 2?
3. What is the exact JSON payload returned by `GET /integrations/whatsapp-conversation-by-number/` (message keys, sender role, timestamp, media URL fields)?
