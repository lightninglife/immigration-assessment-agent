"""Sprint 24B database-authenticated read migration contract."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "postgres/015_manager_case_document_reads.sql"


def test_migration_uses_authenticated_tenant_identity():
    sql = MIGRATION.read_text()

    assert "tenant_identity_lab.current_tenant_id()" in sql
    assert "manager_document_read_scope" in sql
    assert "app.tenant_id" not in sql.split("CREATE POLICY")[1]


def test_migration_preserves_document_rls():
    sql = MIGRATION.read_text()

    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "DISABLE ROW LEVEL SECURITY" not in sql


def test_migration_remains_read_only():
    sql = MIGRATION.read_text()

    assert "GRANT SELECT" in sql
    assert "GRANT INSERT" not in sql
    assert "GRANT UPDATE" not in sql
    assert "GRANT DELETE" not in sql
    assert "GRANT app_runtime" not in sql
