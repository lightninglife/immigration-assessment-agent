# Sprint 22Z — Connection Budget Observability

## Status

Final Sprint 22 stabilization increment.

Fictional-data laboratory prototype only.
Not connected to FastAPI application routes.
Not production-ready.

## Objective

Provide thread-safe, read-only capacity diagnostics for the
tenant-authenticated PostgreSQL connection manager.

## Public API

TenantConnectionManager.capacity_snapshot()

Returns a dictionary containing:

- max_connections
- max_tenant_pools
- pool_count
- reserved_pool_connections
- active_validations
- uncertain_validation_connections
- reserved_connections
- available_connections
- closing
- closed

## Accounting

Snapshots are calculated atomically under the manager's
existing condition lock.

Pool reservations include unique pools in:

- Registered pools
- Retired pools
- Pools undergoing closure
- Shutdown-in-progress pools
- Pools with previously failed closure

Each unique pool reserves its configured max_size.

Active credential validations and uncertain validation
cleanup reservations are counted separately.

## Shutdown behavior

Pools transferred out of the active registry remain
accounted for while shutdown closure is underway.

Successfully closed pools release their reservations.

Failed or unverified pool closures retain capacity.

Original recorded cleanup exceptions are preserved.

Snapshots remain available during and after shutdown.

Available capacity during shutdown is diagnostic only;
it does not permit new connections.

## Security

Snapshots contain no tenant identifiers, database
passwords, usernames, hostnames, or connection strings.

No external metrics endpoint is introduced.

## Limitations

- Accounting is local to one manager instance.
- It is not a server-wide PostgreSQL session count.
- It is not shared across application processes.
- Reservations represent potential capacity, not
  measured physical connection usage.
- No automatic recovery of uncertain cleanup.
- No external monitoring or alerting integration.
- No production-readiness claim.

## Validation

- 10 Sprint 22Z regression tests passed.
- Atomic snapshot and concurrent reader tests passed.
- Shutdown-in-progress accounting tested.
- Failed shutdown reservation retention tested.
- Existing lifecycle error identity preserved.
- Full regression suite: 485 passed, 9 warnings.
- Python compilation and Git whitespace checks passed.
