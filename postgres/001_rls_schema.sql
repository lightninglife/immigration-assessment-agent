-- Sprint 13: independent PostgreSQL RLS laboratory (fictional data only).
-- Bootstrap runs as postgres; app_runtime has no BYPASSRLS or table ownership.
CREATE ROLE app_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE SCHEMA tenant_app;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA tenant_app TO app_runtime;
CREATE TABLE tenant_app.tenants (id uuid PRIMARY KEY, name text NOT NULL);
CREATE TABLE tenant_app.cases (
  tenant_id uuid NOT NULL REFERENCES tenant_app.tenants(id),
  id uuid NOT NULL,
  applicant_id text NOT NULL,
  profile_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  PRIMARY KEY (tenant_id, id)
);
CREATE TABLE tenant_app.documents (
  tenant_id uuid NOT NULL, id uuid NOT NULL, case_id uuid NOT NULL,
  title text NOT NULL,
  PRIMARY KEY (tenant_id, id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES tenant_app.cases(tenant_id, id)
);
CREATE TABLE tenant_app.assessments (
  tenant_id uuid NOT NULL, id uuid NOT NULL, case_id uuid NOT NULL,
  result_json jsonb NOT NULL,
  PRIMARY KEY (tenant_id, id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES tenant_app.cases(tenant_id, id)
);
CREATE FUNCTION tenant_app.current_tenant_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid
$$;
REVOKE ALL ON FUNCTION tenant_app.current_tenant_id() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tenant_app.current_tenant_id() TO app_runtime;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['cases','documents','assessments'] LOOP
    EXECUTE format('ALTER TABLE tenant_app.%I ENABLE ROW LEVEL SECURITY',t);
    EXECUTE format('ALTER TABLE tenant_app.%I FORCE ROW LEVEL SECURITY',t);
    EXECUTE format('CREATE POLICY tenant_scope ON tenant_app.%I FOR ALL TO app_runtime USING (tenant_id = tenant_app.current_tenant_id()) WITH CHECK (tenant_id = tenant_app.current_tenant_id())',t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_app.%I TO app_runtime',t);
  END LOOP;
END $$;
-- Tenant metadata is deliberately not exposed to the application role in this lab.
