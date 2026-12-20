"""Sprint 22Q genuine-login PostgreSQL tenant isolation tests.

Fictional laboratory data only. Opt-in live integration tests.
"""

import os
import secrets
import subprocess

import psycopg
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)

CONTAINER = "immigration-assessment-agent-postgres-rls-1"
DB = "immigration_rls_lab"

TENANTS = {
    "sprint22q_tenant_a": (
        "11111111-1111-4111-8111-111111111111",
        "fictional-applicant-a",
    ),
    "sprint22q_tenant_b": (
        "22222222-2222-4222-8222-222222222222",
        "fictional-applicant-b",
    ),
}


@pytest.fixture(scope="module")
def credentials():
    passwords = {}

    for role in TENANTS:
        password = secrets.token_urlsafe(32)

        result = subprocess.run(
            [
                "docker", "exec", "-i", CONTAINER,
                "psql", "-X", "-v", "ON_ERROR_STOP=1",
                "-U", "postgres", "-d", DB,
            ],
            input=f"ALTER ROLE {role} PASSWORD '{password}';",
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        passwords[role] = password

    yield passwords


def connect(role, credentials):
    return psycopg.connect(
        host="127.0.0.1",
        port=5433,
        dbname=DB,
        user=role,
        password=credentials[role],
        connect_timeout=5,
    )


@pytest.mark.parametrize("role", list(TENANTS))
def test_real_login_identity_and_case_isolation(role, credentials):
    expected_id, expected_applicant = TENANTS[role]

    with connect(role, credentials) as conn:
        identity = conn.execute(
            "SELECT session_user, "
            "tenant_identity_lab.current_tenant_id()"
        ).fetchone()

        applicants = [
            row[0]
            for row in conn.execute(
                "SELECT applicant_id FROM tenant_identity_lab.cases"
            ).fetchall()
        ]

        assert identity == (role, __import__("uuid").UUID(expected_id))
        assert applicants == [expected_applicant]


@pytest.mark.parametrize("role", list(TENANTS))
def test_real_login_rejects_mutable_tenant_spoofing(role, credentials):
    expected_id, expected_applicant = TENANTS[role]
    other_role = next(r for r in TENANTS if r != role)
    other_id = TENANTS[other_role][0]

    with connect(role, credentials) as conn:
        conn.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (other_id,),
        )

        tenant_id = conn.execute(
            "SELECT tenant_identity_lab.current_tenant_id()"
        ).fetchone()[0]

        applicants = [
            row[0]
            for row in conn.execute(
                "SELECT applicant_id FROM tenant_identity_lab.cases"
            ).fetchall()
        ]

        assert str(tenant_id) == expected_id
        assert applicants == [expected_applicant]


def test_real_login_cannot_switch_roles(credentials):
    with connect("sprint22q_tenant_a", credentials) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SET ROLE sprint22q_tenant_b")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM tenant_identity_lab.login_tenants",
        (
            "UPDATE tenant_identity_lab.login_tenants "
            "SET tenant_id = "
            "'22222222-2222-4222-8222-222222222222' "
            "WHERE login_name = 'sprint22q_tenant_a'"
        ),
    ],
)
def test_real_login_cannot_access_mapping(sql, credentials):
    with connect("sprint22q_tenant_a", credentials) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)


