# Sprint 22X — Global Tenant Pool Admission Budget

## Scope

Sprint 22X introduces an optional global tenant-pool count limit
to the isolated PostgreSQL tenant connection manager laboratory.

This implementation is not integrated with FastAPI application routes.
Only fictional test data is supported.

## Implementation

`TenantConnectionManager` accepts an optional `max_tenant_pools`
constructor argument.

When configured, new tenant pool creation is rejected if the
global pool capacity is exhausted.

Capacity accounting includes:

- Registered tenant pools.
- Retired pools awaiting cleanup.
- Pools currently undergoing closure.
- Pools with previously failed closure attempts.

Admission decisions are serialized using the existing condition lock.

## Lifecycle behavior

Existing registered pools remain usable when capacity is exhausted.

Credential rotation does not release capacity prematurely while
an old pool is closing.

Failed pool closures retain capacity because cleanup completion
cannot be independently verified.

Failed pool construction does not reserve a registry slot, although
partial external resource allocation cannot be ruled out.

When `max_tenant_pools` is omitted, the previous admission behavior
is preserved.

## Limitations

This is a pool-count budget, not a physical PostgreSQL connection
budget.

The implementation does not provide:

- A hard database-wide connection limit.
- Fair waiting or admission queues.
- Automatic idle-pool eviction.
- Verified recovery of resources after partial closure failure.
- Coordination with unrelated database clients.
- Production credential or connection management.

Strict capacity enforcement can prevent replacement-pool creation
after unresolved cleanup failures.

## Validation

Eight new deterministic tests:

`tests/test_sprint22x_global_pool_budget.py`

Complete regression suite:

- 463 passed.
- 9 dependency warnings.
- No test failures.

## Production status

Laboratory prototype only.

Do not process real applicant information using these unapproved
components.
