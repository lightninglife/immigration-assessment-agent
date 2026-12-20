"""Sprint 21K: retention security and readiness integration tests.

All applicant records in this module are fictional.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.operations import retention_report
from app.security import create_user, require_identity
from app.workspace import connection

client = TestClient(app)
PASSWORD = "fictional-test-password-123"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "retention_readiness.sqlite3"),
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


def test_offline_report_matches_tenant_preview_without_modifying_cases(
    tmp_path,
):
    create_user("readiness_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("readiness_admin")

    old_case = create_case(admin, "fictional-21k-old")
    recent_case = create_case(admin, "fictional-21k-recent")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (old_timestamp, old_case),
        )
        before = [
            tuple(row)
            for row in conn.execute(
                "SELECT id, applicant_id, profile_json, updated_at "
                "FROM cases ORDER BY id"
            )
        ]

    preview_response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()

    report = retention_report(
        days=365,
        db=tmp_path / "retention_readiness.sqlite3",
        as_of=datetime.fromisoformat(preview["as_of"]),
    )

    assert preview["candidate_count"] == 1
    assert report["candidate_count"] == 1
    assert preview["candidates"] == report["candidates"]
    assert preview["candidates"][0]["case_id"] == old_case
    assert recent_case not in {
        item["case_id"] for item in preview["candidates"]
    }

    with connection() as conn:
        after = [
            tuple(row)
            for row in conn.execute(
                "SELECT id, applicant_id, profile_json, updated_at "
                "FROM cases ORDER BY id"
            )
        ]

    assert after == before


def test_tenant_previews_are_isolated_while_offline_report_is_global(
    tmp_path,
):
    from app.security import provision_tenant

    provision_tenant("Fictional Firm A", "readiness_a", PASSWORD)
    provision_tenant("Fictional Firm B", "readiness_b", PASSWORD)

    admin_a = login("readiness_a")
    admin_b = login("readiness_b")

    case_a = create_case(admin_a, "fictional-21k-tenant-a")
    case_b = create_case(admin_b, "fictional-21k-tenant-b")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id IN (?, ?)",
            (old_timestamp, case_a, case_b),
        )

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

    preview_a = response_a.json()
    preview_b = response_b.json()

    assert preview_a["candidate_count"] == 1
    assert preview_b["candidate_count"] == 1
    assert [item["case_id"] for item in preview_a["candidates"]] == [
        case_a
    ]
    assert [item["case_id"] for item in preview_b["candidates"]] == [
        case_b
    ]

    report = retention_report(
        days=365,
        db=tmp_path / "retention_readiness.sqlite3",
        as_of=datetime.fromisoformat(preview_b["as_of"]),
    )
    assert report["candidate_count"] == 2
    assert {item["case_id"] for item in report["candidates"]} == {
        case_a,
        case_b,
    }


def test_preview_and_confirmed_deletion_have_distinct_audit_events():
    create_user("readiness_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("readiness_admin")
    case_id = create_case(admin, "fictional-21k-delete")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (old_timestamp, case_id),
        )

    preview = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["candidate_count"] == 1

    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    ).status_code == 200

    unconfirmed = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    )
    assert unconfirmed.status_code == 422

    confirmed = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
        params={"confirm": "DELETE"},
    )
    assert confirmed.status_code == 200, confirmed.text

    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    ).status_code == 404

    with connection() as conn:
        events = [
            dict(row)
            for row in conn.execute(
                """
                SELECT event_type, target_id, details
                FROM security_events
                WHERE event_type IN (
                    'retention_preview_accessed',
                    'case_deleted'
                )
                ORDER BY id
                """
            )
        ]

    assert len(events) == 2
    assert events[0]["event_type"] == "retention_preview_accessed"
    assert events[0]["target_id"] is None
    assert events[1]["event_type"] == "case_deleted"
    assert events[1]["target_id"] == case_id


def test_invalid_timestamp_prevents_preview_and_access_audit():
    create_user("readiness_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("readiness_admin")
    case_id = create_case(admin, "fictional-21k-invalid-time")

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

    with connection() as conn:
        assert conn.execute(
            """
            SELECT COUNT(*)
            FROM security_events
            WHERE event_type='retention_preview_accessed'
            """
        ).fetchone()[0] == 0

        assert conn.execute(
            "SELECT COUNT(*) FROM cases WHERE id=?",
            (case_id,),
        ).fetchone()[0] == 1


def test_deletion_audit_failure_rolls_back_case_deletion(monkeypatch):
    import app.workspace as workspace

    create_user("readiness_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("readiness_admin")
    case_id = create_case(admin, "fictional-21k-rollback")

    original_security_event = workspace.security_event

    def fail_deletion_audit(conn, kind, actor=None, target=None, details=""):
        if kind == "case_deleted":
            raise RuntimeError("Simulated deletion audit failure")
        return original_security_event(conn, kind, actor, target, details)

    monkeypatch.setattr(
        workspace,
        "security_event",
        fail_deletion_audit,
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated deletion audit failure",
    ):
        client.delete(
            f"/v1/workspace/cases/{case_id}",
            headers=admin,
            params={"confirm": "DELETE"},
        )

    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    ).status_code == 200

    with connection() as conn:
        assert conn.execute(
            """
            SELECT COUNT(*)
            FROM security_events
            WHERE event_type='case_deleted'
              AND target_id=?
            """,
            (case_id,),
        ).fetchone()[0] == 0
