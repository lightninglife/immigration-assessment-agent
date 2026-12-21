"""Sprint 22U opt-in PostgreSQL credential validation tests.

Fictional laboratory tenants only.
"""

import os

import pytest

from app.tenant_connection_manager import TenantConnectionManager
from tests.test_sprint22q_authenticated_live import TENANTS, credentials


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

    instance = TenantConnectionManager(configs)
    yield instance
    instance.close()


def test_valid_replacement_credentials(manager, credentials):
    tenant_a = TENANTS["sprint22q_tenant_a"][0]
    replacement = {
        **manager._credentials[tenant_a],
        "password": credentials["sprint22q_tenant_a"],
    }

    manager.rotate_credentials(
        tenant_a,
        replacement,
        expected_generation=0,
        validate=True,
    )

    assert manager.credential_generation(tenant_a) == 1

    with manager.tenant_transaction(tenant_a) as conn:
        identity = conn.execute(
            "SELECT session_user, "
            "tenant_identity_lab.current_tenant_id()"
        ).fetchone()

    assert identity[0] == "sprint22q_tenant_a"
    assert str(identity[1]) == tenant_a


def test_invalid_password_preserves_existing_pool(manager):
    tenant_a = TENANTS["sprint22q_tenant_a"][0]

    with manager.tenant_transaction(tenant_a):
        pass

    original_pool = manager._pool(tenant_a)
    original_config = dict(manager._credentials[tenant_a])

    replacement = {
        **original_config,
        "password": "deliberately_invalid_fictional_password",
    }

    with pytest.raises(Exception):
        manager.rotate_credentials(
            tenant_a,
            replacement,
            expected_generation=0,
            validate=True,
        )

    assert manager.credential_generation(tenant_a) == 0
    assert manager._credentials[tenant_a] == original_config
    assert manager._pool(tenant_a) is original_pool


def test_wrong_tenant_identity_rejected(manager, credentials):
    tenant_a = TENANTS["sprint22q_tenant_a"][0]
    original_config = dict(manager._credentials[tenant_a])

    replacement = {
        **original_config,
        "user": "sprint22q_tenant_b",
        "password": credentials["sprint22q_tenant_b"],
    }

    with pytest.raises(
        PermissionError,
        match="Database tenant identity verification failed",
    ):
        manager.rotate_credentials(
            tenant_a,
            replacement,
            expected_generation=0,
            validate=True,
        )

    assert manager.credential_generation(tenant_a) == 0
    assert manager._credentials[tenant_a] == original_config
