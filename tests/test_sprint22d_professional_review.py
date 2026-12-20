"""Sprint 22D: SQLite professional assessment review integration tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, require_identity

client = TestClient(app)
PW = "fictional-review-password-123"
BASE = "/v1/workspace/cases"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22d.sqlite3"),
    )
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


def login(username):
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": PW},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def create_assessment(auth):
    case_response = client.post(
        BASE,
        headers=auth,
        json={
            "profile": {
                "applicant_id": "fictional-review-applicant",
                "consent_to_process": True,
            }
        },
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    assessment_response = client.post(
        f"{BASE}/{case_id}/assessments",
        headers=auth,
    )
    assert assessment_response.status_code == 201, assessment_response.text

    return case_id, assessment_response.json()["id"]


def test_create_and_list_professional_review():
    create_user("review_admin", PW, "admin", bootstrap=True)
    auth = login("review_admin")
    case_id, assessment_id = create_assessment(auth)

    url = f"{BASE}/{case_id}/assessments/{assessment_id}/reviews"

    created = client.post(
        url,
        headers=auth,
        json={"reviewer_notes": "Fictional case: verify evidence."},
    )
    assert created.status_code == 201, created.text

    review = created.json()
    assert review["status"] == "draft"
    assert review["version"] == 1
    assert review["reviewer_id"] is None
    assert review["assessment_id"] == assessment_id

    listed = client.get(url, headers=auth)
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["reviews"]) == 1
    assert listed.json()["reviews"][0]["id"] == review["id"]


def test_review_transitions_and_version_protection():
    create_user("review_admin", PW, "admin", bootstrap=True)
    auth = login("review_admin")
    case_id, assessment_id = create_assessment(auth)

    url = f"{BASE}/{case_id}/assessments/{assessment_id}/reviews"
    created = client.post(url, headers=auth, json={})
    assert created.status_code == 201, created.text

    review_id = created.json()["id"]
    transition_url = f"{url}/{review_id}/transition"

    # A draft cannot skip directly to approval.
    invalid = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 1, "status": "approved"},
    )
    assert invalid.status_code == 409

    # Valid first transition.
    started = client.post(
        transition_url,
        headers=auth,
        json={
            "expected_version": 1,
            "status": "in_review",
            "reviewer_notes": "Review started.",
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["version"] == 2
    assert started.json()["status"] == "in_review"

    # The previous version must not be accepted again.
    stale = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 1, "status": "rejected"},
    )
    assert stale.status_code == 409

    # Professional approval is a final review state.
    approved = client.post(
        transition_url,
        headers=auth,
        json={
            "expected_version": 2,
            "status": "approved",
            "reviewer_notes": "Fictional evidence reviewed.",
        },
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["version"] == 3
    assert approved.json()["reviewer_id"] is not None
    assert approved.json()["reviewed_at"] is not None

    # A final review cannot transition again.
    terminal = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 3, "status": "rejected"},
    )
    assert terminal.status_code == 409

    listed = client.get(url, headers=auth)
    assert listed.status_code == 200
    assert listed.json()["reviews"][0]["status"] == "approved"
    assert listed.json()["reviews"][0]["version"] == 3


def test_review_endpoints_enforce_tenant_isolation():
    from app.security import provision_tenant

    create_user("firm_a_admin", PW, "admin", bootstrap=True)
    provision_tenant("Fictional Firm B", "firm_b_admin", PW)

    a_auth = login("firm_a_admin")
    b_auth = login("firm_b_admin")

    case_id, assessment_id = create_assessment(a_auth)
    url = f"{BASE}/{case_id}/assessments/{assessment_id}/reviews"

    created = client.post(url, headers=a_auth, json={})
    assert created.status_code == 201, created.text
    review_id = created.json()["id"]

    # Another tenant cannot create, list, or transition reviews.
    assert client.post(
        url, headers=b_auth, json={}
    ).status_code == 404

    assert client.get(
        url, headers=b_auth
    ).status_code == 404

    assert client.post(
        f"{url}/{review_id}/transition",
        headers=b_auth,
        json={"expected_version": 1, "status": "in_review"},
    ).status_code == 404

    # Unauthenticated requests must also be rejected.
    assert client.get(url).status_code == 401
    assert client.post(url, json={}).status_code == 401


def test_review_access_follows_case_grants():
    create_user("grant_admin", PW, "admin", bootstrap=True)
    create_user("review_owner", PW, "reviewer")
    other_id = create_user("other_professional", PW, "reviewer")

    admin_auth = login("grant_admin")
    owner_auth = login("review_owner")
    other_auth = login("other_professional")

    case_id, assessment_id = create_assessment(owner_auth)
    case_url = f"{BASE}/{case_id}"
    review_url = f"{case_url}/assessments/{assessment_id}/reviews"

    created = client.post(review_url, headers=owner_auth, json={})
    assert created.status_code == 201, created.text
    review_id = created.json()["id"]
    transition_url = f"{review_url}/{review_id}/transition"

    # Same tenant does not automatically mean case access.
    assert client.get(review_url, headers=other_auth).status_code == 404
    assert client.post(
        review_url, headers=other_auth, json={}
    ).status_code == 404
    assert client.post(
        transition_url,
        headers=other_auth,
        json={"expected_version": 1, "status": "in_review"},
    ).status_code == 404

    granted = client.post(
        f"{case_url}/grants",
        headers=admin_auth,
        json={"user_id": other_id},
    )
    assert granted.status_code == 201, granted.text

    # Explicitly granted professionals can participate in review.
    assert client.get(review_url, headers=other_auth).status_code == 200

    started = client.post(
        transition_url,
        headers=other_auth,
        json={"expected_version": 1, "status": "in_review"},
    )
    assert started.status_code == 200, started.text

    revoked = client.delete(
        f"{case_url}/grants/{other_id}",
        headers=admin_auth,
    )
    assert revoked.status_code == 200, revoked.text

    # Revocation takes effect immediately.
    assert client.get(review_url, headers=other_auth).status_code == 404
    assert client.post(
        transition_url,
        headers=other_auth,
        json={"expected_version": 2, "status": "approved"},
    ).status_code == 404


def test_review_rejects_assessment_from_another_case():
    create_user("review_admin", PW, "admin", bootstrap=True)
    auth = login("review_admin")

    first_case, first_assessment = create_assessment(auth)
    second_case, second_assessment = create_assessment(auth)

    wrong_url = (
        f"{BASE}/{first_case}/assessments/"
        f"{second_assessment}/reviews"
    )

    assert client.post(
        wrong_url, headers=auth, json={}
    ).status_code == 404

    assert client.get(
        wrong_url, headers=auth
    ).status_code == 404

    valid_url = (
        f"{BASE}/{first_case}/assessments/"
        f"{first_assessment}/reviews"
    )

    created = client.post(valid_url, headers=auth, json={})
    assert created.status_code == 201, created.text

    wrong_transition = (
        f"{BASE}/{second_case}/assessments/"
        f"{second_assessment}/reviews/"
        f"{created.json()['id']}/transition"
    )

    assert client.post(
        wrong_transition,
        headers=auth,
        json={"expected_version": 1, "status": "in_review"},
    ).status_code == 404


def test_review_creation_and_transition_are_audited():
    create_user("review_admin", PW, "admin", bootstrap=True)
    auth = login("review_admin")
    case_id, assessment_id = create_assessment(auth)

    review_url = (
        f"{BASE}/{case_id}/assessments/"
        f"{assessment_id}/reviews"
    )

    created = client.post(review_url, headers=auth, json={})
    assert created.status_code == 201, created.text

    review_id = created.json()["id"]

    transitioned = client.post(
        f"{review_url}/{review_id}/transition",
        headers=auth,
        json={"expected_version": 1, "status": "in_review"},
    )
    assert transitioned.status_code == 200, transitioned.text

    audit = client.get(
        f"{BASE}/{case_id}/audit",
        headers=auth,
    )
    assert audit.status_code == 200, audit.text

    # The audit response contains the case's recorded events.
    assert "assessment_review_created" in audit.text
    assert "assessment_review_transitioned" in audit.text
