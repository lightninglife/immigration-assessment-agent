-- Sprint 22Q: least-privilege tenant identity function owner.
-- Isolated fictional PostgreSQL laboratory only.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'sprint22q_identity_reader'
    ) THEN
        CREATE ROLE sprint22q_identity_reader
            NOLOGIN
            NOSUPERUSER
            NOBYPASSRLS
            NOCREATEDB
            NOCREATEROLE;
    END IF;
END;
$$;

GRANT USAGE ON SCHEMA tenant_identity_lab
TO sprint22q_identity_reader;

GRANT SELECT ON tenant_identity_lab.login_tenants
TO sprint22q_identity_reader;

-- Temporarily allow the new owner to own a function in this schema.
GRANT CREATE ON SCHEMA tenant_identity_lab
TO sprint22q_identity_reader;

ALTER FUNCTION tenant_identity_lab.current_tenant_id()
OWNER TO sprint22q_identity_reader;

REVOKE CREATE ON SCHEMA tenant_identity_lab
FROM sprint22q_identity_reader;

COMMIT;
