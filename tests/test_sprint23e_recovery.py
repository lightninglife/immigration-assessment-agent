"""Sprint 23E: persistent shutdown failure verification."""

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANT = "11111111-1111-4111-8111-111111111111"

CONFIG = {
    TENANT: {
        "host": "127.0.0.1",
        "port": 5433,
        "dbname": "fictional_lab",
        "user": "fictional_user",
        "password": "fictional_password",
    }
}


def test_repeated_close_reports_previous_cleanup_failure():
    manager = TenantConnectionManager(CONFIG)

    class FailingPool:
        def __init__(self):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("fictional pool cleanup failed")

    pool = FailingPool()

    with manager._condition:
        manager._pools[TENANT] = pool

    with pytest.raises(ExceptionGroup, match="failed to close"):
        manager.close()

    assert pool.close_attempts == 1

    with pytest.raises(RuntimeError, match="previously failed"):
        manager.close()

    assert pool.close_attempts == 1

    snapshot = manager.capacity_snapshot()
    assert snapshot["closing"] is True
    assert snapshot["closed"] is True
    assert snapshot["pool_count"] == 1


def test_successful_close_remains_idempotent():
    manager = TenantConnectionManager(CONFIG)

    class SuccessfulPool:
        def __init__(self):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1

    pool = SuccessfulPool()

    with manager._condition:
        manager._pools[TENANT] = pool

    manager.close()
    manager.close()

    assert pool.close_attempts == 1
    assert manager.capacity_snapshot()["pool_count"] == 0


def test_provider_preserves_real_manager_shutdown_failure(monkeypatch):
    from app import postgres_workspace

    manager = TenantConnectionManager(CONFIG)

    class FailingPool:
        def __init__(self):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("fictional pool cleanup failed")

    pool = FailingPool()

    with manager._condition:
        manager._pools[TENANT] = pool

    monkeypatch.setattr(
        postgres_workspace, "_manager_instance", [manager]
    )
    monkeypatch.setattr(
        postgres_workspace, "_manager_config_path",
        ["/tmp/fictional-credentials.json"],
    )
    monkeypatch.setattr(
        postgres_workspace, "_manager_shutdown_failed", [False]
    )
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        "/tmp/fictional-credentials.json",
    )

    with pytest.raises(ExceptionGroup, match="failed to close"):
        postgres_workspace.shutdown_manager_provider()

    assert postgres_workspace._manager_shutdown_failed[0] is True
    assert postgres_workspace._manager_instance[0] is manager
    assert pool.close_attempts == 1

    with pytest.raises(RuntimeError, match="shutdown failed"):
        postgres_workspace.manager_provider()

    with pytest.raises(RuntimeError, match="previously failed"):
        postgres_workspace.shutdown_manager_provider()

    assert pool.close_attempts == 1
    assert manager.capacity_snapshot()["pool_count"] == 1


def test_failed_shutdown_diagnostics_exclude_credentials():
    manager = TenantConnectionManager(CONFIG)

    class FailingPool:
        def close(self):
            raise RuntimeError("fictional pool cleanup failed")

    pool = FailingPool()

    with manager._condition:
        manager._pools[TENANT] = pool

    with pytest.raises(ExceptionGroup) as caught:
        manager.close()

    with pytest.raises(RuntimeError) as repeated:
        manager.close()

    diagnostic = str(caught.value) + str(repeated.value)
    snapshot = manager.capacity_snapshot()

    assert "fictional_password" not in diagnostic
    assert TENANT not in diagnostic
    assert "fictional_password" not in str(snapshot)
    assert TENANT not in str(snapshot)

    assert snapshot["pool_count"] == 1
    assert snapshot["closing"] is True
    assert snapshot["closed"] is True


def test_interrupted_shutdown_remains_failed():
    manager = TenantConnectionManager(CONFIG)

    class InterruptedPool:
        def __init__(self):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1
            raise KeyboardInterrupt("fictional shutdown interruption")

    pool = InterruptedPool()

    with manager._condition:
        manager._pools[TENANT] = pool

    with pytest.raises(KeyboardInterrupt):
        manager.close()

    assert pool.close_attempts == 1

    with pytest.raises(RuntimeError, match="previously failed"):
        manager.close()

    assert pool.close_attempts == 1

    snapshot = manager.capacity_snapshot()
    assert snapshot["closing"] is True
    assert snapshot["closed"] is True
    assert snapshot["pool_count"] == 1
