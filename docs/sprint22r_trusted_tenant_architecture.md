# Sprint 22R — Trusted Tenant Identity Architecture

Status: Proposed
Scope: Architecture and threat-model evaluation only
Data: Fictional laboratory records

## 1. Problem

The current FastAPI PostgreSQL pilot authenticates users through
SQLite-backed bearer sessions.

FastAPI resolves tenant identity from the authenticated user record.

However, the PostgreSQL shared-login connection sets tenant context
using the mutable app.tenant_id session variable.

PostgreSQL RLS therefore trusts a value that the connected database
role can modify.

The same issue affects audit attribution through app.actor_id.

Sprint 22P demonstrated cross-tenant impersonation by changing
app.tenant_id through a restricted database connection.

Sprint 22Q demonstrated an isolated alternative based on PostgreSQL
session_user and protected login-to-tenant mapping.

## 2. Security objectives

- Prevent unauthorized cross-tenant reads and writes.
- Prevent unauthorized audit actor impersonation.
- Enforce tenant boundaries independently of mutable SQL settings.
- Preserve legitimate application authorization.
- Minimize infrastructure and operational costs.
- Support tenant onboarding, revocation, and credential rotation.
- Fail closed when identity verification is unavailable.

## 3. Threat model

### Protected assets

- Applicant profiles and immigration assessment records.
- Case ownership and tenant membership.
- Assessment reviews and audit events.
- Consent withdrawal records.
- Authentication and signing credentials.

### Adversary capabilities to evaluate

- Forged HTTP tenant identifiers.
- SQL execution using the restricted database login.
- Modification of PostgreSQL custom session settings.
- Connection-pool reuse and session-state contamination.
- Unauthorized database role switching.
- Attempts to forge audit actor identity.
- Replay of previously valid authorization assertions.
- Compromise of application credentials or signing capability.

### Trust assumptions

- PostgreSQL server and privileged administrators are trusted.
- The restricted application database role is not trusted to
  assert tenant or actor identity without verification.
- A signing-based design requires signing capability to remain
  inaccessible to an attacker with only restricted SQL access.
- Full application compromise may defeat application-held secrets.

## 4. Candidate architectures

### A. Per-tenant PostgreSQL login identities

Advantages:
- PostgreSQL-authenticated tenant identity.
- Demonstrated RLS isolation in Sprint 22Q.
- No mutable tenant selector required for database authorization.

Challenges:
- Credential lifecycle and rotation.
- Tenant-specific connection pooling.
- Increased operational complexity.
- Separate authenticated actor attribution still required.

### B. Shared login with verified authorization assertions

Advantages:
- Potential compatibility with the existing shared pool.
- Tenant and actor identity can be bound to one assertion.
- May reduce per-tenant database connection overhead.

Challenges:
- Secure signature verification inside PostgreSQL.
- Key protection and rotation.
- Assertion expiry, replay, and revocation.
- Database-side authorization and audit integration.
- Full application compromise may permit assertion forgery.

This design is not yet proven secure.

### C. Dedicated trusted database access service

Advantages:
- Centralized authorization enforcement.
- Centralized credential and audit controls.

Challenges:
- Additional service and operational complexity.
- A compromised service may affect multiple tenants.
- More infrastructure than the current prototype requires.

## 5. Decision criteria

Evaluate each candidate against:

1. Cross-tenant isolation under restricted SQL compromise.
2. Independent verification of tenant and actor identity.
3. Credential and key compromise impact.
4. Replay, expiry, and revocation handling.
5. Connection pooling and resource consumption.
6. Tenant onboarding and operational recovery.
7. Testability using local, free tooling.
8. Implementation complexity and maintenance burden.

## 6. Current decision

No production architecture has been selected.

Retain the existing application unchanged.

Keep Sprint 22Q as the database-authenticated identity baseline.

Investigate whether a shared-pool design can independently
authenticate tenant and actor assertions without exposing signing
capability to the restricted database login.

Do not use real applicant data until the production-facing tenant
identity vulnerability is resolved and independently reviewed.

## 7. Preliminary architecture recommendation

Preferred baseline: Per-tenant PostgreSQL authenticated identities.

Rationale:

- Sprint 22Q demonstrated database-enforced tenant isolation.
- PostgreSQL session_user cannot be changed through ordinary
  custom session settings.
- Protected login-to-tenant mappings avoid trusting app.tenant_id.
- The approach requires no additional paid infrastructure.
- It avoids introducing custom cryptographic verification logic.

Remaining requirements:

- Establish trustworthy per-user audit attribution.
- Design tenant credential provisioning and rotation.
- Evaluate per-tenant connection-pool resource consumption.
- Define tenant suspension and revocation behavior.
- Integrate with FastAPI without exposing database credentials.
- Verify isolation under concurrent tenant requests.
- Review database role membership and privilege boundaries.

Decision status: Preliminary; production integration not approved.

The existing tenant_app implementation remains vulnerable to
shared-login tenant-context impersonation and must not be treated
as production-ready.

## 8. Integration prerequisites

The Sprint 22Q laboratory identity mechanism is the preferred
starting point for tenant isolation.

It must not be copied directly into tenant_app without evaluating
the existing application schema, policies, and privileges.

### Tenant isolation

- Authenticate PostgreSQL connections using tenant-specific logins.
- Resolve tenant UUIDs from a protected login-to-tenant mapping.
- Ensure tenant logins cannot modify that mapping.
- Ensure tenant logins cannot assume privileged database roles.
- Apply database-enforced RLS across all tenant-owned tables.
- Remove reliance on mutable app.tenant_id for authorization.
- Verify transaction rollback and connection-pool isolation.

### Audit integrity

- Distinguish tenant identity from individual user identity.
- Do not trust mutable app.actor_id as independently verified identity.
- Define an authenticated actor-to-tenant relationship.
- Ensure audit records cannot impersonate another tenant or actor.
- Test audit integrity during concurrent requests and failures.

### Operational requirements

- Provision and revoke tenant database credentials securely.
- Support credential rotation without cross-tenant exposure.
- Limit active connections and idle pool resource consumption.
- Fail closed for missing, suspended, or unknown tenants.
- Avoid embedding database credentials in application source code.
- Keep the implementation testable using local PostgreSQL.

### Production readiness

Production integration remains blocked until tenant isolation,
actor attribution, credential lifecycle, and privilege boundaries
have been implemented and security-tested.
