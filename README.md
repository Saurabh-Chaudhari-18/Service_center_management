# ServiceHub — Service Center Management SaaS

[![CI](https://github.com/Saurabh-Chaudhari-18/Service_center_management/actions/workflows/ci.yml/badge.svg?branch=Production)](https://github.com/Saurabh-Chaudhari-18/Service_center_management/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![Django 6](https://img.shields.io/badge/Django-6.0-092E20)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1)
![Next.js 16](https://img.shields.io/badge/Next.js-16-000000)

**Multi-tenant SaaS for computer and laptop service centers: job intake, diagnostics, GST invoicing, inventory and delivery, across branches.**

**Live demo:** <https://service-center-management.vercel.app>

A repair shop's day runs through one record, the job card: a device comes in, is diagnosed, parts are used, a GST invoice is raised and the device goes home. ServiceHub models that lifecycle end to end for businesses with several branches, with tax compliance and data isolation built in rather than bolted on.

## Highlights for reviewers

| Decision | Why | Where |
|---|---|---|
| **Tenant isolation in the database** | Organization → Branch → User. Every connection sets the tenant with `set_config`, and PostgreSQL row-level security policies filter tenant tables, so a missed filter in a view can't leak another business's data. | [`0001_tenant_row_level_security.py`](Backend/tenancy/migrations/0001_tenant_row_level_security.py), [`db_context.py`](Backend/tenancy/db_context.py) |
| **No inventory races** | Stock changes and transfers take pessimistic row locks (`select_for_update`): when two counters sell the last part at once, one waits instead of both succeeding. | [`inventory/models.py`](Backend/inventory/models.py) |
| **Gap-free invoice numbers** | A per-branch, per-type sequence row is locked while the next number is issued, with branch prefixes and financial-year resets, as GST invoicing expects. | [`core/models.py`](Backend/core/models.py) (`BranchSequence`) |
| **GST handled by the model** | Interstate supplies get IGST; intrastate supplies get CGST + SGST — chosen from the transaction, not typed by staff. GSTR-1 data and JSON export and a GSTR-3B summary are generated from the same records. | [`billing/models.py`](Backend/billing/models.py), [`gst/views.py`](Backend/gst/views.py) |
| **A job can only move forward legally** | Eleven job statuses with an explicit table of allowed transitions, enforced in the application layer; overriding it needs a dedicated permission. | [`job_card.py`](Backend/jobs/model_modules/job_card.py), [`jobs/application.py`](Backend/jobs/application.py) |
| **Roles from the database** | Six roles (owner, manager, receptionist, technician, accountant, super admin) mapped to permissions stored in the database and cached, rather than hard-coded checks. | [`identity/permissions.py`](Backend/identity/permissions.py) |
| **Secure sessions** | SimpleJWT with 30-minute access tokens, rotating 7-day refresh tokens and a blacklist; accepts a Bearer token or an HTTP-only cookie. | [`identity/authentication.py`](Backend/identity/authentication.py) |
| **Sensitive device data encrypted** | Customers' device and BIOS passwords are stored Fernet-encrypted. | [`core/utils.py`](Backend/core/utils.py) |

## Architecture

```mermaid
flowchart LR
    browser["Browser"] --> fe["Next.js 16 frontend<br/>React 19 · TanStack Query · Tailwind 4"]
    fe --> api["Django 6 + DRF API<br/>JWT · RBAC · drf-spectacular"]
    api --> db[("PostgreSQL 16<br/>row-level security")]
    api --> redis[("Redis 7")]
    redis --> worker["Celery worker + beat<br/>reports, notifications"]
    worker --> db
```

The backend is split into Django apps by domain: `core`, `tenancy`, `customers`, `jobs`, `inventory`, `billing`, `gst`, `reports`, `expenses`, `suppliers`, `enquiries`, `marketing`, `notifications` and `audit`. The frontend has 46 pages under `frontend/src/app`.

## Features

- **Jobs:** intake with device details and photos, diagnostics, technician assignment, status history and pickup requests.
- **Billing:** GST invoices with automatic CGST/SGST/IGST split, PDF invoices, Excel exports, payments.
- **GST:** GSTR-1 data and JSON export, GSTR-3B summary.
- **Inventory:** stock per branch, transfers between branches, a configurable low-stock threshold, suppliers.
- **Business:** customers, enquiries, expenses, marketing, reports and an audit trail.
- **Notifications:** SMS and WhatsApp providers configurable per deployment.

## Quick start

**With Docker** (PostgreSQL, Redis, backend, Celery worker and beat, frontend and nginx):

```bash
cp Backend/.env.example Backend/.env    # then set SECRET_KEY and ENCRYPTION_KEY
docker compose up --build -d
```

Open <http://localhost> (nginx) or <http://localhost:3000> (frontend directly).

**Without Docker:**

```bash
# backend (Python 3.12)
cd Backend
python -m venv venv && source venv/bin/activate    # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                # set SECRET_KEY, ENCRYPTION_KEY, DATABASE_URL
python manage.py migrate
python manage.py runserver 8001

# frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev                                         # http://localhost:3000
```

On Windows, `start_dev.bat` runs both. Production deployment (Docker on a server, or AWS EC2 with nginx and systemd): [DEPLOYMENT.md](DEPLOYMENT.md).

## Tests

| Suite | Command | Covers |
|---|---|---|
| Backend | `cd Backend && pytest` | About 275 tests, including tenant row-level-security boundaries, concurrency guards and RBAC |
| Frontend | `cd frontend && npm run test:run` | Vitest unit and component tests (41 files) |

CI runs Django's deploy checks, migrations, the backend tests and a missing-migrations check; TypeScript, lint, tests and a production build for the frontend; and a Docker Compose smoke test.

## Documentation

[Architecture](docs/architecture.md) · [Data models](docs/data-models.md) · [Flows](docs/flows.md) · [API reference](docs/api-reference.md) · [GST compliance](docs/gst-compliance.md) · [Roles and permissions](docs/rbac.md) · [Developer guide](docs/developer-guide.md) · [Deployment](DEPLOYMENT.md)

Frontend work follows the [UX Constitution](docs/ux/UX_CONSTITUTION.md): the non-negotiable patterns for layouts, CRUD screens, data fetching and components.

## Author

Built by **Saurabh Chaudhari**, Java backend / full-stack engineer in Pune, India.
[Portfolio](https://saurabhbuilds.co.in) · [LinkedIn](https://www.linkedin.com/in/saurabh-chaudhari18) · [GitHub](https://github.com/Saurabh-Chaudhari-18)
