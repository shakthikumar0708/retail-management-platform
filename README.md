# Retail Management Platform

A multi-tenant retail SaaS starter for independent shops and multi-branch businesses. It brings POS, catalogue, inventory, customer membership, online orders, and reporting into one platform.

> **Project status:** MVP foundation. This repository provides a runnable API + starter dashboard and a PostgreSQL schema. Payment gateway production credentials, offline desktop synchronization, mobile apps, and hardened production deployment are planned modules—not represented as completed features.

## Core product principles

- One business can operate one or many branches.
- Every business-owned record is scoped by `business_id`; branch operations are additionally scoped by `branch_id`.
- Owners see their business; branch managers see assigned branches; cashiers see permitted billing operations.
- Financial records are retained and corrected with reversals/void events rather than destructive deletion.
- Sale lines preserve product, price, discount, tax, and cost snapshots so historical reports remain accurate.
- POS offline mode is a planned Electron + SQLite client. Offline-entered payments are not treated as provider-verified settlements.

## Repository layout

```text
backend/       FastAPI API, SQLAlchemy models, auth-ready dependencies
frontend/      Responsive starter dashboard (static HTML/CSS/JS)
database/      PostgreSQL schema and seed data
docs/          Architecture, workflows, roadmap, reporting rules
infra/         Docker Compose
```

## Run locally

Requirements: Docker Desktop or Python 3.11+ and PostgreSQL 16+.

### Option A — Docker

```bash
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build
```

API: http://localhost:8000  
Interactive API docs: http://localhost:8000/docs  
Dashboard: http://localhost:8080

### Option B — Python

```bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API starts with SQLite for a zero-setup demo when `DATABASE_URL` is not supplied. Set `DATABASE_URL` to PostgreSQL for local integration testing.

## Initial API

- `GET /health` — service health
- `GET /api/v1/dashboard/summary` — demo dashboard metrics
- `GET /api/v1/products` — sample catalogue
- `GET /api/v1/branches` — sample branches
- `GET /api/v1/reports/sales` — sales totals with date / branch filters

The demo endpoints use clearly labelled sample data. Before handling real business data, implement login, tenant authorization, permissions, migrations, input validation, audit trails, and payment-provider verification.

## Suggested build sequence

1. Authentication, business onboarding, tenant isolation, RBAC and audit logging.
2. Products, categories, suppliers, purchasing and branch inventory.
3. Sales, GST invoice snapshots, returns, cash sessions and POS.
4. Customer lookup, QR/barcode membership and points ledger.
5. Branch management, stock transfers and consolidated reporting.
6. E-commerce storefront, checkout, provider payments and notifications.
7. Electron offline POS sync, Flutter apps, subscriptions and production hardening.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/REPORTING.md](docs/REPORTING.md), and [docs/ROADMAP.md](docs/ROADMAP.md).

## Security notes

- Never commit real API keys, passwords, production database URLs, customer exports, or payment secrets.
- Copy `.env.example` to `.env`; the latter is git-ignored.
- Public repository visibility means all committed source and documentation are publicly readable.
- Configure secrets in the deployment provider, not in source files.
- The included sample endpoints are not a production authentication system.
