# Sprint 22P — PostgreSQL Tenant Context Security

## Architecture

The PostgreSQL pilot uses authenticated FastAPI identities to establish
tenant context for database transactions.

1. FastAPI validates the bearer token against the server-side session.
2. The authenticated user record supplies the tenant UUID.
3. PostgresRLSAdapter sets app.tenant_id using a transaction-local setting.
4. PostgreSQL row-level security filters tenant-owned records.

Clients cannot select their tenant through HTTP headers or query parameters
on the tested endpoints.

## Verified behavior

Sprint 22O verifies authenticated tenant isolation, forged tenant inputs,
session revocation, and disabled-account rejection.

Sprint 22P verifies:

- A restricted PostgreSQL connection can change its tenant context.
- Transaction-local tenant context clears after connection reuse.

All test records are fictional.

## Known security limitation

The PostgreSQL application login can execute set_config() to change
app.tenant_id.

Consequently, the current RLS design does not independently prevent
cross-tenant access if an attacker obtains arbitrary SQL execution
through the application database connection.

This limitation is not equivalent to an authenticated HTTP client being
able to select another tenant.

## Security requirements

- Never expose database credentials to API clients.
- Never accept client-supplied tenant context as authoritative.
- Continue using parameterized SQL queries.
- Use restricted, non-superuser database credentials.
- Keep tenant settings transaction-local.
- Prevent arbitrary SQL execution through application inputs.
- Reassess database identity architecture before production deployment.

## Production consideration

For stronger isolation against compromised database sessions, evaluate
database-enforced tenant identity mechanisms that do not rely solely
on a mutable application session setting.

The current implementation is a fictional-data pilot and should not
be represented as providing complete database-compromise isolation.
