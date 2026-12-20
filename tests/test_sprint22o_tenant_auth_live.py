"""Sprint 22O: real authentication to PostgreSQL tenant boundary.

Opt-in live PostgreSQL test using fictional records only.
"""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import provision_tenant, require_identity
from tests.test_postgres_reviews_live_http import (
    cleanup_review_fixture,
    run_admin_sql,
)


@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_authenticated_tenant_cannot_override_postgres_context(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22o_auth.sqlite3"),
    )

    previous_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)

    tenants = []
    password = "fictional-sprint22o-password-123"

    try:
        tenant_a, _ = provision_tenant(
            "Sprint 22O Fictional Firm A",
            "sprint22o_admin_a",
            password,
        )
        tenant_b, _ = provision_tenant(
            "Sprint 22O Fictional Firm B",
            "sprint22o_admin_b",
            password,
        )

        tenants.extend([tenant_a, tenant_b])

        case_a = str(uuid4())
        case_b = str(uuid4())

        for tenant, case_id, applicant in (
            (tenant_a, case_a, "fictional-applicant-a"),
            (tenant_b, case_b, "fictional-applicant-b"),
        ):
            run_admin_sql(f"""
                BEGIN;
                INSERT INTO tenant_app.tenants (id, name)
                VALUES ('{tenant}', 'Sprint 22O Fictional Firm');

                INSERT INTO tenant_app.cases (
                    tenant_id, id, applicant_id, profile_json
                )
                VALUES (
                    '{tenant}', '{case_id}', '{applicant}',
                    '{{"applicant_id":"{applicant}","consent_to_process":true}}'::jsonb
                );
                COMMIT;
            """)

        client = TestClient(app)

        def authenticate(username):
            response = client.post(
                "/v1/auth/login",
                json={"username": username, "password": password},
            )
            assert response.status_code == 200, response.text
            return {
                "Authorization":
                    "Bearer " + response.json()["access_token"]
            }

        headers_a = authenticate("sprint22o_admin_a")
        headers_b = authenticate("sprint22o_admin_b")

        assert client.get(
            "/v1/auth/me", headers=headers_a
        ).json()["tenant_id"] == tenant_a

        assert client.get(
            "/v1/auth/me", headers=headers_b
        ).json()["tenant_id"] == tenant_b

        endpoint = "/v1/postgres-pilot/cases"

        response_a = client.get(endpoint, headers=headers_a)
        response_b = client.get(endpoint, headers=headers_b)

        assert response_a.status_code == 200, response_a.text
        assert response_b.status_code == 200, response_b.text

        ids_a = {item["id"] for item in response_a.json()["items"]}
        ids_b = {item["id"] for item in response_b.json()["items"]}

        assert case_a in ids_a
        assert case_b not in ids_a
        assert case_b in ids_b
        assert case_a not in ids_b

        forged_headers = {
            **headers_a,
            "X-Tenant-ID": tenant_b,
        }

        forged = client.get(
            endpoint,
            params={"tenant_id": tenant_b},
            headers=forged_headers,
        )

        assert forged.status_code == 200, forged.text

        forged_ids = {
            item["id"] for item in forged.json()["items"]
        }

        assert case_a in forged_ids
        assert case_b not in forged_ids

        cross_tenant = client.get(
            f"{endpoint}/{case_b}",
            headers=forged_headers,
            params={"tenant_id": tenant_b},
        )

        assert cross_tenant.status_code == 404

        # Revoking the authenticated session must also revoke
        # access to the PostgreSQL pilot.
        logout = client.post(
            "/v1/auth/logout",
            headers=headers_a,
        )
        assert logout.status_code == 200, logout.text

        revoked = client.get(
            endpoint,
            headers=headers_a,
        )
        assert revoked.status_code == 401, revoked.text

        # Revoking Firm A must not invalidate Firm B's session.
        still_active = client.get(
            endpoint,
            headers=headers_b,
        )
        assert still_active.status_code == 200, still_active.text
        assert case_b in {
            item["id"] for item in still_active.json()["items"]
        }

        # Disabling Firm B's account must invalidate its session
        # before any further PostgreSQL access is permitted.
        from app.security import connect

        with connect() as conn:
            conn.execute(
                "UPDATE users SET active=0 WHERE username=?",
                ("sprint22o_admin_b",),
            )
            conn.commit()

        disabled = client.get(
            endpoint,
            headers=headers_b,
        )
        assert disabled.status_code == 401, disabled.text

    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)

        for tenant in reversed(tenants):
            cleanup_review_fixture(tenant)
