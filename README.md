# Donation Inventory Tracker

A full-stack, mobile-friendly web application for tracking in-kind donations from **donor intake** to **verified shelter and old-age home delivery**.

Built with a zero-dependency **Python 3 + SQLite** REST API backend and a responsive **HTML5 / CSS3 / JavaScript** single-page frontend — making it simple to run locally, inspect academically, and deploy anywhere with Python 3.10+.

---

## Core Features

### 1. User Roles & Access Control (RBAC)
- **Admin**: Manages partner shelters, configures staple low-stock thresholds, approves/rejects outbound dispatches, manages user accounts, views the immutable audit ledger, and accesses donor contact details.
- **Volunteer / Staff**: Logs incoming donations, updates item conditions/wash status, records damaged/expired write-offs, packs approved dispatches, and completes handover confirmations with digital signatures.
- **Shelter Representative**: Views dispatch-ready stock, submits monthly item wishlists for their shelter, tracks incoming deliveries, and confirms receipt of delivered packages.

### 2. Donation Intake & Cataloging
- Donor registration with name, phone/email, donation date, collection drive, and an **Anonymous Walk-In Donor** toggle.
- **Dynamic Category Forms**:
  - **Groceries**: Expiry date (blocks past dates), units (`kg`, `liters`, `packs`, `cans`, `boxes`, `bottles`, `units`), staple flag.
  - **Clothes**: Size (`XS`–`XXL`, `Kids`, `Free Size`), gender, wash status (`Washed & Ready` / `Needs Washing`), senior-friendly flag.
  - **Books**: Language, genre, large-print (senior-friendly) flag.
- Multi-item intakes generate unique batch codes (auto or custom), shelf/rack locations, and a unified **Donor Acknowledgment Receipt** (printable & downloadable PDF).

### 3. Inventory Tracking & Automated Alerts
- **Real-Time Stock Math**: Stock increases immediately on intake (`IN`) and deducts **only** when an approved dispatch is marked **Packed** or **Delivered** (`OUT`) — never double-deducted.
- **Expiry & Low-Stock Alerts**: Flags groceries expiring within **14 days** (urgent) and **15–30 days** (warning), highlights staple items below Admin thresholds, and holds unwashed clothes from dispatch.
- **Search & Filtering**: Filter by category, shelter suitability (`senior_friendly`, `large_print`, `regional_language`, `wash_ready`, `staple`), condition, and alert status.

### 4. Shelter Requests, Dispatch & Handover
- Store shelter/old-age home profiles alongside active monthly wishlists.
- Outbound allocation blocks expired groceries, damaged goods, unwashed clothing, and over-allocation.
- Full dispatch lifecycle: `Pending Approval → Approved → Packed (Stock Deducted) → Delivered → Confirmed`.
- Generates printable & PDF **Packing Slips / Delivery Manifests**.
- Mobile-friendly **Handover Confirmation** captures delivery date, volunteer name, recipient name, notes, and a touch-friendly HTML5 canvas **digital signature**.

### 5. Compliance, Security & Reporting
- **Immutable Audit Log**: `transactions` table (`IN`, `OUT`, `DAMAGED`, `EXPIRED`) protected at the database engine level by SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers.
- **Negative Stock Prevention**: Enforced via `CHECK (quantity_available >= 0)` plus atomic `BEGIN IMMEDIATE` transactions.
- **Security & Privacy**: Salted `PBKDF2-HMAC-SHA256` password hashing (210,000 iterations), opaque hashed session tokens (`HttpOnly`, `SameSite=Lax` cookie + `Bearer` token support for Postman/Thunder Client), parameterized SQL queries, HTML escaping, and server-side donor PII masking for non-admins.
- **Impact Reports**: Date-filterable summaries exported as **CSV** and **PDF** (generated in pure Python with no external libraries required).

---

## Project Structure

