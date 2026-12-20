"""Sprint 21B: assessment freshness indicators."""

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.security import require_identity


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "freshness.sqlite3"),
    )
    previous_override = app.dependency_overrides.get(require_identity)

    app.dependency_overrides[require_identity] = lambda: {
        "id": "fictional-admin",
        "username": "fictional-admin",
        "role": "admin",
    }

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous_override


def test_assessment_freshness_tracks_input_changes(client):
    base = "/v1/workspace/cases"
    profile = {
        "applicant_id": "fictional-freshness-001",
        "consent_to_process": True,
    }

    created = client.post(base, json={"profile": profile})
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    url = f"{base}/{case_id}"

    assessment = client.post(f"{url}/assessments")
    assert assessment.status_code == 201, assessment.text

    history = client.get(f"{url}/assessments")
    assert history.status_code == 200
    assert history.json()["items"][0]["freshness"] == "current"
    assert history.json()["items"][0]["current_case_version"] == 1

    changed = client.put(
        url,
        json={
            "profile": {**profile, "age": 30},
            "expected_version": 1,
        },
    )
    assert changed.status_code == 200, changed.text

    history = client.get(f"{url}/assessments")
    assert history.status_code == 200
    assert history.json()["items"][0]["freshness"] == "stale"
    assert history.json()["items"][0]["current_case_version"] == 2

    restored = client.put(
        url,
        json={
            "profile": profile,
            "expected_version": 2,
        },
    )
    assert restored.status_code == 200, restored.text

    history = client.get(f"{url}/assessments")
    assert history.status_code == 200
    assert history.json()["items"][0]["freshness"] == "current"
    assert history.json()["items"][0]["current_case_version"] == 3
