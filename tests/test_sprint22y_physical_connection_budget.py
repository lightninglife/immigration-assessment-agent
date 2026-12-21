"""Sprint 22Y: conservative connection-capacity reservation tests."""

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
        self.created.append(self)
        self.closed = False

    def close(self):
        self.closed = True


def test_connection_budget_rejects_invalid_limits():
    for value in (0, -1):
        with pytest.raises(ValueError):
            TenantConnectionManager(CONFIG, max_connections=value)


def test_connection_budget_rejects_pool_exceeding_capacity():
    FakePool.created.clear()

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=1,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(RuntimeError, match="connection capacity"):
            manager._pool(TENANT_A)

    assert FakePool.created == []
    manager.close()


def test_connection_budget_reserves_full_pool_capacity():
    FakePool.created.clear()

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=3,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        first = manager._pool(TENANT_A)

        with pytest.raises(RuntimeError, match="connection capacity"):
            manager._pool(TENANT_B)

        assert manager._pool(TENANT_A) is first

    assert len(FakePool.created) == 1
    manager.close()


def test_connection_budget_is_optional():
    FakePool.created.clear()

    manager = TenantConnectionManager(CONFIG, max_size=2)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT_A)
        manager._pool(TENANT_B)

    assert len(FakePool.created) == 2
    manager.close()


def test_validation_rejected_when_pool_uses_entire_budget():
    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=2,
    )

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT_A)

    with patch(
        "app.tenant_connection_manager.psycopg.connect"
    ) as connect:
        with pytest.raises(RuntimeError, match="connection capacity"):
            manager._validate_credentials(
                TENANT_B, CONFIG[TENANT_B]
            )

        connect.assert_not_called()

    manager.close()


def test_validation_connection_explicitly_closed():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        def __init__(self):
            self.closed = False

        def execute(self, query):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.closed = True

    connection = FakeConnection()

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        return_value=connection,
    ):
        manager._validate_credentials(
            TENANT_A, CONFIG[TENANT_A]
        )

    assert connection.closed
    manager.close()


def test_validation_failure_releases_connection_reservation():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        side_effect=ConnectionError("Connection refused"),
    ) as connect:
        for _ in range(2):
            with pytest.raises(ConnectionError, match="Connection refused"):
                manager._validate_credentials(
                    TENANT_A, CONFIG[TENANT_A]
                )

    assert connect.call_count == 2
    manager.close()


def test_concurrent_validation_respects_connection_budget():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    started = Event()
    release = Event()

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        closed = False

        def execute(self, query):
            started.set()
            assert release.wait(timeout=5)
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.closed = True

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        side_effect=lambda **kwargs: FakeConnection(),
    ) as connect:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                manager._validate_credentials,
                TENANT_A,
                CONFIG[TENANT_A],
            )

            assert started.wait(timeout=5)

            try:
                with pytest.raises(
                    RuntimeError,
                    match="connection capacity",
                ):
                    manager._validate_credentials(
                        TENANT_A,
                        CONFIG[TENANT_A],
                    )

                assert connect.call_count == 1
            finally:
                release.set()

            first.result(timeout=5)

    manager.close()


def test_pool_admission_respects_active_validation_reservation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    manager = TenantConnectionManager(
        CONFIG,
        max_size=2,
        max_connections=2,
    )

    started = Event()
    release = Event()

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        closed = False

        def execute(self, query):
            started.set()
            assert release.wait(timeout=5)
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.closed = True

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        return_value=FakeConnection(),
    ):
        with patch(
            "app.tenant_connection_manager.ConnectionPool",
            FakePool,
        ):
            with ThreadPoolExecutor(max_workers=1) as executor:
                validation = executor.submit(
                    manager._validate_credentials,
                    TENANT_A,
                    CONFIG[TENANT_A],
                )

                assert started.wait(timeout=5)

                try:
                    with pytest.raises(
                        RuntimeError,
                        match="connection capacity",
                    ):
                        manager._pool(TENANT_B)
                finally:
                    release.set()

                validation.result(timeout=5)

            manager._pool(TENANT_B)

    manager.close()


def test_shutdown_waits_for_active_validation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    started = Event()
    release = Event()

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        closed = False

        def execute(self, query):
            started.set()
            assert release.wait(timeout=5)
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.closed = True

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        return_value=FakeConnection(),
    ):
        with ThreadPoolExecutor(max_workers=2) as executor:
            validation = executor.submit(
                manager._validate_credentials,
                TENANT_A,
                CONFIG[TENANT_A],
            )

            assert started.wait(timeout=5)

            shutdown = executor.submit(manager.close)

            try:
                with manager._condition:
                    assert manager._closing
                    assert manager._validation_connections == 1

                assert not shutdown.done()
            finally:
                release.set()

            validation.result(timeout=5)
            shutdown.result(timeout=5)

    assert manager._closed
    assert manager._validation_connections == 0


def test_failed_validation_close_retains_capacity_and_reports_shutdown():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        closed = False

        def execute(self, query):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            raise OSError("Simulated connection closure failure")

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        return_value=FakeConnection(),
    ) as connect:
        with pytest.raises(
            OSError,
            match="Simulated connection closure failure",
        ):
            manager._validate_credentials(
                TENANT_A,
                CONFIG[TENANT_A],
            )

        assert manager._validation_connections == 0
        assert manager._uncertain_validation_connections == 1

        with pytest.raises(
            RuntimeError,
            match="connection capacity",
        ):
            manager._validate_credentials(
                TENANT_A,
                CONFIG[TENANT_A],
            )

        assert connect.call_count == 1

    with pytest.raises(
        ExceptionGroup,
        match="database connections failed cleanup",
    ):
        manager.close()

    assert manager._closed


def test_close_exception_retains_capacity_even_if_closed_flag_is_true():
    manager = TenantConnectionManager(
        CONFIG,
        max_connections=1,
    )

    class FakeCursor:
        def fetchone(self):
            return (CONFIG[TENANT_A]["user"], TENANT_A)

    class FakeConnection:
        closed = True

        def execute(self, query):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            raise OSError("Simulated ambiguous closure")

    with patch(
        "app.tenant_connection_manager.psycopg.connect",
        return_value=FakeConnection(),
    ):
        with pytest.raises(OSError, match="ambiguous closure"):
            manager._validate_credentials(
                TENANT_A,
                CONFIG[TENANT_A],
            )

    assert manager._validation_connections == 0
    assert manager._uncertain_validation_connections == 1

    with pytest.raises(ExceptionGroup, match="failed cleanup"):
        manager.close()