```text
Web-Application-Development/
├── app.py                        # Entry point (loads .env, initializes DB, runs HTTP server)
├── backend/
│   ├── config.py                 # Environment variable loader (.env parser + defaults)
│   ├── db.py                     # SQLite schema, immutable audit triggers, seed data
│   ├── security.py               # PBKDF2 hashing, tokens, RBAC & PII masking
│   ├── validators.py             # Server-side input & category validation rules
│   ├── pdf_utils.py              # Pure-Python PDF generator (receipts, manifests, reports)
│   ├── routes.py                 # REST API endpoints & controllers
│   └── server.py                 # HTTP request handler, static server, security headers
├── public/
│   ├── index.html                # Responsive SPA shell
│   ├── css/styles.css            # Mobile-first design system & print styles
│   └── js/
│       ├── api.js                # Fetch & file download helper
│       ├── ui.js                 # Modals, toasts, badges, escaping, signature pad
│       ├── views.js              # All 9 role-aware views
│       └── app.js                # Auth state, RBAC navigation & routing
├── tests/
│   └── test_api.py               # Automated unittest suite
├── docs/
│   └── postman_collection.json   # Postman / Thunder Client collection
├── .env.example                  # Placeholder configuration (never commit .env)
└── .gitignore
```

---

## Getting Started Locally

### Prerequisites
- **Python 3.10+** (tested on Python 3.14; uses standard library modules including `sqlite3` — no `pip install` needed).

### Setup & Run
1. Clone the repository:
   ```bash
   git clone https://github.com/Mancy21/Web-Application-Development.git
   cd Web-Application-Development
   ```
2. Create your local environment file from the template:
   ```bash
   cp .env.example .env
   ```
   *(On Windows PowerShell: `Copy-Item .env.example .env`)*
3. Optionally update `APP_SECRET` and ports in `.env`.
4. Start the application:
   ```bash
   python app.py
   ```
5. Open **http://127.0.0.1:8000** in your browser.

---

## Environment Variables (`.env.example`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind host address |
| `PORT` | `8000` | HTTP port |
| `DEBUG` | `false` | Optional debug flag |
| `APP_SECRET` | random ephemeral | Set a strong secret key in production |
| `SESSION_TTL_HOURS` | `12` | Session expiry duration |
| `DATABASE_PATH` | `data/donation_tracker.db` | SQLite database file path |
| `SEED_DEMO_DATA` | `true` | Auto-seed sample shelters, stock & demo accounts on first run |
| `EXPIRY_URGENT_DAYS` | `14` | Urgent grocery expiry window (days) |
| `EXPIRY_WARNING_DAYS` | `30` | Warning grocery expiry window (days) |
| `DEMO_ADMIN_PASSWORD` / `DEMO_STAFF_PASSWORD` / `DEMO_SHELTER_PASSWORD` | documented local defaults | Override seeded demo passwords |

---

## Demo Accounts (Seeded on First Run)

| Role | Email | Default Password |
| --- | --- | --- |
| **Admin** | `admin@donationtracker.org` | `Admin@123` |
| **Volunteer / Staff** | `volunteer@donationtracker.org` | `Staff@123` |
| **Shelter Representative** | `shelter@silveroakhome.org` | `Shelter@123` |

*(For production deployments, set `SEED_DEMO_DATA=false` or override the demo passwords via `.env`.)*

---

## Running Automated Tests

```bash
python -m unittest discover -s tests -v
```

The test suite runs against an isolated temporary SQLite database and verifies authentication, RBAC permissions, donor PII masking, past-expiry & zero-quantity & unwashed-clothing validations, PDF receipt generation, expiry/low-stock alerts, pack-time stock deduction (and no double-deduction), immutable SQLite audit triggers, and CSV/PDF impact report exports.

---

## Key API Endpoints

- `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
- `GET /api/dashboard`
- `GET /api/inventory`, `GET /api/inventory/alerts`, `PATCH /api/inventory/:id/condition`, `POST /api/inventory/:id/writeoff`
- `GET/POST /api/donations`, `GET /api/donations/:id`, `GET /api/donations/:id/receipt.pdf`
- `GET /api/donors` (contact details restricted to `admin`)
- `GET/POST /api/shelters`, `PATCH /api/shelters/:id`
- `GET/POST /api/wishlists`, `PATCH /api/wishlists/:id`
- `GET/POST /api/dispatches`, `POST /api/dispatches/:id/{approve,reject,cancel,pack,deliver,confirm}`, `GET /api/dispatches/:id/manifest.pdf`
- `GET /api/reports/impact`, `GET /api/reports/impact.csv`, `GET /api/reports/impact.pdf`
- `GET /api/transactions` (Admin read-only audit ledger)
- `GET/POST /api/thresholds`, `DELETE /api/thresholds/:id`, `GET/POST /api/users`, `PATCH /api/users/:id`

Import [docs/postman_collection.json](docs/postman_collection.json) into Postman or Thunder Client for interactive API testing.
