# Dukaan Saathi — Autonomous WhatsApp Post-Purchase & RTO Reduction Agent

Built for **Kipps.AI Developer Hackathon Season 2 (Customer Support Track)**.

![Dukaan Saathi Architecture](docs/assets/architecture_workflow.png)

---

## 1. Problem Statement
Small Indian D2C sellers like **Meena**, who runs *Jaipur Saree Mahal* shipping **~80 orders a day**, face severe revenue loss from Cash-on-Delivery (COD) **Return-to-Origin (RTO)**—often 15–30% of orders—driven by unverified buyers, incomplete addresses, missed courier attempts, and delayed support across regional languages. Each failed COD order costs ₹120–₹180 in two-way shipping while locking up inventory for weeks, yet small merchants lack the bandwidth to manually confirm every order, nudge unresponsive buyers to pay online, or intervene before a failed delivery returns. Without automated, multilingual post-purchase orchestration on WhatsApp and clean escalation for sensitive cases, sellers suffer avoidable RTOs, slow query resolution, and lost repeat sales.

---

## 2. Solution & Target Impact
**Dukaan Saathi** is an autonomous post-purchase WhatsApp orchestrator powered by **Kipps.AI** that runs a **SAVE → ACTION → FOLLOW-UP** loop across **15 order states** (`NEW` through `RESOLVED` / `ESCALATED`):

- **Target Success Metric**: **20%+ reduction in COD RTO rate** through pre-dispatch WhatsApp confirmation, risk-scored COD-to-prepaid conversion offers, Hindi voicebot reconfirmation, and pre-RTO courier failure recovery.
- **12 Automated Steps**: Trigger (Webhook / CSV-Sheet Poller) → Save to Kipps Contacts → Verify (EN/HI/Hinglish/TA) → Decide COD Risk → 4h Nudge & 6h Prepaid Link → Voicebot Bonus → Courier AWB Dispatch → Pre-RTO Failure Recovery → Strict-JSON Intent Resolution → `rules.yaml` Return Auto-Approval → Human-in-Control Escalation & Pause → 7-Day Feedback & Weekly ROI Report.

![12-Step Workflow and Demo Scenarios](docs/assets/order_lifecycle_workflow.png)

---

## 3. Demo Walkthrough Video & Preview

> **Watch the full walkthrough video**: [dukaan_saathi_demo.mp4](docs/assets/dukaan_saathi_demo.mp4) | **5-Minute Presenter Script**: [docs/demo_script.md](docs/demo_script.md)

![Dukaan Saathi Demo Preview](docs/assets/demo_preview.gif)

---

## 4. How We Used Kipps.AI

We built **Dukaan Saathi** around **Kipps.AI** as a dual-channel post-purchase engine: **Kipps Contacts** acts as our customer system of record (`SAVE`), storing live `order_id`, `order_value`, `payment_mode`, `risk_score`, `order_status`, `awb`, `language`, and `last_intent` custom fields alongside lifecycle tags (`cod_high_risk`, `prepaid_converted`, `rto_saved`, `escalated`, `feedback_positive`) via `POST`/`PATCH /api/v1/contacts/contacts/`. On the messaging channel (`ACTION` & `FOLLOW-UP`), our FastAPI orchestrator dispatches multilingual proactive notifications through `/integrations/external/whatsapp/send-template/`, guides free-form replies via [kipps_agent_prompt.md](kipps_agent_prompt.md), and polls `/integrations/whatsapp-conversation-by-number/` idempotently in [app/inbound.py](app/inbound.py) to classify intents and route replies. All calls authenticate via Kipps `Api-Key` with auto-resolved `X-Organization-ID`, and unresponsive `HIGH_RISK` COD orders also trigger a Hindi reconfirmation voicebot via `/speech/voicebot/`.

### Exact Kipps.AI Endpoint Mapping

