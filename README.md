# Dukaan Saathi — Autonomous WhatsApp Post-Purchase & RTO Reduction Agent

Built for **Kipps.AI Developer Hackathon Season 2 (Customer Support Track)**.

---

## 1. Problem & Persona
**Persona**: **Meena**, owner of *Jaipur Saree Mahal* (Jaipur, Rajasthan), shipping **~80 saree orders/day** across India.

Small Indian D2C sellers lose 15–30% of Cash-on-Delivery (COD) revenue to **Return-to-Origin (RTO)** caused by:
- Impulse or unverified COD orders and mistyped addresses
- Delivery attempts failing when couriers can't reach buyers or find landmarks
- Slow manual WhatsApp replies in English/Hindi/Hinglish/Tamil, leading to unnecessary cancellations or angry escalations

Every RTO costs ₹120–₹180 in two-way logistics plus weeks of locked saree inventory.

---

## 2. Solution
**Dukaan Saathi** is an autonomous post-purchase WhatsApp orchestrator powered by **Kipps.AI** that runs a **SAVE -> ACTION -> FOLLOW-UP** loop across 15 order states:
1. **Trigger & Save**: Ingests orders from store webhooks (`POST /orders/webhook`) or Google Sheet/CSV (`store_sheet.py`) and syncs customer/order state to **Kipps Contacts**.
2. **Verify & Score**: Computes a rules-based COD risk score (`risk.py`) and sends localized WhatsApp confirmation templates (`1` Confirm / `2` Change Address / `3` Cancel).
3. **Nudge & Convert**: Sends a 4-hour reminder nudge; if still unanswered at 6 hours, marks `HIGH_RISK`, tags `cod_high_risk`, triggers a Hindi Voicebot call (bonus), and sends an instant-discount Razorpay/UPI prepaid link.
4. **Ship & Catch Failures Pre-RTO**: Pushes confirmed orders to courier (`courier_mock.py`), saves AWB on Kipps Contacts, and on `DELIVERY_FAILED` collects landmark + alternate phone + slot *before* RTO (`rto_saved`).
5. **Multilingual Support & Smart Returns**: Classifies inbound replies in English, Hindi, Hinglish, and Tamil into strict JSON (`intents.py`) with prompt-injection guards, and evaluates returns/replacements via `rules.yaml` with full audit logging.
6. **Human-in-Control Escalation**: Detects angry sentiment, legal threats, high order value, low confidence, or repeated failures; alerts Meena with a 1-paragraph summary + suggested reply; tags `escalated`; and pauses automation until Meena replies `resume`.
7. **Re-engage & Report**: Sends 7-day post-delivery feedback requests (positive -> reorder link + `feedback_positive`; negative -> escalate) and weekly ROI reports to Meena.

**Target Success Metric**: **20%+ reduction in COD RTO rate** through pre-dispatch verification, high-risk COD-to-prepaid conversion, and pre-RTO delivery recovery.

---

## 3. Architecture Diagram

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

---

## 4. Exactly How Kipps.AI Is Used (Endpoints & Integration)

### A. Kipps Contacts CMS (`SAVE` Layer)
Implemented in [app/kipps/client.py](app/kipps/client.py), [app/kipps/bootstrap.py](app/kipps/bootstrap.py), and [app/state_machine.py](app/state_machine.py):
- `GET / POST /api/v1/contacts/custom-fields/` — bootstraps 8 custom fields: `order_id`, `order_value`, `payment_mode`, `risk_score`, `order_status`, `awb`, `language`, `last_intent`.
- `GET / POST /api/v1/contacts/tags/` — bootstraps 5 tags: `cod_high_risk`, `prepaid_converted`, `rto_saved`, `escalated`, `feedback_positive`.
- `GET /api/v1/contacts/contacts/?search=<phone>` — resolves canonical contact UUID by phone.
- `POST /api/v1/contacts/contacts/` & `PATCH /api/v1/contacts/contacts/{id}/` — idempotent contact upsert merging tags and custom fields on every state transition.

### B. Kipps WhatsApp Agent & Templates (`ACTION` & `FOLLOW-UP` Layer)
Implemented in [app/kipps/client.py](app/kipps/client.py), [app/inbound.py](app/inbound.py), [kipps_agent_prompt.md](kipps_agent_prompt.md), and [templates/TEMPLATES.md](templates/TEMPLATES.md):
- `GET /integrations/external/whatsapp/agents/` & `GET /integrations/external/whatsapp/templates/` — agent & template discovery.
- `POST /integrations/external/whatsapp/send-template/` (and `/integrations/whatsapp-agent/send-template/`) — sends proactive templates (confirmation, 4h nudge, prepaid offer, AWB tracking, delivery failure alert, escalation summary, 7-day feedback, reorder offer, weekly report).
- `GET /integrations/whatsapp-conversation-by-number/` — polled idempotently by [app/inbound.py](app/inbound.py) (isolated so a direct webhook can drop in cleanly).

