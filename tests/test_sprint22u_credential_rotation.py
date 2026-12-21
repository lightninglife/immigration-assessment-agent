"""Sprint 22U: tenant credential rotation laboratory tests."""

from unittest.mock import patch

import pytest

from app.tenant_connection_manager import TenantConnectionManager


TENANT = "11111111-1111-4111-8111-111111111111"

OLD_CONFIG = {
    "host": "127.0.0.1",
    "port": 5433,
    "dbname": "immigration_rls_lab",
    "user": "fictional_tenant_v1",
    "password": "fictional_password_v1",
}

NEW_CONFIG = {
    **OLD_CONFIG,
    "user": "fictional_tenant_v2",
    "password": "fictional_password_v2",
}


def test_rotation_uses_new_credentials():
    created = []

    class FakePool:
        def __init__(self, **kwargs):
            self.config = kwargs["kwargs"]
            self.closed = False
            created.append(self)

        def close(self):
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        old_pool = manager._pool(TENANT)

        manager.rotate_credentials(TENANT, NEW_CONFIG)

        new_pool = manager._pool(TENANT)

    assert old_pool is not new_pool
    assert old_pool.closed
    assert new_pool.config["user"] == "fictional_tenant_v2"
    assert new_pool.config["password"] == "fictional_password_v2"

    manager.close()


def test_rotation_waits_for_active_transaction():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    entered = Event()
    release_transaction = Event()
    rotation_started = Event()
    rotation_finished = Event()
    created = []

    class FakeCursor:
        def __init__(self, identity):
            self.identity = identity

        def fetchone(self):
            return self.identity

    class FakeConnection:
        def __init__(self, login):
            self.login = login

        def execute(self, query):
            return FakeCursor((self.login, TENANT))

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.login = kwargs["kwargs"]["user"]
            self.closed = False
            created.append(self)

        @contextmanager
        def connection(self):
            assert not self.closed
            yield FakeConnection(self.login)

        def close(self):
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        def active_transaction():
            with manager.tenant_transaction(TENANT):
                entered.set()
                assert release_transaction.wait(timeout=5)

        def rotate():
            rotation_started.set()
            manager.rotate_credentials(TENANT, NEW_CONFIG)
            rotation_finished.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            active = executor.submit(active_transaction)
            assert entered.wait(timeout=5)

            rotation = executor.submit(rotate)

            try:
                assert rotation_started.wait(timeout=5)
                assert not rotation_finished.wait(timeout=0.1)
                assert not created[0].closed
            finally:
                release_transaction.set()

            active.result(timeout=5)
            rotation.result(timeout=5)

        assert created[0].closed

        with manager.tenant_transaction(TENANT):
            pass

        assert len(created) == 2
        assert created[1].login == "fictional_tenant_v2"

    manager.close()


def test_new_transaction_waits_during_rotation():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    active_entered = Event()
    release_active = Event()
    rotation_started = Event()
    rotation_finished = Event()
    new_finished = Event()
    observed_logins = []

    class FakeCursor:
        def __init__(self, login):
            self.login = login

        def fetchone(self):
            return (self.login, TENANT)

    class FakeConnection:
        def __init__(self, login):
            self.login = login

        def execute(self, query):
            return FakeCursor(self.login)

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.login = kwargs["kwargs"]["user"]
            self.closed = False

        @contextmanager
        def connection(self):
            assert not self.closed
            yield FakeConnection(self.login)

        def close(self):
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        def existing_transaction():
            with manager.tenant_transaction(TENANT):
                active_entered.set()
                assert release_active.wait(timeout=5)

        def rotate():
            rotation_started.set()
            manager.rotate_credentials(TENANT, NEW_CONFIG)
            rotation_finished.set()

        def new_transaction():
            with manager.tenant_transaction(TENANT) as conn:
                observed_logins.append(conn.login)
            new_finished.set()

        with ThreadPoolExecutor(max_workers=3) as executor:
            active = executor.submit(existing_transaction)
            assert active_entered.wait(timeout=5)

            rotation = executor.submit(rotate)
            assert rotation_started.wait(timeout=5)

            # Wait until rotation has marked the tenant as retiring.
            with manager._condition:
                assert TENANT in manager._rotating_tenants

            newcomer = executor.submit(new_transaction)

            try:
                assert not new_finished.wait(timeout=0.1)
            finally:
                release_active.set()

            active.result(timeout=5)
            rotation.result(timeout=5)
            newcomer.result(timeout=5)

        assert rotation_finished.is_set()
        assert observed_logins == ["fictional_tenant_v2"]

    manager.close()


