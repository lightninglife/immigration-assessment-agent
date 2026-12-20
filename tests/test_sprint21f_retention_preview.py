"""Sprint 21F: tenant-aware retention preview security tests."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, require_identity
from app.workspace import connection

client = TestClient(app)
PASSWORD = "fictional-test-password-123"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "retention_preview.sqlite3"),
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


def test_admin_can_preview_inactive_cases_without_applicant_data():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    headers = login("preview_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=headers,
        json={
            "profile": {
                "applicant_id": "fictional-private-applicant",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (old_timestamp, case_id),
        )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=headers,
        params={"days": 365},
    )

    assert response.status_code == 200, response.text
    report = response.json()

    assert report["threshold_days"] == 365
    assert report["candidate_count"] == 1
    assert report["candidates"][0]["case_id"] == case_id
    assert "fictional-private-applicant" not in response.text
    assert "profile_json" not in response.text


def create_case(headers, applicant_id):
    response = client.post(
        "/v1/workspace/cases",
        headers=headers,
        json={
            "profile": {
                "applicant_id": applicant_id,
                "consent_to_process": True,
            }
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def age_case(case_id, days=400):
    timestamp = (
        datetime.now(timezone.utc) - timedelta(days=days)
    ).isoformat()
    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (timestamp, case_id),
        )


def test_retention_preview_requires_authentication():
    response = client.get(
        "/v1/workspace/retention-preview",
        params={"days": 365},
    )
    assert response.status_code == 401


def test_reviewer_cannot_access_retention_preview():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    create_user("preview_reviewer", PASSWORD, "reviewer")

    reviewer = login("preview_reviewer")
    response = client.get(
        "/v1/workspace/retention-preview",
        headers=reviewer,
        params={"days": 365},
    )
    assert response.status_code == 403


def test_retention_preview_isolates_tenants():
    from app.security import provision_tenant

    create_user("firm_a_admin", PASSWORD, "admin", bootstrap=True)
    provision_tenant("Fictional Firm B", "firm_b_admin", PASSWORD)

    admin_a = login("firm_a_admin")
    admin_b = login("firm_b_admin")

    case_a = create_case(admin_a, "fictional-firm-a-applicant")
    case_b = create_case(admin_b, "fictional-firm-b-applicant")

    age_case(case_a)
    age_case(case_b)

    response_a = client.get(
        "/v1/workspace/retention-preview",
        headers=admin_a,
        params={"days": 365},
    )
    response_b = client.get(
        "/v1/workspace/retention-preview",
        headers=admin_b,
        params={"days": 365},
    )

    assert response_a.status_code == 200, response_a.text
    assert response_b.status_code == 200, response_b.text

    assert [
        item["case_id"]
        for item in response_a.json()["candidates"]
    ] == [case_a]

    assert [
        item["case_id"]
        for item in response_b.json()["candidates"]
    ] == [case_b]

    assert case_b not in response_a.text
    assert case_a not in response_b.text
    assert "fictional-firm-a-applicant" not in response_a.text
    assert "fictional-firm-b-applicant" not in response_b.text


@pytest.mark.parametrize("days", ["0", "-1", "36501", "abc"])
def test_retention_preview_rejects_invalid_thresholds(days):
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("preview_admin")

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": days},
    )
    assert response.status_code == 422


def test_recent_cases_are_excluded():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("preview_admin")

    old_case = create_case(admin, "fictional-old-case")
    recent_case = create_case(admin, "fictional-recent-case")

    age_case(old_case, 400)
    age_case(recent_case, 30)

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )

    assert response.status_code == 200, response.text
    assert response.json()["candidate_count"] == 1
    assert [
        item["case_id"]
        for item in response.json()["candidates"]
    ] == [old_case]
    assert recent_case not in response.text


def test_timezone_offset_is_normalized_to_utc():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("preview_admin")
    case_id = create_case(admin, "fictional-timezone-case")

    timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).astimezone(timezone(timedelta(hours=5))).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (timestamp, case_id),
        )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )

    assert response.status_code == 200, response.text
    candidate = response.json()["candidates"][0]
    assert candidate["case_id"] == case_id
    assert candidate["updated_at"].endswith("+00:00")


def test_preview_does_not_modify_cases_or_create_deletion_audit():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("preview_admin")
    case_id = create_case(admin, "fictional-read-only-case")
    age_case(case_id)

    with connection() as conn:
        before = tuple(
            conn.execute(
                "SELECT * FROM cases WHERE id=?",
                (case_id,),
            ).fetchone()
        )
        audits_before = conn.execute(
            "SELECT COUNT(*) FROM security_events "
            "WHERE event_type='case_deleted'"
        ).fetchone()[0]

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )
    assert response.status_code == 200, response.text

    with connection() as conn:
        after = tuple(
            conn.execute(
                "SELECT * FROM cases WHERE id=?",
                (case_id,),
            ).fetchone()
        )
        audits_after = conn.execute(
            "SELECT COUNT(*) FROM security_events "
            "WHERE event_type='case_deleted'"
        ).fetchone()[0]

    assert after == before
    assert audits_after == audits_before


def test_malformed_timestamp_fails_without_exposing_case_data():
    create_user("preview_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("preview_admin")
    case_id = create_case(admin, "fictional-malformed-case")

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("not-a-timestamp", case_id),
        )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )

    assert response.status_code == 500
    assert "fictional-malformed-case" not in response.text
    assert case_id not in response.text
