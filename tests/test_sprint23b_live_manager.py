"""Sprint 23B: opt-in live PostgreSQL manager integration.

Fictional data only. Requires the disposable PostgreSQL 16 lab.
"""

import os
from pathlib import Path

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANTS = {
    "a": "11111111-1111-4111-8111-111111111111",
    "b": "22222222-2222-4222-8222-222222222222",
}


@pytest.fixture
def manager():
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live Sprint 23B PostgreSQL tests disabled")

    credentials = {}

    for suffix, tenant_id in TENANTS.items():
        password_path = Path(
            f"/tmp/sprint23b_tenant_{suffix}_password"
        )

        if not password_path.is_file():
            pytest.fail(
                f"Missing fictional credential file: {password_path}"
            )

        credentials[tenant_id] = {
            "host": "127.0.0.1",
            "port": 55432,
            "dbname": "immigration_lab",
            "user": f"sprint22q_tenant_{suffix}",
            "password": password_path.read_text(),
        }

    instance = TenantConnectionManager(
        credentials,
        max_size=1,
        max_tenant_pools=2,
        max_connections=2,
    )

    try:
        yield instance
    finally:
        instance.close()


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_manager_reads_only_authenticated_tenant(manager, suffix):
    tenant_id = TENANTS[suffix]
    other_tenant = TENANTS["b" if suffix == "a" else "a"]

    with manager.tenant_transaction(tenant_id) as conn:
        identity = conn.execute(
            "SELECT session_user, "
            "tenant_identity_lab.current_tenant_id()"
        ).fetchone()

        assert identity[0] == f"sprint22q_tenant_{suffix}"
        assert str(identity[1]) == tenant_id

        rows = conn.execute(
            "SELECT applicant_id "
            "FROM tenant_app.cases"
        ).fetchall()

        assert rows == [
            (f"sprint23b-fictional-applicant-{suffix}",)
        ]

        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (other_tenant,),
        )

        assert conn.execute(
            "SELECT applicant_id "
            "FROM tenant_app.cases"
        ).fetchall() == rows


def test_manager_rejects_unknown_tenant(manager):
    unknown = "33333333-3333-4333-8333-333333333333"

    with pytest.raises(PermissionError, match="Unknown tenant"):
        with manager.tenant_transaction(unknown):
            pass


def test_manager_case_detail_columns_are_readable(manager):
    tenant_id = TENANTS["a"]

    with manager.tenant_transaction(tenant_id) as conn:
        rows = conn.execute(
            """
            SELECT id, profile_json, fsw_json
            FROM tenant_app.cases
            """
        ).fetchall()

        assert len(rows) == 1
        assert isinstance(rows[0][1], dict)
        assert isinstance(rows[0][2], dict)


def test_manager_cannot_read_unapproved_case_columns(manager):
    import psycopg

    tenant_id = TENANTS["a"]

    with manager.tenant_transaction(tenant_id) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "SELECT consent_withdrawn_by FROM tenant_app.cases"
            )
