"""Sprint 22T: deterministic pool lifecycle tests."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from time import sleep
from unittest.mock import patch

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANT = "11111111-1111-4111-8111-111111111111"

CONFIG = {
    TENANT: {
        "host": "127.0.0.1",
        "port": 5433,
        "dbname": "immigration_rls_lab",
        "user": "fictional_tenant",
        "password": "fictional_only",
    }
}


def test_concurrent_requests_share_one_pool():
    barrier = Barrier(8)
    created = []
    creation_lock = Lock()

    class FakePool:
        def __init__(self, **kwargs):
            sleep(0.05)
            with creation_lock:
                created.append(self)

        def close(self):
            pass

    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        def worker(_):
            barrier.wait()
            return manager._pool(TENANT)

        with ThreadPoolExecutor(max_workers=8) as executor:
            pools = list(executor.map(worker, range(8)))

    assert len(created) == 1
    assert all(pool is pools[0] for pool in pools)


def test_close_is_idempotent():
    manager = TenantConnectionManager(CONFIG)

    manager.close()
    manager.close()


def test_close_waits_for_active_transaction():
    from contextlib import contextmanager
    from threading import Event

    entered = Event()
    release = Event()
    closing_started = Event()
    closing_finished = Event()

    class FakeCursor:
        def fetchone(self):
            return ("fictional_tenant", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False

        @contextmanager
        def connection(self):
            assert not self.closed
            yield FakeConnection()

        def close(self):
            self.closed = True

    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        def active_transaction():
            with manager.tenant_transaction(TENANT):
                entered.set()
                assert release.wait(timeout=5)

        def shutdown():
            closing_started.set()
            manager.close()
            closing_finished.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            active = executor.submit(active_transaction)
            assert entered.wait(timeout=5)

            closing = executor.submit(shutdown)
            try:
                assert closing_started.wait(timeout=5)
                assert not closing_finished.wait(timeout=0.1)
            finally:
                release.set()

            active.result(timeout=5)
            closing.result(timeout=5)

        assert closing_finished.is_set()
        assert manager._pools == {}


def test_identity_mismatch_defers_pool_close():
    from contextlib import contextmanager
    from threading import Event

    good_entered = Event()
    release_good = Event()
    mismatch_finished = Event()
    created = []

    class FakeCursor:
        def __init__(self, identity):
            self.identity = identity

        def fetchone(self):
            return self.identity

    class FakeConnection:
        def __init__(self, identity):
            self.identity = identity

        def execute(self, query):
            return FakeCursor(self.identity)

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False
            self.checkouts = 0
            created.append(self)

        @contextmanager
        def connection(self):
            self.checkouts += 1
            if self.checkouts == 1:
                identity = ("fictional_tenant", TENANT)
            else:
                identity = ("wrong_login", TENANT)

            yield FakeConnection(identity)

        def close(self):
            self.closed = True

    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        def good_transaction():
            with manager.tenant_transaction(TENANT):
                good_entered.set()
                assert release_good.wait(timeout=5)

        def bad_transaction():
            try:
                with manager.tenant_transaction(TENANT):
                    pass
            except PermissionError:
                mismatch_finished.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            good = executor.submit(good_transaction)
            assert good_entered.wait(timeout=5)

            bad = executor.submit(bad_transaction)

            try:
                assert mismatch_finished.wait(timeout=5)
                assert not created[0].closed
            finally:
                release_good.set()

            good.result(timeout=5)
            bad.result(timeout=5)

        assert created[0].closed
        assert TENANT not in manager._pools

    manager.close()


def test_concurrent_close_waits_for_physical_shutdown():
    from threading import Event

    close_entered = Event()
    release_close = Event()
    second_started = Event()
    second_finished = Event()
    created = []

    class FakePool:
        def __init__(self, **kwargs):
            created.append(self)

        def close(self):
            close_entered.set()
            assert release_close.wait(timeout=5)

    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT)

        def second_shutdown():
            second_started.set()
            manager.close()
            second_finished.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(manager.close)
            try:
                assert close_entered.wait(timeout=5)
                second = executor.submit(second_shutdown)
                assert second_started.wait(timeout=5)
                assert not second_finished.wait(timeout=0.1)
            finally:
                release_close.set()

            first.result(timeout=5)
            second.result(timeout=5)

    assert second_finished.is_set()
    assert len(created) == 1


def test_shutdown_failure_releases_waiters():
    from threading import Event

    close_entered = Event()
    release_close = Event()
    second_started = Event()
    second_finished = Event()

    class FakePool:
        def __init__(self, **kwargs):
            pass

        def close(self):
            close_entered.set()
            assert release_close.wait(timeout=5)
            raise RuntimeError("Simulated pool close failure")

    manager = TenantConnectionManager(CONFIG)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT)

        def second_shutdown():
            second_started.set()
            manager.close()
            second_finished.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(manager.close)

            try:
                assert close_entered.wait(timeout=5)
                second = executor.submit(second_shutdown)
                assert second_started.wait(timeout=5)
                assert not second_finished.wait(timeout=0.1)
            finally:
                release_close.set()

            with pytest.raises(
                ExceptionGroup,
                match="One or more tenant pools failed to close",
            ) as exc_info:
                first.result(timeout=5)

            assert len(exc_info.value.exceptions) == 1
            assert isinstance(
                exc_info.value.exceptions[0],
                RuntimeError,
            )

            with pytest.raises(
                RuntimeError,
                match="shutdown previously failed",
            ):
                second.result(timeout=5)

    assert not second_finished.is_set()
    assert manager._closed
    assert manager._shutdown_failed


def test_shutdown_attempts_all_pools_after_failure():
    tenants = [
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
        "33333333-3333-4333-8333-333333333333",
    ]

    configs = {
        tenant: dict(CONFIG[TENANT], user=f"fictional_{index}")
        for index, tenant in enumerate(tenants)
    }

    created = []

    class FakePool:
        def __init__(self, **kwargs):
            self.index = len(created)
            self.close_attempted = False
            created.append(self)

        def close(self):
            self.close_attempted = True
            if self.index == 0:
                raise RuntimeError("Simulated first pool failure")

    manager = TenantConnectionManager(configs)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        for tenant in tenants:
            manager._pool(tenant)

        with pytest.raises(ExceptionGroup) as exc_info:
            manager.close()

    assert len(created) == 3
    assert all(pool.close_attempted for pool in created)
    assert len(exc_info.value.exceptions) == 1
    assert manager._closed