def test_stale_credential_rotation_is_rejected():
    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    assert manager.credential_generation(TENANT) == 0

    manager.rotate_credentials(
        TENANT,
        NEW_CONFIG,
        expected_generation=0,
    )

    assert manager.credential_generation(TENANT) == 1

    stale_config = {
        **OLD_CONFIG,
        "user": "fictional_tenant_stale",
        "password": "fictional_password_stale",
    }

    with pytest.raises(
        RuntimeError,
        match="Credential generation conflict",
    ):
        manager.rotate_credentials(
            TENANT,
            stale_config,
            expected_generation=0,
        )

    assert manager.credential_generation(TENANT) == 1
    assert manager._credentials[TENANT] == NEW_CONFIG

    manager.close()


def test_failed_pool_closure_preserves_credentials():
    created = []

    class FakePool:
        def __init__(self, **kwargs):
            self.config = kwargs["kwargs"]
            self.close_attempted = False
            self.fail_on_close = len(created) == 0
            created.append(self)

        def close(self):
            self.close_attempted = True
            if self.fail_on_close:
                raise RuntimeError("Simulated pool closure failure")

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        old_pool = manager._pool(TENANT)

        with pytest.raises(
            RuntimeError,
            match="Simulated pool closure failure",
        ):
            manager.rotate_credentials(
                TENANT,
                NEW_CONFIG,
                expected_generation=0,
            )

        assert old_pool.close_attempted
        assert manager.credential_generation(TENANT) == 0
        assert manager._credentials[TENANT] == OLD_CONFIG
        assert TENANT not in manager._retiring_tenants

        # The failed pool must not be reused.
        replacement_pool = manager._pool(TENANT)
        assert replacement_pool is not old_pool

    with pytest.raises(
        ExceptionGroup,
        match="One or more tenant pools failed to close",
    ):
        manager.close()


def test_shutdown_waits_for_rotation_pool_closure():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    pool_close_entered = Event()
    release_pool_close = Event()
    shutdown_finished = Event()

    class FakePool:
        def __init__(self, **kwargs):
            pass

        def close(self):
            pool_close_entered.set()
            assert release_pool_close.wait(timeout=5)

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT)

        with ThreadPoolExecutor(max_workers=2) as executor:
            rotation = executor.submit(
                manager.rotate_credentials,
                TENANT,
                NEW_CONFIG,
            )

            try:
                assert pool_close_entered.wait(timeout=5)

                shutdown = executor.submit(manager.close)

                # Wait until shutdown has actually begun.
                with manager._condition:
                    assert manager._closing

                assert not shutdown_finished.is_set()
                assert not shutdown.done()
            finally:
                release_pool_close.set()

            with pytest.raises(
                RuntimeError,
                match="Connection manager is closing",
            ):
                rotation.result(timeout=5)

            shutdown.result(timeout=5)

    assert manager._closed
    assert manager.credential_generation(TENANT) == 0
    assert manager._credentials[TENANT] == OLD_CONFIG
    assert not manager._rotating_tenants


def test_concurrent_rotations_reject_stale_generation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    first_close_entered = Event()
    release_first_close = Event()

    class FakePool:
        def __init__(self, **kwargs):
            self.config = kwargs["kwargs"]

        def close(self):
            first_close_entered.set()
            assert release_first_close.wait(timeout=5)

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    alternative_config = {
        **OLD_CONFIG,
        "user": "fictional_tenant_v3",
        "password": "fictional_password_v3",
    }

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                manager.rotate_credentials,
                TENANT,
                NEW_CONFIG,
                expected_generation=0,
            )

            try:
                assert first_close_entered.wait(timeout=5)

                second = executor.submit(
                    manager.rotate_credentials,
                    TENANT,
                    alternative_config,
                    expected_generation=0,
                )

                # Ensure the second request has reached the manager lock.
                with manager._condition:
                    assert TENANT in manager._rotating_tenants
                    assert manager.credential_generation(TENANT) == 0
            finally:
                release_first_close.set()

            first.result(timeout=5)

            with pytest.raises(
                RuntimeError,
                match="Credential generation conflict",
            ):
                second.result(timeout=5)

    assert manager.credential_generation(TENANT) == 1
    assert manager._credentials[TENANT] == NEW_CONFIG

    manager.close()


