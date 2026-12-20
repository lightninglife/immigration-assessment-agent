# Sprint 22Q — Database-Enforced Tenant Identity Hardening

## 1. Objective

Investigate a stronger PostgreSQL tenant-isolation model after
Sprint 22P demonstrated that a restricted shared database login
could manipulate app.tenant_id and impersonate another tenant.

This sprint is an isolated security prototype, not a production
migration or a fix to the existing FastAPI pilot.

## 2. Architecture

The prototype uses the tenant_identity_lab schema and fictional
tenant records.

Tenant identity is derived from PostgreSQL session_user rather
than an application-controlled custom session setting.

A protected login_tenants table maps authenticated PostgreSQL
login roles to tenant UUIDs.

The current_tenant_id() function retrieves that mapping using
SECURITY DEFINER with a fixed search_path.

The function is owned by sprint22q_identity_reader, a dedicated
NOLOGIN, NOSUPERUSER, NOBYPASSRLS role with narrowly scoped
read access to the protected mapping.

The cases table has ENABLE and FORCE ROW LEVEL SECURITY.

Its tenant_identity_scope policy applies to all operations:

    tenant_id = tenant_identity_lab.current_tenant_id()

Both USING and WITH CHECK enforce this tenant boundary.

## 3. SQL Migrations

- 010_tenant_identity_prototype.sql:
  Creates the isolated tenant-identity laboratory.
- 011_tenant_identity_least_privilege.sql:
  Introduces the dedicated least-privilege function owner.
- 012_tenant_identity_write_tests.sql:
  Grants controlled write permissions to fictional tenant
  roles for RLS enforcement testing.

These migrations do not modify the tenant_app schema.

## 4. Security Verification

The following checks passed:

- Administrator-simulated tenant isolation.
- Genuine SCRAM-authenticated tenant login.
- Cross-tenant SELECT isolation.
- Cross-tenant INSERT rejection by RLS.
- Cross-tenant UPDATE and DELETE isolation.
- Rejection of cross-tenant ownership changes.
- Resistance to mutable app.tenant_id spoofing.
- Unauthorized database role-switching denial.
- Protected tenant-mapping access denial.
- Tenant identity preservation across physical connection reuse.

Live security test result:

    16 passed in 0.64 seconds

Full regression test result:

    414 passed, 9 warnings in 62.65 seconds

The full regression suite and opt-in live security suite were
executed separately.

## 5. Security Limitations

The existing shared-login PostgreSQL pilot still relies on a
mutable app.tenant_id session setting. Sprint 22Q does not
eliminate that vulnerability.

The prototype requires a trusted association between an
authenticated database login and a tenant.

Per-tenant database credentials introduce operational challenges,
including credential provisioning, rotation, revocation,
connection-pool management, and tenant lifecycle handling.

The prototype does not demonstrate secure cross-tenant reuse of
one shared authenticated database connection.

The audit actor identity is not independently authenticated by
this prototype. Existing mutable app.actor_id usage requires
separate security analysis.

Successful laboratory tests do not establish production readiness.

## 6. Production Integration Requirements

Before integrating this architecture into FastAPI:

1. Select a trusted database identity and credential model.
2. Define secure tenant provisioning and revocation procedures.
3. Design connection-pool isolation and capacity limits.
4. Establish independently trustworthy audit actor identity.
5. Review function ownership, grants, and migration privileges.
6. Perform application-level adversarial integration testing.
7. Verify failure handling and operational recovery.
8. Conduct a security review before processing real applicant data.

## 7. Conclusion

Sprint 22Q demonstrates that PostgreSQL can enforce tenant
isolation using database-authenticated identity instead of a
mutable application-controlled tenant identifier.

The isolated prototype passed its planned security tests.

The existing application remains unchanged, and production
integration requires a separate architecture and security milestone.
