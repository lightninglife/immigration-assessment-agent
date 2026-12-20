"""Sprint 22H: fictional professional pilot end-to-end integration test."""

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PyPDF2 import PdfReader

from app.main import app
from app.security import create_user, require_identity


client = TestClient(app)
BASE = "/v1/workspace/cases"
PASSWORD = "fictional-pilot-password-123"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22h.sqlite3"),
    )
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


def successful(method, url, headers, expected_status=200, **kwargs):
    response = getattr(client, method)(
        url, headers=headers, **kwargs
    )
    assert response.status_code == expected_status, response.text
    return response


def test_fictional_professional_pilot_end_to_end():
    # 1. Authenticate a fictional licensed-professional pilot administrator.
    create_user("pilot_admin", PASSWORD, "admin", bootstrap=True)

    login = client.post(
        "/v1/auth/login",
        json={"username": "pilot_admin", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    auth = {
        "Authorization": "Bearer " + login.json()["access_token"]
    }

    # 2. Create a fictional applicant case with explicit consent.
    created = successful(
        "post",
        BASE,
        auth,
        201,
        json={
            "profile": {
                "applicant_id": "fictional-pilot-applicant-001",
                "consent_to_process": True,
            }
        },
    )
    case_id = created.json()["id"]
    case_url = f"{BASE}/{case_id}"

    # 3. Confirm adaptive intake identifies missing applicant information.
    intake = successful("get", case_url + "/intake", auth).json()
    assert intake["applicant_id"] == "fictional-pilot-applicant-001"
    assert intake["completion_state"] == "in_progress"
    assert intake["questions"]

    # 4. Save a preliminary assessment snapshot.
    assessment = successful(
        "post", case_url + "/assessments", auth, 201
    ).json()
    assessment_id = assessment["id"]
    assert assessment["case_id"] == case_id
    assert assessment["input_sha256"]

    # 5. Register evidence and document metadata.
    evidence = successful(
        "post",
        case_url + "/evidence",
        auth,
        201,
        json={
            "label": "Fictional employment evidence",
            "status": "submitted",
            "notes": "Requires professional verification.",
        },
    ).json()
    assert evidence["status"] == "submitted"

    document = successful(
        "post",
        case_url + "/documents",
        auth,
        201,
        json={
            "document_type": "employment_record",
            "title": "Fictional employment confirmation",
            "status": "submitted",
        },
    ).json()
    assert document["status"] == "submitted"

    readiness = successful(
        "get", case_url + "/document-readiness", auth
    ).json()
    assert readiness["total_documents"] == 1
    assert readiness["outstanding_documents"] == 1
    assert readiness["readiness_status"] == "action_required"

    checklist = successful(
        "get", case_url + "/document-checklist", auth
    ).json()
    assert checklist["assessment_id"] == assessment_id
    assert checklist["registered_documents"]

    # 6. Record a professional review without claiming eligibility.
    reviews_url = (
        f"{case_url}/assessments/{assessment_id}/reviews"
    )
    review = successful(
        "post",
        reviews_url,
        auth,
        201,
        json={
            "reviewer_notes": (
                "Fictional pilot: missing applicant information "
                "and unverified evidence require follow-up."
            )
        },
    ).json()
    assert review["status"] == "draft"

    transition_url = (
        f"{reviews_url}/{review['id']}/transition"
    )
    in_review = successful(
        "post",
        transition_url,
        auth,
        json={
            "expected_version": 1,
            "status": "in_review",
            "reviewer_notes": "Professional review underway.",
        },
    ).json()
    assert in_review["version"] == 2

    rejected = successful(
        "post",
        transition_url,
        auth,
        json={
            "expected_version": 2,
            "status": "rejected",
            "reviewer_notes": (
                "Insufficient information for professional sign-off."
            ),
        },
    ).json()
    assert rejected["status"] == "rejected"
    assert rejected["reviewer_id"]
    assert rejected["reviewed_at"]

    # 7. Confirm PDF reflects the same assessment and review.
    pdf = successful(
        "get", case_url + "/reports/latest.pdf", auth
    )
    assert pdf.headers["content-type"].startswith(
        "application/pdf"
    )
    assert pdf.headers["cache-control"] == "no-store"

    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(pdf.content)).pages
    )
    assert "Professional Review Status" in text
    assert "Latest recorded review status: rejected" in text
    assert "Not an IRCC decision" in text

    # 8. Verify the workflow is represented in the case audit.
    audit = successful(
        "get", case_url + "/audit", auth
    ).json()
    event_types = {
        item["event_type"] for item in audit["items"]
    }
    assert {
        "case_created",
        "assessment_created",
        "evidence_added",
        "document_registered",
        "assessment_review_created",
        "assessment_review_transitioned",
    } <= event_types

    # 9. Confirm unauthenticated access remains prohibited.
    assert client.get(
        case_url + "/reports/latest.pdf"
    ).status_code == 401


