\set ON_ERROR_STOP on
BEGIN;
INSERT INTO tenant_app.tenants(id,name) VALUES
 ('11111111-1111-4111-8111-111111111111','Fictional Firm A'),
 ('22222222-2222-4222-8222-222222222222','Fictional Firm B');
INSERT INTO tenant_app.cases(tenant_id,id,applicant_id) VALUES
 ('11111111-1111-4111-8111-111111111111','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','fictional-a'),
 ('22222222-2222-4222-8222-222222222222','bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb','fictional-b');
SET LOCAL ROLE app_runtime;
-- With no tenant context, RLS must return zero rows.
DO $$ BEGIN
 IF (SELECT count(*) FROM tenant_app.cases) <> 0 THEN RAISE EXCEPTION 'FAIL: unset tenant leaked rows'; END IF;
END $$;
SELECT set_config('app.tenant_id','11111111-1111-4111-8111-111111111111',true);
DO $$ BEGIN
 IF (SELECT count(*) FROM tenant_app.cases) <> 1 THEN RAISE EXCEPTION 'FAIL: Firm A sees wrong cases'; END IF;
 IF EXISTS (SELECT 1 FROM tenant_app.cases WHERE applicant_id='fictional-b') THEN RAISE EXCEPTION 'FAIL: Firm B case leaked'; END IF;
END $$;
SELECT set_config('app.tenant_id','22222222-2222-4222-8222-222222222222',true);
DO $$ BEGIN
 IF (SELECT count(*) FROM tenant_app.cases) <> 1 THEN RAISE EXCEPTION 'FAIL: Firm B sees wrong cases'; END IF;
 IF EXISTS (SELECT 1 FROM tenant_app.cases WHERE applicant_id='fictional-a') THEN RAISE EXCEPTION 'FAIL: Firm A case leaked'; END IF;
END $$;
ROLLBACK;
\echo 'PASS: PostgreSQL RLS denies unset tenant and isolates Firm A from Firm B'
