"""Sprint 23B database RLS compatibility contracts.

Fictional tenants only. No live database required.
"""

from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
MIGRATION = BASE / "postgres/013_manager_case_list_rls.sql"


def migration_sql():
    return MIGRATION.read_text()


def test_manager_rls_migration_exists():
    assert MIGRATION.is_file()


def test_manager_policy_uses_database_authenticated_identity():
    sql = migration_sql().lower()

    assert "tenant_identity_lab.current_tenant_id()" in sql
    assert "tenant_app.cases" in sql
    assert "create policy" in sql


def test_manager_policy_does_not_trust_application_tenant_setting():
    sql = migration_sql().lower()

    assert "set_config" not in sql
    assert "current_setting" not in sql
    assert "app.tenant_id" not in sql


def test_manager_roles_are_read_only():
    sql = migration_sql().lower()

    assert "grant select" in sql
    assert "grant insert" not in sql
    assert "grant update" not in sql
    assert "grant delete" not in sql


def test_existing_rls_schema_is_not_replaced():
    sql = migration_sql().lower()

    assert "drop policy tenant_scope" not in sql
    assert "disable row level security" not in sql
    assert "no force row level security" not in sql
