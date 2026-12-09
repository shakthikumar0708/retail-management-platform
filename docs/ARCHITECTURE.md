# Architecture and product boundaries

## First release architecture

Use a **modular monolith** first: one FastAPI application, one PostgreSQL database, clear domain modules and tenant-aware services. This keeps hosting and operations affordable while leaving room to split high-volume modules later.

```text
Web Admin / Storefront ─┐
Flutter Owner App       ├── HTTPS API ── FastAPI modules ── PostgreSQL
Electron POS + SQLite  ┘       │                 ├── Redis (later)
                               ├── Payment provider (later)
                               └── Job queue (later)
```

## Domains

- Identity: authentication, sessions, role and permission checks.
- Business: onboarding, settings, branches and subscriptions.
- Catalogue: products, variants, SKUs, barcodes and categories.
- Inventory: branch stock, purchases, adjustments and stock transfers.
- POS: cash sessions, invoices, sale lines, returns and offline sync.
- Customers: name/mobile lookup, membership card token and loyalty ledger.
- Commerce: storefront, carts, online orders, payment and fulfilment.
- Reporting: tenant- and branch-scoped sales, margins, inventory and payment views.
- Platform admin: plans, entitlements, tenant support and system monitoring.

## Tenant isolation

Every business-owned row must include or be unambiguously scoped to `business_id`. Branch data must also carry `branch_id`. The backend must derive allowed businesses and branches from the authenticated membership; it must never trust a raw business or branch ID supplied by a browser. Add composite foreign keys and Postgres Row-Level Security where practical. Unit and integration tests must prove that tenant A cannot read or mutate tenant B.

## Single store and multi-branch behavior

The same application serves both. A single-branch business gets a simplified navigation view and does not need branch administration. A multi-branch business enables branch managers, employee-to-branch access, branch stock, transfers and consolidated reporting. The owner can add branches subject to plan entitlement.

## Product data and inventory

Product identity, SKU, barcode and core descriptions are business-wide. Stock quantity, reorder level, availability and optional price overrides belong to a branch. A global catalogue edit updates shared product data; branch-specific inventory or price changes remain local to that branch.

## Membership card

Find a customer using mobile number or scan a secure opaque QR/barcode token. Do not encode the customer's name or mobile in the QR value. Store a hashed token, support revocation/reissue, and log earn/redeem/reversal/expiry events in an append-only points ledger. The business configures points earn rate, redemption methods, limits, expiry and branch eligibility.

## Offline POS design (planned)

Electron app + local SQLite DB; each offline invoice gets a globally unique ID and idempotency key. Queue immutable sale events in an outbox; retry with exponential backoff; server deduplicates; reconcile stock and payment settlement explicitly. Independent offline branches can oversell the same central stock—define per-branch offline stock buffers or require manager reconciliation. A locally recorded UPI/card payment is not a verified provider settlement.

## Payments and subscriptions (planned)

Integrate a provider such as Razorpay or Cashfree behind a provider adapter. Verify webhook signatures, make webhook handlers idempotent, store provider references, and separate order payment, POS tender recording, refunds, and subscription billing. Never store card numbers or CVV. Put provider secrets in deployment secrets.

## Deployment evolution

Start with one API service, managed PostgreSQL, static web hosting and object storage for product images. Add Redis for caching/rate limiting and a queue for notifications/reports only when required. Use migrations, backups, monitoring, structured logs and restore drills before production onboarding.
