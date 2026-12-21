"""Sprint 22Z: manager-local connection capacity observability."""

from uuid import uuid4

from app.tenant_connection_manager import TenantConnectionManager


TENANT_A = str(uuid4())
TENANT_B = str(uuid4())

CONFIG = {
    tenant_id: {
        "host": "fictional-db.invalid",
        "port": 5432,
        "dbname": "fictional_lab",
        "user": "fictional_user",
        "password": "fictional_secret",
    }
    for tenant_id in (TENANT_A, TENANT_B)
}


EXPECTED_KEYS = {
    "max_connections",
    "max_tenant_pools",
    "pool_count",
    "reserved_pool_connections",
    "active_validations",
    "uncertain_validation_connections",
    "reserved_connections",
    "available_connections",
    "closing",
    "closed",
}


def test_initial_capacity_snapshot():
    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_tenant_pools=3,
        max_connections=8,
    )

    snapshot = manager.capacity_snapshot()

    assert set(snapshot) == EXPECTED_KEYS
    assert snapshot == {
        "max_connections": 8,
        "max_tenant_pools": 3,
        "pool_count": 0,
        "reserved_pool_connections": 0,
        "active_validations": 0,
        "uncertain_validation_connections": 0,
        "reserved_connections": 0,
        "available_connections": 8,
        "closing": False,
        "closed": False,
    }

    manager.close()


def test_unlimited_capacity_snapshot():
    manager = TenantConnectionManager(CONFIG)

    snapshot = manager.capacity_snapshot()

    assert snapshot["max_connections"] is None
    assert snapshot["available_connections"] is None
    assert snapshot["reserved_connections"] == 0

    manager.close()


def test_snapshot_counts_unique_pools():
    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=8,
    )

    pool = object()

    with manager._condition:
        manager._pools[TENANT_A] = pool
        manager._retired.add(pool)
        manager._closing_pools.add(pool)

        snapshot = manager.capacity_snapshot()

        manager._pools.clear()
        manager._retired.clear()
        manager._closing_pools.clear()

    assert snapshot["pool_count"] == 1
    assert snapshot["reserved_pool_connections"] == 2
    assert snapshot["reserved_connections"] == 2
    assert snapshot["available_connections"] == 6

    manager.close()


def test_snapshot_includes_active_and_uncertain_validations():
    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=8,
    )

    with manager._condition:
        manager._validation_connections = 2
        manager._uncertain_validation_connections = 1

        snapshot = manager.capacity_snapshot()

        manager._validation_connections = 0
        manager._uncertain_validation_connections = 0

    assert snapshot["active_validations"] == 2
    assert snapshot["uncertain_validation_connections"] == 1
    assert snapshot["reserved_connections"] == 3
    assert snapshot["available_connections"] == 5

    manager.close()


def test_snapshot_excludes_credentials():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=4,
    )

    snapshot = manager.capacity_snapshot()
    serialized = repr(snapshot)

    assert TENANT_A not in serialized
    assert TENANT_B not in serialized
    assert "fictional_secret" not in serialized
    assert "fictional_user" not in serialized
    assert "fictional-db.invalid" not in serialized

    manager.close()


def test_snapshot_after_shutdown():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=4,
    )

    manager.close()

    snapshot = manager.capacity_snapshot()

    assert snapshot["closing"] is True
    assert snapshot["closed"] is True
    assert snapshot["reserved_connections"] == 0
    assert snapshot["available_connections"] == 4


def test_snapshot_waits_for_atomic_capacity_update():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=8,
    )

    started = Event()
    finished = Event()

    def read_snapshot():
        started.set()
        result = manager.capacity_snapshot()
        finished.set()
        return result

    with ThreadPoolExecutor(max_workers=1) as executor:
        with manager._condition:
            manager._validation_connections = 1

            future = executor.submit(read_snapshot)

            assert started.wait(timeout=5)
            assert not finished.wait(timeout=0.05)

            manager._validation_connections = 2
            manager._uncertain_validation_connections = 1

        snapshot = future.result(timeout=5)

    assert snapshot["active_validations"] == 2
    assert snapshot["uncertain_validation_connections"] == 1
    assert snapshot["reserved_connections"] == 3
    assert snapshot["available_connections"] == 5

    with manager._condition:
        manager._validation_connections = 0
        manager._uncertain_validation_connections = 0

    manager.close()


def test_concurrent_snapshots_preserve_capacity_invariants():
    from concurrent.futures import ThreadPoolExecutor

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=8,
    )

    pool = object()

    def writer():
        for _ in range(100):
            with manager._condition:
                manager._pools[TENANT_A] = pool
                manager._validation_connections = 1

            with manager._condition:
                manager._pools.clear()
                manager._validation_connections = 0

    def reader():
        for _ in range(100):
            snapshot = manager.capacity_snapshot()

            expected = (
                snapshot["reserved_pool_connections"]
                + snapshot["active_validations"]
                + snapshot["uncertain_validation_connections"]
            )

            assert snapshot["reserved_connections"] == expected
            assert (
                snapshot["available_connections"]
                + snapshot["reserved_connections"]
                == snapshot["max_connections"]
            )

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(writer)]
        futures += [
            executor.submit(reader)
            for _ in range(4)
        ]

        for future in futures:
            future.result(timeout=10)

    manager.close()


def test_snapshot_reports_shutdown_in_progress():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=4,
    )

    close_started = Event()
    allow_close = Event()

    class BlockingPool:
        def close(self):
            close_started.set()
            if not allow_close.wait(timeout=5):
                raise TimeoutError("Pool closure was not released")

    pool = BlockingPool()

    with manager._condition:
        manager._pools[TENANT_A] = pool

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(manager.close)

        try:
            assert close_started.wait(timeout=5)

            snapshot = manager.capacity_snapshot()

            assert snapshot["closing"] is True
            assert snapshot["closed"] is False
            assert snapshot["pool_count"] == 1
            assert snapshot["reserved_pool_connections"] == 2
            assert snapshot["reserved_connections"] == 2
            assert snapshot["available_connections"] == 2
        finally:
            allow_close.set()

        future.result(timeout=5)

    final_snapshot = manager.capacity_snapshot()

    assert final_snapshot["closing"] is True
    assert final_snapshot["closed"] is True


def test_failed_shutdown_retains_pool_capacity_and_original_error():
    import pytest

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=4,
    )

    original_error = RuntimeError(
        "Fictional pool cleanup failed"
    )

    class FailingPool:
        def close(self):
            raise original_error

    pool = FailingPool()

    with manager._condition:
        manager._pools[TENANT_A] = pool

    with pytest.raises(
        ExceptionGroup,
        match="One or more tenant pools failed to close",
    ) as caught:
        manager.close()

    assert caught.value.exceptions[0] is original_error

    snapshot = manager.capacity_snapshot()

    assert snapshot["closing"] is True
    assert snapshot["closed"] is True
    assert snapshot["pool_count"] == 1
    assert snapshot["reserved_pool_connections"] == 2
    assert snapshot["reserved_connections"] == 2
    assert snapshot["available_connections"] == 2

    assert manager._failed_pool_closures[pool] is original_error
