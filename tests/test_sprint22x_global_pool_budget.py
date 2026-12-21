"""Sprint 22X: deterministic tenant-pool admission budget tests."""

from unittest.mock import patch

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"

CONFIG = {
    tenant: {
        "host": "127.0.0.1",
        "port": 5433,
        "dbname": "immigration_rls_lab",
        "user": f"fictional_{tenant[0]}",
        "password": "fictional_only",
    }
    for tenant in (TENANT_A, TENANT_B)
}


class FakePool:
    created = []

    def __init__(self, **kwargs):
        self.closed = False
        self.created.append(self)

    def close(self):
        self.closed = True


def test_pool_budget_rejects_invalid_limits():
    for value in (0, -1):
        with pytest.raises(ValueError):
            TenantConnectionManager(CONFIG, max_tenant_pools=value)


def test_pool_budget_rejects_second_tenant_without_affecting_first():
    FakePool.created.clear()
    manager = TenantConnectionManager(CONFIG, max_tenant_pools=1)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        first = manager._pool(TENANT_A)

        with pytest.raises(RuntimeError, match="pool capacity"):
            manager._pool(TENANT_B)

        assert manager._pool(TENANT_A) is first

    assert len(FakePool.created) == 1
    assert set(manager._pools) == {TENANT_A}

    manager.close()
    assert first.closed


def test_pool_budget_is_optional_for_existing_behavior():
    FakePool.created.clear()
    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        first = manager._pool(TENANT_A)
        second = manager._pool(TENANT_B)

    assert first is not second
    assert len(FakePool.created) == 2

    manager.close()


def test_failed_admission_preserves_credentials_and_generations():
    FakePool.created.clear()
    manager = TenantConnectionManager(CONFIG, max_tenant_pools=1)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT_A)

        with pytest.raises(RuntimeError, match="pool capacity"):
            manager._pool(TENANT_B)

    assert manager._credentials[TENANT_B] == CONFIG[TENANT_B]
    assert manager.credential_generation(TENANT_B) == 0

    manager.close()


def test_closing_pool_still_occupies_global_capacity():
    """An in-flight pool close must not release its capacity early."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    close_entered = Event()
    release_close = Event()

    class BlockingPool:
        def __init__(self, **kwargs):
            self.closed = False

        def close(self):
            close_entered.set()
            assert release_close.wait(timeout=5)
            self.closed = True

    manager = TenantConnectionManager(
        CONFIG,
        max_tenant_pools=1,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        BlockingPool,
    ):
        manager._pool(TENANT_A)

        def rotate():
            manager.rotate_credentials(
                TENANT_A,
                CONFIG[TENANT_A],
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            rotation = executor.submit(rotate)

            try:
                assert close_entered.wait(timeout=5)

                with pytest.raises(
                    RuntimeError,
                    match="pool capacity",
                ):
                    manager._pool(TENANT_B)
            finally:
                release_close.set()

            rotation.result(timeout=5)

        # Successful closure releases capacity.
        second = manager._pool(TENANT_B)
        assert second is not None

        # This fake pool must not block shutdown.
        manager.close()


def test_failed_rotation_closure_retains_global_capacity():
    """Unverified cleanup must not release the pool's capacity."""
    class FailingPool:
        def __init__(self, **kwargs):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("simulated pool closure failure")

    manager = TenantConnectionManager(
        CONFIG,
        max_tenant_pools=1,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FailingPool,
    ):
        old_pool = manager._pool(TENANT_A)

        with pytest.raises(
            RuntimeError,
            match="simulated pool closure failure",
        ):
            manager.rotate_credentials(
                TENANT_A,
                CONFIG[TENANT_A],
            )

        assert old_pool in manager._retired
        assert old_pool in manager._failed_pool_closures

        with pytest.raises(
            RuntimeError,
            match="pool capacity",
        ):
            manager._pool(TENANT_B)

        with pytest.raises(
            RuntimeError,
            match="pool capacity",
        ):
            manager._pool(TENANT_A)

    # Shutdown must continue reporting unresolved cleanup.
    with pytest.raises(ExceptionGroup):
        manager.close()


def test_concurrent_tenants_cannot_exceed_global_pool_budget():
    """Concurrent admission must never create more pools than allowed."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    barrier = Barrier(2)
    creation_lock = Lock()
    created = []

    class CountingPool:
        def __init__(self, **kwargs):
            with creation_lock:
                created.append(self)

        def close(self):
            pass

    manager = TenantConnectionManager(
        CONFIG,
        max_tenant_pools=1,
    )

    def worker(tenant):
        barrier.wait(timeout=5)
        try:
            return manager._pool(tenant)
        except RuntimeError as exc:
            if "pool capacity" not in str(exc):
                raise
            return None

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        CountingPool,
    ):
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(worker, (TENANT_A, TENANT_B))
            )

    assert sum(pool is not None for pool in results) == 1
    assert len(created) == 1
    assert len(manager._pools) == 1

    manager.close()


def test_failed_pool_construction_does_not_consume_capacity():
    """Constructor failure must not reserve a permanent pool slot."""
    attempts = []

    class SometimesFailingPool:
        def __init__(self, **kwargs):
            attempts.append(self)
            if len(attempts) == 1:
                raise RuntimeError("simulated construction failure")

        def close(self):
            pass

    manager = TenantConnectionManager(
        CONFIG,
        max_tenant_pools=1,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        SometimesFailingPool,
    ):
        with pytest.raises(
            RuntimeError,
            match="simulated construction failure",
        ):
            manager._pool(TENANT_A)

        assert manager._pools == {}

        second = manager._pool(TENANT_B)
        assert second is not None

    assert len(attempts) == 2
    assert set(manager._pools) == {TENANT_B}

    manager.close()
