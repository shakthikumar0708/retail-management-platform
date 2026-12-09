# Retail Management Platform

A multi-tenant SaaS foundation for independent retailers and multi-branch businesses. The current milestone implements real API authentication, business onboarding, role-based and branch-scoped access, database-backed product catalogue, and branch inventory.

> **Status:** Secure foundation / early MVP. POS billing, e-commerce checkout, subscriptions, mobile and desktop clients, offline synchronization, full reporting, email verification, password reset, and production operations are not yet complete. Do not onboard paying stores yet.

## What is implemented

- Owner registration creates a user, business, first branch and owner membership in one database transaction.
- Email/password login, Argon2 password hashing, signed short-lived JWT access tokens, logout revocation.
- Additional business creation for an authenticated account.
- Single-store / multi-branch mode is reflected from active branch count.
- Owner-created branches, manager/cashier invitations, one-time invitation acceptance and assigned branch scopes.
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
| POST | /auth/register | Create owner account + business + first branch |
| POST | /auth/login | Sign in |
| POST | /auth/logout | Revoke current user's access tokens |
| GET | /auth/me | Current user and accessible businesses/branches |
| POST | /auth/accept-invitation | Accept one-time team invite |
| POST | /businesses | Create another business for signed-in account |
| GET | /businesses/{id}/branches | List branches visible to caller |
| POST | /businesses/{id}/branches | Owner creates a branch |
| POST | /businesses/{id}/members/invitations | Owner invites a manager/cashier |
| GET | /businesses/{id}/products | Search/list business catalogue |
| POST | /businesses/{id}/products | Owner creates product |
| PATCH | /businesses/{id}/products/{product_id} | Owner updates or archives product |
| GET | /businesses/{id}/inventory | List branch stock within caller scope |
| PUT | /businesses/{id}/inventory | Owner/manager sets stock in an assigned branch |

Swagger docs are available only outside production.

## Role permissions

| Capability | Owner | Manager | Cashier |
|---|---:|---:|---:|
| View business | Yes | Yes | Yes |
| View branches | All | Assigned | Assigned |
| Create branches | Yes | No | No |
| Manage team access | Yes | No | No |
| View products | Yes | Yes | Yes |
| Create/edit product catalogue | Yes | No | No |
| View inventory | All | Assigned | Assigned |
| Update inventory | All | Assigned | No |
| Reports access | All | Assigned | No |

The API checks the current user's membership and permission on every business request. A manager/cashier cannot gain access by changing a branch ID in the request.

## Product and inventory model

A product belongs to a business and its catalogue identity (SKU, barcode, name, category, price and tax) is shared across that business. Stock quantity and reorder level belong to a branch. A manager can update inventory only at explicitly assigned branches.

Historical sale snapshots are planned for the POS milestone; current product prices must not be used to rewrite historical invoices.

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

Tests cover registration, product CRUD, tenant isolation, logout revocation, branch-scoped manager access, role permissions, and safe error responses.

## Security posture and release gate

Security controls included here do not equal a completed security audit. Before production, add verified email and password recovery, MFA for owners, transactional invite delivery, durable account-level abuse monitoring, refresh-token/session device management, production TLS termination, managed secret storage, database backup/restore tests, dependency scanning, penetration testing, privacy/data-retention policies, and security review of any new endpoints.

Never commit real secrets, customer exports, database dumps, signing keys or payment credentials. Public repository contents are readable by anyone.