def test_identity_retirement_cannot_clear_rotation_marker():
    from threading import Event, Thread

    rotation_close_entered = Event()
    release_rotation_close = Event()

    class FakePool:
        def __init__(self, **kwargs):
            self.config = kwargs["kwargs"]

        def close(self):
            rotation_close_entered.set()
            assert release_rotation_close.wait(timeout=5)

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        pool = manager._pool(TENANT)

        # Simulate identity-retirement cleanup still pending.
        with manager._condition:
            manager._retired.add(pool)
            manager._retiring_tenants.add(TENANT)

        # Complete the simulated retirement marker cleanup.
        with manager._condition:
            manager._retired.discard(pool)
            manager._retiring_tenants.discard(TENANT)

        rotation_errors = []

        def rotate():
            try:
                manager.rotate_credentials(
                    TENANT,
                    NEW_CONFIG,
                    expected_generation=0,
                )
            except Exception as exc:
                rotation_errors.append(exc)

        thread = Thread(target=rotate)
        thread.start()

        try:
            assert rotation_close_entered.wait(timeout=5)

            # Simulate late identity-retirement cleanup.
            with manager._condition:
                manager._retiring_tenants.discard(TENANT)
                manager._condition.notify_all()

            with manager._condition:
                assert TENANT in manager._rotating_tenants
        finally:
            release_rotation_close.set()
            thread.join(timeout=5)

        assert not thread.is_alive()
        assert not rotation_errors

    manager.close()



def test_two_identity_mismatches_preserve_retirement_barrier():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Barrier, Event

    both_checked_out = Barrier(2)
    close_entered = Event()
    release_close = Event()
    third_entered = Event()
    created = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            if len(created) == 1:
                both_checked_out.wait(timeout=5)
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False
            created.append(self)

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            if self is created[0]:
                close_entered.set()
                assert release_close.wait(timeout=5)
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def mismatch():
        with pytest.raises(
            PermissionError,
            match="Database tenant identity verification failed",
        ):
            with manager.tenant_transaction(TENANT):
                pass

    def third_transaction():
        try:
            with manager.tenant_transaction(TENANT):
                third_entered.set()
        except PermissionError:
            third_entered.set()

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with ThreadPoolExecutor(max_workers=3) as executor:
            first = executor.submit(mismatch)
            second = executor.submit(mismatch)

            assert close_entered.wait(timeout=5)

            third = executor.submit(third_transaction)

            try:
                with manager._condition:
                    assert TENANT in manager._retiring_tenants

                assert not third_entered.wait(timeout=0.1)
            finally:
                release_close.set()

            first.result(timeout=5)
            second.result(timeout=5)
            third.result(timeout=5)

        assert created[0].closed
        assert TENANT not in manager._retiring_tenants

    manager.close()


def test_shutdown_waits_for_identity_retirement_cleanup():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    close_entered = Event()
    release_close = Event()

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
        @contextmanager
        def connection(self):
            yield FakeConnection()

        def __init__(self, **kwargs):
            pass

        def close(self):
            close_entered.set()
            assert release_close.wait(timeout=5)

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def mismatched_transaction():
        with pytest.raises(
            PermissionError,
            match="Database tenant identity verification failed",
        ):
            with manager.tenant_transaction(TENANT):
                pass

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with ThreadPoolExecutor(max_workers=2) as executor:
            mismatch = executor.submit(mismatched_transaction)

            assert close_entered.wait(timeout=5)

            shutdown = executor.submit(manager.close)

            try:
                with manager._condition:
                    assert manager._closing
                    assert manager._closing_pools

                assert not shutdown.done()
            finally:
                release_close.set()

            mismatch.result(timeout=5)
            shutdown.result(timeout=5)

    assert manager._closed
    assert not manager._closing_pools
    assert not manager._retiring_tenants


def test_failed_preflight_validation_preserves_existing_pool():
    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False

        def close(self):
            self.closed = True

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        original_pool = manager._pool(TENANT)

        with patch.object(
            manager,
            "_validate_credentials",
            side_effect=PermissionError(
                "Database tenant identity verification failed"
            ),
            create=True,
        ):
            with pytest.raises(
                PermissionError,
                match="Database tenant identity verification failed",
            ):
                manager.rotate_credentials(
                    TENANT,
                    NEW_CONFIG,
                    expected_generation=0,
                    validate=True,
                )

        assert manager._pool(TENANT) is original_pool
        assert not original_pool.closed
        assert manager._credentials[TENANT] == OLD_CONFIG
        assert manager.credential_generation(TENANT) == 0
        assert TENANT not in manager._rotating_tenants

    manager.close()