| Layer | Kipps.AI Endpoint | Purpose in Dukaan Saathi | Code Location |
|---|---|---|---|
| **Auth & Tenant** | `GET /tenant/organizations/` | Auto-resolve `X-Organization-ID` UUID when `KIPPS_ORG_ID` is unset | [app/kipps/client.py](app/kipps/client.py) |
| **Auth** | `Authorization: Api-Key <KIPPS_API_KEY>` (or `POST /api/login/`) | Server-to-server authentication (`Api-Key` bypasses `/api/login/` reCAPTCHA gate) | [app/kipps/client.py](app/kipps/client.py) |
| **SAVE (Schema)** | `GET / POST /api/v1/contacts/custom-fields/` | Idempotent bootstrap of 8 custom fields (`order_id`, `order_value`, `payment_mode`, `risk_score`, `order_status`, `awb`, `language`, `last_intent`) | [app/kipps/bootstrap.py](app/kipps/bootstrap.py) |
| **SAVE (Tags)** | `GET / POST /api/v1/contacts/tags/` | Idempotent bootstrap of 5 lifecycle tags (`cod_high_risk`, `prepaid_converted`, `rto_saved`, `escalated`, `feedback_positive`) | [app/kipps/bootstrap.py](app/kipps/bootstrap.py) |
| **SAVE (Records)** | `GET /api/v1/contacts/contacts/?search=<phone>`<br/>`POST /api/v1/contacts/contacts/`<br/>`PATCH /api/v1/contacts/contacts/{id}/` | Resolve canonical contact UUID, create contact on order trigger, and merge custom fields + tags on every state transition | [app/kipps/client.py](app/kipps/client.py), [app/state_machine.py](app/state_machine.py) |
| **ACTION (Templates)** | `GET /integrations/external/whatsapp/agents/`<br/>`GET /integrations/external/whatsapp/templates/`<br/>`POST /integrations/external/whatsapp/send-template/` | Discover agents/templates and dispatch proactive WhatsApp templates (confirmation, 4h nudge, prepaid offer, AWB, pre-RTO alert, escalation, feedback, weekly report) | [app/kipps/client.py](app/kipps/client.py), [templates/TEMPLATES.md](templates/TEMPLATES.md) |
| **FOLLOW-UP (Inbound)** | `GET /integrations/whatsapp-conversation-by-number/` | Idempotent polling of customer & seller WhatsApp replies (isolated so a webhook can drop in later) | [app/inbound.py](app/inbound.py) |
| **VOICE (Bonus)** | `GET / POST /speech/voicebot/`<br/>`GET /speech/voicebot-templates/` | Ensure & trigger Hindi COD reconfirmation voicebot for unresponsive `HIGH_RISK` COD orders | [app/kipps/client.py](app/kipps/client.py), [app/state_machine.py](app/state_machine.py) |

### Verification Status (Live Account vs. Mock Mode)
- **Verified Live (`https://backend.kipps.ai` with `Authorization: Api-Key ...`)**:
  - `GET /tenant/organizations/` (`200 OK`, org ID auto-resolved)
  - `GET / POST /api/v1/contacts/custom-fields/` (all 8 custom fields created `201 Created` & idempotent on re-run)
  - `GET / POST /api/v1/contacts/tags/` (all 5 tags created `201 Created` & idempotent on re-run)
  - `GET / POST / PATCH /api/v1/contacts/contacts/` (live test contact `+91******0001` created and patched with merged tags & custom fields)
  - `GET /integrations/external/whatsapp/agents/`, `GET /integrations/whatsapp-user/`, `GET /integrations/whatsapp-conversation-by-number/` (`200 OK`; live org currently has `0` linked WhatsApp numbers/agents)
- **Verified Offline (`MOCK_KIPPS=true` & `httpx.MockTransport`)**:
  - Full template dispatch, inbound reply polling, voicebot setup/trigger, and all 4 end-to-end scenarios (`38/38` pytest tests passing).

---

## 5. Architecture Diagram (Mermaid)