### C. Kipps Auth, Tenant & Voicebot Bonus
- `GET /tenant/organizations/` — resolves `X-Organization-ID` header automatically.
- `POST /api/login/` & `Authorization: Api-Key <KIPPS_API_KEY>` — documented in [docs/kipps_api_notes.md](docs/kipps_api_notes.md).
- `GET / POST /speech/voicebot/` & `GET /speech/voicebot-templates/` — Hindi COD reconfirmation voicebot setup/trigger for `HIGH_RISK` orders.

---

## 5. Decision Tables

### A. COD Risk Scoring (`app/risk.py`)
| Factor | Condition | Points |
|---|---|---:|
| Payment Mode | `COD` (`PREPAID` = 0) | +30 |
| Order Value | `>= ₹3,000` (`>= ₹1,500` = +10) | +20 |
| Buyer History | First-time buyer | +15 |
| Prior RTO | Previous RTO / `cod_high_risk` | +25 |
| Pincode Risk | High-RTO pincode or remote prefix | +15 |
| Engagement | No reply to confirmation/nudge | +15 |

- **Score `>= 60` (`HIGH`)**: Tagged `cod_high_risk`, triggers prepaid discount link + Hindi voicebot bonus.

### B. Return & Escalation Rules (`rules.yaml`, `app/rules.py`, `app/escalation.py`)
| Scenario | Decision | Audit Action |
|---|---|---|
| `damaged` or `wrong_item`, `<= ₹1,000`, photo attached | Auto-approve replacement (`RESOLVED`) | `return_auto_approved` |
| Missing photo | Request clear photo (`RETURN_REQUESTED`) | `return_photo_requested` |
| `> ₹1,000`, `changed_mind`, or cash refund | Escalate to Meena + pause bot | `escalation_triggered` |
| `angry` sentiment / legal keywords (`consumer court`, `lawyer`) | Escalate to Meena + pause bot | `escalation_triggered` |
| Low LLM confidence (`< 0.50`) or prompt injection | Escalate to Meena + pause bot | `escalation_triggered` |
| Repeated delivery failures (`>= 2` attempts) | Escalate to Meena + pause bot | `escalation_triggered` |

**Per-Customer Pause Design**: Because Kipps' `manual_reply_enabled` flag is number-level rather than per-contact, Dukaan Saathi maintains a `customer_pauses` SQLite table alongside the `escalated` Kipps Contact tag. When paused, all automated outbound templates and automated inbound replies for that phone number are suppressed until Meena replies `resume <order_id|phone>` (or calls `POST /escalations/resume`).

---

## 6. Setup & Environment Variables

### Local Setup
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
| `KIPPS_EMAIL` / `KIPPS_PASSWORD` | Kipps account credentials (note `/api/login/` has reCAPTCHA) |
| `KIPPS_ORG_ID` / `KIPPS_AGENT_UUID` | Optional overrides (org auto-resolved if unset) |
| `SELLER_PHONE` | Meena's WhatsApp number in E.164 (`+91...`) |
| `LLM_API_KEY` | Optional OpenAI-compatible key (falls back to deterministic classifier) |
| `WEBHOOK_SECRET` | Shared secret / HMAC key for `POST /orders/webhook` |
| `DATABASE_URL` | SQLite URL (`sqlite:///./dukaan_saathi.db`) |

### Bootstrap Kipps Schema & Run Server
```bash
python scripts/bootstrap_kipps.py
uvicorn app.main:app --reload --port 8000
```

### Docker
```bash
docker compose up --build
```

---

## 7. Demo Walkthrough & Testing
Run the full accelerated 4-scenario simulation (offline, zero setup required):
```bash
python scripts/simulate_demo.py
```
Run the complete automated test suite:
```bash
python -m pytest -v
```

---

## 8. Security & Limitations
- **Security Controls**: Shared-secret / HMAC-SHA256 webhook auth, per-IP sliding-window rate limiting, strict `+91` E.164 validation, phone redaction in logs, prompt-injection isolation (`<customer_message>`), and immutable `AuditLog`. See [SECURITY_FINDINGS.md](SECURITY_FINDINGS.md) for Kipps API findings observed during testing.
- **Limitations & Future Work**:
  - Kipps currently exposes polling (`/integrations/whatsapp-conversation-by-number/`) rather than a documented outbound WhatsApp message webhook; `app/inbound.py` is isolated so a webhook can replace polling without touching business logic.
  - Real courier (Shiprocket / Delhivery) and Razorpay Payment Links webhooks can replace `courier_mock.py` and `payments_mock.py` behind the same interfaces.
  - Live Kipps account currently has `0` linked WhatsApp numbers (`whatsapp-user count: 0`), so template sending was verified via `MockKippsClient` and `httpx.MockTransport` while Contacts CMS CRUD, custom fields, and tags were verified live.
