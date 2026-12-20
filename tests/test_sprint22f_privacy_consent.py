"""Sprint 22F: privacy and consent security regressions.

Fictional applicant records only.
"""
from app.workspace import connection
from tests.test_sprint21d_privacy import (
    PASSWORD,
    client,
    create_user,
    isolated_database,  # noqa: F401 - reuse isolated test fixture
    login,
)


def test_deleting_case_removes_professional_reviews():
    create_user("privacy_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("privacy_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-privacy-review",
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
    assessment_id = assessment.json()["id"]

    review = client.post(
        f"/v1/workspace/cases/{case_id}/assessments/{assessment_id}/reviews",
        headers=admin,
        json={"reviewer_notes": "Fictional professional review."},
    )
    assert review.status_code == 201, review.text
    review_id = review.json()["id"]

    deleted = client.delete(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
        params={"confirm": "DELETE"},
    )
    assert deleted.status_code == 200, deleted.text

    with connection() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM assessment_reviews WHERE id=?",
            (review_id,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM assessments WHERE id=?",
            (assessment_id,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM cases WHERE id=?",
            (case_id,),
        ).fetchone()[0] == 0

        audit = conn.execute(
            """
            SELECT COUNT(*) FROM security_events
            WHERE event_type='case_deleted' AND target_id=?
            """,
            (case_id,),
        ).fetchone()[0]
        assert audit == 1


def test_review_deletion_rolls_back_when_audit_fails(monkeypatch):
    import pytest
    import app.workspace as workspace

    create_user("rollback_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("rollback_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-review-rollback",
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
    assessment_id = assessment.json()["id"]

    review = client.post(
        f"/v1/workspace/cases/{case_id}/assessments/{assessment_id}/reviews",
        headers=admin,
        json={"reviewer_notes": "Fictional rollback test."},
    )
    assert review.status_code == 201, review.text
    review_id = review.json()["id"]

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated deletion audit failure")

    monkeypatch.setattr(workspace, "security_event", fail_audit)

    with pytest.raises(RuntimeError, match="Simulated deletion audit failure"):
        client.delete(
            f"/v1/workspace/cases/{case_id}",
            headers=admin,
            params={"confirm": "DELETE"},
        )

    with connection() as conn:
        for table, record_id in (
            ("cases", case_id),
            ("assessments", assessment_id),
            ("assessment_reviews", review_id),
        ):
            assert conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE id=?",
                (record_id,),
            ).fetchone()[0] == 1, table

        assert conn.execute(
            """
            SELECT COUNT(*) FROM security_events
            WHERE event_type='case_deleted' AND target_id=?
            """,
            (case_id,),
        ).fetchone()[0] == 0


def test_consent_withdrawal_blocks_future_assessments():
    create_user("consent_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("consent_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-consent-withdrawal",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    withdrawn = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=admin,
        json={"expected_version": 1},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    case = client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    )
    assert case.status_code == 200
    assert case.json()["profile"]["consent_to_process"] is False
    assert case.json()["version"] == 2

    assessment = client.post(
        f"/v1/workspace/cases/{case_id}/assessments",
        headers=admin,
    )
    assert assessment.status_code == 422


def test_ordinary_update_cannot_reactivate_withdrawn_consent():
    create_user("reactivation_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("reactivation_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-reactivation",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    withdrawn = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=admin,
        json={"expected_version": 1},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    updated = client.put(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-reactivation",
                "consent_to_process": True,
            },
            "expected_version": 2,
        },
    )

    assert updated.status_code == 409, updated.text

    case = client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    )
    assert case.status_code == 200
    assert case.json()["version"] == 2
    assert case.json()["profile"]["consent_to_process"] is False


