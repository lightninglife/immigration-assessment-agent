# Sprint 22T — Concurrent Tenant Pool Lifecycle

## Scope

Strengthens the Sprint 22S tenant-authenticated PostgreSQL
connection manager laboratory prototype.

This implementation is not connected to production FastAPI routes.
Only fictional tenant data is permitted.

## Implemented protections

- Synchronized lazy pool creation per tenant.
- Active transaction tracking.
- Shutdown waits for active transactions.
- Identity mismatch retires the affected pool.
- Retired pool closure is deferred until active use ends.
- Concurrent shutdown callers coordinate completion.
- Shutdown waiters are released after closure errors.
- All registered pools receive a shutdown attempt even
  if another pool raises an exception.
- Pool closure errors are reported using ExceptionGroup.

## Validation

Sprint 22T:
- 7 deterministic concurrency tests passed.

Sprint 22S:
- 7 live PostgreSQL integration tests passed.

Full regression:
- 428 tests passed.
- 9 dependency deprecation warnings.

## Remaining limitations

- No global PostgreSQL connection budget.
- Pool limits apply independently to each tenant.
- Internal _pool() access does not provide a tracked lease.
- No production credential rotation implementation.
- No production lifecycle integration with FastAPI.
- Database-authenticated tenant identity does not establish
  authenticated human actor identity.
- Existing shared-login tenant_app architecture remains
  outside this prototype and retains its known security risk.
- No production readiness or real-applicant-data authorization.

## Next steps

- Review credential lifecycle and rotation.
- Design a bounded global connection budget.
- Establish trustworthy actor identity.
- Plan migration away from shared-login tenant_app.
- Validate lifecycle behavior under sustained load.
