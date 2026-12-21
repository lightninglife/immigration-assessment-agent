# Sprint 22S — Tenant-Aware PostgreSQL Connection Manager

Status: Laboratory prototype
Data: Fictional records only

## Implementation

Introduces `TenantConnectionManager`, an isolated prototype
that maintains separate PostgreSQL-authenticated connection
pools for individual tenants.

The manager:

- Creates pools lazily with min_size=0.
- Limits each tenant pool to max_size=2 by default.
- Uses tenant-specific PostgreSQL login credentials.
- Rejects unknown tenant identifiers.
- Verifies session_user against the configured login.
- Verifies the database-resolved tenant UUID against the
  expected tenant UUID.
- Rejects credential-to-tenant mismatches.
- Removes and closes pools following identity mismatches.
- Provides explicit pool shutdown.

## Validation

Seven opt-in live PostgreSQL integration tests cover:

- Authenticated access for both fictional tenants.
- Unknown tenant rejection.
- Swapped credential rejection.
- Resistance to mutable tenant-context spoofing.
- Tenant-specific physical connection reuse.
- Pool cleanup after failed identity verification.

## Limitations

- Not integrated into existing FastAPI routes.
- Does not migrate existing tenant_app RLS policies.
- Does not establish trustworthy individual actor attribution.
- Pool registry is not concurrency-safe.
- No idle-pool eviction or global connection budget.
- No production credential provisioning or rotation.
- Requires protected database login-to-tenant mapping.
- Only tested against fictional tenant_identity_lab records.

## Security boundary

The existing shared-login tenant_app architecture remains
vulnerable to mutable tenant-context impersonation.

This prototype must not be treated as production-ready or
used to process real applicant information.
