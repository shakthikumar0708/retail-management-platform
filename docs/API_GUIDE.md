# API quick guide

Use the Authorization: Bearer <access_token> header on protected endpoints. Tokens expire after the configured short lifetime; sign in again when expired. Do not put real tokens in screenshots, Git commits or logs.

## Provision the first Master Admin

Public self-registration is disabled. After database migrations, an operator with backend access provisions the first platform-level Master Admin:

~~~bash
docker compose --env-file .env -f infra/docker-compose.yml exec api sh
cd /app
python -m scripts.create_master_admin --email admin@example.com --name "Platform Admin"
~~~

The script prompts for the password twice (minimum 16 characters). Do not put the password in a command, environment variable, or Git commit. The default role is `super_admin`, which is the top-level Super Platform Master. To provision a delegated Platform Master explicitly, add `--role platform_admin`. Sign in through the web login page.

The Super Platform Master can grant or revoke Platform Master access for an existing active user account from the Platform Masters page. Platform Masters can create businesses, branches and business invitations, but cannot grant platform-wide access. The first Super Platform Master must be provisioned through this operator-only script; it cannot be created from the public login or dashboard.

`POST /api/v1/auth/register` intentionally returns HTTP 403. Business creation and first-branch provisioning are restricted to the Master Admin.

## Sign in

POST /api/v1/auth/login

~~~json
{ "email": "owner@example.com", "password": "a-long-unique-password-12" }
~~~

## Create another branch

POST /api/v1/businesses/{business_id}/branches

~~~json
{ "name": "Anna Nagar", "code": "ANNANAGAR" }
~~~

Creating the second active branch switches the business operating mode to multi_branch.

## Create product

POST /api/v1/businesses/{business_id}/products

~~~json
{
  "sku": "TSH-001",
  "barcode": "8901234567890",
  "name": "Cotton T-Shirt",
  "category": "Apparel",
  "unit_price": "499.00",
  "tax_rate": "5.000"
}
~~~

## Set stock for a branch

PUT /api/v1/businesses/{business_id}/inventory

~~~json
{
  "branch_id": "branch-uuid-from-your-business",
  "product_id": "product-uuid-from-your-business",
  "quantity": "24.000",
  "reorder_level": "5.000"
}
~~~

Only the owner or a manager assigned to that branch can update stock. A cashier can read stock only for assigned branches.

## Invite a manager

POST /api/v1/businesses/{business_id}/members/invitations

~~~json
{
  "email": "manager@example.com",
  "role": "manager",
  "branch_ids": ["branch-uuid"]
}
~~~

The response contains a one-time invitation token. Share it privately; the invited person submits it to POST /api/v1/auth/accept-invitation with their full name and a new password. In the current MVP, the owner must deliver this token manually; email delivery is not yet integrated.

## POS sales

All endpoints require a Bearer access token and a business membership with sales permission. Owners can sell in every active branch; managers and cashiers are limited to assigned active branches.

### Create a sale

`POST /api/v1/businesses/{business_id}/sales`

Example request:

```json
{
  "branch_id": "branch UUID",
  "idempotency_key": "a new UUID for this checkout attempt",
  "items": [
    {"product_id": "product UUID", "quantity": "2.000"}
  ],
  "payments": [
    {"method": "upi", "amount": "210.00", "reference": "optional UTR"}
  ],
  "customer_name": "Optional customer",
  "customer_mobile": "Optional mobile"
}
```

The API derives prices and tax rates from the current product catalogue; clients cannot submit a price. Unit price is pre-tax. It calculates each line subtotal and tax, checks that recorded payment amounts equal the invoice grand total, locks the branch's inventory rows, and commits sale snapshots, payments, audit log and stock reduction in one transaction. A missing stock row, insufficient quantity or mismatched payment prevents the sale.

Supported tender methods: `cash`, `upi`, and `card`. The API accepts up to three payment entries, which can be used for split tender. This records a payment method as received by the cashier; it is not a payment gateway and does not verify bank/UPI/card settlement.

The `idempotency_key` must be a fresh UUID per new checkout. A retry with the same key and identical request returns the original sale; reusing the key with different request data returns HTTP 409.

### Sales history and invoice

- `GET /api/v1/businesses/{business_id}/sales?from_date=YYYY-MM-DD&to_date=YYYY-MM-DD&branch_id=UUID&search=invoice-or-customer`
- `GET /api/v1/businesses/{business_id}/sales/{sale_id}`

The detail response contains immutable item name/SKU/quantity/price/tax snapshots and payment entries. It does not change if the product catalogue price is updated later.

### Sales reports

`GET /api/v1/businesses/{business_id}/reports/sales?from_date=YYYY-MM-DD&to_date=YYYY-MM-DD&branch_id=UUID`

Returns order count, subtotal, tax, gross sales, average order value, daily totals, branch totals and payment-method totals. Omit `branch_id` to include all branches the signed-in user is allowed to access.

## Customer membership cards

All customer routes require a Bearer token, active business membership and the sales permission. Card records are business-scoped.

- `POST /api/v1/businesses/{business_id}/customers` — body: `{"full_name":"Customer Name","mobile":"9876501234"}`. The server issues a random card code prefixed with `RMC-`.
- `GET /api/v1/businesses/{business_id}/customers?search=name-or-mobile-or-card` — search the business's directory.
- `GET /api/v1/businesses/{business_id}/customers/card/{card_code}` — look up a card for POS checkout.

The card code is a random identifier and does not encode customer name or mobile data. A card lookup in another business returns 404.

## Loyalty points