def test_consent_withdrawal_rolls_back_when_audit_fails(monkeypatch):
    import pytest

    create_user("consent_rollback_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("consent_rollback_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-consent-rollback",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated consent audit failure")

    monkeypatch.setattr("app.workspace.security_event", fail_audit)

    with pytest.raises(RuntimeError, match="Simulated consent audit failure"):
        client.post(
            f"/v1/workspace/cases/{case_id}/consent/withdraw",
            headers=admin,
            json={"expected_version": 1},
        )

    case = client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=admin,
    )
    assert case.status_code == 200
    assert case.json()["version"] == 1
    assert case.json()["profile"]["consent_to_process"] is True

    with connection() as conn:
        row = conn.execute(
            """
            SELECT consent_withdrawn_at, consent_withdrawn_by
            FROM cases WHERE id=?
            """,
            (case_id,),
        ).fetchone()

        assert row["consent_withdrawn_at"] is None
        assert row["consent_withdrawn_by"] is None

        assert conn.execute(
            """
            SELECT COUNT(*) FROM events
            WHERE case_id=? AND event_type='consent_withdrawn'
            """,
            (case_id,),
        ).fetchone()[0] == 0


def test_other_tenant_cannot_withdraw_consent():
    create_user("consent_tenant_a", PASSWORD, "admin", bootstrap=True)
    tenant_a = login("consent_tenant_a")

    created = client.post(
        "/v1/workspace/cases",
        headers=tenant_a,
        json={
            "profile": {
                "applicant_id": "fictional-tenant-consent",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    from app.security import provision_tenant

    provision_tenant(
        "Fictional Tenant B",
        "consent_tenant_b",
        PASSWORD,
    )
    tenant_b = login("consent_tenant_b")

    denied = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=tenant_b,
        json={"expected_version": 1},
    )
    assert denied.status_code in (403, 404), denied.text

    original = client.get(
        f"/v1/workspace/cases/{case_id}",
        headers=tenant_a,
    )
    assert original.status_code == 200
    assert original.json()["version"] == 1
    assert original.json()["profile"]["consent_to_process"] is True


def test_only_case_owner_or_admin_can_withdraw_consent():
    create_user("consent_owner_admin", PASSWORD, "admin", bootstrap=True)
    create_user("consent_owner_reviewer", PASSWORD, "reviewer")
    create_user("consent_other_reviewer", PASSWORD, "reviewer")

    owner = login("consent_owner_reviewer")
    other = login("consent_other_reviewer")

    created = client.post(
        "/v1/workspace/cases",
        headers=owner,
        json={
            "profile": {
                "applicant_id": "fictional-reviewer-consent",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    denied = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=other,
        json={"expected_version": 1},
    )
    assert denied.status_code in (403, 404), denied.text

    withdrawn = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=owner,
        json={"expected_version": 1},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["version"] == 2


def test_consent_withdrawal_creates_minimal_audit_records():
    create_user("consent_audit_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("consent_audit_admin")

    created = client.post(
        "/v1/workspace/cases",
        headers=admin,
        json={
            "profile": {
                "applicant_id": "fictional-consent-audit-secret",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    withdrawn = client.post(
        f"/v1/workspace/cases/{case_id}/consent/withdraw",
        headers=admin,
        json={"expected_version": 1},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    with connection() as conn:
        case_events = conn.execute(
            """
            SELECT event_type, details_json
            FROM events
            WHERE case_id=? AND event_type='consent_withdrawn'
            """,
            (case_id,),
        ).fetchall()

        security_events = conn.execute(
            """
            SELECT event_type, actor_id, target_id
            FROM security_events
            WHERE event_type='consent_withdrawn' AND target_id=?
            """,
            (case_id,),
        ).fetchall()

        assert len(case_events) == 1
        assert len(security_events) == 1
        assert security_events[0]["actor_id"] == withdrawn.json()["consent_withdrawn_by"]

        assert "fictional-consent-audit-secret" not in case_events[0]["details_json"]
        assert "fictional-consent-audit-secret" not in str(tuple(security_events[0]))

        assert case_events[0]["event_type"] == "consent_withdrawn"
