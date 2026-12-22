-- Sprint 24B: manager-authenticated case detail and document reads.
-- Disposable fictional PostgreSQL laboratory only.
-- Requires migrations 001 through 014.

BEGIN;

-- Expand case access only to fields needed by the detail response.
GRANT SELECT (profile_json, fsw_json)
ON tenant_app.cases
TO sprint23b_case_reader;

-- Document metadata only; no write privileges.
GRANT SELECT (
    id,
    case_id,
    document_type,
    title,
    status,
    reviewer_notes,
    verified_at,
    created_at,
    updated_at
)
ON tenant_app.documents
TO sprint23b_case_reader;

-- Database-authenticated tenant identity, not mutable app.tenant_id.
CREATE POLICY manager_document_read_scope
ON tenant_app.documents
FOR SELECT
TO sprint23b_case_reader
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

ALTER TABLE tenant_app.documents
ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenant_app.documents
FORCE ROW LEVEL SECURITY;

COMMIT;
