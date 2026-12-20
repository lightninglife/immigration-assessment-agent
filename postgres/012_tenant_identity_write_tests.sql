-- Sprint 22Q: controlled RLS write-testing permissions.
-- Fictional laboratory only; does not modify tenant_app.

BEGIN;

GRANT INSERT, UPDATE, DELETE
ON tenant_identity_lab.cases
TO sprint22q_tenant_a, sprint22q_tenant_b;

COMMIT;