def test_transactions_continue_during_credential_preflight():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    validation_started = Event()
    release_validation = Event()

    class FakeCursor:
        def fetchone(self):
            return (OLD_CONFIG["user"], TENANT)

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
            yield FakeConnection()

        def close(self):
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def slow_validation(tenant_id, config):
        validation_started.set()
        assert release_validation.wait(timeout=5)

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with patch.object(
            manager,
            "_validate_credentials",
            side_effect=slow_validation,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                rotation = executor.submit(
                    manager.rotate_credentials,
                    TENANT,
                    NEW_CONFIG,
                    expected_generation=0,
                    validate=True,
                )

                assert validation_started.wait(timeout=5)

                try:
                    with manager.tenant_transaction(TENANT):
                        pass

                    assert not rotation.done()
                    assert manager.credential_generation(TENANT) == 0
                finally:
                    release_validation.set()

                rotation.result(timeout=5)

        assert manager.credential_generation(TENANT) == 1

    manager.close()


def test_shutdown_during_preflight_aborts_rotation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    validation_started = Event()
    release_validation = Event()

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def slow_validation(tenant_id, config):
        validation_started.set()
        assert release_validation.wait(timeout=5)

    with patch.object(
        manager,
        "_validate_credentials",
        side_effect=slow_validation,
    ):
        with ThreadPoolExecutor(max_workers=2) as executor:
            rotation = executor.submit(
                manager.rotate_credentials,
                TENANT,
                NEW_CONFIG,
                expected_generation=0,
                validate=True,
            )

            assert validation_started.wait(timeout=5)

            shutdown = executor.submit(manager.close)

            try:
                # Wait for shutdown to enter its closing state.
                with manager._condition:
                    assert manager._closing

                assert not shutdown.done()
            finally:
                release_validation.set()

            with pytest.raises(
                RuntimeError,
                match="Connection manager is closing",
            ):
                rotation.result(timeout=5)

            shutdown.result(timeout=5)

    assert manager._closed
    assert manager._credentials[TENANT] == OLD_CONFIG
    assert manager.credential_generation(TENANT) == 0
    assert TENANT not in manager._rotating_tenants


def test_rotation_does_not_double_close_identity_retired_pool():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    validation_started = Event()
    release_validation = Event()
    mismatch_checked_out = Event()
    release_mismatch = Event()
    close_count = []

    class FakeCursor:
        def fetchone(self):
            return ("wrong_login", TENANT)

    class FakeConnection:
        def execute(self, query):
            mismatch_checked_out.set()
            assert release_mismatch.wait(timeout=5)
            return FakeCursor()

        @contextmanager
        def transaction(self):
            yield self

    class FakePool:
        def __init__(self, **kwargs):
            pass

        @contextmanager
        def connection(self):
            yield FakeConnection()

        def close(self):
            close_count.append(self)

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def slow_validation(tenant_id, config):
        validation_started.set()
        assert release_validation.wait(timeout=5)

    def mismatched_transaction():
        with pytest.raises(
            PermissionError,
            match="Database tenant identity verification failed",
        ):
            with manager.tenant_transaction(TENANT):
                pass

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        with patch.object(
            manager,
            "_validate_credentials",
            side_effect=slow_validation,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                rotation = executor.submit(
                    manager.rotate_credentials,
                    TENANT,
                    NEW_CONFIG,
                    expected_generation=0,
                    validate=True,
                )

                assert validation_started.wait(timeout=5)

                mismatch = executor.submit(mismatched_transaction)
                assert mismatch_checked_out.wait(timeout=5)

                release_validation.set()
                release_mismatch.set()

                rotation.result(timeout=5)
                mismatch.result(timeout=5)

        assert len(close_count) == 1

    manager.close()


def test_identity_cleanup_cannot_release_rotation_barrier():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    rotation_close_started = Event()
    release_rotation_close = Event()

    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False

        def close(self):
            rotation_close_started.set()
            assert release_rotation_close.wait(timeout=5)
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        original_pool = manager._pool(TENANT)

        with ThreadPoolExecutor(max_workers=2) as executor:
            rotation = executor.submit(
                manager.rotate_credentials,
                TENANT,
                NEW_CONFIG,
                expected_generation=0,
            )

            assert rotation_close_started.wait(timeout=5)

            try:
                with manager._condition:
                    assert TENANT in manager._rotation_committing

                    # Simulate identity cleanup releasing its own
                    # retirement marker while rotation remains active.
                    manager._retiring_tenants.discard(TENANT)
                    manager._condition.notify_all()

                    assert TENANT in manager._rotating_tenants

                # A transaction must not acquire a replacement pool
                # before rotation finishes.
                assert manager._pools.get(TENANT) is None
            finally:
                release_rotation_close.set()

            rotation.result(timeout=5)

        assert original_pool.closed
        assert manager.credential_generation(TENANT) == 1

    manager.close()


def test_rotation_barrier_survives_other_cleanup():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event

    close_started = Event()
    release_close = Event()
    transaction_entered = Event()

    class FakeCursor:
        def fetchone(self):
            return (NEW_CONFIG["user"], TENANT)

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
            yield FakeConnection()

        def close(self):
            close_started.set()
            assert release_close.wait(timeout=5)
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    def transaction():
        with manager.tenant_transaction(TENANT):
            transaction_entered.set()

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        manager._pool(TENANT)

        with ThreadPoolExecutor(max_workers=2) as executor:
            rotation = executor.submit(
                manager.rotate_credentials,
                TENANT,
                NEW_CONFIG,
                expected_generation=0,
            )

            assert close_started.wait(timeout=5)

            with manager._condition:
                assert TENANT in manager._rotation_committing

                # Simulate another cleanup path removing the
                # shared retirement marker.
                manager._retiring_tenants.discard(TENANT)
                manager._condition.notify_all()

            future = executor.submit(transaction)

            try:
                assert not transaction_entered.wait(timeout=0.2)
            finally:
                release_close.set()

            rotation.result(timeout=5)
            future.result(timeout=5)

    manager.close()


def test_completed_rotation_does_not_retain_closed_pools():
    class FakePool:
        def __init__(self, **kwargs):
            self.closed = False

        def close(self):
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})

    with patch(
        "app.tenant_connection_manager.ConnectionPool",
        FakePool,
    ):
        original_pool = manager._pool(TENANT)

        manager.rotate_credentials(
            TENANT,
            NEW_CONFIG,
            expected_generation=0,
        )

        assert original_pool.closed
        assert not manager._closed_pools
        assert manager.credential_generation(TENANT) == 1

    manager.close()


