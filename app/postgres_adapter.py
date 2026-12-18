
"""Sprint 14A/14B: PostgreSQL RLS integration adapter.

The existing SQLite workspace remains separate from the PostgreSQL pilot.
Use fictional test data only.

The Sprint 13 app_runtime role is NOLOGIN. Laboratory tests may use
SET LOCAL ROLE app_runtime through assume_lab_superuser=True.
Never use a superuser connection in production.
"""

import os
from contextlib import contextmanager
from uuid import UUID, uuid5


# Stable namespace for mapping the original SQLite tenant to PostgreSQL.
# Keep this constant unchanged once PostgreSQL records have been created.
LEGACY_TENANT_NAMESPACE = UUID(
    "a5a8a3c4-4cf9-4a98-91c2-fb82449ef121"
)

LEGACY_TENANT_ID = "legacy-default"


def validated_tenant_id(value: str) -> str:
    """Validate tenant identity and map the legacy tenant to a stable UUID.

    Existing UUID tenant IDs are preserved.
    The original SQLite tenant ID is mapped deterministically.
    All other malformed tenant IDs are rejected.
    """
    if not isinstance(value, str) or not value:
        raise ValueError("An authenticated tenant UUID is required")

    if value == LEGACY_TENANT_ID:
        return str(uuid5(LEGACY_TENANT_NAMESPACE, value))

    return str(UUID(value))


class PostgresRLSAdapter:
    """PostgreSQL adapter compatible with psycopg_pool.ConnectionPool.

    The pool must use autocommit=False.

    Laboratory-only assume_lab_superuser=True uses SET LOCAL ROLE
    app_runtime. Never enable this in production.
    """

    def __init__(self, pool, *, assume_lab_superuser=False):
        self.pool = pool
        self.assume_lab_superuser = assume_lab_superuser

    @contextmanager
    def tenant_transaction(self, authenticated_tenant_id: str):
        tenant = validated_tenant_id(authenticated_tenant_id)

        with self.pool.connection() as conn:
            # Commit on success; roll back on failure.
            with conn.transaction():
                if self.assume_lab_superuser:
                    conn.execute("SET LOCAL ROLE app_runtime")

                # Transaction-local tenant context prevents connection
                # reuse from retaining the previous tenant's identity.
                conn.execute(
                    "SELECT set_config('app.tenant_id', %s, true)",
                    (tenant,),
                )

                yield conn

    def list_cases(self, authenticated_tenant_id: str):
        with self.tenant_transaction(authenticated_tenant_id) as conn:
            rows = conn.execute(
                """
                SELECT id, applicant_id
                FROM tenant_app.cases
                ORDER BY id
                """
            ).fetchall()

            return [
                {
                    "id": str(row[0]),
                    "applicant_id": row[1],
                }
                for row in rows
            ]


def create_local_lab_pool():
    """Create an opt-in PostgreSQL laboratory connection pool.

    Credentials must be supplied through environment variables.
    Never hardcode database credentials.
    """
    from psycopg_pool import ConnectionPool

    conninfo = os.environ.get("SPRINT14_LAB_DATABASE_URL")

    if not conninfo:
        raise RuntimeError("SPRINT14_LAB_DATABASE_URL is required")

    return ConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=1,
        kwargs={"autocommit": False},
    )
