# Dukaan Saathi — 5-Minute Hackathon Video Demo Script

**Total Runtime**: 5:00  
**Presenter**: Developer / Product Builder  
**Persona**: Meena, owner of *Jaipur Saree Mahal* (~80 orders/day, heavy COD volume)

---

## [0:00 – 0:45] Problem & Persona
- **Visual**: Slide / README header showing Meena's Jaipur saree store metrics (80 orders/day, ~70% COD, 25–30% RTO on unverified COD).
- **Narration**:
  > "Meet Meena, who runs Jaipur Saree Mahal, shipping 80 ethnic wear orders a day across India. Like most Indian D2C sellers, 70% of her orders are Cash-on-Delivery — and nearly 1 in 4 comes back as RTO because of fake numbers, impulse buys, or minor address gaps. Each RTO costs ₹150+ in round-trip shipping plus blocked saree inventory. Meena can't manually call 80 buyers every day. That's why we built **Dukaan Saathi** on Kipps.AI."

## [0:45 – 1:45] Dual-Channel Kipps.AI Architecture
- **Visual**: Show Mermaid diagram in [architecture.md](architecture.md) and open `docs/kipps_api_notes.md` + `scripts/bootstrap_kipps.py`.
- **Narration**:
  > "Dukaan Saathi uses **both** Kipps Contacts CMS and the Kipps WhatsApp Agent via direct API:
  > - **SAVE**: Kipps Contacts is our customer system of record with 8 custom fields (`order_id`, `order_value`, `payment_mode`, `risk_score`, `order_status`, `awb`, `language`, `last_intent`) and 5 lifecycle tags (`cod_high_risk`, `prepaid_converted`, `rto_saved`, `escalated`, `feedback_positive`).
  > - **ACTION & FOLLOW-UP**: Proactive messages go through approved multi-language WhatsApp templates (`send-template`), free-form replies use our `kipps_agent_prompt.md`, and `inbound.py` polls `/integrations/whatsapp-conversation-by-number/` idempotently."
- **Action**: Run `python scripts/bootstrap_kipps.py` live against Kipps (showing `created_fields`/`skipped_fields` and tags).

## [1:45 – 3:30] Live Accelerated Demo (`scripts/simulate_demo.py`)
- **Visual**: Terminal running `python scripts/simulate_demo.py`.
- **Walkthrough of the 4 scenarios as logs print**:
  1. **Scenario A (Smooth Order)**: Order arrives -> risk scored -> Hinglish confirmation sent -> buyer replies `"Haan 1 confirm"` -> AWB saved to Kipps Contact -> delivered -> 7 days later feedback request -> `"5 mast saree hai!"` -> `feedback_positive` tag + 10% reorder link.
  2. **Scenario B (Risky COD -> Prepaid + Voice Bonus)**: ₹3,200 COD order in high-risk pincode -> no reply at 4h (`FOLLOW-UP` nudge) -> at 6.5h marked `HIGH_RISK`, tagged `cod_high_risk`, sent ₹150-off UPI/Razorpay link + triggered Hindi Voicebot (`/speech/voicebot/`) -> buyer pays -> converted to `PREPAID` (`prepaid_converted` tag).
  3. **Scenario C (Angry Customer + Escalation + Pause)**: Buyer sends damaged photo + `"consumer court"` threat -> `ESCALATE` sends Meena a WhatsApp summary + suggested reply, tags `escalated`, and enables `CustomerPause` -> next message from buyer is suppressed (`human_in_control`) -> Meena replies `resume ORD-C-303` -> automation resumes cleanly.
  4. **Scenario D (Pre-RTO Recovery)**: Courier reports `DELIVERY_FAILED` -> Dukaan Saathi alerts buyer before RTO -> captures landmark, alternate `+91` phone, and evening slot -> courier updated, `RTO_AVERTED`, tagged `rto_saved`.
  5. **Weekly Report**: Shows Meena's weekly ROI summary (`confirmed`, `cod_to_prepaid_converted`, `rto_averted`, `estimated_money_saved_inr`).

## [3:30 – 4:30] Multilingual Support, Rules & Security Findings
- **Visual**: Show `locales/{en,hi,hinglish,ta}.yaml`, `rules.yaml`, `app/intents.py`, and `SECURITY_FINDINGS.md`.
- **Narration**:
  > "Dukaan Saathi detects English, Hindi, Hinglish, and Tamil automatically and replies in matching script. Return replacements under ₹1,000 with a photo are auto-approved via `rules.yaml` and written to `AuditLog`, while prompt-injection attempts are neutralized by treating customer messages strictly as data. During API integration we also documented real findings in `SECURITY_FINDINGS.md`, including the undocumented reCAPTCHA gate on `/api/login/` and credential exposure in the `Whatsapp` schema."

## [4:30 – 5:00] Impact & Closing
- **Visual**: `README.md` KPI section + passing `pytest` run (`python -m pytest -v`).
- **Narration**:
  > "By verifying COD orders upfront, converting high-risk COD to prepaid, and recovering failed deliveries before RTO, Dukaan Saathi targets a **20%+ reduction in RTO** while keeping Meena in full control whenever human empathy is needed. Everything is Dockerized, tested, and ready to deploy. Thank you!"
