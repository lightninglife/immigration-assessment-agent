"""Sprint 17B: PostgreSQL professional review tests.

Fictional data only. No live PostgreSQL or external AI calls.
"""

import json
from contextlib import contextmanager
from uuid import uuid4

from app import postgres_workspace as workspace
from app.review_models import CreateReviewRequest
from app.unified import UnifiedRequest, assess_all
from test_unified import profile
from test_postgres_assessments import (
    ADMIN_A,
    CASE_ID,
    TENANT_A,
    FakeConnection,
    FakeResult,
    add_case,
)


class ReviewConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.reviews = {}
        self.events = {}

    def execute(self, sql, params=None):
        if "INSERT INTO tenant_app.assessment_reviews" in sql:
            tenant, review_id, assessment_id, payload, notes = params
            self.reviews[(tenant, review_id)] = {
                "assessment_id": assessment_id,
                "explanation": json.loads(payload),
                "notes": notes,
            }
            return FakeResult()

        if "INSERT INTO tenant_app.assessment_review_events" in sql:
            tenant, event_id, review_id, actor_id, notes = params
            self.events[(tenant, event_id)] = {
                "review_id": review_id,
                "actor_id": actor_id,
                "notes": notes,
            }
            return FakeResult()

        return super().execute(sql, params)


class ReviewAdapter:
    def __init__(self):
        self.conn = ReviewConnection()

    @contextmanager
    def tenant_transaction(self, tenant):
        assert self.conn.tenant is None
        self.conn.tenant = tenant

        original_reviews = dict(self.conn.reviews)
        original_events = dict(self.conn.events)

        try:
            yield self.conn
        except Exception:
            self.conn.reviews = original_reviews
            self.conn.events = original_events
            raise
        finally:
            self.conn.tenant = None


def test_create_draft_review(monkeypatch):
    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )

    assessment_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {
            "case_version": 2,
            "assessment": assessment.model_dump(mode="json"),
        },
    )

    result = workspace.create_postgres_review(
        CASE_ID,
        assessment_id,
        body=CreateReviewRequest(
            reviewer_notes="Initial professional review requested."
        ),
        identity=ADMIN_A,
    )

    assert result["status"] == "draft"
    assert result["version"] == 1
    assert result["assessment_id"] == assessment_id

    assert len(fake.conn.reviews) == 1
    assert len(fake.conn.events) == 1

    saved_review = next(iter(fake.conn.reviews.values()))
    assert saved_review["notes"] == (
        "Initial professional review requested."
    )
    assert saved_review["explanation"]["draft"][
        "professional_review_required"
    ] is True

    saved_event = next(iter(fake.conn.events.values()))
    assert saved_event["actor_id"] == ADMIN_A["id"]


def test_audit_failure_rolls_back_review(monkeypatch):
    import pytest

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )
    assessment_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {
            "case_version": 2,
            "assessment": assessment.model_dump(mode="json"),
        },
    )

    original_execute = fake.conn.execute

    def fail_event_insert(sql, params=None):
        if "INSERT INTO tenant_app.assessment_review_events" in sql:
            raise RuntimeError("Simulated audit insert failure")
        return original_execute(sql, params)

    monkeypatch.setattr(fake.conn, "execute", fail_event_insert)

    with pytest.raises(RuntimeError, match="Simulated audit insert failure"):
        workspace.create_postgres_review(
            CASE_ID,
            assessment_id,
            body=CreateReviewRequest(
                reviewer_notes="Rollback verification"
            ),
            identity=ADMIN_A,
        )

    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_cross_tenant_review_creation_denied(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from test_postgres_assessments import ADMIN_B

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    # Create fictional Firm A case and assessment.
    add_case(fake, TENANT_A, {}, {})

    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )
    assessment_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {
            "case_version": 2,
            "assessment": assessment.model_dump(mode="json"),
        },
    )

    # Firm B attempts to create a review for Firm A.
    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            assessment_id,
            body=CreateReviewRequest(),
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404

    # No review or audit event should have been created.
    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_unauthorized_role_cannot_create_review(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    unauthorized = {
        **ADMIN_A,
        "role": "viewer",
    }

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            str(uuid4()),
            body=CreateReviewRequest(),
            identity=unauthorized,
        )

    assert error.value.status_code == 403
    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_invalid_assessment_id_returns_404(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            "not-a-valid-uuid",
            body=CreateReviewRequest(),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 404
    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_missing_assessment_returns_404(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            str(uuid4()),
            body=CreateReviewRequest(),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Assessment not found"
    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_ai_provider_failure_creates_no_review(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )
    assessment_id = str(uuid4())

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {
            "case_version": 2,
            "assessment": assessment.model_dump(mode="json"),
        },
    )

    # External providers are deliberately unsupported.
    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", "external")

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            assessment_id,
            body=CreateReviewRequest(),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 503
    assert error.value.detail == "AI explanation service unavailable"

    assert fake.conn.reviews == {}
    assert fake.conn.events == {}
