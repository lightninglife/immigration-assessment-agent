"""Sprint 22C: saved-case applicant intake integration tests."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, provision_tenant, require_identity

client = TestClient(app)
PW = "fictional-intake-password-123"
BASE = "/v1/workspace/cases"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22c.sqlite3"),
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


def create_case(auth, applicant_id="fictional-applicant"):
    response = client.post(
        BASE,
        headers=auth,
        json={
            "profile": {
                "applicant_id": applicant_id,
                "consent_to_process": True,
            }
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_saved_case_intake_identifies_missing_information():
    create_user("intake_admin", PW, "admin", bootstrap=True)
    auth = headers("intake_admin")
    case = create_case(auth)

    response = client.get(
        f"{BASE}/{case['id']}/intake",
        headers=auth,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applicant_id"] == "fictional-applicant"
    assert body["completion_state"] == "in_progress"
    assert {"age", "marital_status", "language_tests"} <= {
        question["field"] for question in body["questions"]
    }


def test_saved_case_intake_requires_authentication():
    create_user("intake_admin", PW, "admin", bootstrap=True)
    case = create_case(headers("intake_admin"))

    response = client.get(f"{BASE}/{case['id']}/intake")
    assert response.status_code == 401


def test_saved_case_intake_is_tenant_isolated():
    create_user("firm_a_admin", PW, "admin", bootstrap=True)
    provision_tenant("Fictional Firm B", "firm_b_admin", PW)

    a_auth = headers("firm_a_admin")
    b_auth = headers("firm_b_admin")
    case = create_case(a_auth)

    response = client.get(
        f"{BASE}/{case['id']}/intake",
        headers=b_auth,
    )
    assert response.status_code == 404


def test_saved_case_intake_is_read_only():
    create_user("intake_admin", PW, "admin", bootstrap=True)
    auth = headers("intake_admin")
    case = create_case(auth)

    before = client.get(f"{BASE}/{case['id']}", headers=auth)
    assert before.status_code == 200

    response = client.get(
        f"{BASE}/{case['id']}/intake",
        headers=auth,
    )
    assert response.status_code == 200

    after = client.get(f"{BASE}/{case['id']}", headers=auth)
    assert after.status_code == 200
    assert after.json() == before.json()

    assessments = client.get(
        f"{BASE}/{case['id']}/assessments",
        headers=auth,
    )
    assert assessments.status_code == 200
    assert assessments.json()["items"] == []


def test_intake_access_follows_owner_and_grants():
    create_user("intake_admin", PW, "admin", bootstrap=True)
    create_user("case_owner", PW, "reviewer")
    other_id = create_user("other_reviewer", PW, "reviewer")

    admin_auth = headers("intake_admin")
    owner_auth = headers("case_owner")
    other_auth = headers("other_reviewer")

    case = create_case(owner_auth)
    url = f"{BASE}/{case['id']}"
    intake_url = url + "/intake"

    # The owner can inspect missing information.
    owner_response = client.get(intake_url, headers=owner_auth)
    assert owner_response.status_code == 200
    assert owner_response.json()["completion_state"] == "in_progress"

    # Another reviewer in the same tenant has no automatic access.
    assert client.get(intake_url, headers=other_auth).status_code == 404

    # Only an administrator may grant access.
    denied_grant = client.post(
        url + "/grants",
        headers=owner_auth,
        json={"user_id": other_id},
    )
    assert denied_grant.status_code == 403

    granted = client.post(
        url + "/grants",
        headers=admin_auth,
        json={"user_id": other_id},
    )
    assert granted.status_code == 201, granted.text

    # A granted reviewer can inspect intake without becoming the owner.
    allowed = client.get(intake_url, headers=other_auth)
    assert allowed.status_code == 200
    assert allowed.json()["applicant_id"] == "fictional-applicant"

    # Revocation immediately removes access.
    revoked = client.delete(
        url + "/grants/" + other_id,
        headers=admin_auth,
    )
    assert revoked.status_code == 200, revoked.text
    assert client.get(intake_url, headers=other_auth).status_code == 404


def test_intake_recalculates_after_saved_profile_update():
    create_user("intake_admin", PW, "admin", bootstrap=True)
    auth = headers("intake_admin")
    case = create_case(auth)
    url = f"{BASE}/{case['id']}"

    before = client.get(url + "/intake", headers=auth)
    assert before.status_code == 200
    before_questions = before.json()["questions"]
    assert any(q["field"] == "age" for q in before_questions)

    updated_profile = dict(case["profile"])
    updated_profile["age"] = 30

    updated = client.put(
        url,
        headers=auth,
        json={
            "profile": updated_profile,
            "fsw": case["fsw"],
            "expected_version": case["version"],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == case["version"] + 1

    after = client.get(url + "/intake", headers=auth)
    assert after.status_code == 200, after.text
    assert after.json()["completion_state"] == "in_progress"
    assert not any(
        q["field"] == "age"
        for q in after.json()["questions"]
    )
    assert len(after.json()["questions"]) < len(before_questions)