def test_distinct_retired_pools_preserve_tenant_barrier():
    from threading import Event, Thread

    first_close_started = Event()
    release_first_close = Event()
    second_close_started = Event()
    release_second_close = Event()

    class FakePool:
        def __init__(self, name):
            self.name = name
            self.closed = False

        def close(self):
            if self.name == "first":
                first_close_started.set()
                assert release_first_close.wait(timeout=5)
            else:
                second_close_started.set()
                assert release_second_close.wait(timeout=5)
            self.closed = True

    manager = TenantConnectionManager({TENANT: OLD_CONFIG})
    first_pool = FakePool("first")
    second_pool = FakePool("second")

    with manager._condition:
        manager._retired.update({first_pool, second_pool})
        manager._retired_pool_tenants[first_pool] = TENANT
        manager._retired_pool_tenants[second_pool] = TENANT
        manager._retiring_tenants.add(TENANT)
        manager._closing_pools.update({first_pool, second_pool})

    def finish_retirement(pool):
        try:
            pool.close()
        finally:
            with manager._condition:
                manager._closing_pools.discard(pool)
                manager._retired.discard(pool)
                manager._retired_pool_tenants.pop(pool, None)

                if TENANT not in manager._retired_pool_tenants.values():
                    manager._retiring_tenants.discard(TENANT)

                manager._condition.notify_all()

    first_thread = Thread(
        target=finish_retirement,
        args=(first_pool,),
    )
    second_thread = Thread(
        target=finish_retirement,
        args=(second_pool,),
    )

    first_thread.start()
    second_thread.start()

    try:
        assert first_close_started.wait(timeout=5)
        assert second_close_started.wait(timeout=5)

        release_first_close.set()
        first_thread.join(timeout=5)

        assert not first_thread.is_alive()
        assert first_pool.closed
        assert not second_pool.closed

        with manager._condition:
            assert TENANT in manager._retiring_tenants
            assert second_pool in manager._retired_pool_tenants
    finally:
        release_first_close.set()
        release_second_close.set()
        first_thread.join(timeout=5)
        second_thread.join(timeout=5)

    assert second_pool.closed

    with manager._condition:
        assert TENANT not in manager._retiring_tenants
        assert not manager._retired_pool_tenants

    manager.close()
