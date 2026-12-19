-- Sprint 17A: professional review workflow.
-- Fictional data only. Apply only to the local PostgreSQL pilot.

BEGIN;

CREATE TABLE tenant_app.assessment_reviews (
    tenant_id UUID NOT NULL,
    id UUID NOT NULL,
    assessment_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'in_review', 'approved', 'rejected')),
    explanation_json JSONB NOT NULL,
    reviewer_id TEXT,
    reviewer_notes TEXT NOT NULL DEFAULT ''
        CHECK (char_length(reviewer_notes) <= 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),

    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, assessment_id)
        REFERENCES tenant_app.assessments (tenant_id, id)
);

CREATE TABLE tenant_app.assessment_review_events (
    tenant_id UUID NOT NULL,
    id UUID NOT NULL,
    review_id UUID NOT NULL,
    actor_id TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
        CHECK (char_length(notes) <= 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, review_id)
        REFERENCES tenant_app.assessment_reviews (tenant_id, id),
    CHECK (from_status IS NULL OR from_status IN
        ('draft', 'in_review', 'approved', 'rejected')),
    CHECK (to_status IN ('draft', 'in_review', 'approved', 'rejected'))
);

DO $$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'assessment_reviews',
        'assessment_review_events'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE tenant_app.%I ENABLE ROW LEVEL SECURITY',
            table_name
        );
        EXECUTE format(
            'ALTER TABLE tenant_app.%I FORCE ROW LEVEL SECURITY',
            table_name
        );
        EXECUTE format(
            'CREATE POLICY tenant_scope ON tenant_app.%I
             FOR ALL TO app_runtime
             USING (tenant_id = tenant_app.current_tenant_id())
             WITH CHECK (tenant_id = tenant_app.current_tenant_id())',
            table_name
        );
        IF table_name = 'assessment_review_events' THEN
            EXECUTE format(
                'GRANT SELECT, INSERT ON tenant_app.%I TO app_runtime',
                table_name
            );
        ELSE
            EXECUTE format(
                'GRANT SELECT, INSERT, UPDATE ON tenant_app.%I TO app_runtime',
                table_name
            );
        END IF;
    END LOOP;
END
$$;

COMMIT;
