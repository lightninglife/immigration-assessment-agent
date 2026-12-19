"""HTTP tests for PostgreSQL review transitions. Fictional data only."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.security import require_identity
from app import postgres_workspace as workspace
from test_postgres_assessments import ADMIN_A, CASE_ID, TENANT_A, add_case
from test_postgres_reviews import ReviewAdapter


def test_http_review_transition_to_in_review(monkeypatch):
    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment_id = str(uuid4())
    review_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {"assessment": {}},
    )

    fake.conn.reviews[(TENANT_A, review_id)] = {
        "assessment_id": assessment_id,
        "explanation": {},
        "notes": None,
        "status": "draft",
        "version": 1,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: ADMIN_A

    try:
        client = TestClient(app)
        response = client.post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "in_review",
                "expected_version": 1,
            },
        )

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "in_review"
        assert response.json()["version"] == 2

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous


def test_http_viewer_cannot_transition_review(monkeypatch):
    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    viewer = {
        "id": "fictional-viewer",
        "role": "viewer",
        "tenant_id": TENANT_A,
    }

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: viewer

    try:
        client = TestClient(app)
        response = client.post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{uuid4()}/reviews/{uuid4()}/transition",
            json={
                "status": "in_review",
                "expected_version": 1,
            },
        )

        assert response.status_code == 403
        assert response.json()["detail"] == "Insufficient permissions"

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous


def test_http_rejects_stale_review_version(monkeypatch):
    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment_id = str(uuid4())
    review_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {"assessment": {}},
    )

    fake.conn.reviews[(TENANT_A, review_id)] = {
        "assessment_id": assessment_id,
        "explanation": {},
        "notes": None,
        "status": "draft",
        "version": 2,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: ADMIN_A

    try:
        response = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "in_review",
                "expected_version": 1,
            },
        )

        assert response.status_code == 409
        assert "Stale review version" in response.json()["detail"]
        assert fake.conn.reviews[(TENANT_A, review_id)]["version"] == 2
        assert fake.conn.reviews[(TENANT_A, review_id)]["status"] == "draft"

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous


def test_http_cross_tenant_review_is_not_accessible(monkeypatch):
    from test_postgres_assessments import ADMIN_B

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment_id = str(uuid4())
    review_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {"assessment": {}},
    )

    fake.conn.reviews[(TENANT_A, review_id)] = {
        "assessment_id": assessment_id,
        "explanation": {},
        "notes": None,
        "status": "draft",
        "version": 1,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: ADMIN_B

    try:
        response = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "in_review",
                "expected_version": 1,
            },
        )

        assert response.status_code == 404
        assert fake.conn.reviews[(TENANT_A, review_id)]["status"] == "draft"
        assert fake.conn.reviews[(TENANT_A, review_id)]["version"] == 1

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous


def test_http_review_transition_requires_authentication():
    previous = app.dependency_overrides.pop(require_identity, None)

    try:
        response = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{uuid4()}/reviews/{uuid4()}/transition",
            json={
                "status": "in_review",
                "expected_version": 1,
            },
        )

        assert response.status_code == 401
        assert response.json()["detail"] == "Authentication required"

    finally:
        if previous is not None:
            app.dependency_overrides[require_identity] = previous

def test_http_rejects_invalid_review_transition(monkeypatch):
    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment_id = str(uuid4())
    review_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {"assessment": {}},
    )

    fake.conn.reviews[(TENANT_A, review_id)] = {
        "assessment_id": assessment_id,
        "explanation": {},
        "notes": None,
        "status": "draft",
        "version": 1,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: ADMIN_A

    try:
        response = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{CASE_ID}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "approved",
                "expected_version": 1,
            },
        )

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Invalid review status transition"
        )

        review = fake.conn.reviews[(TENANT_A, review_id)]
        assert review["status"] == "draft"
        assert review["version"] == 1
        assert fake.conn.events == {}

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous
