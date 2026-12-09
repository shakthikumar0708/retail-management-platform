# Product decisions and open questions

## Proposed defaults

| Topic | Initial decision |
|---|---|
| Architecture | Modular monolith |
| Backend | Python + FastAPI |
| Database | PostgreSQL |
| Web admin | React/Next.js (current repo starts with static UI) |
| Mobile | Flutter (later phase) |
| Desktop POS | Electron + SQLite (later phase) |
| Currency/timezone | INR / Asia-Kolkata by default; configurable per business |
| Tenant model | Shared database with business_id isolation |
| POS connectivity | Online first; offline mode later |
| Membership | Mobile lookup + secure QR/barcode token |

## Commercial assumptions to validate

Illustrative pricing discussed during discovery—not validated pricing: Basic ₹199/month, Standard ₹399/month, Multi-Branch ₹599/month, additional branch ₹99/month. Validate hosting, support, gateway, tax, messaging and onboarding costs before publishing plans.

## Decisions needed before production

1. GST invoice formats and tax configuration by product/business.
2. Whether each business requires its own storefront subdomain and custom domain add-on.
3. Exact online payment provider and supported recurring mandate flow.
4. Returns, exchanges, partial refunds, credit notes and stock-restock rules.
5. Loyalty point valuation, expiry, negative balances and refund reversal policy.
6. Offline POS limits and stock conflict handling across simultaneous disconnected branches.
7. Data retention, customer consent, privacy notice and deletion/export workflow.
