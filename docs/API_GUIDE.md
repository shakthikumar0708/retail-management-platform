# API quick guide

Use the Authorization: Bearer <access_token> header on protected endpoints. Tokens expire after the configured short lifetime; sign in again when expired. Do not put real tokens in screenshots, Git commits or logs.

## Register owner and first shop

POST /api/v1/auth/register

~~~json
{
  "business_name": "Chennai Fashion Store",
  "owner_full_name": "Store Owner",
  "email": "owner@example.com",
  "password": "a-long-unique-password-12",
  "mobile": "+919876543210",
  "first_branch_name": "Main Store"
}
~~~

The response contains a bearer token, business ID and first branch ID. Keep the token private.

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
