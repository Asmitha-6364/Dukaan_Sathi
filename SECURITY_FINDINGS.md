# Security Findings & Hardening Notes

This document records security observations made while inspecting the Kipps.AI OpenAPI specification (`docs/openapi.yaml`) and testing against our own Kipps account, as well as the security controls built into Dukaan Saathi.

> **Testing Scope**: All observations below were gathered solely from the published OpenAPI schema (`https://backend.kipps.ai/api/schema/`) and authorized calls using our own developer account and test data.

---

## 1. Kipps.AI API Observations (Schema Review & Live Account Checks)

### Finding 1: Undocumented reCAPTCHA Gate on `POST /api/login/`
- **Observation (Verified Live)**: `POST https://backend.kipps.ai/api/login/` with valid `username` and `password` (matching `TokenObtainPairRequest` in `docs/openapi.yaml`) fails with:
  - `HTTP 400 Bad Request`: `{"error": "Invalid or missing reCAPTCHA token."}`
- **Reproduction Steps**:
  1. Send `POST https://backend.kipps.ai/api/login/` with `Content-Type: application/json` and body `{"username": "<email>", "password": "<password>"}`.
  2. Observe `400 Bad Request` citing an undocumented reCAPTCHA field.
- **Impact & Mitigation**: Headless integrations cannot use password login directly; Dukaan Saathi supports `Authorization: Api-Key <KIPPS_API_KEY>` (verified live with `200`/`201` responses).

### Finding 2: Sensitive Credential Exposure in `Whatsapp` Schema (`GET /integrations/whatsapp-user/`)
- **Observation (`docs/openapi.yaml`)**: The `Whatsapp` response schema returned by `GET /integrations/whatsapp-user/` declares plaintext secret/token properties alongside connection metadata:
  - `whatsapp_access_token`
  - `whatsapp_webhook_token`
  - `freshchat_api_token`
- **Risk**: If any authenticated user in an organization can list WhatsApp integrations, returning raw Meta/Freshchat bearer tokens in a standard `GET` list response increases blast radius if a frontend session or JWT is leaked (and risks accidental logging).
- **Recommended Mitigation**: Return masked/write-only indicators (e.g., `has_whatsapp_access_token: true`) on `GET` endpoints and restrict raw token retrieval to a dedicated admin action.
- **Live Verification Status**: Live account returned `[]` (`whatsapp-user count: 0` — no WhatsApp number linked yet in this org), so raw field population could not be observed on live data yet.

### Finding 3: Missing Token Refresh Endpoint in Published OpenAPI Schema
- **Observation (`docs/openapi.yaml`)**: `POST /api/login/` returns both `access` and `refresh` JWTs (`TokenObtainPair`), but no `/api/token/refresh/` (or `/api/login/refresh/`) endpoint is exposed in the published OpenAPI schema.
- **Risk**: Long-running backend integrations without a documented refresh endpoint must either use long-lived API keys or re-authenticate on expiry.
- **Mitigation in Dukaan Saathi**: Prefer `KIPPS_API_KEY` (`Authorization: Api-Key ...`), and keep JWT fallback handling in `RealKippsClient` strictly in memory.

### Finding 4: Inconsistent Identifier Types in Contact Lookup vs. Update
- **Observation (`docs/openapi.yaml` + Live Verification)**: `GET /api/v1/contacts/view-details/{phone_number}/` (`ContactMetaResponse`) types `id` as `integer | null`, whereas `GET/PATCH /api/v1/contacts/contacts/{id}/` requires a `uuid` path parameter (e.g. `c3c6ad31-2680-423a-9bea-010dd22d1ffd` observed live).
- **Impact**: Naive callers passing `view-details` IDs to `PATCH /contacts/{id}/` will receive 404/validation errors.
- **Mitigation in Dukaan Saathi**: `RealKippsClient.find_contact_by_phone()` resolves contacts through `GET /api/v1/contacts/contacts/?search=<phone>` to obtain the canonical UUID, and `upsert_contact()` merges tags and custom fields via `PATCH`.

---

## 2. Dukaan Saathi Application Security Controls
- **Webhook Authentication**: `POST /orders/webhook` enforces shared-secret / HMAC-SHA256 signature verification (`X-Webhook-Signature` / `X-Webhook-Secret`) using constant-time comparison.
- **Rate Limiting**: In-memory sliding-window rate limiter on inbound webhook endpoints.
- **Input Validation**: Strict E.164 Indian mobile validation (`+91[6-9]\d{9}`) before persisting or calling Kipps.
- **PII Log Redaction**: `redact_phone()` and `redact_phones_in_text()` mask middle digits in logs and exceptions.
- **Prompt Injection Defense**: Customer WhatsApp text is strictly delimited as untrusted data in `intents.py` and `kipps_agent_prompt.md`, and deterministic business rules (`rules.yaml`) govern refunds/replacements.
- **Audit Trail**: All auto-approvals, escalations, and pause/resume actions are logged to the `audit_logs` SQLite table.
