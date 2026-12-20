"""Sprint 22I: enforce consent withdrawal across workspace mutations."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, require_identity


client = TestClient(app)
BASE = "/v1/workspace/cases"
PASSWORD = "fictional-consent-test-password"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22i.sqlite3"),
    )
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


def test_withdrawal_blocks_eight_processing_mutations():
    create_user("consent_admin", PASSWORD, "admin", bootstrap=True)
    reviewer_id = create_user(
        "consent_reviewer", PASSWORD, "reviewer"
    )
    replacement_id = create_user(
        "consent_replacement", PASSWORD, "reviewer"
    )

    login = client.post(
        "/v1/auth/login",
        json={"username": "consent_admin", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    auth = {
        "Authorization": "Bearer " + login.json()["access_token"]
    }

    created = client.post(
        BASE,
        headers=auth,
        json={
            "profile": {
                "applicant_id": "fictional-consent-22i",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text
    case = created.json()
    url = f"{BASE}/{case['id']}"

    assessment = client.post(
        url + "/assessments", headers=auth
    )
    assert assessment.status_code == 201, assessment.text
    reviews_url = (
        url + "/assessments/" + assessment.json()["id"] + "/reviews"
    )

    review = client.post(
        reviews_url,
        headers=auth,
        json={"reviewer_notes": "Fictional initial review"},
    )
    assert review.status_code == 201, review.text

    evidence_payload = {
        "label": "Fictional evidence",
        "status": "submitted",
        "notes": "Fictional notes",
    }
    evidence = client.post(
        url + "/evidence",
        headers=auth,
        json=evidence_payload,
    )
    assert evidence.status_code == 201, evidence.text

    document_payload = {
        "document_type": "employment_record",
        "title": "Fictional document",
        "status": "submitted",
    }
    document = client.post(
        url + "/documents",
        headers=auth,
        json=document_payload,
    )
    assert document.status_code == 201, document.text

    grant = client.post(
        url + "/grants",
        headers=auth,
        json={"user_id": reviewer_id},
    )
    assert grant.status_code == 201, grant.text

    withdrawn = client.post(
        url + "/consent/withdraw",
        headers=auth,
        json={"expected_version": case["version"]},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    attempts = [
        (
            "create_review",
            "post",
            reviews_url,
            {"reviewer_notes": "Must be blocked"},
        ),
        (
            "transition_review",
            "post",
            reviews_url + "/" + review.json()["id"] + "/transition",
            {
                "expected_version": 1,
                "status": "in_review",
                "reviewer_notes": "Must be blocked",
            },
        ),
        (
            "add_evidence",
            "post",
            url + "/evidence",
            evidence_payload,
        ),
        (
            "update_evidence",
            "put",
            url + "/evidence/" + evidence.json()["id"],
            evidence_payload,
        ),
        (
            "create_document",
            "post",
            url + "/documents",
            document_payload,
        ),
        (
            "update_document",
            "put",
            url + "/documents/" + document.json()["id"],
            document_payload,
        ),
        (
            "reassign_case",
            "put",
            url + "/owner",
            {"owner_id": replacement_id},
        ),
        (
            "grant_access",
            "post",
            url + "/grants",
            {"user_id": replacement_id},
        ),
    ]

    for name, method, endpoint, payload in attempts:
        response = getattr(client, method)(
            endpoint,
            headers=auth,
            json=payload,
        )
        assert response.status_code == 409, (
            name, response.status_code, response.text
        )
        assert "consent" in response.json()["detail"].lower()

    # Authorized historical reads remain available.
    assert client.get(url, headers=auth).status_code == 200
    assert client.get(
        url + "/evidence", headers=auth
    ).status_code == 200
    assert client.get(
        url + "/documents", headers=auth
    ).status_code == 200
    assert client.get(
        reviews_url, headers=auth
    ).status_code == 200
    assert client.get(
        url + "/audit", headers=auth
    ).status_code == 200

    # Administrators can still revoke existing access.
    revoked = client.delete(
        url + "/grants/" + reviewer_id,
        headers=auth,
    )
    assert revoked.status_code == 200, revoked.text

    # The blocked operations did not change stored records.
    evidence_after = client.get(
        url + "/evidence", headers=auth
    ).json()["items"]
    documents_after = client.get(
        url + "/documents", headers=auth
    ).json()["items"]
    reviews_after = client.get(
        reviews_url, headers=auth
    ).json()["reviews"]

    assert len(evidence_after) == 1
    assert len(documents_after) == 1
    assert len(reviews_after) == 1
    assert reviews_after[0]["status"] == "draft"

    case_after = client.get(url, headers=auth).json()
    assert case_after["profile"]["consent_to_process"] is False


def test_withdrawn_case_remains_hidden_from_other_tenants():
    from app.security import provision_tenant

    create_user("consent_firm_a", PASSWORD, "admin", bootstrap=True)
    provision_tenant(
        "Fictional Consent Firm B",
        "consent_firm_b",
        PASSWORD,
    )

    def authenticate(username):
        response = client.post(
            "/v1/auth/login",
            json={"username": username, "password": PASSWORD},
        )
        assert response.status_code == 200, response.text
        return {
            "Authorization": "Bearer " + response.json()["access_token"]
        }

    firm_a = authenticate("consent_firm_a")
    firm_b = authenticate("consent_firm_b")

    created = client.post(
        BASE,
        headers=firm_a,
        json={
            "profile": {
                "applicant_id": "fictional-private-consent-case",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text

    case = created.json()
    url = f"{BASE}/{case['id']}"

    withdrawn = client.post(
        url + "/consent/withdraw",
        headers=firm_a,
        json={"expected_version": case["version"]},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    # Another tenant must see 404, not a consent-related 409.
    attempts = [
        ("post", url + "/evidence", {
            "label": "Cross-tenant attempt",
            "status": "submitted",
        }),
        ("post", url + "/documents", {
            "document_type": "employment_record",
            "title": "Cross-tenant attempt",
        }),
        ("put", url + "/owner", {
            "owner_id": "fictional-user-id",
        }),
        ("post", url + "/grants", {
            "user_id": "fictional-user-id",
        }),
    ]

    for method, endpoint, payload in attempts:
        response = getattr(client, method)(
            endpoint,
            headers=firm_b,
            json=payload,
        )
        assert response.status_code == 404, (
            method, endpoint, response.status_code, response.text
        )

    assert client.get(
        url, headers=firm_b
    ).status_code == 404

    # The owning firm can still inspect its withdrawn case.
    own_case = client.get(url, headers=firm_a)
    assert own_case.status_code == 200, own_case.text
    assert own_case.json()["profile"]["consent_to_process"] is False
