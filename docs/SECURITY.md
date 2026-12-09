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
