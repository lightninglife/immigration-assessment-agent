"""Sprint 14A: isolated PostgreSQL RLS integration laboratory.

NOT connected to the SQLite-backed FastAPI workspace. Only fictional test data.
The Sprint 13 database role is NOLOGIN: for local tests, the caller must use
SET LOCAL ROLE app_runtime; never use a superuser connection in production.
"""
import os
from contextlib import contextmanager
from uuid import UUID


def validated_tenant_id(value: str) -> str:
    """Reject missing, malformed and ambiguous tenant identities."""
    if not isinstance(value, str) or not value:
        raise ValueError('An authenticated tenant UUID is required')
    return str(UUID(value))


class PostgresRLSAdapter:
    """Small dependency-injected adapter; compatible with psycopg_pool.ConnectionPool.

    The pool must be constructed by the caller with autocommit=False.
    Lab-only `assume_lab_superuser=True` uses SET LOCAL ROLE app_runtime because
    Sprint 13's app_runtime role is NOLOGIN. Do not enable this in production.
    """
    def __init__(self, pool, *, assume_lab_superuser=False):
        self.pool = pool
        self.assume_lab_superuser = assume_lab_superuser

    @contextmanager
    def tenant_transaction(self, authenticated_tenant_id: str):
        tenant = validated_tenant_id(authenticated_tenant_id)
        with self.pool.connection() as conn:
            # psycopg transaction context commits on success, rolls back on failure.
            with conn.transaction():
                if self.assume_lab_superuser:
                    conn.execute('SET LOCAL ROLE app_runtime')
                # Parameterized, transaction-local setting: no tenant survives commit.
                conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant,))
                yield conn

    def list_cases(self, authenticated_tenant_id: str):
        with self.tenant_transaction(authenticated_tenant_id) as conn:
            rows = conn.execute('SELECT id, applicant_id FROM tenant_app.cases ORDER BY id').fetchall()
            return [{'id': str(row[0]), 'applicant_id': row[1]} for row in rows]


def create_local_lab_pool():
    """Opt-in lab pool; credentials supplied through environment, never hardcoded."""
    from psycopg_pool import ConnectionPool
    conninfo = os.environ.get('SPRINT14_LAB_DATABASE_URL')
    if not conninfo:
        raise RuntimeError('SPRINT14_LAB_DATABASE_URL is required')
    return ConnectionPool(conninfo=conninfo, min_size=1, max_size=1, kwargs={'autocommit': False})
