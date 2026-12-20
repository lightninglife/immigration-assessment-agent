"""Sprint 22P: PostgreSQL tenant-context trust-boundary test.

Fictional records only. Opt-in local PostgreSQL laboratory.
"""

import os

import psycopg
import pytest

from test_postgres_reviews_live_http import (
    cleanup_review_fixture,
    create_two_tenant_review_fixtures,
)


pytestmark = pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)


def test_restricted_login_can_impersonate_tenant_via_session_setting():
    """Document the existing trust limitation, not a desired guarantee."""
    url = os.environ.get("IMMIGRATION_PG_PILOT_DATABASE_URL")
    assert url, "Restricted PostgreSQL connection URL is required"

    fixtures = create_two_tenant_review_fixtures()
    tenant_a, tenant_b = fixtures

    try:
        with psycopg.connect(url) as conn:
            with conn.transaction():
                conn.execute(
                    "SELECT set_config('app.tenant_id', %s, true)",
                    (tenant_a["tenant_id"],),
                )

                before = conn.execute(
                    "SELECT id FROM tenant_app.cases WHERE id = %s",
                    (tenant_b["case_id"],),
                ).fetchall()
                assert before == []

                # Simulate control of the restricted DB connection.
                conn.execute(
                    "SELECT set_config('app.tenant_id', %s, true)",
                    (tenant_b["tenant_id"],),
                )

                after = conn.execute(
                    "SELECT id FROM tenant_app.cases WHERE id = %s",
                    (tenant_b["case_id"],),
                ).fetchall()

                # Expected under the CURRENT design: impersonation works.
                assert [str(row[0]) for row in after] == [
                    tenant_b["case_id"]
                ]
    finally:
        for fixture in fixtures:
            cleanup_review_fixture(fixture["tenant_id"])


def test_live_pool_reuse_does_not_retain_tenant_context():
    """Verify tenant context clears when a real connection is reused."""
    from psycopg_pool import ConnectionPool
    from app.postgres_adapter import PostgresRLSAdapter

    url = os.environ.get("IMMIGRATION_PG_PILOT_DATABASE_URL")
    assert url, "Restricted PostgreSQL connection URL is required"

    with ConnectionPool(
        conninfo=url,
        min_size=1,
        max_size=1,
        kwargs={"autocommit": False},
    ) as pool:
        adapter = PostgresRLSAdapter(pool)

        with adapter.tenant_transaction(
            "11111111-1111-4111-8111-111111111111"
        ) as conn:
            tenant = conn.execute(
                "SELECT tenant_app.current_tenant_id()"
            ).fetchone()[0]

            assert str(tenant) == (
                "11111111-1111-4111-8111-111111111111"
            )

        # Verify context has cleared after the transaction.
        with pool.connection() as conn:
            with conn.transaction():
                tenant = conn.execute(
                    "SELECT tenant_app.current_tenant_id()"
                ).fetchone()[0]

                assert tenant is None

        # Verify the same pool can safely serve another tenant.
        with adapter.tenant_transaction(
            "22222222-2222-4222-8222-222222222222"
        ) as conn:
            tenant = conn.execute(
                "SELECT tenant_app.current_tenant_id()"
            ).fetchone()[0]

            assert str(tenant) == (
                "22222222-2222-4222-8222-222222222222"
            )
