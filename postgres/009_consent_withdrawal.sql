-- Sprint 22F: fictional-data PostgreSQL consent withdrawal.
-- Apply after 008_verify_review_workflow.sql.
-- Existing cases RLS remains enabled and forced.

BEGIN;

ALTER TABLE tenant_app.cases
    ADD COLUMN IF NOT EXISTS consent_withdrawn_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS consent_withdrawn_by TEXT;

CREATE TABLE tenant_app.consent_withdrawal_events (
    tenant_id UUID NOT NULL,
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL,
    actor_id TEXT NOT NULL,
    from_version INTEGER NOT NULL,
    to_version INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, case_id)
        REFERENCES tenant_app.cases (tenant_id, id),
    CHECK (to_version = from_version + 1)
);

ALTER TABLE tenant_app.consent_withdrawal_events
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenant_app.consent_withdrawal_events
    FORCE ROW LEVEL SECURITY;

CREATE POLICY consent_audit_tenant_read
ON tenant_app.consent_withdrawal_events
FOR SELECT TO app_runtime
USING (tenant_id = tenant_app.current_tenant_id());

GRANT SELECT ON tenant_app.consent_withdrawal_events
TO app_runtime;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'consent_audit_writer'
    ) THEN
        CREATE ROLE consent_audit_writer
            NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
END;
$$;

GRANT USAGE ON SCHEMA tenant_app TO consent_audit_writer;
GRANT EXECUTE ON FUNCTION tenant_app.current_tenant_id()
TO consent_audit_writer;

GRANT INSERT ON tenant_app.consent_withdrawal_events
TO consent_audit_writer;

CREATE POLICY consent_audit_writer_insert
ON tenant_app.consent_withdrawal_events
FOR INSERT TO consent_audit_writer
WITH CHECK (tenant_id = tenant_app.current_tenant_id());

CREATE OR REPLACE FUNCTION tenant_app.audit_consent_withdrawal()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, tenant_app
AS $$
DECLARE
    actor TEXT;
BEGIN
    actor := NULLIF(current_setting('app.actor_id', true), '');

    IF actor IS NULL THEN
        RAISE EXCEPTION 'Authenticated consent actor is required';
    END IF;

    IF OLD.consent_withdrawn_at IS NOT NULL THEN
        RAISE EXCEPTION 'Consent withdrawal is irreversible';
    END IF;

    IF NEW.consent_withdrawn_by IS DISTINCT FROM actor THEN
        RAISE EXCEPTION 'Consent withdrawal actor mismatch';
    END IF;

    IF NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'Consent withdrawal must increment version';
    END IF;

    INSERT INTO tenant_app.consent_withdrawal_events (
        tenant_id, case_id, actor_id, from_version, to_version
    )
    VALUES (
        NEW.tenant_id, NEW.id, actor, OLD.version, NEW.version
    );

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.audit_consent_withdrawal()
FROM PUBLIC;


-- Prevent reactivation or alteration of withdrawal metadata.
CREATE OR REPLACE FUNCTION tenant_app.guard_withdrawn_consent()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, tenant_app
AS $$
BEGIN
    IF OLD.consent_withdrawn_at IS NOT NULL THEN
        IF NEW.consent_withdrawn_at IS DISTINCT FROM OLD.consent_withdrawn_at
           OR NEW.consent_withdrawn_by IS DISTINCT FROM OLD.consent_withdrawn_by
           OR NEW.profile_json->>'consent_to_process' IS DISTINCT FROM 'false'
        THEN
            RAISE EXCEPTION 'Withdrawn consent cannot be reactivated or modified';
        END IF;
    END IF;

    IF OLD.consent_withdrawn_at IS NULL
       AND NEW.consent_withdrawn_at IS NULL
       AND NEW.consent_withdrawn_by IS NOT NULL THEN
        RAISE EXCEPTION 'Withdrawal actor requires withdrawal timestamp';
    END IF;

    IF OLD.consent_withdrawn_at IS NULL
       AND NEW.consent_withdrawn_at IS NOT NULL THEN
        IF NEW.profile_json->>'consent_to_process' IS DISTINCT FROM 'false'
           OR NEW.consent_withdrawn_by IS NULL THEN
            RAISE EXCEPTION 'Withdrawal requires inactive consent and actor';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.guard_withdrawn_consent()
FROM PUBLIC;

CREATE TRIGGER trg_guard_withdrawn_consent
BEFORE UPDATE ON tenant_app.cases
FOR EACH ROW
EXECUTE FUNCTION tenant_app.guard_withdrawn_consent();

CREATE TRIGGER trg_audit_consent_withdrawal
AFTER UPDATE OF consent_withdrawn_at
ON tenant_app.cases
FOR EACH ROW
WHEN (
    OLD.consent_withdrawn_at IS NULL
    AND NEW.consent_withdrawn_at IS NOT NULL
)
EXECUTE FUNCTION tenant_app.audit_consent_withdrawal();

GRANT CREATE ON SCHEMA tenant_app TO consent_audit_writer;

ALTER FUNCTION tenant_app.audit_consent_withdrawal()
OWNER TO consent_audit_writer;

REVOKE CREATE ON SCHEMA tenant_app
FROM consent_audit_writer;

COMMIT;
