# WhatsApp Message Templates (`TEMPLATES.md`)

Create and submit these approved WhatsApp templates in the **Kipps.AI Dashboard -> WhatsApp -> Templates** so outbound proactive flows (`send-template`) work in **English (`en`)**, **Hindi (`hi`)**, **Hinglish (`hinglish`)**, and **Tamil (`ta`)**.

> **Note on Hinglish**: Meta WhatsApp Business approves Romanized Hinglish under `en` (or `en_IN`) locale with distinct template names (`*_hinglish`).

---

## 1. Order Confirmation (`dukaan_order_confirm_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` item_name, `{{4}}` amount, `{{5}}` payment_mode

- **`dukaan_order_confirm_en` (`en`)**:
  > Namaste {{1}}! Thank you for shopping with Jaipur Saree Mahal. Your order *{{2}}* ({{3}}, {{4}} - {{5}}) is received. Reply *1* to Confirm, *2* to Change Address, or *3* to Cancel.
- **`dukaan_order_confirm_hi` (`hi`)**:
  > नमस्ते {{1}} जी! जयपुर साड़ी महल से खरीदारी के लिए धन्यवाद। आपका ऑर्डर *{{2}}* ({{3}}, {{4}} - {{5}}) प्राप्त हुआ है। पक्का करने के लिए *1*, पता बदलने के लिए *2*, या रद्द करने के लिए *3* लिखें।
- **`dukaan_order_confirm_hinglish` (`en`)**:
  > Namaste {{1}} ji! Jaipur Saree Mahal se order karne ke liye dhanyavad. Aapka order *{{2}}* ({{3}}, {{4}} - {{5}}) ready hai. Confirm karne ke liye *1*, address change ke liye *2*, ya cancel karne ke liye *3* reply karein.
- **`dukaan_order_confirm_ta` (`ta`)**:
  > வணக்கம் {{1}}! ஜெய்ப்பூர் சாரி மஹாலில் வாங்கியதற்கு நன்றி. உங்கள் ஆர்டர் *{{2}}* ({{3}}, {{4}} - {{5}}) பெறப்பட்டது. உறுதிப்படுத்த *1*, முகவரி மாற்ற *2*, ரத்து செய்ய *3* என அனுப்பவும்.

---

## 2. 4-Hour Confirmation Reminder (`dukaan_confirm_nudge_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` item_name

- **`dukaan_confirm_nudge_en` (`en`)**:
  > Hi {{1}}, quick reminder to confirm your order *{{2}}* ({{3}}) so we can dispatch it today from Jaipur. Reply *1* to confirm or *3* to cancel.
- **`dukaan_confirm_nudge_hi` (`hi`)**:
  > नमस्ते {{1}} जी, कृपया अपने ऑर्डर *{{2}}* ({{3}}) की पुष्टि करें ताकि हम आज ही जयपुर से पार्सल भेज सकें। कन्फर्म के लिए *1* या रद्द करने के लिए *3* लिखें।
- **`dukaan_confirm_nudge_hinglish` (`en`)**:
  > Hi {{1}} ji, aapka order *{{2}}* ({{3}}) dispatch ke liye wait kar raha hai. Please *1* reply karke confirm karein ya *3* se cancel karein.
- **`dukaan_confirm_nudge_ta` (`ta`)**:
  > வணக்கம் {{1}}, உங்கள் ஆர்டர் *{{2}}* ({{3}}) இன்று அனுப்ப *1* என உறுதிப்படுத்தவும் அல்லது *3* என ரத்து செய்யவும்.

---

## 3. High-Risk COD -> Prepaid Offer (`dukaan_prepaid_offer_*`) — `MARKETING`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` discount, `{{4}}` payable_amount, `{{5}}` payment_link

- **`dukaan_prepaid_offer_en` (`en`)**:
  > Hi {{1}}, get an instant *{{3}} OFF* on your order *{{2}}* by paying online via UPI/Card! Pay only *{{4}}* here for priority dispatch: {{5}}
