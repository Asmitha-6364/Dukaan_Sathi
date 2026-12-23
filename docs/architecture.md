# Dukaan Saathi — System Architecture

## 1. End-to-End Architecture

```mermaid
flowchart TD
    Webhook["Store Trigger<br/>POST /orders/webhook (HMAC)<br/>or CSV / Google Sheet Poller"] --> Orch["FastAPI Orchestrator<br/>(state_machine.py, risk.py, rules.py)"]
    Orch -->|SAVE: Upsert Contact, 8 Custom Fields, 5 Tags| Contacts["Kipps Contacts CMS<br/>/api/v1/contacts/contacts/<br/>/api/v1/contacts/custom-fields/<br/>/api/v1/contacts/tags/"]
    Orch -->|ACTION & FOLLOW-UP: Proactive Templates| WA["Kipps WhatsApp Templates & Agent<br/>/integrations/external/whatsapp/send-template/"]
    WA -->|Customer Replies| Poller["inbound.py Idempotent Poller<br/>/integrations/whatsapp-conversation-by-number/"]
    Poller --> Intents["intents.py Classifier<br/>Strict JSON + Prompt-Injection Guard"]
    Intents --> Orch
    Orch -->|Step 5-6: AWB + Pre-RTO Tracking| Courier["courier_mock.py"]
    Orch -->|Step 4: COD-to-Prepaid Link| Pay["payments_mock.py"]
    Orch -->|Step 9: Seller Alert + CustomerPause| Escalate["escalation.py<br/>Human-in-Control Pause until 'resume'"]
    Orch -->|Step 12 Bonus: Hindi Reconfirm| Voice["Kipps Voicebot<br/>/speech/voicebot/"]
    Orch -->|State, AuditLog, Idempotency| DB[("SQLite + SQLAlchemy")]
    Sched["APScheduler<br/>(Nudge, Inbound Poll, Sheet Poll, Feedback, Weekly Report)"] --> Orch
```

## 2. 15-State Order Lifecycle

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> AWAITING_CONFIRMATION: Verify template sent
    AWAITING_CONFIRMATION --> CONFIRMED: Reply 1 confirm
    AWAITING_CONFIRMATION --> ADDRESS_CHANGE: Reply 2 address
    ADDRESS_CHANGE --> CONFIRMED: New address saved
    AWAITING_CONFIRMATION --> CANCELLED: Reply 3 cancel
    AWAITING_CONFIRMATION --> HIGH_RISK: 4h nudge + 6h no reply
    HIGH_RISK --> CONFIRMED: Prepaid link paid / confirmed
    CONFIRMED --> SHIPPED: Push to courier + AWB saved
    SHIPPED --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    OUT_FOR_DELIVERY --> DELIVERY_FAILED: Attempt failed
    DELIVERY_FAILED --> RTO_AVERTED: Landmark / slot collected (tag rto_saved)
    RTO_AVERTED --> DELIVERED
    DELIVERY_FAILED --> RTO: Unrecovered
    DELIVERED --> RETURN_REQUESTED: Return / replacement request
    RETURN_REQUESTED --> RESOLVED: Auto-approved via rules.yaml
    DELIVERED --> RESOLVED: Positive 7-day feedback
    AWAITING_CONFIRMATION --> ESCALATED: Angry / legal / low confidence
    DELIVERY_FAILED --> ESCALATED: Repeated failures >= 2
    RETURN_REQUESTED --> ESCALATED: Value > Rs 1000 or cash refund
    ESCALATED --> RESOLVED: Seller sends 'resume'
```

## 3. Dual-Channel SAVE / ACTION / FOLLOW-UP Loop
- **SAVE**: Every order lifecycle change, risk score, AWB, detected language, and tag (`cod_high_risk`, `prepaid_converted`, `rto_saved`, `escalated`, `feedback_positive`) is persisted to **Kipps Contacts** via `POST/PATCH /api/v1/contacts/contacts/`.
- **ACTION**: Proactive notifications (confirmation, prepaid link, tracking, delivery-failure recovery, seller escalation alerts, reorder offers, weekly summary) are sent via Kipps WhatsApp `send-template`, and high-risk COD orders trigger a Hindi Voicebot call (`/speech/voicebot/`).
- **FOLLOW-UP**: APScheduler runs 4-hour confirmation nudges, 6-hour high-risk prepaid offers, inbound reply polling, 7-day post-delivery feedback checks, and Sunday weekly reports.
