-- Sprint 22Q: isolated database-enforced tenant identity prototype.
-- Fictional data only. Does not modify existing tenant_app policies.

BEGIN;

CREATE SCHEMA IF NOT EXISTS tenant_identity_lab;

REVOKE ALL ON SCHEMA tenant_identity_lab FROM PUBLIC;

CREATE TABLE tenant_identity_lab.login_tenants (
    login_name NAME PRIMARY KEY,
    tenant_id UUID NOT NULL
);

CREATE TABLE tenant_identity_lab.cases (
    tenant_id UUID NOT NULL,
    id UUID NOT NULL,
    applicant_id TEXT NOT NULL,
    PRIMARY KEY (tenant_id, id)
);

ALTER TABLE tenant_identity_lab.cases
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenant_identity_lab.cases
    FORCE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION tenant_identity_lab.current_tenant_id()
RETURNS UUID
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, tenant_identity_lab
AS $$
    SELECT tenant_id
    FROM tenant_identity_lab.login_tenants
    WHERE login_name = session_user;
$$;

REVOKE ALL ON FUNCTION tenant_identity_lab.current_tenant_id()
FROM PUBLIC;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'sprint22q_tenant_a'
    ) THEN
        CREATE ROLE sprint22q_tenant_a
            LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'sprint22q_tenant_b'
    ) THEN
        CREATE ROLE sprint22q_tenant_b
            LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END;
$$;

INSERT INTO tenant_identity_lab.login_tenants (login_name, tenant_id)
VALUES
    ('sprint22q_tenant_a', '11111111-1111-4111-8111-111111111111'),
    ('sprint22q_tenant_b', '22222222-2222-4222-8222-222222222222');

INSERT INTO tenant_identity_lab.cases (tenant_id, id, applicant_id)
VALUES
    (
        '11111111-1111-4111-8111-111111111111',
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        'fictional-applicant-a'
    ),
    (
        '22222222-2222-4222-8222-222222222222',
        'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        'fictional-applicant-b'
    );

CREATE POLICY tenant_identity_scope
ON tenant_identity_lab.cases
FOR ALL
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
)
WITH CHECK (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

GRANT USAGE ON SCHEMA tenant_identity_lab
TO sprint22q_tenant_a, sprint22q_tenant_b;

GRANT EXECUTE ON FUNCTION tenant_identity_lab.current_tenant_id()
TO sprint22q_tenant_a, sprint22q_tenant_b;

GRANT SELECT ON tenant_identity_lab.cases
TO sprint22q_tenant_a, sprint22q_tenant_b;

COMMIT;
