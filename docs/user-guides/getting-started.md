# Getting Started (`docs/user-guides/getting-started.md`)

## Seeded Demo Company & Accounts
Running `python -m scripts.seed_demo` creates the demo company **"Himalayan Wholesale Traders Pvt. Ltd."** (`Asia/Kathmandu`, `NPR`) and 5 accounts (one for each RBAC role from Proposal §2.2):

| Role | Email | Default Dev Password | Capabilities |
|---|---|---|---|
| `owner_admin` | `owner@himalayan.example.com` | `Owner@Hisab2026!` | Full config, users, policies, approvals, audit, go-live |
| `accounts_manager` | `manager@himalayan.example.com` | `Manager@Hisab2026!` | Imports, mappings, parties, invoices, payments, exceptions, reports |
| `accounts_staff` | `staff@himalayan.example.com` | `Staff@Hisab2026!` | Operational due lists, party/contact notes, import viewing |
| `supervisor_approver` | `approver@himalayan.example.com` | `Approver@Hisab2026!` | Review, approve, edit, reject, or defer flagged reminders |
| `readonly_viewer` | `viewer@himalayan.example.com` | `Viewer@Hisab2026!` | Read-only KPIs and reports |

> Change all default passwords immediately outside local development.