```mermaid
flowchart TD
    Trigger["Order Trigger<br/>POST /orders/webhook (HMAC) / CSV Poller"] --> Orch["FastAPI Orchestrator<br/>(state_machine.py, risk.py, rules.py)"]
    Orch -->|SAVE: Upsert Contact, Custom Fields, Tags| KippsContacts["Kipps Contacts CMS<br/>/api/v1/contacts/*"]
    Orch -->|ACTION & FOLLOW-UP: Approved Templates| KippsWA["Kipps WhatsApp Agent & Templates<br/>/integrations/external/whatsapp/send-template/"]
    KippsWA -->|Customer & Seller Replies| Inbound["inbound.py Idempotent Poller<br/>/integrations/whatsapp-conversation-by-number/"]
    Inbound --> Intents["intents.py Classifier<br/>Strict JSON + Prompt-Injection Guard"]
    Intents --> Orch
    Orch -->|Push AWB & Catch Failures| Courier["courier_mock.py"]
    Orch -->|Prepaid Conversion Link| Pay["payments_mock.py"]
    Orch -->|Alert Seller + Pause Bot| Escalate["escalation.py (CustomerPause)"]
    Orch -->|Bonus Hindi Call| Voice["Kipps Voicebot<br/>/speech/voicebot/"]
    Orch -->|State & AuditLog| SQLite[("SQLite + SQLAlchemy")]
```

Full 15-state lifecycle diagram: [docs/architecture.md](docs/architecture.md).

---

## 6. Decision Tables

### A. COD Risk Scoring (`app/risk.py`)
| Factor | Condition | Points |
|---|---|---:|
| Payment Mode | `COD` (`PREPAID` = 0) | +30 |
| Order Value | `>= ₹3,000` (`>= ₹1,500` = +10) | +20 |
| Buyer History | First-time buyer | +15 |
| Prior RTO | Previous RTO / `cod_high_risk` | +25 |
| Pincode Risk | High-RTO pincode (`110094`, `201301`, etc.) or remote prefix (`79`, `85`, `19`) | +15 |
| Engagement | No reply to confirmation/nudge | +15 |

- **Score `>= 60` (`HIGH`)**: Tagged `cod_high_risk` in Kipps Contacts; triggers 5% prepaid discount UPI link + Hindi voicebot bonus.

### B. Return & Escalation Rules (`rules.yaml`, `app/rules.py`, `app/escalation.py`)
| Scenario | Decision | Audit Action |
|---|---|---|
| `damaged` or `wrong_item`, `<= ₹1,000`, photo attached | Auto-approve replacement (`RESOLVED`) | `return_auto_approved` |
| Missing photo on eligible return | Request clear photo (`RETURN_REQUESTED`) | `return_photo_requested` |
| `> ₹1,000`, `changed_mind`, or cash refund | Escalate to Meena + pause bot | `escalation_triggered` |
| `angry` sentiment / legal keywords (`consumer court`, `lawyer`) | Escalate to Meena + pause bot | `escalation_triggered` |
| Low LLM confidence (`< 0.50`) or prompt injection | Escalate to Meena + pause bot | `escalation_triggered` |
| Repeated delivery failures (`>= 2` attempts) | Escalate to Meena + pause bot | `escalation_triggered` |

**Per-Customer Pause Design**: Because Kipps' `manual_reply_enabled` flag is number-level rather than per-contact, Dukaan Saathi maintains a `customer_pauses` SQLite table alongside the `escalated` Kipps Contact tag. When paused, all automated outbound templates and automated inbound replies for that phone number are suppressed until Meena replies `resume <order_id|phone>` (or calls `POST /escalations/resume`).

---

## 7. Multilingual Support & Templates
- **Locale Packs**: [locales/en.yaml](locales/en.yaml), [locales/hi.yaml](locales/hi.yaml), [locales/hinglish.yaml](locales/hinglish.yaml), [locales/ta.yaml](locales/ta.yaml)
- **Language Detection**: Detects script/markers from the customer's first reply (`app/intents.py`), updates Kipps Contact `language`, and sends matching templates ([templates/TEMPLATES.md](templates/TEMPLATES.md)).
- **Dashboard Prompt**: Paste [kipps_agent_prompt.md](kipps_agent_prompt.md) into your Kipps WhatsApp Agent.

---

## 8. Setup, API Endpoints & Running Locally

### Installation
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

