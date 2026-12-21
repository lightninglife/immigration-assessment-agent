"""Sprint 22S tenant-aware connection manager integration tests.

Fictional data only. Requires opt-in local PostgreSQL.
"""

import os
from uuid import uuid4

import pytest

from app.tenant_connection_manager import TenantConnectionManager
from tests.test_sprint22q_authenticated_live import (
    TENANTS,
    credentials,
)

pytestmark = pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)


@pytest.fixture
def manager(credentials):
    configs = {
        tenant_id: {
            "host": "127.0.0.1",
            "port": 5433,
            "dbname": "immigration_rls_lab",
            "user": role,
            "password": credentials[role],
        }
        for role, (tenant_id, _) in TENANTS.items()
    }

    instance = TenantConnectionManager(configs, max_size=2)
    yield instance
    instance.close()


@pytest.mark.parametrize("role", list(TENANTS))
def test_correct_tenant_access(manager, role):
    tenant_id, applicant = TENANTS[role]

    with manager.tenant_transaction(tenant_id) as conn:
        rows = conn.execute(
            "SELECT applicant_id FROM tenant_identity_lab.cases"
        ).fetchall()

    assert rows == [(applicant,)]


def test_unknown_tenant_rejected(manager):
    with pytest.raises(PermissionError, match="Unknown tenant"):
        with manager.tenant_transaction(str(uuid4())):
            pass


def test_swapped_credentials_rejected(credentials):
    tenant_a = TENANTS["sprint22q_tenant_a"][0]

    wrong_config = {
        tenant_a: {
            "host": "127.0.0.1",
            "port": 5433,
            "dbname": "immigration_rls_lab",
            "user": "sprint22q_tenant_b",
            "password": credentials["sprint22q_tenant_b"],
        }
    }

    manager = TenantConnectionManager(wrong_config)

    try:
        with pytest.raises(
            PermissionError,
            match="Database tenant identity verification failed",
        ):
            with manager.tenant_transaction(tenant_a):
                pass
    finally:
        manager.close()


def test_tenant_isolation_after_session_spoof(manager):
    tenant_a, applicant_a = TENANTS["sprint22q_tenant_a"]
    tenant_b, _ = TENANTS["sprint22q_tenant_b"]

    with manager.tenant_transaction(tenant_a) as conn:
        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (tenant_b,),
        )

        rows = conn.execute(
            "SELECT applicant_id FROM tenant_identity_lab.cases"
        ).fetchall()

        assert rows == [(applicant_a,)]


def test_connection_reuse_preserves_identity(manager):
    tenant_a, _ = TENANTS["sprint22q_tenant_a"]
    tenant_b, _ = TENANTS["sprint22q_tenant_b"]

    with manager.tenant_transaction(tenant_a) as conn:
        first_pid = conn.execute(
            "SELECT pg_backend_pid()"
        ).fetchone()[0]

    with manager.tenant_transaction(tenant_b) as conn:
        other_pid = conn.execute(
            "SELECT pg_backend_pid()"
        ).fetchone()[0]

    with manager.tenant_transaction(tenant_a) as conn:
        second_pid = conn.execute(
            "SELECT pg_backend_pid()"
        ).fetchone()[0]

        authenticated_role = conn.execute(
            "SELECT session_user"
        ).fetchone()[0]

    assert first_pid == second_pid
    assert first_pid != other_pid
    assert authenticated_role == "sprint22q_tenant_a"


def test_identity_mismatch_closes_pool(credentials):
    tenant_a = TENANTS["sprint22q_tenant_a"][0]

    config = {
        tenant_a: {
            "host": "127.0.0.1",
            "port": 5433,
            "dbname": "immigration_rls_lab",
            "user": "sprint22q_tenant_b",
            "password": credentials["sprint22q_tenant_b"],
        }
    }

    manager = TenantConnectionManager(config)

    try:
        with pytest.raises(
            PermissionError,
            match="Database tenant identity verification failed",
        ):
            with manager.tenant_transaction(tenant_a):
                pass

        assert tenant_a not in manager._pools
    finally:
        manager.close()
