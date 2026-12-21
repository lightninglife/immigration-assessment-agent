"""Sprint 22S: isolated tenant-authenticated PostgreSQL pool prototype.

Fictional laboratory data only. Not wired into FastAPI routes.
"""

from contextlib import contextmanager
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

    def _pool(self, tenant_id):
        tenant_id = str(UUID(tenant_id))

        if tenant_id not in self._credentials:
            raise PermissionError("Unknown tenant")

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

    @contextmanager
    def tenant_transaction(self, tenant_id):
        expected_tenant = str(UUID(tenant_id))
        pool = self._pool(expected_tenant)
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
            if identity_mismatch:
                if self._pools.get(expected_tenant) is pool:
                    del self._pools[expected_tenant]
                    pool.close()

    def close(self):
        for pool in self._pools.values():
            pool.close()
        self._pools.clear()
