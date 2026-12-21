# Sprint 22Y — Conservative PostgreSQL Connection Budget

## Status

Laboratory prototype using fictional tenant data only.

Not integrated with FastAPI application routes.
Not production-ready.

## Objective

Introduce an optional manager-wide connection-capacity
reservation budget without changing existing tenant
authentication and isolation behavior.

## Configuration

TenantConnectionManager accepts:

- max_size: maximum physical connections per tenant pool.
- max_tenant_pools: optional global tenant-pool count limit.
- max_connections: optional connection-capacity reservation limit.

The default max_connections=None preserves existing behavior.

## Pool capacity reservations

Each registered tenant pool reserves its full max_size.

Capacity accounting includes:

- Registered pools.
- Retired pools.
- Pools currently closing.
- Pools with failed or uncertain closure.

Reservations are checked atomically under the manager's
existing condition lock.

## Credential validation

Each active credential-validation attempt reserves one
additional connection slot.

Validation connections are explicitly closed.

Successful cleanup releases the reservation.

Uncertain cleanup retains capacity and is reported
during manager shutdown.

## Concurrency and shutdown

Pool admission and credential validation share the
same manager-local capacity budget.

Shutdown waits for active validation operations.

Uncertain validation cleanup is tracked separately
so shutdown can report errors instead of waiting
indefinitely.

Existing pool shutdown diagnostics remain backward-compatible.

## Limitations

- The budget applies only to one manager instance.
- It is not shared across processes or application replicas.
- It does not control unrelated PostgreSQL clients.
- Pool reservations represent maximum potential capacity,
  not measured live physical connections.
- No automatic pool eviction or fairness guarantees.
- A connection attempt that fails before returning a
  connection object is treated as not retaining a
  manager-controlled connection.
- Uncertain cleanup may permanently reduce available
  capacity until the manager is replaced.
- PostgreSQL server-wide limits require separate controls.
- No production security certification or readiness claim.

## Validation

Sprint 22Y:

- 12 targeted regression tests passed.
- Concurrent validation and pool admission tested.
- Failed validation connection closure tested.
- Shutdown synchronization tested.

Full regression:

475 passed, 9 dependency warnings.

Python compilation and git diff --check passed.