The initial MVP loyalty rule is fixed:
- Earn whole points equal to 2% of the final bill after points discount and whole-rupee round-up (rounded to the nearest whole point).
- Redeem 100 points for ₹10 off the calculated bill total.
- The API checks the customer's available balance, updates the balance and writes earn/redeem ledger rows in the same transaction as checkout.
- This version supports points as bill discount. A configurable gift/reward catalogue is not implemented.

## Cash tender and change

For a single `cash` payment, the `amount` in the payment request is the amount received from the customer and may exceed the bill total. The API stores the amount applied to the invoice separately from the tendered amount and returns `change_due` in the sale response. For `upi` and `card`, the amount must equal the exact bill total. Split tenders must add up exactly to the bill total; overpayment/change is currently supported only for a single cash tender.

The sale response includes `subtotal`, `tax_total`, `discount_amount`, `grand_total`, `amount_received`, `change_due`, `loyalty_points_redeemed` and `loyalty_points_earned`.

## Persistent login session

- Successful login and invitation acceptance set a refresh cookie named retailos_refresh. Public registration is disabled.
- The cookie is HttpOnly, SameSite=Lax, Secure in production, scoped to /api/v1/auth, and has a 30-day absolute server-side lifetime from login. Silent refresh does not extend the maximum session lifetime.
- POST /api/v1/auth/refresh rotates the cookie value and returns a fresh short-lived access token. Only a hash of each refresh token is stored. If the browser supplies an Origin header, it must match a configured CORS origin.
- POST /api/v1/auth/logout revokes all active sessions for the account and increments the user token version.
- The browser restores the session after page reload using the refresh cookie. The access token is kept in memory only.

## Owner-wide and branch-specific login

POST /api/v1/auth/login accepts an email and password.

- Platform Master Admin and business owner/admin accounts receive owner-wide access.
- Manager/cashier/staff accounts must have exactly one active branch assignment for direct sign-in. If an account has zero or multiple active branch assignments, sign-in is denied and the account must be corrected by the Master Admin.
- For branch-scoped accounts, the server derives the business and branch from the active assignment; clients cannot select an arbitrary branch by passing a branch ID.
- Business membership, branch list, inventory, sales and report endpoints enforce the resulting scope on the server.

The GET /api/v1/auth/me response includes access_mode (owner_all_branches or single_branch) and, for a branch login, active_branch_id.
## Workspace dashboard and responsive POS

The browser workspace has separate pages for Overview, Sales & POS, Sales History, Reports, Products, Inventory, Branches, Customers & Cards and Team Access. The Overview page is available to owner and manager roles and reads sales aggregates, recent sales and inventory through authenticated business APIs. Its values are scoped by the server to the signed-in business and allowed branch context.

The POS screen supports scanner/keyboard input in the product search field. Pressing Enter adds an exact barcode, SKU or product-name match; ambiguous terms stay in the selectable product list. The bill table shows item, SKU, unit price, quantity, tax and line total. The checkout summary includes the membership card, points redemption, amount received and change due.

Layout behavior: desktop uses a cart-and-summary two-column POS layout. At tablet widths the checkout summary moves below the cart. At mobile widths navigation moves to a horizontally scrollable bottom bar and forms/summary fields stack for narrow screens. Wide tables remain horizontally scrollable.

## Duplicate customer protection and member search

- Customer mobile numbers are normalized to digits (common Indian leading +91 and leading 0 formats are normalized) and are unique within a business.
- Attempting to create a second member with the same normalized mobile returns HTTP 409 and identifies the existing membership card.
- The customer search endpoint searches name, mobile, canonical card number and preserved legacy card aliases.
- Database migration 0005 merges existing duplicate customer records that share a normalized mobile into the earliest record. It transfers the point balance, points ledger and historical sales references to that record, and stores each previous card code as an alias so already-issued cards continue to work.
- GET /api/v1/businesses/{business_id}/customers/{customer_id}/points returns the current member balance and the earn/redeem statement.

## POS amount rounding

- After tax and any membership points discount, the API rounds any fractional rupee upward to the next whole rupee. For example, ₹3.30 becomes ₹4.00 and ₹3.70 becomes ₹4.00.
- round_off_amount is stored on the sale and returned by the sale detail response and printed receipt.
- Member points earned are 2% of the final rounded payable total, rounded to the nearest whole point. A sale without a member does not earn loyalty points.
- The redemption value remains 100 points = ₹10 off. The server validates the balance and writes the earn/redeem ledger in the same transaction as checkout.

## POS layout and manual number entry

- On desktop, the POS terminal controls, open-bill tabs, product search and shopping cart stay in the left lane. The cart summary is aligned at the top of the right lane, beside the terminal header.
- The checkout summary no longer has its own internal scrollbar. The normal page scrolls when the full summary is taller than the viewport. On smaller screens the summary stacks below the product/cart workspace.
- Cart quantity is entered manually as whole units (1, 2, 3, ...). Decimal quantities are rejected by both the browser and the sale API.
- Payment received and loyalty point redemption use manual digit-only entry. POS payment amounts must be whole rupees; paise values are rejected by both the browser and the sale API.
- Number input spinner arrows are removed from the workspace controls.

## Platform administration hierarchy

- **Super Platform Master**: bootstrapped by an operator using `scripts.create_master_admin` (default role). Can grant/revoke Platform Master access for existing active user accounts.
- **Platform Master**: can manage businesses, branches, business invitations and subscriptions. Cannot grant platform-wide administrator access.
- **Business Owner / Business Admin**: business-wide access across active branches. The Platform Master creates the initial owner invitation.
- **Branch Manager / Cashier / Staff**: branch-scoped accounts. The server derives their branch scope from active assignments and does not accept arbitrary branch selection from the client.

Platform Master provisioning currently requires the target user to already have an active RetailOS account. The dashboard does not create a new platform-admin password or send an email invitation for that role.
