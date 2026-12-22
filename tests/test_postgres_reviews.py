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
        self.actor_id = None

    def execute(self, sql, params=None):
        if "set_config('app.actor_id'" in sql:
            self.actor_id = params[0]
            return FakeResult()

        if "INSERT INTO tenant_app.assessment_reviews" in sql:
            tenant, review_id, assessment_id, payload, notes = params

            if not self.actor_id:
                raise RuntimeError("Authenticated review actor is required")

            self.reviews[(tenant, review_id)] = {
                "assessment_id": assessment_id,
                "explanation": json.loads(payload),
                "notes": notes,
                "status": "draft",
                "version": 1,
                "reviewer_id": None,
                "reviewed_at": None,
            }

            # Simulate PostgreSQL AFTER INSERT audit trigger.
            event_id = str(uuid4())
            self.events[(tenant, event_id)] = {
                "review_id": review_id,
                "actor_id": self.actor_id,
                "notes": notes,
                "from_status": None,
                "to_status": "draft",
            }

            return FakeResult()

        if "UPDATE tenant_app.assessment_reviews" in sql:
            status, reviewer_id, notes, final, review_id = params
            review = self.reviews.get((self.tenant, review_id))

            if review is None:
                return FakeResult(None)

            if not self.actor_id:
                raise RuntimeError("Authenticated review actor is required")

            previous_status = review["status"]

            from app.review_workflow import can_transition

            if not can_transition(previous_status, status):
                raise RuntimeError("Invalid review status transition")

            from datetime import datetime, timezone

            review["status"] = status
            review["version"] += 1
            review["reviewer_id"] = reviewer_id
            review["notes"] = notes
            review["reviewed_at"] = (
                datetime.now(timezone.utc) if final else None
            )

            event_id = str(uuid4())
            self.events[(self.tenant, event_id)] = {
                "review_id": review_id,
                "actor_id": self.actor_id,
                "notes": notes,
                "from_status": previous_status,
                "to_status": status,
            }

            return FakeResult((
                review["status"],
                review["version"],
                review["reviewer_id"],
                review["notes"],
                review["reviewed_at"],
            ))

        if "INSERT INTO tenant_app.assessment_review_events" in sql:
            raise PermissionError(
                "Direct audit event insertion is prohibited"
            )

        if (
            "FROM tenant_app.assessment_reviews AS r" in sql
            and "FOR UPDATE OF r" in sql
        ):
            review_id, assessment_id, case_id = params
            review = self.reviews.get((self.tenant, review_id))
            assessment = self.assessments.get(
                (self.tenant, assessment_id)
            )

            if (
                review is None
                or assessment is None
                or review["assessment_id"] != assessment_id
                or str(assessment[0]) != str(case_id)
            ):
                return FakeResult(row=None)

            return FakeResult(
                row=(review["status"], review["version"])
            )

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
            self.conn.actor_id = None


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
        if "INSERT INTO tenant_app.assessment_reviews" in sql:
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


def test_review_transition_to_approval(monkeypatch):
    """A reviewer can submit and approve a fictional assessment."""
    from app.review_models import ReviewTransitionRequest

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
        "explanation": {"fictional": True},
        "notes": "",
        "status": "draft",
        "version": 1,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    submitted = workspace.transition_postgres_review(
        CASE_ID,
        assessment_id,
        review_id,
        body=ReviewTransitionRequest(
            expected_version=1,
            status="in_review",
            reviewer_notes="Ready for professional review.",
        ),
        identity=ADMIN_A,
    )

    assert submitted["status"] == "in_review"
    assert submitted["version"] == 2
    assert submitted["reviewer_id"] is None

    approved = workspace.transition_postgres_review(
        CASE_ID,
        assessment_id,
        review_id,
        body=ReviewTransitionRequest(
            expected_version=2,
            status="approved",
            reviewer_notes="Fictional assessment reviewed.",
        ),
        identity=ADMIN_A,
    )

    assert approved["status"] == "approved"
    assert approved["version"] == 3
    assert approved["reviewer_id"] == ADMIN_A["id"]
    assert approved["reviewed_at"] is not None

    events = list(fake.conn.events.values())

    assert len(events) == 2
    assert [event["to_status"] for event in events] == [
        "in_review",
        "approved",
    ]
    assert all(event["actor_id"] == ADMIN_A["id"] for event in events)


