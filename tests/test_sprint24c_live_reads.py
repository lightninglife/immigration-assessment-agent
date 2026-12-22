"""Sprint 24C: live assessment RLS and least-privilege tests."""

import psycopg
import pytest

from test_sprint23b_live_manager import TENANTS, manager


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_assessment_reads_are_tenant_isolated(manager, suffix):
    tenant = TENANTS[suffix]
    other = TENANTS["b" if suffix == "a" else "a"]

    with manager.tenant_transaction(tenant) as conn:
        before = conn.execute(
            "SELECT id, result_json FROM tenant_app.assessments"
        ).fetchall()

        assert all(isinstance(row[1], dict) for row in before)

        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (other,),
        )

        after = conn.execute(
            "SELECT id, result_json FROM tenant_app.assessments"
        ).fetchall()

        assert after == before


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_assessment_columns_are_restricted(manager, suffix):
    with manager.tenant_transaction(TENANTS[suffix]) as conn:
        for column in ("tenant_id",):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(
                        f"SELECT {column} FROM tenant_app.assessments"
                    )


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_manager_cannot_modify_assessments(manager, suffix):
    with manager.tenant_transaction(TENANTS[suffix]) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute(
                    "DELETE FROM tenant_app.assessments WHERE id = %s",
                    ("00000000-0000-4000-8000-000000000000",),
                )
