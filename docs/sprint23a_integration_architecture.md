# Sprint 23A — Authenticated PostgreSQL Integration Boundary

## Objective

Introduce a narrowly scoped, opt-in transaction-provider selector
for authenticated PostgreSQL case listing.

This sprint does not connect the tenant connection manager to live
FastAPI database traffic.

## Existing architecture

- Authentication remains SQLite-backed.
- The professional SQLite workspace remains unchanged.
- PostgreSQL pilot routes require IMMIGRATION_PG_PILOT_ENABLED=1.
- PostgresRLSAdapter remains the default PostgreSQL transaction provider.
- Tenant identity comes from the authenticated server-side identity.
- PostgreSQL RLS remains a required security boundary.

## New integration selector

IMMIGRATION_PG_MANAGER_LIST_ENABLED=1 selects manager_provider()
for GET /v1/postgres-pilot/cases.

When the flag is absent or not equal to 1, the route uses the
existing PostgresRLSAdapter.

manager_provider() deliberately raises RuntimeError until an
explicit tenant-specific manager is configured.

Manager failures must not fall back to the shared PostgreSQL adapter.

## Scope

Only the PostgreSQL case-list route uses the selector.

Existing PostgreSQL write operations and SQLite workspace routes
remain unchanged.

No database migrations, new credentials, external services, or
additional infrastructure are introduced.

## Security boundaries

- The API must require authentication.
- The tenant identifier must be derived from authenticated identity.
- Client-supplied tenant identifiers must not select database tenants.
- Manager selection must be explicit.
- Missing manager configuration must fail closed.
- Database-side identity verification and RLS must be preserved
  before manager-backed access is operationally enabled.

## Validation

Command:

IMMIGRATION_PG_PILOT_ENABLED=1 PYTHONPATH=. python -m pytest -q --tb=short

Sprint 23A result:

453 passed, 40 skipped, 2 warnings.

The skipped tests do not establish live database coverage.

## Remaining work

Sprint 23B should address:

1. Explicit tenant-specific credential configuration.
2. Manager lifecycle ownership and shutdown.
3. Database role permissions and RLS compatibility.
4. Live authenticated tenant-isolation tests.
5. Connection failures, capacity limits, and cleanup.
6. Controlled activation and rollback procedures.

Do not enable manager-backed access for real applicant data
until these requirements have been validated.
