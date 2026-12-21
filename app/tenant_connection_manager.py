"""Tenant-authenticated PostgreSQL connection manager laboratory prototype.

Fictional data only. Not connected to FastAPI application routes.
"""

from contextlib import contextmanager
from threading import Condition, RLock
from uuid import UUID

from psycopg_pool import ConnectionPool


class TenantConnectionManager:
    def __init__(self, credentials, *, max_size=2):
        if max_size < 1:
            raise ValueError("max_size must be positive")

        self._credentials = {
            str(UUID(tenant_id)): dict(config)
            for tenant_id, config in credentials.items()
        }
        self._max_size = max_size
        self._pools = {}
        self._active = {}
        self._retired = set()
        self._retiring_tenants = set()
        self._closing_pools = set()
        self._closed = False
        self._condition = Condition(RLock())
        self._closing = False

    def _pool_locked(self, tenant_id):
        if self._closing:
            raise RuntimeError("Connection manager is closing")

        if tenant_id not in self._credentials:
            raise PermissionError("Unknown tenant")

        while tenant_id in self._retiring_tenants:
            self._condition.wait()
            if self._closing:
                raise RuntimeError("Connection manager is closing")

        if tenant_id not in self._pools:
            config = self._credentials[tenant_id]
            self._pools[tenant_id] = ConnectionPool(
                conninfo="",
                kwargs={
                    "host": config["host"],
                    "port": config["port"],
                    "dbname": config["dbname"],
                    "user": config["user"],
                    "password": config["password"],
                    "autocommit": False,
                },
                min_size=0,
                max_size=self._max_size,
                open=True,
            )

        return self._pools[tenant_id]

    def _pool(self, tenant_id):
        tenant_id = str(UUID(tenant_id))
        with self._condition:
            return self._pool_locked(tenant_id)

    @contextmanager
    def tenant_transaction(self, tenant_id):
        expected_tenant = str(UUID(tenant_id))

        with self._condition:
            pool = self._pool_locked(expected_tenant)
            self._active[pool] = self._active.get(pool, 0) + 1

        identity_mismatch = False

        try:
            with pool.connection() as conn:
                with conn.transaction():
                    identity = conn.execute(
                        "SELECT session_user, "
                        "tenant_identity_lab.current_tenant_id()"
                    ).fetchone()

                    expected_login = self._credentials[
                        expected_tenant
                    ]["user"]

                    if (
                        identity is None
                        or identity[0] != expected_login
                        or str(identity[1]) != expected_tenant
                    ):
                        identity_mismatch = True
                        raise PermissionError(
                            "Database tenant identity verification failed"
                        )

                    yield conn
        finally:
            pools_to_close = []

            with self._condition:
                if identity_mismatch:
                    self._retired.add(pool)
                    self._retiring_tenants.add(expected_tenant)
                    if self._pools.get(expected_tenant) is pool:
                        del self._pools[expected_tenant]

                self._active[pool] -= 1

                if self._active[pool] == 0:
                    del self._active[pool]
                    if pool in self._retired:
                        self._closing_pools.add(pool)
                        pools_to_close.append(pool)

                self._condition.notify_all()

            for retired_pool in pools_to_close:
                try:
                    retired_pool.close()
                finally:
                    with self._condition:
                        self._closing_pools.discard(retired_pool)
                        self._retired.discard(retired_pool)
                        self._retiring_tenants.discard(expected_tenant)
                        self._condition.notify_all()

    def close(self):
        with self._condition:
            if self._closing:
                while not self._closed:
                    self._condition.wait()
                return

            self._closing = True

            while self._active or self._closing_pools:
                self._condition.wait()

            pools = list(self._pools.values())
            self._pools.clear()

        errors = []

        try:
            for pool in pools:
                try:
                    pool.close()
                except Exception as exc:
                    errors.append(exc)
        finally:
            with self._condition:
                self._closed = True
                self._condition.notify_all()

        if errors:
            raise ExceptionGroup(
                "One or more tenant pools failed to close",
                errors,
            )