- **`dukaan_prepaid_offer_hi` (`hi`)**:
  > नमस्ते {{1}} जी, अपने ऑर्डर *{{2}}* पर UPI से ऑनलाइन पेमेंट करने पर पाएं *{{3}} की तुरंत छूट*! केवल *{{4}}* यहाँ पे करें: {{5}}
- **`dukaan_prepaid_offer_hinglish` (`en`)**:
  > Namaste {{1}} ji, apne order *{{2}}* par *{{3}} instant discount* paayein! UPI se sirf *{{4}}* pay karein aur priority delivery paayein: {{5}}
- **`dukaan_prepaid_offer_ta` (`ta`)**:
  > வணக்கம் {{1}}, உங்கள் ஆர்டர் *{{2}}* மீது *{{3}} தள்ளுபடி* பெற UPI மூலம் *{{4}}* மட்டும் செலுத்தவும்: {{5}}

---

## 4. Prepaid Conversion Confirmed (`dukaan_prepaid_confirmed_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` payment_id

- **`dukaan_prepaid_confirmed_en` (`en`)**:
  > Thank you {{1}}! Payment received ({{3}}) for order *{{2}}*. Your order is now Prepaid & Confirmed for priority dispatch.
- **`dukaan_prepaid_confirmed_hi` (`hi`)**:
  > धन्यवाद {{1}} जी! ऑर्डर *{{2}}* का पेमेंट ({{3}}) प्राप्त हो गया है। आपका ऑर्डर अब प्रीपेड और कन्फर्म है।
- **`dukaan_prepaid_confirmed_hinglish` (`en`)**:
  > Shukriya {{1}} ji! Order *{{2}}* ka payment ({{3}}) mil gaya hai. Aapka order Prepaid & Confirmed ho gaya hai!
- **`dukaan_prepaid_confirmed_ta` (`ta`)**:
  > நன்றி {{1}}! ஆர்டர் *{{2}}* க்கான கட்டணம் ({{3}}) பெறப்பட்டது. உங்கள் ஆர்டர் உறுதி செய்யப்பட்டது.

---

## 5. Order Shipped / Tracking (`dukaan_order_shipped_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` awb, `{{4}}` tracking_url

- **`dukaan_order_shipped_en` (`en`)**:
  > Great news {{1}}! Your order *{{2}}* has been shipped via courier. AWB: *{{3}}*. Track here: {{4}}
- **`dukaan_order_shipped_hi` (`hi`)**:
  > शुभ समाचार {{1}} जी! आपका ऑर्डर *{{2}}* भेज दिया गया है। AWB: *{{3}}*। ट्रैक करें: {{4}}
- **`dukaan_order_shipped_hinglish` (`en`)**:
  > Good news {{1}} ji! Aapka order *{{2}}* ship ho gaya hai. AWB: *{{3}}*. Yahan track karein: {{4}}
- **`dukaan_order_shipped_ta` (`ta`)**:
  > நல்ல செய்தி {{1}}! உங்கள் ஆர்டர் *{{2}}* அனுப்பப்பட்டது. AWB: *{{3}}*. ட்ராக் செய்யவும்: {{4}}

---

## 6. Out For Delivery (`dukaan_out_for_delivery_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` awb

- **`dukaan_out_for_delivery_en` (`en`)**:
  > Hi {{1}}, your order *{{2}}* (AWB {{3}}) is out for delivery today! Please keep your phone reachable.
- **`dukaan_out_for_delivery_hi` (`hi`)**:
  > नमस्ते {{1}} जी, आपका ऑर्डर *{{2}}* (AWB {{3}}) आज डिलीवरी के लिए निकला है। कृपया फोन चालू रखें।
- **`dukaan_out_for_delivery_hinglish` (`en`)**:
  > Hi {{1}} ji, aapka order *{{2}}* (AWB {{3}}) aaj delivery ke liye out hai. Please apna phone reachable rakhein.
- **`dukaan_out_for_delivery_ta` (`ta`)**:
  > வணக்கம் {{1}}, உங்கள் ஆர்டர் *{{2}}* (AWB {{3}}) இன்று டெலிவரிக்கு வருகிறது.