def test_fictional_pilot_enforces_cross_tenant_isolation():
    from app.security import provision_tenant

    create_user("pilot_firm_a", PASSWORD, "admin", bootstrap=True)
    provision_tenant("Fictional Pilot Firm B", "pilot_firm_b", PASSWORD)

    def login(username):
        response = client.post(
            "/v1/auth/login",
            json={"username": username, "password": PASSWORD},
        )
        assert response.status_code == 200, response.text
        return {
            "Authorization": "Bearer " + response.json()["access_token"]
        }

    firm_a = login("pilot_firm_a")
    firm_b = login("pilot_firm_b")

    created = successful(
        "post",
        BASE,
        firm_a,
        201,
        json={
            "profile": {
                "applicant_id": "fictional-firm-a-applicant",
                "consent_to_process": True,
            }
        },
    )
    case_url = f"{BASE}/{created.json()['id']}"

    assessment = successful(
        "post", case_url + "/assessments", firm_a, 201
    ).json()
    reviews_url = (
        f"{case_url}/assessments/{assessment['id']}/reviews"
    )

    for endpoint in (
        case_url,
        case_url + "/intake",
        case_url + "/assessments",
        case_url + "/document-readiness",
        case_url + "/document-checklist",
        case_url + "/evidence",
        case_url + "/documents",
        reviews_url,
        case_url + "/reports/latest.pdf",
        case_url + "/audit",
    ):
        response = client.get(endpoint, headers=firm_b)
        assert response.status_code == 404, (
            endpoint,
            response.status_code,
            response.text,
        )

    # Cross-tenant users cannot modify another firm's review records.
    response = client.post(
        reviews_url,
        headers=firm_b,
        json={"reviewer_notes": "Unauthorized fictional review"},
    )
    assert response.status_code == 404, response.text

    # The owning firm retains access to its own assessment.
    own = client.get(
        case_url + "/assessments", headers=firm_a
    )
    assert own.status_code == 200, own.text


def test_fictional_pilot_respects_consent_withdrawal():
    create_user("pilot_consent_admin", PASSWORD, "admin", bootstrap=True)

    login = client.post(
        "/v1/auth/login",
        json={
            "username": "pilot_consent_admin",
            "password": PASSWORD,
        },
    )
    assert login.status_code == 200, login.text

    auth = {
        "Authorization": "Bearer " + login.json()["access_token"]
    }

    # A fictional applicant cannot be saved without affirmative consent.
    denied = client.post(
        BASE,
        headers=auth,
        json={
            "profile": {
                "applicant_id": "fictional-no-consent",
                "consent_to_process": False,
            }
        },
    )
    assert denied.status_code == 422, denied.text

    # Create an authorized fictional case and initial assessment.
    created = successful(
        "post",
        BASE,
        auth,
        201,
        json={
            "profile": {
                "applicant_id": "fictional-withdrawal-applicant",
                "consent_to_process": True,
            }
        },
    ).json()

    case_url = f"{BASE}/{created['id']}"

    initial = successful(
        "post", case_url + "/assessments", auth, 201
    )
    assert initial.json()["id"]

    # Withdraw consent using the current optimistic case version.
    withdrawn = successful(
        "post",
        case_url + "/consent/withdraw",
        auth,
        json={"expected_version": created["version"]},
    ).json()

    assert withdrawn["version"] == created["version"] + 1
    assert withdrawn["consent_withdrawn_at"]
    assert withdrawn["consent_withdrawn_by"]

    case = successful("get", case_url, auth).json()
    assert case["profile"]["consent_to_process"] is False
    assert case["version"] == withdrawn["version"]

    # A withdrawn case cannot receive new assessment snapshots.
    blocked_assessment = client.post(
        case_url + "/assessments",
        headers=auth,
    )
    assert blocked_assessment.status_code == 422

    # Ordinary updates cannot silently restore withdrawn consent.
    blocked_update = client.put(
        case_url,
        headers=auth,
        json={
            "expected_version": withdrawn["version"],
            "profile": {
                "applicant_id": "fictional-withdrawal-applicant",
                "consent_to_process": True,
            },
        },
    )
    assert blocked_update.status_code == 409

    # Repeating the withdrawal must not create a second withdrawal.
    repeated = client.post(
        case_url + "/consent/withdraw",
        headers=auth,
        json={"expected_version": withdrawn["version"]},
    )
    assert repeated.status_code == 409

    audit = successful(
        "get", case_url + "/audit", auth
    ).json()
    withdrawal_events = [
        event for event in audit["items"]
        if event["event_type"] == "consent_withdrawn"
    ]
    assert len(withdrawal_events) == 1

    # Previously saved assessments remain available under the
    # prototype's separate retention and deletion policies.
    previous = successful(
        "get", case_url + "/assessments", auth
    )
    assert previous.json()["items"]
