# Infrastructure notes

The included Compose file is a local development convenience, not a production deployment. It uses development-only database credentials and publishes PostgreSQL on the local host. Do not expose this configuration to the public internet.

For production, use managed PostgreSQL, private networking, strong generated credentials, TLS, encrypted backups, a secret manager, migrations, least-privilege service accounts, monitoring and tested restore procedures.