@pytest.mark.parametrize("role", list(TENANTS))
def test_real_login_write_isolation(role, credentials):
    """Prove own-tenant writes work and cross-tenant writes are blocked."""
    import uuid

    own_id, _ = TENANTS[role]
    other_role = next(r for r in TENANTS if r != role)
    other_id, other_applicant = TENANTS[other_role]
    own_case_id = str(uuid.uuid4())

    with connect(role, credentials) as conn:
        try:
            # Own-tenant INSERT succeeds.
            conn.execute(
                """
                INSERT INTO tenant_identity_lab.cases
                    (tenant_id, id, applicant_id)
                VALUES (%s, %s, %s)
                """,
                (own_id, own_case_id, "fictional-write-test"),
            )

            # Cross-tenant INSERT must fail specifically due to RLS.
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege,
                match="row-level security policy",
            ):
                with conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO tenant_identity_lab.cases
                            (tenant_id, id, applicant_id)
                        VALUES (%s, %s, %s)
                        """,
                        (other_id, str(uuid.uuid4()), "forbidden-insert"),
                    )

            # Cross-tenant UPDATE must not affect any rows.
            updated = conn.execute(
                """
                UPDATE tenant_identity_lab.cases
                SET applicant_id = 'forbidden-update'
                WHERE tenant_id = %s
                RETURNING id
                """,
                (other_id,),
            ).fetchall()
            assert updated == []

            # Cross-tenant DELETE must not affect any rows.
            deleted = conn.execute(
                """
                DELETE FROM tenant_identity_lab.cases
                WHERE tenant_id = %s
                RETURNING id
                """,
                (other_id,),
            ).fetchall()
            assert deleted == []

            # Changing an own-tenant row to another tenant is rejected.
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege,
                match="row-level security policy",
            ):
                with conn.transaction():
                    conn.execute(
                        """
                        UPDATE tenant_identity_lab.cases
                        SET tenant_id = %s
                        WHERE id = %s
                        """,
                        (other_id, own_case_id),
                    )

            # Own-tenant UPDATE and DELETE still work.
            updated = conn.execute(
                """
                UPDATE tenant_identity_lab.cases
                SET applicant_id = 'fictional-updated'
                WHERE id = %s
                RETURNING applicant_id
                """,
                (own_case_id,),
            ).fetchone()
            assert updated == ("fictional-updated",)

            deleted = conn.execute(
                """
                DELETE FROM tenant_identity_lab.cases
                WHERE id = %s
                RETURNING id
                """,
                (own_case_id,),
            ).fetchone()
            assert str(deleted[0]) == own_case_id

        finally:
            # Roll back every change, including successful own-tenant writes.
            conn.rollback()


@pytest.mark.parametrize("role", list(TENANTS))
def test_real_login_pool_reuse_preserves_identity(role, credentials):
    """A reused connection retains its authenticated tenant boundary."""
    from psycopg_pool import ConnectionPool

    own_id, own_applicant = TENANTS[role]
    other_role = next(r for r in TENANTS if r != role)
    other_id, other_applicant = TENANTS[other_role]

    with ConnectionPool(
        conninfo=(
            "host=127.0.0.1 port=5433 "
            "dbname=immigration_rls_lab "
            f"user={role}"
        ),
        kwargs={
            "password": credentials[role],
            "connect_timeout": 5,
        },
        min_size=1,
        max_size=1,
        open=True,
    ) as pool:
        with pool.connection() as conn:
            first_pid = conn.execute(
                "SELECT pg_backend_pid()"
            ).fetchone()[0]

            conn.execute(
                "SELECT set_config('app.tenant_id', %s, true)",
                (other_id,),
            )

            assert str(conn.execute(
                "SELECT tenant_identity_lab.current_tenant_id()"
            ).fetchone()[0]) == own_id

        # The first transaction has completed.
        # The single physical connection is now reused.
        with pool.connection() as conn:
            second_pid = conn.execute(
                "SELECT pg_backend_pid()"
            ).fetchone()[0]

            identity = conn.execute(
                "SELECT session_user, "
                "tenant_identity_lab.current_tenant_id(), "
                "current_setting('app.tenant_id', true)"
            ).fetchone()

            applicants = [
                row[0]
                for row in conn.execute(
                    "SELECT applicant_id "
                    "FROM tenant_identity_lab.cases"
                ).fetchall()
            ]

            assert second_pid == first_pid
            assert identity[0] == role
            assert str(identity[1]) == own_id
            assert identity[2] in (None, "")
            assert applicants == [own_applicant]
            assert other_applicant not in applicants
