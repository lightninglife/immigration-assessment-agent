-- Sprint 23B: database-authenticated, read-only case listing.
-- Fictional PostgreSQL laboratory only.
-- Requires migrations 001 through 011.

BEGIN;

-- Dedicated role for manager-backed case listing.
-- No login, no table ownership, no RLS bypass.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'sprint23b_case_reader'
    ) THEN
        CREATE ROLE sprint23b_case_reader
            NOLOGIN
            NOSUPERUSER
            NOBYPASSRLS
            NOCREATEDB
            NOCREATEROLE;
    END IF;
END;
$$;

-- Remove potentially inherited app_runtime membership.
-- A manager login must not inherit the legacy tenant-context role.
REVOKE app_runtime FROM sprint22q_tenant_a;
REVOKE app_runtime FROM sprint22q_tenant_b;

GRANT sprint23b_case_reader
TO sprint22q_tenant_a, sprint22q_tenant_b;

GRANT USAGE ON SCHEMA tenant_app
TO sprint23b_case_reader;

GRANT SELECT ON tenant_app.cases
TO sprint23b_case_reader;

GRANT EXECUTE
ON FUNCTION tenant_identity_lab.current_tenant_id()
TO sprint23b_case_reader;

-- Keep existing tenant_scope policy unchanged.
-- This policy applies only to the dedicated manager reader role.
CREATE POLICY manager_case_list_scope
ON tenant_app.cases
FOR SELECT
TO sprint23b_case_reader
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

-- Preserve mandatory RLS.
ALTER TABLE tenant_app.cases
ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenant_app.cases
FORCE ROW LEVEL SECURITY;

COMMIT;
