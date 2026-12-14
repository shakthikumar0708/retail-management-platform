# Retail Management Platform

A multi-tenant SaaS foundation for independent retailers and multi-branch businesses. The current milestone implements Master Admin-controlled business provisioning, secure invitation-based account activation, role-based and branch-scoped access, database-backed product catalogue, and branch inventory.

> **Status:** Early MVP with a working authenticated POS sale flow, printable sales receipts, sales history and date/branch-filtered reports. It records payment tenders but does not process payments through a bank/UPI/card gateway. Returns/refunds, GST-compliant invoice configuration, e-commerce checkout, subscriptions, mobile/desktop clients, offline sync, account recovery, MFA and production operations remain incomplete. Do not onboard paying stores or use this as a production GST invoicing system yet.

## What is implemented

- Master Admin creates each business and its first branch; public self-registration is disabled.
- Email/password login, Argon2 password hashing, signed short-lived JWT access tokens, logout revocation.
- Multiple Business Admins can be invited by the Master Admin for business-wide access.
- Single-store / multi-branch mode is reflected from active branch count.
- Master Admin-created branch and employee invitations, one-time invitation acceptance, reporting-manager assignment and single-branch staff scopes.
- Business-scoped product create/list/update, search and archive (deactivate).
- Branch-specific inventory quantities and reorder levels.
- Tenant-aware database constraints, audit entries, generic database conflict responses, login/register/invitation rate limits and security headers.
- PostgreSQL + Alembic migrations, local SQLite test support, Docker Compose, and API security tests.

## Run locally with Docker

Requirements: Docker Desktop / Docker Engine and Docker Compose.

1. Copy .env.example to .env in the repository root.
2. Generate two different random secrets (run twice):

   ~~~bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ~~~

3. Put one value in POSTGRES_PASSWORD and the other in JWT_SECRET_KEY in .env. Do not commit .env.
4. Start the stack:

   ~~~bash
   docker compose --env-file .env -f infra/docker-compose.yml up --build
   ~~~

Open the app at http://localhost:8080. The API is at http://localhost:8000 and development API docs at http://localhost:8000/docs. The API container runs alembic upgrade head before starting.

The local Compose ports are bound to loopback; PostgreSQL and Redis are not exposed on the host. Keep the API behind the included trusted Nginx proxy so the X-Real-IP rate-limit key is supplied by that proxy, not a client. Compose configures Redis and enables trusted proxy headers only for this reverse-proxy deployment.

## Run the backend without Docker

Use Python 3.11+ and either SQLite for local development or PostgreSQL. Copy the root .env.example to .env and set generated secrets. Then:

~~~bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
~~~

If running SQLite directly, set DATABASE_URL=sqlite:///./retail_dev.db in the root .env. Production must use PostgreSQL and TLS.

## API entry points

All endpoints are under /api/v1.

| Method | Path | Purpose |
|---|---|---|
| POST | /auth/register | Disabled; Master Admin provisioning is performed by the offline bootstrap command |
| POST | /auth/login | Sign in |
| POST | /auth/logout | Revoke current user's access tokens |
| GET | /auth/me | Current user and accessible businesses/branches |
| POST | /auth/accept-invitation | Accept one-time team invite |
| POST | /businesses | Disabled; only Master Admin can create businesses |
| GET | /businesses/{id}/branches | List branches visible to caller |
| POST | /businesses/{id}/branches | Disabled for business users; only Master Admin can create branches |
| POST | /businesses/{id}/members/invitations | Owner invites a manager/cashier |
| GET | /businesses/{id}/products | Search/list business catalogue |
| POST | /businesses/{id}/products | Owner creates product |
| PATCH | /businesses/{id}/products/{product_id} | Owner updates or archives product |
| GET | /businesses/{id}/inventory | List branch stock within caller scope |
| PUT | /businesses/{id}/inventory | Owner/manager sets stock in an assigned branch |

Swagger docs are available only outside production. The sales endpoints are documented under the `sales` tag.

## Role permissions

| Capability | Business Admin | Store Manager | Cashier / Staff |
|---|---:|---:|---:|
| View business | Yes | Yes | Yes |
| View branches | All | Assigned | Assigned |
| Create branches / manage hierarchy | No (Master Admin only) | No | No |
| Create users / change roles / branch assignments | No (Master Admin only) | No | No |
| View products | Yes | Yes | Yes |
| Create/edit product catalogue | Yes | No | No |
| View inventory | All | Assigned | Assigned |
| Update inventory | All | Assigned | No |
| Record/view sales | Yes | Assigned | Assigned |\n| Reports access | All | Assigned | No |

The API checks the current user's membership and permission on every business request. A manager/cashier cannot gain access by changing a branch ID in the request.

