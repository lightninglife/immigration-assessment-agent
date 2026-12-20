"""Sprint 22B: professional onboarding security regression tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import security
from app.security import (
    connect,
    create_user,
    provision_tenant,
    require_identity,
)

client = TestClient(app)
PW = "fictional-onboarding-password-123"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22b.sqlite3"),
    )
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


def headers(username):
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": PW},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def test_user_creation_audit_identifies_administrator():
    admin_id = create_user(
        "firm_admin", PW, "admin", bootstrap=True
    )
    admin_headers = headers("firm_admin")

    response = client.post(
        "/v1/auth/users",
        headers=admin_headers,
        json={
            "username": "fictional_reviewer",
            "password": PW,
            "role": "reviewer",
        },
    )
    assert response.status_code == 201, response.text
    new_user_id = response.json()["id"]

    events = client.get(
        "/v1/auth/security-events",
        headers=admin_headers,
    )
    assert events.status_code == 200

    created = [
        event
        for event in events.json()["items"]
        if event["event_type"] == "user_created"
        and event["target_id"] == new_user_id
    ]

    assert len(created) == 1
    assert created[0]["actor_id"] == admin_id
    assert created[0]["details"] == "reviewer"
    assert PW not in str(created)


def test_onboarding_audit_events_are_tenant_isolated():
    create_user("firm_a_admin", PW, "admin", bootstrap=True)
    provision_tenant(
        "Fictional Firm B", "firm_b_admin", PW
    )

    a_headers = headers("firm_a_admin")
    b_headers = headers("firm_b_admin")

    response_a = client.post(
        "/v1/auth/users",
        headers=a_headers,
        json={
            "username": "firm_a_reviewer",
            "password": PW,
            "role": "reviewer",
        },
    )
    response_b = client.post(
        "/v1/auth/users",
        headers=b_headers,
        json={
            "username": "firm_b_reviewer",
            "password": PW,
            "role": "reviewer",
        },
    )

    assert response_a.status_code == 201, response_a.text
    assert response_b.status_code == 201, response_b.text

    a_events = client.get(
        "/v1/auth/security-events", headers=a_headers
    ).json()["items"]
    b_events = client.get(
        "/v1/auth/security-events", headers=b_headers
    ).json()["items"]

    a_targets = {
        event["target_id"]
        for event in a_events
        if event["event_type"] == "user_created"
    }
    b_targets = {
        event["target_id"]
        for event in b_events
        if event["event_type"] == "user_created"
    }

    assert response_a.json()["id"] in a_targets
    assert response_b.json()["id"] not in a_targets
    assert response_b.json()["id"] in b_targets
    assert response_a.json()["id"] not in b_targets


def test_audit_failure_rolls_back_user_creation(monkeypatch):
    create_user("firm_admin", PW, "admin", bootstrap=True)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated audit failure")

    monkeypatch.setattr(security, "security_event", fail_audit)

    with pytest.raises(
        RuntimeError, match="Simulated audit failure"
    ):
        create_user(
            "rollback_reviewer",
            PW,
            "reviewer",
            actor_id="fictional-admin-id",
        )

    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE username=?",
            ("rollback_reviewer",),
        ).fetchone()

    assert row is None