---

## 7. Pre-RTO Delivery Failure Alert (`dukaan_delivery_failed_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` failure_reason

- **`dukaan_delivery_failed_en` (`en`)**:
  > Alert {{1}}: Delivery attempt for order *{{2}}* failed ({{3}}). Before it returns to Jaipur, reply with a nearby *landmark*, *alternate phone*, and *preferred slot* (morning/evening).
- **`dukaan_delivery_failed_hi` (`hi`)**:
  > सूचना {{1}} जी: ऑर्डर *{{2}}* की डिलीवरी नहीं हो सकी ({{3}})। पार्सल वापस जाने से पहले कृपया नजदीकी *लैंडमार्क*, *वैकल्पिक नंबर* और *डिलीवरी समय* भेजें।
- **`dukaan_delivery_failed_hinglish` (`en`)**:
  > Alert {{1}} ji: Order *{{2}}* ki delivery attempt fail hui ({{3}}). Parcel RTO hone se pehle please apna *landmark*, *alternate number* aur *preferred slot* reply karein.
- **`dukaan_delivery_failed_ta` (`ta`)**:
  > தகவல் {{1}}: ஆர்டர் *{{2}}* டெலிவரி முயற்சி தோல்வி ({{3}}). அருகிலுள்ள *அடையாளம்*, *மாற்று எண்* மற்றும் *நேரத்தை* அனுப்பவும்.

---

## 8. Re-attempt Confirmed (`dukaan_reattempt_confirmed_*`) — `UTILITY`
Variables: `{{1}}` customer_name, `{{2}}` order_id, `{{3}}` preferred_slot

- **`dukaan_reattempt_confirmed_en` (`en`)**:
  > Thank you {{1}}! We have updated the courier with your details for order *{{2}}*. Re-attempt scheduled for *{{3}}*.
- **`dukaan_reattempt_confirmed_hi` (`hi`)**:
  > धन्यवाद {{1}} जी! ऑर्डर *{{2}}* के लिए आपकी जानकारी कूरियर को भेज दी गई है। *{{3}}* में पुनः डिलीवरी होगी।
- **`dukaan_reattempt_confirmed_hinglish` (`en`)**:
  > Dhanyavad {{1}} ji! Order *{{2}}* ke liye courier update kar diya gaya hai. Re-attempt *{{3}}* mein hoga.
- **`dukaan_reattempt_confirmed_ta` (`ta`)**:
  > நன்றி {{1}}! ஆர்டர் *{{2}}* மறு டெலிவரி *{{3}}* நேரத்தில் திட்டமிடப்பட்டது.

---

## 9. Live Order Status / Cancelled / Address Prompt — `UTILITY`
- `dukaan_order_status_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id, `{{3}}` status, `{{4}}` awb):
  - `en`: `Hi {{1}}, your order *{{2}}* is currently *{{3}}* (AWB: {{4}}).`
  - `hi`: `नमस्ते {{1}} जी, आपका ऑर्डर *{{2}}* अभी *{{3}}* स्थिति में है (AWB: {{4}})।`
  - `hinglish`: `Hi {{1}} ji, aapka order *{{2}}* abhi *{{3}}* status par hai (AWB: {{4}}).`
  - `ta`: `வணக்கம் {{1}}, உங்கள் ஆர்டர் *{{2}}* நிலை: *{{3}}* (AWB: {{4}}).`
- `dukaan_order_cancelled_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id)
- `dukaan_ask_new_address_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id)

---

## 10. Returns & Customer Escalation Ack — `UTILITY`
- `dukaan_return_photo_request_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id):
  - `en`: `Hi {{1}}, to check your return/replacement for order *{{2}}*, please reply with a clear *photo* of the saree and tag.`
  - `hi`: `नमस्ते {{1}} जी, ऑर्डर *{{2}}* के रिप्लेसमेंट के लिए कृपया साड़ी की साफ *फोटो* भेजें।`
  - `hinglish`: `Hi {{1}} ji, order *{{2}}* ke replacement check ke liye please saree ki clear *photo* bhejein.`
  - `ta`: `வணக்கம் {{1}}, ஆர்டர் *{{2}}* மாற்றத்திற்கு புடவையின் தெளிவான *புகைப்படத்தை* அனுப்பவும்.`
