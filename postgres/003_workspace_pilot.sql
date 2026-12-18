-- Apply once to the Sprint 13 fictional PostgreSQL lab, as postgres.
-- Does not copy or modify existing SQLite data.
ALTER TABLE tenant_app.cases
  ADD COLUMN IF NOT EXISTS fsw_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN IF NOT EXISTS owner_id text,
  ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1,
  ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
-- Existing tenant_app.cases RLS policies remain in force.
-- A dedicated LOGIN role is used instead of a PostgreSQL superuser.
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='app_pilot_login') THEN
  CREATE ROLE app_pilot_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
END $$;
GRANT app_runtime TO app_pilot_login;
-- The LOGIN role inherits app_runtime's table privileges and RLS policies
-- only when app_runtime is inherited; PostgreSQL 16 supports this grant option.
