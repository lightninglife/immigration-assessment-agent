"""Sprint 22N live PostgreSQL security-boundary tests.

Fictional data only. Requires the opt-in local PostgreSQL laboratory.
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


def test_restricted_login_enforces_case_tenant_isolation():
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

                own = conn.execute(
                    "SELECT id FROM tenant_app.cases WHERE id = %s",
                    (tenant_a["case_id"],),
                ).fetchall()
                assert [str(row[0]) for row in own] == [
                    tenant_a["case_id"]
                ]

                other = conn.execute(
                    "SELECT id FROM tenant_app.cases WHERE id = %s",
                    (tenant_b["case_id"],),
                ).fetchall()
                assert other == []

                changed = conn.execute(
                    """
                    UPDATE tenant_app.cases
                    SET applicant_id = 'unauthorized-change'
                    WHERE id = %s
                    RETURNING id
                    """,
                    (tenant_b["case_id"],),
                ).fetchall()
                assert changed == []

            with conn.transaction():
                visible = conn.execute(
                    """
                    SELECT id FROM tenant_app.cases
                    WHERE id IN (%s, %s)
                    """,
                    (tenant_a["case_id"], tenant_b["case_id"]),
                ).fetchall()
                assert visible == []

    finally:
        for fixture in fixtures:
            cleanup_review_fixture(fixture["tenant_id"])


def test_restricted_login_cannot_write_consent_audit():
    """Application login must not have direct audit-write privileges."""
    url = os.environ.get("IMMIGRATION_PG_PILOT_DATABASE_URL")
    assert url, "Restricted PostgreSQL connection URL is required"

    with psycopg.connect(url) as conn:
        role = conn.execute("""
            SELECT current_user, rolsuper, rolbypassrls
            FROM pg_roles
            WHERE rolname = current_user
        """).fetchone()

        assert role == ("app_pilot_login", False, False)

        permissions = conn.execute("""
            SELECT
                has_table_privilege(
                    current_user,
                    'tenant_app.consent_withdrawal_events',
                    'SELECT'
                ),
                has_table_privilege(
                    current_user,
                    'tenant_app.consent_withdrawal_events',
                    'INSERT'
                ),
                has_table_privilege(
                    current_user,
                    'tenant_app.consent_withdrawal_events',
                    'UPDATE'
                ),
                has_table_privilege(
                    current_user,
                    'tenant_app.consent_withdrawal_events',
                    'DELETE'
                )
        """).fetchone()

        assert permissions == (True, False, False, False)


def test_restricted_login_cannot_bypass_rls():
    """Disabling row_security must not expose tenant-protected cases."""
    url = os.environ.get("IMMIGRATION_PG_PILOT_DATABASE_URL")
    assert url, "Restricted PostgreSQL connection URL is required"

    with psycopg.connect(url) as conn:
        role = conn.execute("""
            SELECT rolsuper, rolbypassrls
            FROM pg_roles
            WHERE rolname = current_user
        """).fetchone()

        assert role == (False, False)

        with pytest.raises(
            psycopg.errors.InsufficientPrivilege
        ) as exc_info:
            with conn.transaction():
                conn.execute("SET LOCAL row_security = off")
                conn.execute(
                    "SELECT count(*) FROM tenant_app.cases"
                ).fetchone()

        assert exc_info.value.sqlstate == "42501"

        owner = conn.execute("""
            SELECT pg_get_userbyid(relowner)
            FROM pg_class
            WHERE oid = 'tenant_app.cases'::regclass
        """).fetchone()[0]

        assert owner != "app_pilot_login"


def test_restricted_login_cannot_control_security_schema():
    """Restricted login must not own protected tables or schema."""
    url = os.environ.get("IMMIGRATION_PG_PILOT_DATABASE_URL")
    assert url, "Restricted PostgreSQL connection URL is required"

    with psycopg.connect(url) as conn:
        for table in (
            "tenant_app.cases",
            "tenant_app.consent_withdrawal_events",
        ):
            owner, is_member = conn.execute("""
                SELECT
                    pg_get_userbyid(c.relowner),
                    pg_has_role(current_user, c.relowner, 'MEMBER')
                FROM pg_class c
                WHERE c.oid = %s::regclass
            """, (table,)).fetchone()

            assert owner != "app_pilot_login"
            assert is_member is False

        can_create = conn.execute("""
            SELECT has_schema_privilege(
                current_user, 'tenant_app', 'CREATE'
            )
        """).fetchone()[0]

        assert can_create is False

        triggers = dict(conn.execute("""
            SELECT tgname, tgenabled
            FROM pg_trigger
            WHERE tgrelid = 'tenant_app.cases'::regclass
              AND tgname IN (
                  'trg_guard_withdrawn_consent',
                  'trg_audit_consent_withdrawal'
              )
        """).fetchall())

        assert triggers == {
            "trg_guard_withdrawn_consent": "O",
            "trg_audit_consent_withdrawal": "O",
        }