### Environment Variables (`.env`)
| Variable | Description |
|---|---|
| `MOCK_KIPPS` | `true` for offline mock client; `false` for live Kipps API |
| `KIPPS_BASE_URL` | Kipps backend URL (`https://backend.kipps.ai`) |
| `KIPPS_API_KEY` | Recommended server-to-server API key (`Authorization: Api-Key ...`) |
| `KIPPS_EMAIL` / `KIPPS_PASSWORD` | Kipps login credentials (`POST /api/login/` has a reCAPTCHA gate) |
| `KIPPS_ORG_ID` / `KIPPS_AGENT_UUID` | Optional overrides (`X-Organization-ID` auto-resolved if unset) |
| `SELLER_PHONE` | Meena's WhatsApp number in E.164 (`+91...`) |
| `LLM_API_KEY` | Optional OpenAI-compatible key (falls back to deterministic classifier) |
| `WEBHOOK_SECRET` | Shared secret / HMAC key for `POST /orders/webhook` |
| `DATABASE_URL` | SQLite URL (`sqlite:///./dukaan_saathi.db`) |

### Bootstrap, Run Server, or Run Accelerated Demo
```bash
# 1. Bootstrap Kipps custom fields & tags
python scripts/bootstrap_kipps.py

# 2. Run accelerated 4-scenario demo (offline)
python scripts/simulate_demo.py

# 3. Start FastAPI + APScheduler server
uvicorn app.main:app --reload --port 8000

# 4. Run full test suite (38 tests)
python -m pytest -v
```

### Docker
```bash
docker compose up --build
```

### FastAPI Endpoints
- `GET /health` — service health & mode
- `POST /orders/webhook` — ingest order (HMAC `X-Webhook-Signature` or `X-Webhook-Secret`, rate-limited, `+91` E.164 validated)
- `POST /orders/sync-sheet` — poll CSV / Google Sheet URL idempotently
- `POST /payments/mock/callback` — confirm UPI/Razorpay conversion (`COD` → `PREPAID`)
- `POST /inbound/poll` — poll Kipps WhatsApp conversations
- `POST /courier/dispatch/{order_id}` & `POST /courier/event` — dispatch & simulate courier tracking (`DELIVERY_FAILED` → `RTO_AVERTED`)
- `POST /escalations/resume` — resume automation after human intervention
- `POST /scheduler/nudge-sweep` & `POST /scheduler/feedback-sweep` — trigger scheduled sweeps
- `GET / POST /reports/weekly` — preview or send Meena's weekly ROI summary
- `POST /voice/reconfirm/{order_id}` — trigger Hindi voicebot reconfirmation
- `GET /orders/{order_id}` — inspect order state (with masked phone)

---

## 9. Security Controls & Kipps API Findings
- **Application Security**: HMAC-SHA256 / shared-secret webhook verification, sliding-window rate limiter, strict `+91` E.164 validation, phone number redaction in all logs/errors, `<customer_message>` prompt-injection isolation, and immutable `AuditLog`.
- **Kipps API Security Findings**: Documented in [SECURITY_FINDINGS.md](SECURITY_FINDINGS.md) and [docs/kipps_api_notes.md](docs/kipps_api_notes.md), including the undocumented reCAPTCHA gate on `POST /api/login/`, plaintext credential fields declared in `GET /integrations/whatsapp-user/` schema, missing `/api/token/refresh/` endpoint, and integer vs. UUID ID mismatch in `view-details`.

---

## 10. Limitations & Future Work
- **Polling vs. Inbound Webhook**: Kipps' published OpenAPI schema (`docs/openapi.yaml`) exposes conversation polling (`GET /integrations/whatsapp-conversation-by-number/`) rather than an outbound WhatsApp webhook to external servers; `app/inbound.py` isolates polling so a webhook can replace it cleanly.
- **WhatsApp Number Onboarding**: Live Kipps Contacts CRUD/tags/custom fields are verified on our live org, while live WhatsApp template delivery requires linking a WhatsApp Business number & approving templates from [templates/TEMPLATES.md](templates/TEMPLATES.md).
- **Production Logistics & Payments**: Swap `courier_mock.py` and `payments_mock.py` with live Shiprocket/Delhivery and Razorpay Payment Links webhooks behind the existing interfaces.
