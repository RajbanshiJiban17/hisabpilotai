# Operator Guide — Accounts Staff & Accounts Manager

**Audience:** `accounts_staff` and `accounts_manager` roles performing daily BUSY export validation, reconciliation, exception handling, and safe notification monitoring.

---

## 1. Daily Routine Checklist (10 Minutes)

1. **Confirm BUSY Data Freshness:** Check the **Data as-of** banner on `/` (Owner Dashboard) or `/imports`. Verify today's BUSY sync succeeded without a **Stale Data** warning.
2. **Inspect Import Jobs (`/imports`):**
   - Review row counts (`accepted` vs `quarantined`).
   - Click any job with quarantined rows (`ImportRowIssue`) to see exact validation reasons (missing due date, negative amount, duplicate bill).
   - Export corrected vouchers in **BUSY Desktop** (HisabPilot never edits BUSY directly).
3. **Resolve Exceptions (`/exceptions`):**
   - Triage `UNMATCHED_PAYMENT`, `AMBIGUOUS_PARTY`, `MISSING_CONTACT`, `DISPUTED_BALANCE`, and `STALE_DATA`.
   - Assign owners, add investigation notes, link unmatched receipts (`Payments` -> Manual Allocation or approve suggested FIFO matches), and mark resolved once corrected.
4. **Monitor Parties & Invoices (`/parties`, `/invoices`, `/payments`):**
   - Open any customer's **Party Dossier** to inspect their ledger, invoice ageing, payment allocations, contacts, consent/opt-out status, and reminder history.
   - Use **Customer Notes** or **Dispute Flags** when a customer queries a bill so automated reminders pause immediately.
5. **Run Operational Reports (`/reports`):**
   - Export all 8 standard reports (`Outstanding`, `Due & Overdue`, `Reminder Activity`, `Delivery Failure`, `Payment Reconciliation`, `Import & Sync Health`, `Approval & Exception`, `Audit`) to **CSV**, **XLSX**, or **Devanagari-safe PDF**.

---

## 2. Onboarding a Real BUSY Export Mapping (Accounts Manager)

1. Obtain an authentic sample `.csv` or `.xlsx` export from the business's **BUSY Desktop**.
2. Open **BUSY Imports (`/imports`)** -> **Column Mapping Wizard**.
3. Upload the sample file, map columns to HisabPilot canonical fields (`busy_party_code`, `invoice_number`, `due_date`, `outstanding_amount`, etc.), and run **Preview & Validate**.
4. Save and activate the verified mapping version (`v1` defaults are labeled `ASSUMED - verify with real export`).

---

## 3. Sandbox & Safe Delivery Diagnostics (`/notifications`)

- Before enabling real sends, keep `SEND_MODE=sandbox` (uses the **Sandbox Inbox** tab so zero real SMS/WhatsApp/Emails leave the office).
- Check the **Delivery Diagnostics** panel on `/notifications` to spot blockers (`QUEUE_PAUSED`, `STALE_DATA`, `SEND_MODE`, missing provider credentials).
- Use **Send Direct Test Message** to send a verified test reminder to an internal test phone/email and inspect delivery state (`sent` -> `delivered` / `failed` / `unknown`; `unknown` is never displayed as `delivered`).
- Use the **Do-Not-Contact & Opt-Outs** tab (`/notifications`) to review suppressed customers; only authorized managers/owners can re-enable opted-out contacts with a logged reason.
