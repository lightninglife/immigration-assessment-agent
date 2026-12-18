-- Sprint 15C: PostgreSQL document metadata
-- Metadata only; no uploaded file contents.

BEGIN;

ALTER TABLE tenant_app.documents
    ADD COLUMN IF NOT EXISTS document_type TEXT NOT NULL DEFAULT 'other',
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'missing',
    ADD COLUMN IF NOT EXISTS reviewer_notes TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Preserve SQLite document field limits and allowed statuses.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'tenant_app.documents'::regclass
          AND conname = 'documents_metadata_validation'
    ) THEN
        ALTER TABLE tenant_app.documents
            ADD CONSTRAINT documents_metadata_validation
            CHECK (
                char_length(document_type) BETWEEN 1 AND 80
                AND char_length(title) BETWEEN 1 AND 200
                AND char_length(reviewer_notes) <= 2000
                AND status IN (
                    'missing',
                    'requested',
                    'submitted',
                    'verified',
                    'rejected'
                )
            );
    END IF;
END
$$;

COMMIT;
