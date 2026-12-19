\set ON_ERROR_STOP on

BEGIN;

-- Fictional test data. All changes are rolled back.
INSERT INTO tenant_app.tenants (id, name)
VALUES (
    'a18a0000-0000-4000-8000-000000000001',
    'Sprint 18A Fictional Firm'
);

INSERT INTO tenant_app.cases (tenant_id, id, applicant_id)
VALUES (
    'a18a0000-0000-4000-8000-000000000001',
    'a18a1000-0000-4000-8000-000000000001',
    'fictional-review-applicant'
);

INSERT INTO tenant_app.assessments (
    tenant_id, id, case_id, result_json
)
VALUES (
    'a18a0000-0000-4000-8000-000000000001',
    'a18a3000-0000-4000-8000-000000000001',
    'a18a1000-0000-4000-8000-000000000001',
    '{}'::jsonb
);

SET LOCAL ROLE app_runtime;

SELECT set_config(
    'app.tenant_id',
    'a18a0000-0000-4000-8000-000000000001',
    true
);

SELECT set_config(
    'app.actor_id',
    'fictional-reviewer-001',
    true
);

-- Creating a review must generate the initial audit event.
INSERT INTO tenant_app.assessment_reviews (
    tenant_id, id, assessment_id, explanation_json
)
VALUES (
    'a18a0000-0000-4000-8000-000000000001',
    'a18a4000-0000-4000-8000-000000000001',
    'a18a3000-0000-4000-8000-000000000001',
    '{}'::jsonb
);

-- First permitted transition.
UPDATE tenant_app.assessment_reviews
SET
    status = 'in_review',
    version = version + 1,
    updated_at = clock_timestamp() + interval '1 second'
WHERE id = 'a18a4000-0000-4000-8000-000000000001';

-- Second permitted transition.
UPDATE tenant_app.assessment_reviews
SET
    status = 'approved',
    version = version + 1,
    reviewer_id = 'fictional-reviewer-001',
    reviewer_notes = 'Fictional approval',
    reviewed_at = clock_timestamp(),
    updated_at = clock_timestamp() + interval '2 seconds'
WHERE id = 'a18a4000-0000-4000-8000-000000000001';

-- Assert final state and audit history.
DO $$
DECLARE
    review_status text;
    review_version integer;
    event_count integer;
BEGIN
    SELECT status, version
    INTO review_status, review_version
    FROM tenant_app.assessment_reviews
    WHERE id = 'a18a4000-0000-4000-8000-000000000001';

    IF review_status IS DISTINCT FROM 'approved'
       OR review_version IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION 'FAIL: incorrect final review state';
    END IF;

    SELECT COUNT(*)
    INTO event_count
    FROM tenant_app.assessment_review_events
    WHERE review_id = 'a18a4000-0000-4000-8000-000000000001';

    IF event_count <> 3 THEN
        RAISE EXCEPTION 'FAIL: expected 3 audit events, got %', event_count;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM tenant_app.assessment_review_events
        WHERE review_id = 'a18a4000-0000-4000-8000-000000000001'
          AND from_status IS NULL
          AND to_status = 'draft'
    ) OR NOT EXISTS (
        SELECT 1
        FROM tenant_app.assessment_review_events
        WHERE review_id = 'a18a4000-0000-4000-8000-000000000001'
          AND from_status = 'draft'
          AND to_status = 'in_review'
    ) OR NOT EXISTS (
        SELECT 1
        FROM tenant_app.assessment_review_events
        WHERE review_id = 'a18a4000-0000-4000-8000-000000000001'
          AND from_status = 'in_review'
          AND to_status = 'approved'
    ) THEN
        RAISE EXCEPTION 'FAIL: incorrect audit transition history';
    END IF;

    RAISE NOTICE 'PASS: review transitions, version and audit history';
END
$$;


-- An approved review must not return to draft.
DO $$
DECLARE
    rejected boolean := false;
BEGIN
    BEGIN
        UPDATE tenant_app.assessment_reviews
        SET
            status = 'draft',
            version = version + 1,
            updated_at = clock_timestamp() + interval '3 seconds'
        WHERE id = 'a18a4000-0000-4000-8000-000000000001';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM = 'Invalid review status transition' THEN
                rejected := true;
            ELSE
                RAISE;
            END IF;
    END;

    IF NOT rejected THEN
        RAISE EXCEPTION
            'FAIL: invalid review transition was accepted';
    END IF;

    RAISE NOTICE 'PASS: invalid review transition rejected';
END
$$;


-- A status transition must increment the review version.
INSERT INTO tenant_app.assessment_reviews (
    tenant_id, id, assessment_id, explanation_json
)
VALUES (
    'a18a0000-0000-4000-8000-000000000001',
    'a18a4000-0000-4000-8000-000000000002',
    'a18a3000-0000-4000-8000-000000000001',
    '{}'::jsonb
);

DO $$
DECLARE
    rejected boolean := false;
BEGIN
    BEGIN
        UPDATE tenant_app.assessment_reviews
        SET
            status = 'in_review',
            updated_at = clock_timestamp() + interval '1 second'
        WHERE id = 'a18a4000-0000-4000-8000-000000000002';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM = 'Review version must increment by one' THEN
                rejected := true;
            ELSE
                RAISE;
            END IF;
    END;

    IF NOT rejected THEN
        RAISE EXCEPTION 'FAIL: incorrect review version was accepted';
    END IF;

    RAISE NOTICE 'PASS: incorrect review version rejected';
END
$$;

ROLLBACK;

\echo 'PASS: Sprint 18A review workflow verification completed'
