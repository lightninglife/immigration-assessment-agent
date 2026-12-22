-- Sprint 24C: opt-in manager-backed assessment listing.
-- Disposable fictional PostgreSQL laboratory only.
-- Requires migrations 001 through 015.

BEGIN;

-- Assessment listing also requires case_id for its WHERE predicate.
GRANT SELECT (id, case_id, result_json)
ON tenant_app.assessments
TO sprint23b_case_reader;

-- Manager logins use database-authenticated tenant identity.
-- The legacy app_runtime policy remains unchanged.
CREATE POLICY manager_assessment_read_scope
ON tenant_app.assessments
FOR SELECT
TO sprint23b_case_reader
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

ALTER TABLE tenant_app.assessments
ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenant_app.assessments
FORCE ROW LEVEL SECURITY;

COMMIT;
