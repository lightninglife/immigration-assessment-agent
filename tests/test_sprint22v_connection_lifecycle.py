"""Sprint 22V: connection lifecycle failure regression tests."""

from contextlib import contextmanager
from unittest.mock import patch

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANT = "11111111-1111-4111-8111-111111111111"

CONFIG = {
    "host": "127.0.0.1",
    "port": 5433,
    "dbname": "immigration_rls_lab",
    "user": "fictional_tenant_v1",
    "password": "fictional_password_v1",
}


def test_failed_identity_retirement_close_preserves_barrier():
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False
            self.close_attempts = 0
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("simulated pool close failure")

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(
            RuntimeError,
            match="simulated pool close failure",
        ):
            with manager.tenant_transaction(TENANT):
                pass

        assert len(created) == 1
        assert created[0].close_attempts == 1

        with manager._condition:
            assert TENANT in manager._retiring_tenants
            assert created[0] in manager._retired
            assert manager._retired_pool_tenants[created[0]] == TENANT


def test_shutdown_retries_failed_identity_retirement_close():
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.close_attempts = 0
            self.closed = False
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            self.close_attempts += 1

            if self.close_attempts == 1:
                raise RuntimeError("transient pool close failure")

            self.closed = True

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(
            RuntimeError,
            match="transient pool close failure",
        ):
            with manager.tenant_transaction(TENANT):
                pass

        assert len(created) == 1
        assert created[0].close_attempts == 1

        with manager._condition:
            assert created[0] in manager._retired
            assert TENANT in manager._retiring_tenants

        with pytest.raises(
            ExceptionGroup,
            match="One or more tenant pools failed to close",
        ) as exc_info:
            manager.close()

        assert created[0].close_attempts == 2
        assert created[0].closed
        assert "cleanup completion is unverified" in str(
            exc_info.value.exceptions[0]
        )

        with manager._condition:
            assert manager._closed
            assert created[0] in manager._retired
            assert manager._retired_pool_tenants[created[0]] == TENANT
            assert TENANT in manager._retiring_tenants
            assert created[0] in manager._failed_pool_closures


def test_partial_close_failure_preserves_retirement_state():
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False
            self.close_attempts = 0
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            self.close_attempts += 1

            if self.closed:
                return

            self.closed = True
            raise RuntimeError("cleanup failed after pool closed")

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(
            RuntimeError,
            match="cleanup failed after pool closed",
        ):
            with manager.tenant_transaction(TENANT):
                pass

        assert created[0].closed

        with manager._condition:
            assert TENANT in manager._retiring_tenants
            assert created[0] in manager._retired
            assert manager._retired_pool_tenants[created[0]] == TENANT


def test_shutdown_does_not_claim_partial_cleanup_succeeded():
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False
            self.cleanup_completed = False
            self.close_attempts = 0
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            self.close_attempts += 1

            if self.closed:
                return

            self.closed = True
            raise RuntimeError("cleanup interrupted")

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(
            RuntimeError,
            match="cleanup interrupted",
        ):
            with manager.tenant_transaction(TENANT):
                pass

        assert created[0].closed
        assert not created[0].cleanup_completed

        with pytest.raises(
            ExceptionGroup,
            match="One or more tenant pools failed to close",
        ):
            manager.close()

        with manager._condition:
            assert created[0] in manager._retired
            assert TENANT in manager._retiring_tenants


def test_rotation_close_failure_is_not_marked_successful():
    created = []

    class FakePool:
        def __init__(self, **kwargs):
            self.close_attempts = 0
            created.append(self)

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("rotation pool cleanup failed")

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        pool = manager._pool(TENANT)

        with pytest.raises(
            RuntimeError,
            match="rotation pool cleanup failed",
        ):
            manager.rotate_credentials(
                TENANT,
                {**CONFIG, "password": "fictional_password_v2"},
                expected_generation=0,
            )

        assert pool.close_attempts == 1
        assert manager.credential_generation(TENANT) == 0

        with manager._condition:
            assert pool in manager._failed_pool_closures
            assert pool not in manager._closed_pools


def test_repeated_shutdown_close_failure_preserves_diagnostics():
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.close_attempts = 0
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("persistent cleanup failure")

    manager = TenantConnectionManager({TENANT: CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with pytest.raises(
            RuntimeError,
            match="persistent cleanup failure",
        ):
            with manager.tenant_transaction(TENANT):
                pass

        original_failure = manager._failed_pool_closures[created[0]]

        with pytest.raises(
            ExceptionGroup,
            match="One or more tenant pools failed to close",
        ):
            manager.close()

        assert created[0].close_attempts == 2

        with manager._condition:
            assert manager._closed
            assert created[0] in manager._retired
            assert TENANT in manager._retiring_tenants
            assert (
                manager._failed_pool_closures[created[0]]
                is original_failure
            )
