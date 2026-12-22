"""Sprint 24B: live tenant-authenticated read isolation.

Disposable PostgreSQL laboratory. Fictional data only.
"""

import pytest

from test_sprint23b_live_manager import TENANTS, manager


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_case_detail_is_tenant_isolated(manager, suffix):
    tenant = TENANTS[suffix]
    other = TENANTS["b" if suffix == "a" else "a"]

    with manager.tenant_transaction(tenant) as conn:
        rows = conn.execute(
            """
            SELECT applicant_id, profile_json, fsw_json
            FROM tenant_app.cases
            """
        ).fetchall()

        assert len(rows) == 1
        assert rows[0][0] == (
            f"sprint23b-fictional-applicant-{suffix}"
        )
        assert isinstance(rows[0][1], dict)
        assert isinstance(rows[0][2], dict)

        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (other,),
        )

        assert conn.execute(
            """
            SELECT applicant_id, profile_json, fsw_json
            FROM tenant_app.cases
            """
        ).fetchall() == rows


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_document_metadata_is_tenant_isolated(manager, suffix):
    tenant = TENANTS[suffix]
    other = TENANTS["b" if suffix == "a" else "a"]

    with manager.tenant_transaction(tenant) as conn:
        rows = conn.execute(
            """
            SELECT title, status
            FROM tenant_app.documents
            """
        ).fetchall()

        assert rows == [
            (
                f"Sprint24B Fictional Document {suffix.upper()}",
                "submitted",
            )
        ]

        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (other,),
        )

        assert conn.execute(
            """
            SELECT title, status
            FROM tenant_app.documents
            """
        ).fetchall() == rows


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_manager_cannot_modify_documents(manager, suffix):
    import psycopg

    with manager.tenant_transaction(TENANTS[suffix]) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                UPDATE tenant_app.documents
                SET status = 'verified'
                WHERE title = %s
                """,
                (
                    f"Sprint24B Fictional Document {suffix.upper()}",
                ),
            )