## POS checkout rules\n\n- Unit prices are treated as pre-tax prices. Each line's GST/tax is calculated from the product tax rate and rounded to two decimal places; invoice total must be fully paid before a sale is accepted.\n- A cashier/manager can sell only at branches assigned to their membership. Owners can sell at all active branches.\n- Checkout uses database row locks for stock rows, rejects insufficient stock, writes the sale, line snapshots, payment records, audit entry and stock decrement in one transaction. A failed checkout does not commit those changes.\n- The frontend sends an idempotency key; retrying the same checkout returns the original invoice instead of creating a second sale.\n- Cash/UPI/card are payment methods recorded by the cashier. No card processing, UPI intent/collect, settlement reconciliation or payment-provider verification is performed by this local MVP. Do not treat a selected payment method as external processor confirmation.\n- Receipts are printable, but GSTIN, legal seller address, HSN/SAC, place-of-supply and other tax invoice setup are not configured. Validate invoice requirements with an Indian tax professional before real-world use.\n\n## Product and inventory model

A product belongs to a business and its catalogue identity (SKU, barcode, name, category, price and tax) is shared across that business. Stock quantity and reorder level belong to a branch. A manager can update inventory only at explicitly assigned branches.

Historical sale snapshots preserve the product name, SKU, unit price and tax rate used at checkout; current product prices do not rewrite old invoices.

## Invite a manager or cashier

1. Owner signs in.
2. Choose a business and create an invitation for a manager or cashier.
3. Select the branches that member can access.
4. Privately share the returned one-time token with the invitee.
5. The invitee opens Accept invite, sets a password and accepts within 48 hours.

The current MVP returns the one-time invite token to the authenticated owner for manual secure delivery. It does not send email yet. Add a verified transactional email provider before public launch. Tokens are stored as SHA-256 hashes and the invite can be accepted once.

## Tests

~~~bash
cd backend
pytest ../tests -q
~~~

Tests cover registration, product CRUD, tenant isolation, logout revocation, persistent refresh-cookie rotation and recovery, branch-bound login, owner-wide branch visibility, branch-scoped manager access, role permissions, safe error responses, POS invoice calculations, payment reconciliation, idempotent checkout, stock decrement and cashier branch restrictions.

## Security posture and release gate

Security controls included here do not equal a completed security audit. Before production, add verified email and password recovery, MFA for owners, transactional invite delivery, durable account-level abuse monitoring, multi-device session management, production TLS termination, managed secret storage, database backup/restore tests, dependency scanning, penetration testing, privacy/data-retention policies, and security review of any new endpoints.

Never commit real secrets, customer exports, database dumps, signing keys or payment credentials. Public repository contents are readable by anyone.


## Customers and membership cards

- `POST /api/v1/businesses/{business_id}/customers` creates a customer with name and mobile number and issues a random `RMC-...` membership card code.
- `GET /api/v1/businesses/{business_id}/customers` lists/searches customers by name, mobile or card number.
- `GET /api/v1/businesses/{business_id}/customers/card/{card_code}` looks up a card within the selected business.
- The card number is random and contains no name, mobile number or other customer PII. A card from one business cannot be looked up in another business.
- A mobile number is unique within a business. Existing duplicate customer records are consolidated by mobile during migration; points and sales are moved to the earliest customer record and previous card numbers remain valid as card aliases.
- Member search accepts customer name, mobile number and current or previous card number. The customer points page displays the earn/redeem ledger.
- The POS can look up the card, show the member and available points, and attach the customer to the sale.
- Current loyalty rule: earn 2% of the final rounded bill as whole points. Redeem 100 points for ₹10 off the bill. Points are checked and updated by the API in the same transaction as the sale. The point ledger stores each earn/redeem event.
- Gift rewards are not included yet; the implemented redemption in this MVP is bill discount only.

## Cash received and change due

The POS amount-received field represents the amount handed over by the customer. For a single cash payment, the amount may exceed the bill and the API stores the amount applied to the invoice separately from the amount tendered; the difference is returned as `change_due`. For UPI/card, the cashier must enter the exact bill amount. Split tenders must add up exactly to the invoice total. Cash change is not included in sales revenue or payment-method totals.

## Persistent sessions and branch login

