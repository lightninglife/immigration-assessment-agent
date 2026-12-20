from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, require_identity

client = TestClient(app)
PW = "fictional-review-password-123"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22g.sqlite3"),
    )
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


def authenticated_client():
    create_user("output_admin", PW, "admin", bootstrap=True)
    response = client.post(
        "/v1/auth/login",
        json={"username": "output_admin", "password": PW},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def create(auth):
    response = client.post(
        "/v1/workspace/cases",
        headers=auth,
        json={
            "profile": {
                "applicant_id": "fictional-output-applicant",
                "consent_to_process": True,
            }
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def extract_pdf_text(pdf_bytes):
    from PyPDF2 import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_pdf_explicitly_discloses_missing_professional_review():
    auth = authenticated_client()
    case_id = create(auth)
    base = f"/v1/workspace/cases/{case_id}"

    saved = client.post(base + "/assessments", headers=auth)
    assert saved.status_code == 201, saved.text

    response = client.get(base + "/reports/latest.pdf", headers=auth)
    assert response.status_code == 200, response.text

    text = extract_pdf_text(response.content)

    assert "Professional Review Status" in text
    assert "No professional review recorded" in text
    assert "Not an IRCC decision" in text


def test_pdf_discloses_internal_professional_approval():
    auth = authenticated_client()
    case_id = create(auth)
    base = f"/v1/workspace/cases/{case_id}"

    saved = client.post(base + "/assessments", headers=auth)
    assert saved.status_code == 201, saved.text
    assessment_id = saved.json()["id"]

    reviews_url = f"{base}/assessments/{assessment_id}/reviews"

    created = client.post(reviews_url, headers=auth, json={})
    assert created.status_code == 201, created.text
    review_id = created.json()["id"]

    transition_url = f"{reviews_url}/{review_id}/transition"

    started = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 1, "status": "in_review"},
    )
    assert started.status_code == 200, started.text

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

    pdf = client.get(base + "/reports/latest.pdf", headers=auth)
    assert pdf.status_code == 200, pdf.text

    text = extract_pdf_text(pdf.content)

    assert "Professional Review Status" in text
    assert "Latest recorded review status: approved" in text
    assert "Recorded review count: 1" in text
    assert "Reviewer ID:" in text
    assert "Review date:" in text
    assert "Not an IRCC decision" in text


def test_pdf_discloses_rejected_professional_review():
    auth = authenticated_client()
    case_id = create(auth)
    base = f"/v1/workspace/cases/{case_id}"

    saved = client.post(base + "/assessments", headers=auth)
    assert saved.status_code == 201, saved.text
    assessment_id = saved.json()["id"]

    reviews_url = f"{base}/assessments/{assessment_id}/reviews"

    created = client.post(reviews_url, headers=auth, json={})
    assert created.status_code == 201, created.text

    transition_url = f"{reviews_url}/{created.json()['id']}/transition"

    started = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 1, "status": "in_review"},
    )
    assert started.status_code == 200, started.text

    rejected = client.post(
        transition_url,
        headers=auth,
        json={
            "expected_version": 2,
            "status": "rejected",
            "reviewer_notes": "Fictional evidence is insufficient.",
        },
    )
    assert rejected.status_code == 200, rejected.text

    pdf = client.get(base + "/reports/latest.pdf", headers=auth)
    assert pdf.status_code == 200, pdf.text

    text = extract_pdf_text(pdf.content)

    assert "Professional Review Status" in text
    assert "Latest recorded review status: rejected" in text
    assert "Recorded review count: 1" in text
    assert "Reviewer ID:" in text
    assert "Review date:" in text
    assert "Not an IRCC decision" in text
    assert "Latest recorded review status: approved" not in text


def test_pdf_discloses_conflicting_professional_reviews():
    auth = authenticated_client()
    case_id = create(auth)
    base = f"/v1/workspace/cases/{case_id}"

    saved = client.post(base + "/assessments", headers=auth)
    assert saved.status_code == 201, saved.text
    assessment_id = saved.json()["id"]

    reviews_url = f"{base}/assessments/{assessment_id}/reviews"

    for final_status in ("approved", "rejected"):
        created = client.post(
            reviews_url,
            headers=auth,
            json={"reviewer_notes": "Fictional professional review."},
        )
        assert created.status_code == 201, created.text

        transition_url = (
            f"{reviews_url}/{created.json()['id']}/transition"
        )

        started = client.post(
            transition_url,
            headers=auth,
            json={"expected_version": 1, "status": "in_review"},
        )
        assert started.status_code == 200, started.text

        completed = client.post(
            transition_url,
            headers=auth,
            json={
                "expected_version": 2,
                "status": final_status,
                "reviewer_notes": f"Fictional {final_status} review.",
            },
        )
        assert completed.status_code == 200, completed.text

    pdf = client.get(base + "/reports/latest.pdf", headers=auth)
    assert pdf.status_code == 200, pdf.text

    text = extract_pdf_text(pdf.content)

    assert "Professional Review Status" in text
    assert "Recorded review count: 2" in text
    assert "Multiple review records exist" in text
    assert "does not represent unanimous professional approval" in text
    assert "Review outcomes: approved: 1; rejected: 1" in text
    assert "Not an IRCC decision" in text


def test_pdf_review_status_is_scoped_to_latest_assessment():
    auth = authenticated_client()
    case_id = create(auth)
    base = f"/v1/workspace/cases/{case_id}"

    first = client.post(base + "/assessments", headers=auth)
    assert first.status_code == 201, first.text

    reviews_url = (
        f"{base}/assessments/{first.json()['id']}/reviews"
    )
    created = client.post(reviews_url, headers=auth, json={})
    assert created.status_code == 201, created.text

    transition_url = f"{reviews_url}/{created.json()['id']}/transition"

    started = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 1, "status": "in_review"},
    )
    assert started.status_code == 200, started.text

    approved = client.post(
        transition_url,
        headers=auth,
        json={"expected_version": 2, "status": "approved"},
    )
    assert approved.status_code == 200, approved.text

    second = client.post(base + "/assessments", headers=auth)
    assert second.status_code == 201, second.text
    assert second.json()["id"] != first.json()["id"]

    pdf = client.get(base + "/reports/latest.pdf", headers=auth)
    assert pdf.status_code == 200, pdf.text

    text = extract_pdf_text(pdf.content)

    assert second.json()["id"] in text
    assert "No professional review recorded" in text
    assert "Latest recorded review status: approved" not in text
    assert "Not an IRCC decision" in text


def test_pdf_denies_access_to_another_tenant():
    from app.security import provision_tenant

    auth_a = authenticated_client()
    case_id = create(auth_a)
    base = f"/v1/workspace/cases/{case_id}"

    saved = client.post(base + "/assessments", headers=auth_a)
    assert saved.status_code == 201, saved.text

    provision_tenant(
        "Fictional Immigration Firm B",
        "output_firm_b_admin",
        PW,
    )

    login_b = client.post(
        "/v1/auth/login",
        json={
            "username": "output_firm_b_admin",
            "password": PW,
        },
    )
    assert login_b.status_code == 200, login_b.text

    auth_b = {
        "Authorization": "Bearer " + login_b.json()["access_token"]
    }

    forbidden = client.get(
        base + "/reports/latest.pdf",
        headers=auth_b,
    )
    assert forbidden.status_code == 404, forbidden.text

    unauthenticated = client.get(base + "/reports/latest.pdf")
    assert unauthenticated.status_code == 401, unauthenticated.text

    allowed = client.get(
        base + "/reports/latest.pdf",
        headers=auth_a,
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.content.startswith(b"%PDF-")
