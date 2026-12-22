"""Sprint 24D: manager-backed assessment writes over HTTP.

Disposable PostgreSQL laboratory only. Fictional data only.
"""

import os
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace as workspace
from app.security import require_identity
from test_sprint23b_live_manager import manager


TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"
CASE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def identity(tenant_id=TENANT_A, role="admin", actor="fictional-admin-a"):
    return {
        "id": actor,
        "tenant_id": tenant_id,
        "role": role,
    }


def url(case_id=CASE_A):
    return f"/v1/postgres-pilot/cases/{case_id}/assessments"


def cleanup_assessment(assessment_id):
    """Remove only the assessment created by this test."""
    from uuid import UUID

    safe_id = str(UUID(assessment_id))
    sql = (
        "DELETE FROM tenant_app.assessments "
        f"WHERE id = '{safe_id}'::uuid "
        f"AND tenant_id = '{TENANT_A}'::uuid;"
    )
    subprocess.run(
        [
            "docker", "exec", "-i",
            "immigration-sprint23b-postgres",
            "psql", "-X", "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "immigration_lab",
        ],
        input=sql,
        text=True,
        capture_output=True,
        check=True,
    )


@pytest.fixture
def live_setup(monkeypatch, manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Disposable PostgreSQL lab disabled")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED", "1"
    )
    monkeypatch.setattr(
        workspace, "manager_provider", lambda: manager
    )

    def forbidden_adapter():
        raise AssertionError("Legacy adapter must not be used")

    monkeypatch.setattr(workspace, "adapter", forbidden_adapter)

    previous = dict(app.dependency_overrides)
    try:
        yield manager
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_manager_http_assessment_write_and_isolation(live_setup):
    app.dependency_overrides[require_identity] = lambda: identity()

    assessment_id = None

    try:
        with TestClient(app) as client:
            response = client.post(url())

        assert response.status_code == 201, response.text

        payload = response.json()
        assessment_id = payload["id"]

        assert payload["case_id"] == CASE_A
        assert payload["case_version"] == 1
        assert "assessment" in payload
        assert "input_sha256" in payload

        with live_setup.tenant_transaction(TENANT_A) as conn:
            own_row = conn.execute(
                """
                SELECT id, case_id, result_json
                FROM tenant_app.assessments
                WHERE id = %s
                """,
                (assessment_id,),
            ).fetchone()

        assert own_row is not None
        assert str(own_row[1]) == CASE_A
        assert own_row[2]["input_sha256"] == payload["input_sha256"]

        with live_setup.tenant_transaction(TENANT_B) as conn:
            other_row = conn.execute(
                """
                SELECT id
                FROM tenant_app.assessments
                WHERE id = %s
                """,
                (assessment_id,),
            ).fetchone()

        assert other_row is None

    finally:
        if assessment_id is not None:
            cleanup_assessment(assessment_id)


@pytest.mark.parametrize("role", ["viewer", "applicant"])
def test_unauthorized_roles_cannot_create_assessments(
    live_setup, role
):
    app.dependency_overrides[require_identity] = (
        lambda: identity(role=role)
    )

    with TestClient(app) as client:
        response = client.post(url())

    assert response.status_code == 403, response.text


def test_reviewer_cannot_write_unowned_case(live_setup):
    app.dependency_overrides[require_identity] = (
        lambda: identity(
            role="reviewer",
            actor="fictional-non-owner",
        )
    )

    with TestClient(app) as client:
        response = client.post(url())

    assert response.status_code == 404, response.text


def test_cross_tenant_write_returns_404(live_setup):
    app.dependency_overrides[require_identity] = (
        lambda: identity(
            tenant_id=TENANT_B,
            actor="fictional-admin-b",
        )
    )

    with TestClient(app) as client:
        response = client.post(url(CASE_A))

    assert response.status_code == 404, response.text


def test_unknown_tenant_fails_closed(live_setup):
    app.dependency_overrides[require_identity] = (
        lambda: identity(
            tenant_id="33333333-3333-4333-8333-333333333333",
            actor="fictional-unknown-admin",
        )
    )

    with TestClient(
        app, raise_server_exceptions=False
    ) as client:
        response = client.post(url())

    assert response.status_code == 500
    assert "Unknown tenant" not in response.text


def test_manager_failure_never_uses_legacy(live_setup, monkeypatch):
    def unavailable():
        raise RuntimeError("Fictional manager unavailable")

    monkeypatch.setattr(
        workspace, "manager_provider", unavailable
    )

    app.dependency_overrides[require_identity] = (
        lambda: identity()
    )

    with TestClient(app) as client:
        with pytest.raises(
            RuntimeError,
            match="Fictional manager unavailable",
        ):
            client.post(url())


@pytest.mark.parametrize(
    ("database_message", "expected_detail"),
    [
        (
            "Stale case version",
            "Stale version: refresh case before updating",
        ),
        (
            "Assessment inputs are stale",
            "Assessment inputs changed: refresh case",
        ),
        (
            "Consent is not active",
            "Consent is not active",
        ),
    ],
)
def test_http_database_conflicts_return_409(
    live_setup, monkeypatch, database_message, expected_detail
):
    from types import SimpleNamespace

    class SimulatedDatabaseConflict(Exception):
        sqlstate = "P0001"

        def __init__(self):
            self.diag = SimpleNamespace(
                message_primary=database_message
            )
            super().__init__(database_message)

    original = workspace._persist_manager_assessment

    def simulated_conflict(conn, case, assessment_id, snapshot):
        class ConflictConnection:
            def execute(self, *_args, **_kwargs):
                raise SimulatedDatabaseConflict()

        return original(
            ConflictConnection(),
            case,
            assessment_id,
            snapshot,
        )

    monkeypatch.setattr(
        workspace,
        "_persist_manager_assessment",
        simulated_conflict,
    )

    app.dependency_overrides[require_identity] = (
        lambda: identity()
    )

    with TestClient(app) as client:
        response = client.post(url())

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == expected_detail
