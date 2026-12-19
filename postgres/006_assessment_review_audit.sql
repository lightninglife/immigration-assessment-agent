-- Sprint 17C: database-managed assessment review audit events.
-- Local fictional-data PostgreSQL pilot only.
-- Apply after 005_assessment_reviews.sql.

BEGIN;

CREATE OR REPLACE FUNCTION tenant_app.guard_new_assessment_review()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, tenant_app
AS $$
BEGIN
    IF NEW.status <> 'draft'
       OR NEW.version <> 1
       OR NEW.reviewer_id IS NOT NULL
       OR NEW.reviewed_at IS NOT NULL THEN
        RAISE EXCEPTION 'New reviews must start as unfinished drafts';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.guard_new_assessment_review()
FROM PUBLIC;

CREATE TRIGGER trg_guard_new_assessment_review
BEFORE INSERT ON tenant_app.assessment_reviews
FOR EACH ROW
EXECUTE FUNCTION tenant_app.guard_new_assessment_review();

CREATE OR REPLACE FUNCTION tenant_app.guard_assessment_review()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, tenant_app
AS $$
BEGIN
    IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.assessment_id IS DISTINCT FROM OLD.assessment_id
       OR NEW.explanation_json IS DISTINCT FROM OLD.explanation_json
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Review identity and explanation are immutable';
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF NOT (
            (OLD.status = 'draft' AND NEW.status = 'in_review')
            OR
            (OLD.status = 'in_review'
             AND NEW.status IN ('approved', 'rejected'))
        ) THEN
            RAISE EXCEPTION 'Invalid review status transition';
        END IF;

        IF NEW.version <> OLD.version + 1 THEN
            RAISE EXCEPTION 'Review version must increment by one';
        END IF;

        IF NEW.updated_at <= OLD.updated_at THEN
            RAISE EXCEPTION 'Review updated_at must advance';
        END IF;

        IF NEW.status = 'in_review' THEN
            IF NEW.reviewer_id IS NOT NULL
               OR NEW.reviewed_at IS NOT NULL THEN
                RAISE EXCEPTION 'Pending review cannot be finalized';
            END IF;
        ELSE
            IF NEW.reviewer_id IS DISTINCT FROM
               NULLIF(current_setting('app.actor_id', true), '')
               OR NEW.reviewed_at IS NULL THEN
                RAISE EXCEPTION 'Final review requires actor and timestamp';
            END IF;
        END IF;
    ELSE
        RAISE EXCEPTION 'Review updates require a status transition';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.guard_assessment_review()
FROM PUBLIC;

CREATE TRIGGER trg_guard_assessment_review
BEFORE UPDATE ON tenant_app.assessment_reviews
FOR EACH ROW
EXECUTE FUNCTION tenant_app.guard_assessment_review();

CREATE OR REPLACE FUNCTION tenant_app.audit_assessment_review()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, tenant_app
AS $$
DECLARE
    actor TEXT;
BEGIN
    actor := NULLIF(
        current_setting('app.actor_id', true),
        ''
    );

    IF actor IS NULL THEN
        RAISE EXCEPTION 'Authenticated review actor is required';
    END IF;

    IF TG_OP = 'UPDATE'
       AND NEW.status IS NOT DISTINCT FROM OLD.status THEN
        RETURN NEW;
    END IF;

    INSERT INTO tenant_app.assessment_review_events (
        tenant_id,
        id,
        review_id,
        actor_id,
        from_status,
        to_status,
        notes
    )
    VALUES (
        NEW.tenant_id,
        gen_random_uuid(),
        NEW.id,
        actor,
        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.status END,
        NEW.status,
        NEW.reviewer_notes
    );

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION tenant_app.audit_assessment_review()
FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_assessment_review_audit
ON tenant_app.assessment_reviews;

CREATE TRIGGER trg_assessment_review_audit
AFTER INSERT OR UPDATE OF status
ON tenant_app.assessment_reviews
FOR EACH ROW
EXECUTE FUNCTION tenant_app.audit_assessment_review();

REVOKE INSERT, UPDATE, DELETE
ON tenant_app.assessment_review_events
FROM app_runtime;

COMMIT;