- `dukaan_return_approved_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id, `{{3}}` reason):
  - `en`: `Good news {{1}}! Your replacement for order *{{2}}* ({{3}}) is approved. Pickup & new dispatch details will follow shortly.`
  - `hi`: `नमस्ते {{1}} जी, ऑर्डर *{{2}}* ({{3}}) का रिप्लेसमेंट मंजूर हो गया है। पिकअप की जानकारी जल्द मिलेगी।`
  - `hinglish`: `Good news {{1}} ji! Order *{{2}}* ({{3}}) ka replacement approve ho gaya hai. Jaldi pickup update milega.`
  - `ta`: `நல்ல செய்தி {{1}}! ஆர்டர் *{{2}}* ({{3}}) மாற்றம் அனுமதிக்கப்பட்டது.`
- `dukaan_escalation_customer_ack_{en,hi,hinglish,ta}` (`{{1}}` name, `{{2}}` order_id):
  - `en`: `Hi {{1}}, Meena (store owner) has been notified about your order *{{2}}* and will personally assist you shortly.`
  - `hi`: `नमस्ते {{1}} जी, आपकी बात मीना जी (दुकान संचालिका) तक पहुंचा दी गई है। वे स्वयं आपसे जल्द बात करेंगी।`
  - `hinglish`: `Hi {{1}} ji, aapka message Meena ji (store owner) ko bhej diya gaya hai. Woh khud aapko jaldi reply karengi.`
  - `ta`: `வணக்கம் {{1}}, உங்கள் ஆர்டர் *{{2}}* குறித்து உரிமையாளர் மீனாவுக்கு தெரிவிக்கப்பட்டுள்ளது. விரைவில் தொடர்பு கொள்வார்.`

---

## 11. Seller Escalation, Resume Ack, Feedback & Weekly Report
- **`dukaan_seller_escalation` (`en`)** (`{{1}}` order_id, `{{2}}` sentiment, `{{3}}` summary, `{{4}}` suggested_reply):
  > *ESCALATION ALERT* for Order *{{1}}* ({{2}}): {{3}} | *Suggested Reply*: "{{4}}" | Reply *resume {{1}}* once resolved to re-enable bot.
- **`dukaan_seller_resume_ack` (`en`)** (`{{1}}` order_id, `{{2}}` resumed_bool):
  > Automation resume for *{{1}}*: {{2}}.
- **`dukaan_feedback_request_{en,hi,hinglish,ta}`** (`{{1}}` name, `{{2}}` order_id):
  - `en`: `Hi {{1}}, how did you like your saree from order *{{2}}*? Reply with a rating 1–5!`
  - `hi`: `नमस्ते {{1}} जी, ऑर्डर *{{2}}* की साड़ी आपको कैसी लगी? कृपया 1 से 5 में रेटिंग दें।`
  - `hinglish`: `Hi {{1}} ji, order *{{2}}* ki saree kaisi lagi? Please 1 se 5 rating reply karein!`
  - `ta`: `வணக்கம் {{1}}, ஆர்டர் *{{2}}* புடவை எப்படி இருந்தது? 1–5 மதிப்பீடு அனுப்பவும்.`
- **`dukaan_reorder_offer_{en,hi,hinglish,ta}`** (`{{1}}` name, `{{2}}` reorder_link)
- **`dukaan_weekly_report` (`en`)** (`{{1}}` period, `{{2}}` confirmed, `{{3}}` prepaid_converted, `{{4}}` rto_averted, `{{5}}` money_saved, `{{6}}` auto_resolved, `{{7}}` escalated):
  > *Dukaan Saathi Weekly Report ({{1}})*: Confirmed: {{2}} | COD->Prepaid: {{3}} | RTO Averted: {{4}} (Est. Saved: {{5}}) | Auto-Resolved: {{6}} | Escalated: {{7}}.
