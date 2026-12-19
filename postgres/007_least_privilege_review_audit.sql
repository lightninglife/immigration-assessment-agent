BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'assessment_audit_writer'
    ) THEN
        CREATE ROLE assessment_audit_writer
            NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
END;
$$;

GRANT USAGE ON SCHEMA tenant_app
TO assessment_audit_writer;

GRANT EXECUTE ON FUNCTION tenant_app.current_tenant_id()
TO assessment_audit_writer;

GRANT INSERT ON tenant_app.assessment_review_events
TO assessment_audit_writer;

CREATE POLICY audit_writer_insert
ON tenant_app.assessment_review_events
FOR INSERT
TO assessment_audit_writer
WITH CHECK (
    tenant_id = tenant_app.current_tenant_id()
);

GRANT CREATE ON SCHEMA tenant_app
TO assessment_audit_writer;

ALTER FUNCTION tenant_app.audit_assessment_review()
OWNER TO assessment_audit_writer;

REVOKE CREATE ON SCHEMA tenant_app
FROM assessment_audit_writer;

COMMIT;
