"""Tenant-authenticated PostgreSQL connection manager laboratory prototype.

Fictional data only. Not connected to FastAPI application routes.
"""

from contextlib import contextmanager
from threading import Condition, RLock
from uuid import UUID

import psycopg
from psycopg_pool import ConnectionPool


class TenantConnectionManager:
    def __init__(
        self,
        credentials,
        *,
        max_size=2,
        max_tenant_pools=None,
        max_connections=None,
    ):
        if max_size < 1:
            raise ValueError("max_size must be positive")
        if max_tenant_pools is not None and max_tenant_pools < 1:
            raise ValueError("max_tenant_pools must be positive")
        if max_connections is not None and max_connections < 1:
            raise ValueError("max_connections must be positive")

        self._credentials = {
            str(UUID(tenant_id)): dict(config)
            for tenant_id, config in credentials.items()
        }
        self._generations = {
            tenant_id: 0 for tenant_id in self._credentials
        }
        self._max_size = max_size
        self._max_tenant_pools = max_tenant_pools
        self._max_connections = max_connections
        self._validation_connections = 0
        self._uncertain_validation_connections = 0
        self._pools = {}
        self._active = {}
        self._retired = set()
        self._retired_pool_tenants = {}
        self._retiring_tenants = set()
        self._rotating_tenants = set()
        self._rotation_committing = set()
        self._closing_pools = set()
        self._shutdown_pools = set()
        self._closed_pools = set()
        self._failed_pool_closures = {}
        self._closed = False
        self._shutdown_failed = False
        self._condition = Condition(RLock())
        self._closing = False

    def capacity_snapshot(self):
        """Return a credential-free, manager-local capacity snapshot."""
        with self._condition:
            occupied = set(self._pools.values())
            occupied.update(self._retired)
            occupied.update(self._closing_pools)
            occupied.update(self._shutdown_pools)
            occupied.update(self._failed_pool_closures)

            pool_count = len(occupied)
            reserved_pool_connections = pool_count * self._max_size

            reserved_connections = (
                reserved_pool_connections
                + self._validation_connections
                + self._uncertain_validation_connections
            )

            available_connections = (
                None
                if self._max_connections is None
                else max(
                    0,
                    self._max_connections - reserved_connections,
                )
            )

            return {
                "max_connections": self._max_connections,
                "max_tenant_pools": self._max_tenant_pools,
                "pool_count": pool_count,
                "reserved_pool_connections": reserved_pool_connections,
                "active_validations": self._validation_connections,
                "uncertain_validation_connections": (
                    self._uncertain_validation_connections
                ),
                "reserved_connections": reserved_connections,
                "available_connections": available_connections,
                "closing": self._closing,
                "closed": self._closed,
            }

    def _pool_locked(self, tenant_id):
        if self._closing:
            raise RuntimeError("Connection manager is closing")

        if tenant_id not in self._credentials:
            raise PermissionError("Unknown tenant")

        while (
            tenant_id in self._retiring_tenants
            or tenant_id in self._rotation_committing
        ):
            self._condition.wait()
            if self._closing:
                raise RuntimeError("Connection manager is closing")

        if tenant_id not in self._pools:
            occupied = set(self._pools.values())
            occupied.update(self._retired)
            occupied.update(self._closing_pools)
            occupied.update(self._shutdown_pools)
            occupied.update(self._failed_pool_closures)

            if (
                self._max_tenant_pools is not None
                and len(occupied) >= self._max_tenant_pools
            ):
                raise RuntimeError(
                    "Global tenant pool capacity exhausted"
                )

            if (
                self._max_connections is not None
                and (
                    (len(occupied) + 1) * self._max_size
                    + self._validation_connections
                    + self._uncertain_validation_connections
                ) > self._max_connections
            ):
                raise RuntimeError(
                    "Global connection capacity exhausted"
                )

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
            expected_login = self._credentials[expected_tenant]["user"]
            self._active[pool] = self._active.get(pool, 0) + 1

        identity_mismatch = False

        try:
            with pool.connection() as conn:
                with conn.transaction():
                    identity = conn.execute(
                        "SELECT session_user, "
                        "tenant_identity_lab.current_tenant_id()"
                    ).fetchone()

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
                    self._retired_pool_tenants[pool] = expected_tenant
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
                closed_successfully = False
                try:
                    retired_pool.close()
                    closed_successfully = True
                except Exception as exc:
                    with self._condition:
                        self._failed_pool_closures[retired_pool] = exc
                    raise
                finally:
                    with self._condition:
                        self._closing_pools.discard(retired_pool)

                        if closed_successfully:
                            if expected_tenant in self._rotating_tenants:
                                self._closed_pools.add(retired_pool)

                            self._retired.discard(retired_pool)
                            self._retired_pool_tenants.pop(retired_pool, None)

                            if (
                                expected_tenant
                                not in self._retired_pool_tenants.values()
                            ):
                                self._retiring_tenants.discard(expected_tenant)

                        self._condition.notify_all()

    def credential_generation(self, tenant_id):
        tenant_id = str(UUID(tenant_id))
        with self._condition:
            if tenant_id not in self._generations:
                raise PermissionError("Unknown tenant")
            return self._generations[tenant_id]

    def _validate_credentials(self, tenant_id, config):
        """Validate credentials with a reserved connection slot."""
        with self._condition:
            if self._closing:
                raise RuntimeError("Connection manager is closing")

            occupied = set(self._pools.values())
            occupied.update(self._retired)
            occupied.update(self._closing_pools)
            occupied.update(self._shutdown_pools)
            occupied.update(self._failed_pool_closures)

            reserved = (
                len(occupied) * self._max_size
                + self._validation_connections
                + self._uncertain_validation_connections
            )

            if (
                self._max_connections is not None
                and reserved + 1 > self._max_connections
            ):
                raise RuntimeError(
                    "Global connection capacity exhausted"
                )

            self._validation_connections += 1

        conn = None
        release_reservation = False
        close_attempted = False
        close_succeeded = False

        try:
            conn = psycopg.connect(
                host=config["host"],
                port=config["port"],
                dbname=config["dbname"],
                user=config["user"],
                password=config["password"],
                connect_timeout=5,
            )

            try:
                with conn:
                    identity = conn.execute(
                        "SELECT session_user, "
                        "tenant_identity_lab.current_tenant_id()"
                    ).fetchone()

                    if (
                        identity is None
                        or identity[0] != config["user"]
                        or str(identity[1]) != tenant_id
                    ):
                        raise PermissionError(
                            "Database tenant identity verification failed"
                        )
            finally:
                close_attempted = True
                conn.close()
                close_succeeded = True

            release_reservation = True

        except BaseException:
            if conn is None:
                # No connection object was returned.
                release_reservation = True
            elif close_attempted and close_succeeded:
                release_reservation = True
            raise

        finally:
            with self._condition:
                self._validation_connections -= 1
                if not release_reservation:
                    self._uncertain_validation_connections += 1
                self._condition.notify_all()

    def rotate_credentials(
        self,
        tenant_id,
        new_config,
        *,
        expected_generation=None,
        validate=False,
    ):
        tenant_id = str(UUID(tenant_id))
        config = dict(new_config)
        required = ("host", "port", "dbname", "user", "password")

        if any(not config.get(key) for key in required):
            raise ValueError("Incomplete tenant credential configuration")

        with self._condition:
            if self._closing:
                raise RuntimeError("Connection manager is closing")
            if tenant_id not in self._credentials:
                raise PermissionError("Unknown tenant")

            while (
                tenant_id in self._retiring_tenants
                or tenant_id in self._rotating_tenants
            ):
                self._condition.wait()
                if self._closing:
                    raise RuntimeError("Connection manager is closing")

            if (
                expected_generation is not None
                and self._generations[tenant_id] != expected_generation
            ):
                raise RuntimeError("Credential generation conflict")

            self._rotating_tenants.add(tenant_id)

        try:
            # Preflight: existing transactions remain operational.
            if validate:
                self._validate_credentials(tenant_id, config)

            with self._condition:
                if self._closing:
                    raise RuntimeError("Connection manager is closing")

                # Commit phase: independently block new checkouts.
                self._rotation_committing.add(tenant_id)
                pool = self._pools.pop(tenant_id, None)

            if pool is not None:
                with self._condition:
                    while self._active.get(pool, 0):
                        self._condition.wait()

                    while (
                        pool in self._retired
                        or pool in self._closing_pools
                    ):
                        self._condition.wait()

                    already_closed = pool in self._closed_pools

                    if not already_closed:
                        # Claim closure ownership before releasing the lock.
                        self._closing_pools.add(pool)

                if not already_closed:
                    closed_successfully = False
                    try:
                        pool.close()
                        closed_successfully = True
                    except Exception as exc:
                        with self._condition:
                            self._failed_pool_closures[pool] = exc
                            self._retired.add(pool)
                            self._retired_pool_tenants[pool] = tenant_id
                            # The failed pool is quarantined, but rotation
                            # failure alone does not block replacement pools.
                        raise
                    finally:
                        with self._condition:
                            self._closing_pools.discard(pool)
                            if closed_successfully:
                                self._closed_pools.add(pool)
                            self._condition.notify_all()

            with self._condition:
                if self._closing:
                    raise RuntimeError("Connection manager is closing")

                self._credentials[tenant_id] = config
                self._generations[tenant_id] += 1

        finally:
            with self._condition:
                if "pool" in locals() and pool is not None:
                    self._closed_pools.discard(pool)
                self._rotation_committing.discard(tenant_id)
                self._rotating_tenants.discard(tenant_id)
                self._condition.notify_all()

    def close(self):
        with self._condition:
            if self._closing:
                while not self._closed:
                    self._condition.wait()
                if self._shutdown_failed:
                    raise RuntimeError(
                        "Connection manager shutdown previously failed; "
                        "cleanup completion is unverified"
                    )
                return

            self._closing = True

            while (
                self._active
                or self._closing_pools
                or self._rotating_tenants
                or self._validation_connections
            ):
                self._condition.wait()

            pools = list(dict.fromkeys(
                [*self._pools.values(), *self._retired]
            ))
            self._shutdown_pools.update(pools)
            self._pools.clear()

        errors = []

        try:
            for pool in pools:
                try:
                    pool.close()
                except Exception as exc:
                    errors.append(exc)
                    with self._condition:
                        self._failed_pool_closures.setdefault(pool, exc)
                        self._condition.notify_all()
                else:
                    with self._condition:
                        if pool in self._failed_pool_closures:
                            errors.append(
                                RuntimeError(
                                    "Pool closure previously failed; "
                                    "cleanup completion is unverified"
                                )
                            )
                            continue

                        self._shutdown_pools.discard(pool)
                        self._retired.discard(pool)
                        self._retired_pool_tenants.pop(pool, None)
                        self._closed_pools.discard(pool)

                        self._retiring_tenants = {
                            tenant
                            for tenant in self._retiring_tenants
                            if tenant in self._retired_pool_tenants.values()
                        }

                        self._condition.notify_all()
        except BaseException:
            with self._condition:
                self._shutdown_failed = True
            raise
        finally:
            with self._condition:
                uncertain_validation_cleanup = bool(
                    self._uncertain_validation_connections
                )

                if uncertain_validation_cleanup:
                    errors.append(
                        RuntimeError(
                            "Credential validation connection cleanup "
                            "is unverified"
                        )
                    )

                self._shutdown_failed = (
                    self._shutdown_failed or bool(errors)
                )
                self._closed = True
                self._condition.notify_all()

        if errors:
            message = (
                "One or more database connections failed cleanup"
                if uncertain_validation_cleanup
                else "One or more tenant pools failed to close"
            )
            raise ExceptionGroup(message, errors)
