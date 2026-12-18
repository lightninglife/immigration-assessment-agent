from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def test_rls_policy_applies_to_all_tenant_tables():
    sql=(ROOT/'postgres/001_rls_schema.sql').read_text()
    for table in ('cases','documents','assessments'):
        assert f"'{table}'" in sql
    assert 'ENABLE ROW LEVEL SECURITY' in sql
    assert 'FORCE ROW LEVEL SECURITY' in sql
    assert 'WITH CHECK (tenant_id = tenant_app.current_tenant_id())' in sql
    assert 'NOBYPASSRLS' in sql

def test_children_have_tenant_scoped_foreign_keys():
    sql=(ROOT/'postgres/001_rls_schema.sql').read_text()
    assert sql.count('FOREIGN KEY (tenant_id, case_id)') == 2
    assert sql.count('PRIMARY KEY (tenant_id, id)') == 3

def test_postgres_lab_is_separate_and_local_only():
    compose=(ROOT/'compose.postgres.yaml').read_text()
    assert '127.0.0.1:5433:5432' in compose
    assert 'SPRINT13_POSTGRES_PASSWORD:?' in compose
    assert 'postgres/001_rls_schema.sql' in compose
    assert 'sprint13_postgres_data' in compose

def test_rls_integration_script_checks_both_tenants():
    sql=(ROOT/'postgres/002_verify_rls.sql').read_text()
    assert 'SET LOCAL ROLE app_runtime' in sql
    assert 'unset tenant leaked rows' in sql
    assert 'Firm A case leaked' in sql
    assert 'Firm B case leaked' in sql
