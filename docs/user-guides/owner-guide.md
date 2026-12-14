# Owner & Supervisor Guide (`docs/user-guides/owner-guide.md`)

**Audience:** `owner_admin` and `supervisor_approver` overseeing receivables collection policy, high-value approvals, daily executive summaries, AI Copilot queries, and PDF §16.1 Go-Live control.

---

## 1. Owner Dashboard (`/`)

The landing page gives an executive snapshot backed by live MySQL ground truth:
- **KPI Strip:** Total Outstanding (NPR), Open Invoices, Due Today, Upcoming (configured window), Overdue Total, Pending Approvals, Open Exceptions.
- **Ageing Breakdown:** `upcoming`, `due_today`, `1-7`, `8-15`, `16-30`, `31-60`, `60+ days`, and `due_date_missing`.
- **Top Debtor Parties & Funnel:** Highest outstanding debtors and reminder status funnel (`queued`, `sent`, `delivered`, `failed`, `blocked`, `awaiting_approval`).
- **Sync Health & Freshness:** Live `data_as_of` badge showing when BUSY exports were last imported.

---

## 2. AI Copilot Assistant (English & Nepali — Zero Hallucination)

Click the bottom-right **`AI Copilot` / `AI सहायक`** widget on any page:
- Works in **English**, **Devanagari Nepali (`नेपाली`)**, and **Romanized Nepali** (e.g., `"kasko kati baki xa"`, `"aaja due kati xa"`, `"Namaste"`).
- **Strictly Database-Grounded:** Every customer name, invoice number, NPR balance, and approval count is queried live from MySQL (`services/ai_assistant/chatbot.py`). It never invents numbers, dates, or payment receipts.
- **Role-Aware Actions:** Owners/Supervisors can navigate directly to parties, open the Approval Inbox, inspect exceptions, or queue safe test reminders with one click.

---

## 3. Policy Editor & Simulator (`/settings`)

- Configure quiet hours (`20:00–08:00 Asia/Kathmandu`), allowed days/holidays, minimum outstanding threshold, frequency caps, channel priority (`WhatsApp -> SMS -> Email`), high-value approval thresholds, and **per-party consolidation**.
- Run **What-If Simulator** before activating a new policy version. Every activation is versioned, diffable, and supports one-click **Rollback**.
- **AI Drafting Toggle:** Enable/disable `AI_ENABLED`; all AI drafts pass strict factual + banned-phrase validation (no threats, waivers, discounts, or false receipt claims) with automatic fallback to approved fixed templates.

---

## 4. Approval Inbox (`/approvals`)

High-value or sensitive accounts never send automatically. In `/approvals`:
- Review the policy rule trigger, verified invoice/outstanding breakdown, customer opt-in preference, prior reminder timeline, and proposed bilingual text.
- Choose **Approve**, **Edit & Approve**, **Reject**, or **Defer** with mandatory audit comments.

---

## 5. PDF §16.1 Go-Live Gate & Admin Console (`/users`)

Live sending (`SEND_MODE=live`) stays **hard-locked** at both UI and API layers until:
1. Open **Admin -> Modes & Go-Live Checklist**.
2. Verify all **8 PDF §16.1 items** (BUSY mapping sign-off, BUSY reconciliation test date, owner-approved policy & bilingual templates, contacts & opt-out verification, approval roles assigned, backup/restore test confirmed, sandbox test scenarios passed, staff trained + support/rollback contact documented).
3. Click **Approve Go-Live Checklist**, then switch `SEND_MODE` from `dry_run`/`sandbox` -> `live` (initially with `pilot_allowlist` enabled!).
