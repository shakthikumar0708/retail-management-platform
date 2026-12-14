# Security model and release checklist

## Implemented controls

- Argon2 password hashing via pwdlib; plaintext passwords are never stored.
- Minimum 12-character passwords and request field validation with extra fields forbidden.
- Signed HS256 JWTs with issuer, audience, expiry, not-before, issued-at, token ID and token-version claims.
- Access-token lifetime is configurable and defaults to 20 minutes (hard cap: 60).
- Logout increments a server-side token version, invalidating already issued access tokens.
- Unknown-user login performs a dummy password hash verification and returns a generic credential error.
- Login, registration and invitation acceptance have rate limits. Production startup requires shared Redis-backed rate limiting.
- Explicit CORS origins, trusted-host validation, browser security headers and no-store API responses.
- Production startup rejects weak/missing signing secrets, SQLite databases, non-TLS PostgreSQL URLs, wildcard/non-HTTPS CORS and non-Redis rate limiting.
- ORM queries scope business-owned records by authenticated membership; branch routes additionally enforce explicit branch assignments.
- Composite foreign keys prevent an inventory row or branch assignment from linking a branch/product from another business.
- Roles are fixed by API validation and database check constraints. Public APIs cannot grant owner role.
- Invitation token is generated with a cryptographic random generator, only its SHA-256 hash is stored, token expires after 48 hours and acceptance is single-use.
- Database uniqueness/check constraints and generic integrity errors reduce duplicate records without exposing SQL/constraint internals.
- Important business, team, product and inventory operations create audit records.

## Important limitations

This repository is still an early MVP. Email addresses are not verified yet; there is no password reset, MFA, refresh-token rotation, organization SSO, user self-service session list, automated alerting, or external penetration-test result. The invite token is returned once to the business owner and must be sent through a trusted channel manually; wire a verified email service before launch. Rate limiting is IP-based in this implementation; add durable per-account and per-address abuse controls.

JWTs are held in JavaScript memory by the included preview, not localStorage. A page reload signs the user out. Do not put bearer tokens in localStorage. A production browser client should use a reviewed session design and secure transport.

## Production checklist

- [ ] Add email verification and password recovery with single-use, expiring tokens.
- [ ] Add owner MFA and stronger admin/session controls.
- [ ] Send invitations using verified transactional email; do not log invite tokens.
- [ ] Put secrets in a secret manager; rotate signing keys and database credentials.
- [ ] Use HTTPS at the edge, strict TLS to PostgreSQL and private database networking.
- [ ] Configure explicit production CORS origins and trusted hostnames.
- [ ] Ensure shared Redis-backed rate limits are highly available and monitored.
- [ ] Add database backups, encrypted retention and tested restoration.
- [ ] Review authorization tests for every new route and background job.
- [ ] Add dependency/container scanning, SAST, DAST and independent penetration testing.
- [ ] Complete applicable privacy, consumer, tax and data-retention reviews before onboarding real stores.

## POS / sales controls

- Every sale route requires a valid access token, active business membership and the specific sales permission.
- A cashier/manager must have an explicit active branch assignment; submitted branch IDs are checked server-side.
- Prices and tax rates are read from the business's product records. The browser cannot supply or override unit prices.
- Inventory rows and active product rows are locked for checkout on databases that support row-level locks. Insufficient stock is rejected. Sale, invoice snapshots, tender records, audit event and inventory decrement are committed together.
- A unique business-scoped idempotency key and request fingerprint stop duplicate sales from retrying the same checkout.
- Invoice item snapshots preserve product name, SKU, price and tax at the time of sale.
- No payment gateway is connected. Cash/UPI/card values are recorded as cashier-entered tender methods; do not use them as proof of external settlement.
- Receipts are printable but are not configured as validated GST tax invoices. Business GSTIN, seller address, HSN/SAC, place-of-supply and invoice compliance details must be configured and professionally reviewed before launch.

## Customer and loyalty privacy controls

- Membership card identifiers are generated from cryptographically random bytes and do not embed the customer's name or mobile number.
- Card lookup always includes the authenticated business ID; the API does not permit a card to be resolved across business tenants.
- Customer directory routes require an active membership and sales read/write permission.
- Customer point balance and the append-only points ledger are updated in the same transaction as the sale.
- The browser does not calculate or award points independently; the API checks balances and calculates earning/redemption on the server.
- Membership card numbers are identifiers, not passwords or account authentication factors. Protect customer directory access with normal account permissions.
- Cash overpayment is stored separately as change due; revenue and payment-method reporting use the amount applied to the invoice, not the excess cash handed over.

## Persistent authentication and branch scope

- Access tokens are short-lived. The browser obtains replacement tokens through a rotating refresh token cookie rather than putting access or refresh tokens in web storage.
- The refresh cookie is HttpOnly, SameSite=Lax, Secure in production, and scoped to the authentication routes. Only a SHA-256 hash of the refresh secret is stored in auth_sessions.
- Refresh secrets rotate on every use; logout increments the user token version and revokes active database sessions.
- Branch staff login requires an active branch ID and an explicit UserBranchAccess row. The branch and business identifiers are signed into the access token.
- get_membership, ensure_branch_access, and scoped_branch_ids enforce the signed branch context across business, inventory, sales and reporting endpoints. UI filtering is supplemental, not the security boundary.
- Owner-wide tokens can access only businesses where that account has an active owner membership. Supplying an owner branch ID does not reduce owner access.
- Branch staff cannot create additional businesses through the owner business-creation route.
- Refresh-session expiry is absolute (30 days from login by default) and is not extended by silent token refresh. An inactivity timeout is not currently implemented.
- The cookie-based refresh route checks a supplied Origin against configured allowed origins; other business-changing API routes require bearer Authorization rather than cookie authentication.
- Refresh-token rotation takes a database row lock to serialize concurrent refreshes on PostgreSQL. Reuse detection for previously rotated refresh-token values is not yet implemented.
- The API Docker image runs with a non-root numeric UID.