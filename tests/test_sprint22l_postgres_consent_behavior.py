"""Behavioral PostgreSQL consent enforcement tests using fake adapters."""

from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app import postgres_workspace as workspace
from app.workspace import DocumentInput

from test_postgres_assessments import CASE_ID, TENANT_A, ADMIN_A
from test_postgres_documents import document_adapter  # noqa: F401


def test_withdrawn_consent_blocks_document_creation_without_writes(
    document_adapter,
):
    conn = document_adapter.conn
    key = (TENANT_A, CASE_ID)

    original = conn.cases[key]
    withdrawn_at = datetime.now(timezone.utc)

    # The case row's final field is consent_withdrawn_at.
    conn.cases[key] = (*original[:-1], withdrawn_at)

    before_documents = dict(conn.documents)

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_document(
            CASE_ID,
            DocumentInput(
                document_type="passport",
                title="Fictional Passport",
                status="submitted",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert conn.documents == before_documents


def test_withdrawn_consent_blocks_document_review_without_writes(
    document_adapter,
):
    from app.workspace import DocumentUpdate

    conn = document_adapter.conn

    # Create a document while consent is active.
    created = workspace.create_postgres_document(
        CASE_ID,
        DocumentInput(
            document_type="passport",
            title="Fictional Passport",
            status="submitted",
        ),
        identity=ADMIN_A,
    )

    before_documents = dict(conn.documents)

    # Withdraw consent before attempting to review the document.
    key = (TENANT_A, CASE_ID)
    original = conn.cases[key]
    conn.cases[key] = (
        *original[:-1],
        datetime.now(timezone.utc),
    )

    with pytest.raises(HTTPException) as error:
        workspace.review_postgres_document(
            CASE_ID,
            created["id"],
            DocumentUpdate(
                document_type="passport",
                title="Fictional Passport",
                status="verified",
                reviewer_notes="Should not be saved",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert conn.documents == before_documents


def test_withdrawn_consent_blocks_professional_review_creation_without_writes(
    monkeypatch,
):
    from uuid import uuid4

    from app.review_models import CreateReviewRequest
    from test_postgres_assessments import add_case
    from test_postgres_reviews import ReviewAdapter

    fake = ReviewAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})

    assessment_id = str(uuid4())
    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {"assessment": {}},
    )

    # Simulate consent withdrawal before professional review creation.
    key = (TENANT_A, CASE_ID)
    original = fake.conn.cases[key]
    fake.conn.cases[key] = (
        *original[:-1],
        datetime.now(timezone.utc),
    )

    before_reviews = dict(fake.conn.reviews)
    before_events = dict(fake.conn.events)

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_review(
            CASE_ID,
            assessment_id,
            body=CreateReviewRequest(
                reviewer_notes="Must not be created after withdrawal."
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert fake.conn.reviews == before_reviews
    assert fake.conn.events == before_events


def test_withdrawn_consent_blocks_review_transition_without_writes(
    monkeypatch,
):
    from copy import deepcopy
    from uuid import uuid4

    from app.review_models import ReviewTransitionRequest
    from test_postgres_assessments import add_case
    from test_postgres_reviews import ReviewAdapter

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

    before_reviews = deepcopy(fake.conn.reviews)
    before_events = deepcopy(fake.conn.events)

    # Withdraw consent before attempting the status transition.
    key = (TENANT_A, CASE_ID)
    original = fake.conn.cases[key]
    fake.conn.cases[key] = (
        *original[:-1],
        datetime.now(timezone.utc),
    )

    with pytest.raises(HTTPException) as error:
        workspace.transition_postgres_review(
            CASE_ID,
            assessment_id,
            review_id,
            body=ReviewTransitionRequest(
                expected_version=1,
                status="in_review",
                reviewer_notes="Must not transition after withdrawal.",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert fake.conn.reviews == before_reviews
    assert fake.conn.events == before_events



@pytest.mark.parametrize(
    "operation",
    [
        "create_postgres_document",
        "review_postgres_document",
        "create_postgres_review",
        "transition_postgres_review",
    ],
)
def test_consent_protected_operations_request_case_row_lock(operation):
    """Verify the existing case lookup requests a row lock."""
    import inspect

    source = inspect.getsource(getattr(workspace, operation))

    assert "_visible_case(conn, case_id, identity, lock=True)" in source
