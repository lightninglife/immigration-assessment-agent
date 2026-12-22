-- Sprint 23B: restrict manager case-list reader to required columns.
-- Fictional PostgreSQL laboratory only.

BEGIN;

REVOKE SELECT ON tenant_app.cases
FROM sprint23b_case_reader;

GRANT SELECT (
    id,
    applicant_id,
    version,
    created_at,
    updated_at,
    owner_id
)
ON tenant_app.cases
TO sprint23b_case_reader;

COMMIT;
