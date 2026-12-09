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
