"""Sprint 21C: assessment persistence reliability.

Uses fictional applicant data and an isolated SQLite database.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import require_identity
from app import workspace


ADMIN = {
    "id": "test-admin",
    "username": "test",
    "role": "admin",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint21c.sqlite3"),
    )

    previous_override = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: ADMIN

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous_override


def test_audit_failure_rolls_back_assessment_snapshot(client, monkeypatch):
    created = client.post(
        "/v1/workspace/cases",
        json={
            "profile": {
                "applicant_id": "fictional-sprint21c",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text

    case_id = created.json()["id"]
    assessment_path = f"/v1/workspace/cases/{case_id}/assessments"

    original_event = workspace.event

    def fail_assessment_audit(conn, event_case_id, kind, details):
        if kind == "assessment_created":
            raise RuntimeError("Simulated assessment audit failure")
        return original_event(conn, event_case_id, kind, details)

    monkeypatch.setattr(workspace, "event", fail_assessment_audit)

    with pytest.raises(
        RuntimeError,
        match="Simulated assessment audit failure",
    ):
        client.post(assessment_path)

    history = client.get(assessment_path)
    assert history.status_code == 200, history.text
    assert history.json()["items"] == []

    audit = client.get(f"/v1/workspace/cases/{case_id}/audit")
    assert audit.status_code == 200, audit.text

    event_types = [
        item["event_type"]
        for item in audit.json()["items"]
    ]
    assert event_types == ["case_created"]


def test_postgres_failure_after_insert_rolls_back(monkeypatch):
    """A failure after INSERT must not leave a committed snapshot."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from app import postgres_workspace
    from test_postgres_assessments import (
        ADMIN_A,
        CASE_ID,
        TENANT_A,
        FakeAdapter,
        add_case,
    )

    fake = FakeAdapter()
    add_case(fake, TENANT_A, {}, {})

    original_transaction = fake.tenant_transaction

    @contextmanager
    def fail_after_insert(tenant):
        with original_transaction(tenant) as conn:
            yield conn
            assert conn.assessments, "Expected INSERT before failure"
            raise RuntimeError("Simulated post-insert transaction failure")

    fake.tenant_transaction = fail_after_insert

    monkeypatch.setattr(postgres_workspace, "adapter", lambda: fake)

    monkeypatch.setattr(
        postgres_workspace.ApplicantProfile,
        "model_validate",
        lambda value: SimpleNamespace(
            model_dump=lambda mode: {"applicant_id": "fictional"}
        ),
    )
    monkeypatch.setattr(
        postgres_workspace.FSWDetails,
        "model_validate",
        lambda value: SimpleNamespace(model_dump=lambda mode: {}),
    )
    monkeypatch.setattr(
        postgres_workspace,
        "require_consent",
        lambda profile: None,
    )
    monkeypatch.setattr(
        postgres_workspace,
        "UnifiedRequest",
        lambda profile, fsw: SimpleNamespace(
            profile=profile,
            fsw=fsw,
        ),
    )
    monkeypatch.setattr(
        postgres_workspace,
        "assess_all",
        lambda request: SimpleNamespace(
            ruleset="test-ruleset",
            model_dump=lambda mode: {
                "audit": {},
                "programs": {},
                "overall_status": "review_required",
            },
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated post-insert transaction failure",
    ):
        postgres_workspace.create_postgres_assessment(
            CASE_ID,
            identity=ADMIN_A,
        )

    assert fake.conn.assessments == {}
    assert fake.conn.tenant is None


def test_assessment_engine_failure_leaves_no_snapshot(client, monkeypatch):
    """An assessment-engine exception must not create a success record."""
    created = client.post(
        "/v1/workspace/cases",
        json={
            "profile": {
                "applicant_id": "fictional-engine-failure",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text

    case_id = created.json()["id"]
    assessment_path = f"/v1/workspace/cases/{case_id}/assessments"

    def fail_engine(request):
        raise RuntimeError("Simulated assessment engine failure")

    monkeypatch.setattr(workspace, "assess_all", fail_engine)

    with pytest.raises(
        RuntimeError,
        match="Simulated assessment engine failure",
    ):
        client.post(assessment_path)

    history = client.get(assessment_path)
    assert history.status_code == 200, history.text
    assert history.json()["items"] == []

    audit = client.get(f"/v1/workspace/cases/{case_id}/audit")
    assert audit.status_code == 200, audit.text

    assert [
        item["event_type"]
        for item in audit.json()["items"]
    ] == ["case_created"]
