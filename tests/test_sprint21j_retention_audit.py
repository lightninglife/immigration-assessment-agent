"""Sprint 21J: minimal, tenant-aware retention-preview access auditing."""

import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, provision_tenant, require_identity
from app.workspace import connection

client = TestClient(app)
PASSWORD = "fictional-test-password-123"
ENDPOINT = "/v1/workspace/retention-preview"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "retention_audit.sqlite3"),
    )
    previous = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def login(username):
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def audit_rows():
    with connection() as conn:
        return [
            dict(row)
            for row in conn.execute(
                """
                SELECT actor_id, event_type, target_id, details
                FROM security_events
                WHERE event_type='retention_preview_accessed'
                ORDER BY id
                """
            ).fetchall()
        ]


def test_successful_preview_creates_minimal_audit_event():
    admin_id = create_user(
        "audit_admin", PASSWORD, "admin", bootstrap=True
    )
    admin = login("audit_admin")

    response = client.get(
        ENDPOINT,
        headers=admin,
        params={"days": 365, "limit": 7, "offset": 2},
    )

    assert response.status_code == 200, response.text
    events = audit_rows()
    assert len(events) == 1

    event = events[0]
    assert event["actor_id"] == admin_id
    assert event["target_id"] is None

    details = json.loads(event["details"])
    assert details == {
        "days": 365,
        "limit": 7,
        "offset": 2,
        "candidate_count": 0,
    }


def test_audit_does_not_expose_applicant_data():
    create_user("audit_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("audit_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-private-21j-applicant",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    response = client.get(
        ENDPOINT,
        headers=admin,
        params={"days": 365},
    )
    assert response.status_code == 200, response.text

    serialized = json.dumps(audit_rows())
    assert "fictional-private-21j-applicant" not in serialized
    assert case_id not in serialized
    assert "profile_json" not in serialized


def test_unauthenticated_preview_creates_no_access_audit():
    response = client.get(ENDPOINT, params={"days": 365})
    assert response.status_code == 401
    assert audit_rows() == []


def test_non_admin_preview_creates_no_access_audit():
    create_user("audit_admin", PASSWORD, "admin", bootstrap=True)
    create_user("audit_reviewer", PASSWORD, "reviewer")
    reviewer = login("audit_reviewer")

    response = client.get(
        ENDPOINT,
        headers=reviewer,
        params={"days": 365},
    )

    assert response.status_code == 403
    assert audit_rows() == []


def test_invalid_query_creates_no_access_audit():
    create_user("audit_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("audit_admin")

    response = client.get(
        ENDPOINT,
        headers=admin,
        params={"days": 0},
    )

    assert response.status_code == 422
    assert audit_rows() == []


def test_audit_failure_prevents_successful_preview(monkeypatch):
    import app.workspace as workspace

    create_user("audit_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("audit_admin")

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated retention audit failure")

    monkeypatch.setattr(workspace, "security_event", fail_audit)

    with pytest.raises(
        RuntimeError,
        match="Simulated retention audit failure",
    ):
        client.get(
            ENDPOINT,
            headers=admin,
            params={"days": 365},
        )

    assert audit_rows() == []


def test_security_events_endpoint_exposes_only_own_tenant_events():
    provision_tenant("Fictional Tenant A", "tenant_a_admin", PASSWORD)
    provision_tenant("Fictional Tenant B", "tenant_b_admin", PASSWORD)

    admin_a = login("tenant_a_admin")
    admin_b = login("tenant_b_admin")

    assert client.get(
        ENDPOINT, headers=admin_a, params={"days": 365}
    ).status_code == 200

    assert client.get(
        ENDPOINT, headers=admin_b, params={"days": 730}
    ).status_code == 200

    events_a = client.get(
        "/v1/auth/security-events", headers=admin_a
    )
    events_b = client.get(
        "/v1/auth/security-events", headers=admin_b
    )

    assert events_a.status_code == 200
    assert events_b.status_code == 200

    previews_a = [
        e for e in events_a.json()["items"]
        if e["event_type"] == "retention_preview_accessed"
    ]
    previews_b = [
        e for e in events_b.json()["items"]
        if e["event_type"] == "retention_preview_accessed"
    ]

    assert len(previews_a) == 1
    assert len(previews_b) == 1
    assert json.loads(previews_a[0]["details"])["days"] == 365
    assert json.loads(previews_b[0]["details"])["days"] == 730
