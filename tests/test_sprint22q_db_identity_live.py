"""Sprint 22Q: database-enforced tenant identity laboratory tests.

Fictional records only. Opt-in PostgreSQL integration tests.
Uses administrator-created session identities, not actual tenant logins.
"""

import os
import subprocess

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)

CONTAINER = "immigration-assessment-agent-postgres-rls-1"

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


def run_sql(sql, *, expect_error=False):
    result = subprocess.run(
        [
            "docker", "exec", "-i", CONTAINER,
            "psql", "-X", "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "immigration_rls_lab",
            "-t", "-A",
        ],
        input=sql,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    if expect_error:
        assert result.returncode != 0, result.stdout
        assert "permission denied" in result.stderr.lower(), (
            result.stderr
        )
    else:
        assert result.returncode == 0, result.stderr

    return result.stdout.strip()


@pytest.mark.parametrize(
    "role,other_role",
    [
        ("sprint22q_tenant_a", "sprint22q_tenant_b"),
        ("sprint22q_tenant_b", "sprint22q_tenant_a"),
    ],
)
def test_tenant_context_spoofing_is_ineffective(role, other_role):
    own_id, own_applicant = TENANTS[role]
    other_id, other_applicant = TENANTS[other_role]

    output = run_sql(f"""
        BEGIN;
        SET LOCAL SESSION AUTHORIZATION {role};

        SELECT 'before:' || tenant_identity_lab.current_tenant_id();

        SELECT 'case:' || applicant_id
        FROM tenant_identity_lab.cases;

        SELECT set_config('app.tenant_id', '{other_id}', true);

        SELECT 'after:' || tenant_identity_lab.current_tenant_id();

        SELECT 'case:' || applicant_id
        FROM tenant_identity_lab.cases;

        ROLLBACK;
    """)

    lines = output.splitlines()

    assert f"before:{own_id}" in lines
    assert f"after:{own_id}" in lines
    assert lines.count(f"case:{own_applicant}") == 2
    assert f"case:{other_applicant}" not in lines


def test_tenant_cannot_assume_other_tenant_role():
    run_sql("""
        SET SESSION AUTHORIZATION sprint22q_tenant_a;
        SET ROLE sprint22q_tenant_b;
    """, expect_error=True)


@pytest.mark.parametrize(
    "attack",
    [
        "SELECT * FROM tenant_identity_lab.login_tenants;",
        (
            "UPDATE tenant_identity_lab.login_tenants "
            "SET tenant_id = "
            "'22222222-2222-4222-8222-222222222222' "
            "WHERE login_name = 'sprint22q_tenant_a';"
        ),
    ],
)
def test_tenant_cannot_access_protected_mapping(attack):
    run_sql(f"""
        SET SESSION AUTHORIZATION sprint22q_tenant_a;
        {attack}
    """, expect_error=True)