- The API access token is short-lived (20 minutes by default). The browser automatically requests a new access token before expiry.
- A rotating refresh token is kept in a HttpOnly, SameSite=Lax cookie and only its SHA-256 hash is stored in the database. The session has a server-enforced 30-day absolute lifetime from login; background refresh does not extend that maximum. Sign-out revokes active sessions and access tokens.
- Refreshing the browser page restores the signed-in session; the access token is not stored in localStorage or sessionStorage.
- The workspace refreshes product, inventory, POS and sales data automatically while the page is open, and reloads the affected data after a successful save. It does not perform a full browser-page reload.
- Owner sign-in: leave Branch ID blank. The owner sees all branches across businesses where they are an owner.
- Manager/cashier sign-in: enter the assigned Branch ID with the email and password. The signed-in token is restricted server-side to that branch. The employee cannot access another branch by changing a URL or request parameter.
- The owner can copy a Branch ID from the Branches page and share it privately with the assigned employee. To sign in to a different assigned branch, sign out and sign in again using that branch's ID.
- Product catalogue and membership-card directory are shared across the business by design. Branch inventory, sales history, reports and branch lists are restricted to the selected branch for branch logins.
- Optional setting: REFRESH_SESSION_TTL_DAYS=30 (allowed range 1–90). Access token lifetime remains controlled by ACCESS_TOKEN_TTL_MINUTES.
- The cookie-based refresh endpoint also rejects a supplied Origin header unless it matches the configured CORS origin.
- The API container runs as an unprivileged numeric user rather than root.
## Workspace interface

- The POS workspace uses a terminal-style layout with a barcode/SKU/product search field, itemized shopping cart, tax column, customer membership lookup, cash/change calculation and prominent checkout summary.
- The POS search accepts scanner/keyboard input. Press Enter after a barcode or exact SKU/product name to add the matching product; ambiguous matches remain in the result list for selection.
- The owner/manager Overview page is populated from authenticated sales, inventory and report APIs. It includes sales/order/average order/low-stock KPIs, daily sales, branch performance, recent transactions and tender summaries.
- On phones, the sidebar becomes a horizontally scrollable bottom navigation and POS checkout panels stack vertically. Tables remain horizontally scrollable where their columns need more width.
- Overview values are live API results for the selected business and the user's allowed branches. The dashboard does not use the old sample figures.
## POS parked bills and receipt viewing

- The Sales & POS workspace supports up to 10 in-progress bills as separate tabs. Each tab retains its own cart, quantities, selected member, points redemption, branch, payment method, amount received and payment reference while the app remains open.
- Starting a new transaction opens a new bill tab instead of clearing the previous unfinished cart. Cashiers can switch between tabs or deliberately close a tab; closing a non-empty bill asks for confirmation.
- Completing a sale removes only the completed in-progress bill and opens a receipt-only Bill Details page. The product search/cart controls are hidden while viewing a receipt.
- Sales History > View receipt opens the same receipt-only page. Use New sale to return to POS and continue another open bill, or Sales history to return to the transaction list.
- In-progress bill tabs are held in browser memory for the current app session. Reloading or closing the browser discards uncompleted tabs; completed bills remain permanently in Sales History. Durable parked-ticket storage is a future enhancement.
## POS layout and manual number entry

- On desktop, the POS terminal controls, open-bill tabs, product search and shopping cart stay in the left lane. The cart summary is aligned at the top of the right lane, beside the terminal header.
- The checkout summary no longer has its own internal scrollbar. The normal page scrolls when the full summary is taller than the viewport. On smaller screens the summary stacks below the product/cart workspace.
- Cart quantity is entered manually as whole units (1, 2, 3, ...). Decimal quantities are rejected by both the browser and the sale API.
- Payment received and loyalty point redemption use manual digit-only entry. POS payment amounts must be whole rupees; paise values are rejected by both the browser and the sale API.
- Number input spinner arrows are removed from the workspace controls.

## Master Admin control center

Business creation and login-account provisioning are controlled centrally. Public self-registration is disabled. Existing RetailOS sign-in and invitation acceptance remain the only entry points:

- Sign in automatically routes a provisioned Platform Admin to the Master Admin control center.
- Business Admins enter their business-wide workspace. Legacy Business Owner accounts remain supported for compatibility.
- Store Managers, Cashiers and Staff are restricted to their assigned store.
- The existing **Accept invite** tab accepts one-time invitation tokens created by the Master Admin.
- Business Admins cannot create businesses, branches, employee accounts or invitations, or change reporting lines and branch assignments.

### Provision the first Master Admin

After the Docker stack is running and Alembic migrations have completed, run this from the repository root in PowerShell (replace the email and name with your own values):

```powershell
docker compose --env-file .env -f infra/docker-compose.yml exec api python -m scripts.create_master_admin --email "admin@example.com" --name "Platform Administrator"
```

The command prompts for the password twice without displaying it. Use a unique password of at least 16 characters. An optional mobile number can be supplied with `--mobile`. The script refuses to promote an existing ordinary user account. There is no public Master Admin registration endpoint.

### Master Admin capabilities

- Create businesses and their initial branch.
- Add branches to existing businesses; business users have read-only branch directory access.
- Create one-time invitations for Business Owners, Business Admins, Store Managers, Cashiers and Staff.
- Assign store-level users to one branch and optionally assign their reporting manager.
- View business members and suspend/reactivate user accounts. Suspending a user revokes their active refresh sessions.

Apply database changes with Alembic before deploying the new application version. The new migration is `0006_master_admin`.
