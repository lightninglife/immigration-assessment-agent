-- Sprint 24D: restricted manager assessment persistence.
-- Disposable fictional-data PostgreSQL laboratory only.
-- Requires migrations 001-016.
-- Validated against disposable PostgreSQL lab fixtures; not production-approved.

BEGIN;

CREATE ROLE sprint24d_assessment_writer
    NOLOGIN NOSUPERUSER NOBYPASSRLS
    NOCREATEDB NOCREATEROLE;

GRANT USAGE ON SCHEMA tenant_app
TO sprint24d_assessment_writer;

GRANT USAGE ON SCHEMA tenant_identity_lab
TO sprint24d_assessment_writer;

GRANT EXECUTE ON FUNCTION
    tenant_identity_lab.current_tenant_id()
TO sprint24d_assessment_writer;

GRANT SELECT (
    tenant_id, id, version, owner_id, profile_json,
    fsw_json, consent_withdrawn_at
)
ON tenant_app.cases
TO sprint24d_assessment_writer;

-- Only the NOLOGIN function owner receives this privilege.
-- Tenant login roles receive no case UPDATE grant.
GRANT UPDATE (id)
ON tenant_app.cases
TO sprint24d_assessment_writer;

GRANT INSERT (
    tenant_id, id, case_id, result_json
)
ON tenant_app.assessments
TO sprint24d_assessment_writer;

CREATE POLICY sprint24d_case_lock_scope
ON tenant_app.cases
FOR SELECT TO sprint24d_assessment_writer
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

CREATE POLICY sprint24d_case_lock_update_scope
ON tenant_app.cases
FOR UPDATE TO sprint24d_assessment_writer
USING (
    tenant_id = tenant_identity_lab.current_tenant_id()
)
WITH CHECK (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

CREATE POLICY sprint24d_assessment_insert_scope
ON tenant_app.assessments
FOR INSERT TO sprint24d_assessment_writer
WITH CHECK (
    tenant_id = tenant_identity_lab.current_tenant_id()
);

CREATE FUNCTION tenant_app.persist_manager_assessment(
    p_case_id UUID,
    p_assessment_id UUID,
    p_expected_version INTEGER,
    p_profile JSONB,
    p_fsw JSONB,
    p_snapshot JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, tenant_app
AS $$
DECLARE
    v_tenant UUID;
    v_case RECORD;
BEGIN
    v_tenant := tenant_identity_lab.current_tenant_id();

    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'Authenticated tenant is required';
    END IF;

    SELECT
        id, version, profile_json, fsw_json,
        owner_id, consent_withdrawn_at
    INTO v_case
    FROM tenant_app.cases
    WHERE tenant_id = v_tenant
      AND id = p_case_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Case not found';
    END IF;

    IF v_case.version <> p_expected_version THEN
        RAISE EXCEPTION 'Stale case version';
    END IF;

    IF v_case.consent_withdrawn_at IS NOT NULL
       OR v_case.profile_json->>'consent_to_process'
          IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION 'Consent is not active';
    END IF;

    IF v_case.profile_json IS DISTINCT FROM p_profile
       OR v_case.fsw_json IS DISTINCT FROM p_fsw THEN
        RAISE EXCEPTION 'Assessment inputs are stale';
    END IF;

    IF p_snapshot->>'case_version'
       IS DISTINCT FROM p_expected_version::TEXT THEN
        RAISE EXCEPTION 'Snapshot case version mismatch';
    END IF;

    IF p_snapshot IS NULL
       OR jsonb_typeof(p_snapshot) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_snapshot->'assessment')
          IS DISTINCT FROM 'object'
       OR NULLIF(p_snapshot->>'ruleset', '') IS NULL
       OR NULLIF(p_snapshot->>'input_sha256', '') IS NULL
       OR NULLIF(p_snapshot->>'created_at', '') IS NULL THEN
        RAISE EXCEPTION 'Invalid assessment snapshot';
    END IF;

    INSERT INTO tenant_app.assessments (
        tenant_id, id, case_id, result_json
    )
    VALUES (
        v_tenant,
        p_assessment_id,
        p_case_id,
        p_snapshot
    );

    RETURN p_assessment_id;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.persist_manager_assessment(
    UUID, UUID, INTEGER, JSONB, JSONB, JSONB
) FROM PUBLIC;

GRANT CREATE ON SCHEMA tenant_app
TO sprint24d_assessment_writer;

ALTER FUNCTION tenant_app.persist_manager_assessment(
    UUID, UUID, INTEGER, JSONB, JSONB, JSONB
) OWNER TO sprint24d_assessment_writer;

REVOKE CREATE ON SCHEMA tenant_app
FROM sprint24d_assessment_writer;

GRANT EXECUTE ON FUNCTION tenant_app.persist_manager_assessment(
    UUID, UUID, INTEGER, JSONB, JSONB, JSONB
) TO sprint23b_case_reader;

COMMIT;
