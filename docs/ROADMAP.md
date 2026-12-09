# Delivery roadmap

## Phase 0 — engineering foundation
- Settings and secrets management, structured logging and health checks.
- Database migrations, automated tests, CI, linting and API versioning.
- Authentication, business onboarding, tenant isolation and RBAC.
- Owner / manager / cashier permission matrix and audit logging.

## Phase 1 — retail core
- Categories, product variants, SKU and barcode.
- Suppliers, purchases, stock adjustments and branch inventory.
- Sales, invoices, returns, cash-register sessions and payment tender records.
- Branch setup, manager access and stock transfers.

## Phase 2 — customers and retention
- Name/mobile customer lookup.
- Opaque QR/barcode membership token.
- Configurable points earn, gift redemption, bill discount conversion and expiry.
- Refund-linked points reversal and duplicate event protection.

## Phase 3 — reporting
- Branch/date/product/cashier/customer/channel/payment filters.
- Month, prior-month, year and prior-year comparisons.
- Profit/margin, stock, returns, payment and employee reports.
- Permission-aware export and scheduled reports.

## Phase 4 — e-commerce
- Storefront, search, product detail, cart and checkout.
- Online orders, payment-provider adapter, signed webhooks and fulfilment.
- Customer order history, notifications and custom domain support.

## Phase 5 — clients and scale
- Electron POS with SQLite outbox sync and conflict handling.
- Flutter owner app and customer app.
- Subscription plans, entitlements, billing and usage metering.
- Monitoring, backups, load tests, security review and incident runbooks.

## Release gate

Do not onboard paying stores until tenant isolation, authorization, invoice calculations, tax configuration, payment verification, backup/restore, audit logging and data export/deletion policies have been tested. Obtain qualified review for GST/accounting and privacy/legal obligations.
