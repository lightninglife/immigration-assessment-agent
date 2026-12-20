"""Sprint 21D: case deletion security regression tests.

Fictional applicant records only.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, provision_tenant, require_identity

client = TestClient(app)
PASSWORD = "fictional-test-password-123"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "privacy.sqlite3"),
    )
    previous_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)


def login(username):
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def test_cross_tenant_admin_cannot_delete_case():
    create_user("firm_a_admin", PASSWORD, "admin", bootstrap=True)
    provision_tenant("Fictional Firm B", "firm_b_admin", PASSWORD)

    admin_a = login("firm_a_admin")
    admin_b = login("firm_b_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin_a,
        json={
            "profile": {
                "applicant_id": "fictional-applicant-21d",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    response = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin_b,
        params={"confirm": "DELETE"},
    )

    assert response.status_code == 404
    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin_a,
    ).status_code == 200


def test_reviewer_cannot_delete_owned_case():
    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    create_user("firm_reviewer", PASSWORD, "reviewer")

    reviewer = login("firm_reviewer")

    created = client.post(
        "/v1/workspace/cases",
        headers=reviewer,
        json={
            "profile": {
                "applicant_id": "fictional-reviewer-case",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    response = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=reviewer,
        params={"confirm": "DELETE"},
    )

    assert response.status_code == 403
    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=reviewer,
    ).status_code == 200


def test_admin_must_explicitly_confirm_deletion():
    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("firm_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-confirmation-case",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    for params in ({}, {"confirm": "NO"}):
        response = client.delete(
            f"/v1/workspace/cases/{case_id}",
            headers=admin,
            params=params,
        )
        assert response.status_code == 422

    assert client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    ).status_code == 200


def test_confirmed_deletion_removes_related_records_and_preserves_minimal_audit():
    from app.workspace import connection

    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    create_user("firm_reviewer", PASSWORD, "reviewer")
    admin = login("firm_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-delete-me-21d",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    assessment = client.post(
        f"/v1/workspace/cases/{case_id}/assessments",
        headers=admin,
    )
    assert assessment.status_code == 201, assessment.text

    evidence = client.post(
        f"/v1/workspace/cases/{case_id}/evidence",
        headers=admin,
        json={"label": "Fictional language evidence"},
    )
    assert evidence.status_code == 201, evidence.text

    with connection() as conn:
        reviewer_id = conn.execute(
            "SELECT id FROM users WHERE username=?",
            ("firm_reviewer",),
        ).fetchone()["id"]

    grant = client.post(
        f"/v1/workspace/cases/{case_id}/grants",
        headers=admin,
        json={"user_id": reviewer_id},
    )
    assert grant.status_code == 201, grant.text

    deleted = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
        params={"confirm": "DELETE"},
    )
    assert deleted.status_code == 200, deleted.text

    with connection() as conn:
        for table in (
            "cases",
            "assessments",
            "evidence",
            "documents",
            "events",
            "case_grants",
        ):
            column = "id" if table == "cases" else "case_id"
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column}=?",
                (case_id,),
            ).fetchone()[0]
            assert count == 0, table

        audit = conn.execute(
            """
            SELECT actor_id, event_type, target_id, details
            FROM security_events
            WHERE event_type='case_deleted' AND target_id=?
            """,
            (case_id,),
        ).fetchall()

        assert len(audit) == 1
        assert audit[0]["event_type"] == "case_deleted"
        assert "fictional-delete-me-21d" not in str(dict(audit[0]))
        assert "Fictional language evidence" not in str(dict(audit[0]))


def test_deletion_audit_failure_rolls_back_case_and_children(monkeypatch):
    import app.workspace as workspace
    from app.workspace import connection

    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("firm_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-rollback-21d",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    with connection() as conn:
        before = conn.execute(
            "SELECT COUNT(*) FROM events WHERE case_id=?",
            (case_id,),
        ).fetchone()[0]

    def fail_security_audit(*args, **kwargs):
        raise RuntimeError("Simulated audit failure")

    monkeypatch.setattr(workspace, "security_event", fail_security_audit)

    with pytest.raises(RuntimeError, match="Simulated audit failure"):
        client.delete(
            f"/v1/workspace/cases/{case_id}",
            headers=admin,
            params={"confirm": "DELETE"},
        )

    with connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM cases WHERE id=?",
            (case_id,),
        ).fetchone()[0] == 1

        assert conn.execute(
            "SELECT COUNT(*) FROM events WHERE case_id=?",
            (case_id,),
        ).fetchone()[0] == before

        assert conn.execute(
            """
            SELECT COUNT(*) FROM security_events
            WHERE event_type='case_deleted' AND target_id=?
            """,
            (case_id,),
        ).fetchone()[0] == 0


def test_repeated_deletion_returns_404():
    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("firm_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-repeat-delete",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    url = f"/v1/workspace/cases/{case_id}"
    params = {"confirm": "DELETE"}

    first = client.delete(url, headers=admin, params=params)
    assert first.status_code == 200, first.text

    second = client.delete(url, headers=admin, params=params)
    assert second.status_code == 404

    assert client.get(url, headers=admin).status_code == 404


def test_deletion_removes_document_metadata():
    from app.workspace import connection

    create_user("firm_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("firm_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-document-delete",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    document = client.post(
        f"/v1/workspace/cases/{case_id}/documents",
        headers=admin,
        json={
            "document_type": "language_test",
            "title": "Fictional IELTS Report",
            "status": "requested",
        },
    )
    assert document.status_code == 201, document.text
    document_id = document.json()["id"]

    with connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM documents WHERE id=? AND case_id=?",
            (document_id, case_id),
        ).fetchone()[0] == 1

    deleted = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
        params={"confirm": "DELETE"},
    )
    assert deleted.status_code == 200, deleted.text

    with connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM documents WHERE id=?",
            (document_id,),
        ).fetchone()[0] == 0

        assert conn.execute(
            "SELECT COUNT(*) FROM events WHERE case_id=?",
            (case_id,),
        ).fetchone()[0] == 0