def test_review_transition_rejects_stale_version(monkeypatch):
    """An outdated version cannot modify a review."""
    import pytest
    from fastapi import HTTPException
    from app.review_models import ReviewTransitionRequest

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
        "explanation": {"fictional": True},
        "notes": "",
        "status": "in_review",
        "version": 2,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    with pytest.raises(HTTPException) as error:
        workspace.transition_postgres_review(
            CASE_ID,
            assessment_id,
            review_id,
            body=ReviewTransitionRequest(
                expected_version=1,
                status="approved",
                reviewer_notes="Outdated approval attempt.",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert fake.conn.reviews[(TENANT_A, review_id)]["status"] == "in_review"
    assert fake.conn.reviews[(TENANT_A, review_id)]["version"] == 2
    assert fake.conn.events == {}


def test_review_transition_rejects_invalid_status_change(monkeypatch):
    """A draft cannot be approved without entering review."""
    import pytest
    from fastapi import HTTPException
    from app.review_models import ReviewTransitionRequest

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
        "explanation": {"fictional": True},
        "notes": "",
        "status": "draft",
        "version": 1,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    with pytest.raises(HTTPException) as error:
        workspace.transition_postgres_review(
            CASE_ID,
            assessment_id,
            review_id,
            body=ReviewTransitionRequest(
                expected_version=1,
                status="approved",
                reviewer_notes="Invalid direct approval.",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert fake.conn.reviews[(TENANT_A, review_id)]["status"] == "draft"
    assert fake.conn.reviews[(TENANT_A, review_id)]["version"] == 1
    assert fake.conn.events == {}


def test_viewer_cannot_transition_review(monkeypatch):
    """A viewer cannot submit or approve professional reviews."""
    import pytest
    from fastapi import HTTPException
    from app.review_models import ReviewTransitionRequest

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    viewer = {
        **ADMIN_A,
        "role": "viewer",
    }

    with pytest.raises(HTTPException) as error:
        workspace.transition_postgres_review(
            CASE_ID,
            str(uuid4()),
            str(uuid4()),
            body=ReviewTransitionRequest(
                expected_version=1,
                status="approved",
                reviewer_notes="Unauthorized approval attempt.",
            ),
            identity=viewer,
        )

    assert error.value.status_code == 403
    assert fake.conn.reviews == {}
    assert fake.conn.events == {}


def test_cross_tenant_review_transition_denied(monkeypatch):
    """Firm B cannot transition Firm A's professional review."""
    import pytest
    from fastapi import HTTPException
    from app.review_models import ReviewTransitionRequest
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
        "explanation": {"fictional": True},
        "notes": "",
        "status": "in_review",
        "version": 2,
        "reviewer_id": None,
        "reviewed_at": None,
    }

    with pytest.raises(HTTPException) as error:
        workspace.transition_postgres_review(
            CASE_ID,
            assessment_id,
            review_id,
            body=ReviewTransitionRequest(
                expected_version=2,
                status="approved",
                reviewer_notes="Unauthorized cross-tenant attempt.",
            ),
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404

    review = fake.conn.reviews[(TENANT_A, review_id)]
    assert review["status"] == "in_review"
    assert review["version"] == 2
    assert fake.conn.events == {}


def test_review_creation_never_invokes_ollama(monkeypatch):
    """Review creation remains deterministic even when Ollama is selected."""
    from app import ai_factory

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)
    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", "local_ollama")

    def forbidden_provider(*args, **kwargs):
        raise AssertionError(
            "Review creation must not invoke the configurable AI provider"
        )

    monkeypatch.setattr(
        ai_factory, "get_ai_provider", forbidden_provider
    )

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
        body=CreateReviewRequest(),
        identity=ADMIN_A,
    )

    assert result["status"] == "draft"
    assert result["explanation"]["draft"]["provider"] == "local_mock"
    assert len(fake.conn.reviews) == 1
