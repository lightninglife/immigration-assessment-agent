"""Sprint 15C PostgreSQL document metadata tests.

Uses a fake database; no live PostgreSQL connection.
"""

from datetime import datetime, timezone
from uuid import UUID

import pytest
from fastapi import HTTPException

from app import postgres_workspace as workspace
from app.workspace import DocumentInput, DocumentUpdate

from test_postgres_assessments import (
    FakeAdapter,
    FakeResult,
    add_case,
    CASE_ID,
    TENANT_A,
    TENANT_B,
    ADMIN_A,
    ADMIN_B,
)


class DocumentConnection:
    def __init__(self):
        self.cases = {}
        self.documents = {}
        self.assessments = {}
        self.tenant = None

    def execute(self, sql, params=None):
        if "FROM tenant_app.cases" in sql:
            case_id = str(params[0])
            return FakeResult(
                row=self.cases.get((self.tenant, case_id))
            )

        if "INSERT INTO tenant_app.documents" in sql:
            (
                tenant, document_id, case_id,
                document_type, title, status,
                notes, verified, created, updated,
            ) = params

            row = (
                UUID(document_id),
                UUID(case_id),
                document_type,
                title,
                status,
                notes,
                verified,
                created,
                updated,
            )

            self.documents[(tenant, document_id)] = row
            return FakeResult(row=row)

        if "UPDATE tenant_app.documents" in sql:
            (
                document_type, title, status,
                notes, verified, updated,
                document_id, case_id,
            ) = params

            key = (self.tenant, document_id)
            old = self.documents[key]

            row = (
                old[0], old[1],
                document_type, title, status,
                notes, verified, old[7], updated,
            )

            self.documents[key] = row
            return FakeResult(row=row)

        if "FROM tenant_app.documents" in sql:
            if "FOR UPDATE" in sql:
                document_id, case_id = params
                row = self.documents.get(
                    (self.tenant, document_id)
                )

                if row is None or str(row[1]) != str(case_id):
                    return FakeResult(row=None)

                return FakeResult(row=(row[6],))

            case_id = str(params[0])

            rows = [
                row
                for (tenant, _), row in self.documents.items()
                if tenant == self.tenant
                and str(row[1]) == case_id
            ]

            if "SELECT status FROM tenant_app.documents" in sql:
                return FakeResult(rows=[(row[4],) for row in rows])

            return FakeResult(rows=rows)

        raise AssertionError(f"Unexpected SQL: {sql}")


@pytest.fixture
def document_adapter(monkeypatch):
    fake = FakeAdapter()
    fake.conn = DocumentConnection()

    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    add_case(fake, TENANT_A, {}, {})
    return fake


def test_document_registration(document_adapter):
    body = DocumentInput(
        document_type="passport",
        title="Fictional Passport",
        status="submitted",
        reviewer_notes="Test only",
    )

    result = workspace.create_postgres_document(
        CASE_ID,
        body,
        identity=ADMIN_A,
    )

    assert result["document_type"] == "passport"
    assert result["status"] == "submitted"
    assert result["verified_at"] is None

    assert (
        TENANT_A,
        result["id"],
    ) in document_adapter.conn.documents


def test_document_listing(document_adapter):
    body = DocumentInput(
        document_type="passport",
        title="Fictional Passport",
        status="submitted",
    )

    workspace.create_postgres_document(
        CASE_ID, body, identity=ADMIN_A
    )

    result = workspace.list_postgres_documents(
        CASE_ID, identity=ADMIN_A
    )

    assert len(result["items"]) == 1
    assert result["items"][0]["title"] == "Fictional Passport"


def test_document_review(document_adapter):
    created = workspace.create_postgres_document(
        CASE_ID,
        DocumentInput(
            document_type="passport",
            title="Fictional Passport",
            status="submitted",
        ),
        identity=ADMIN_A,
    )

    updated = workspace.review_postgres_document(
        CASE_ID,
        created["id"],
        DocumentUpdate(
            document_type="passport",
            title="Fictional Passport",
            status="verified",
            reviewer_notes="Verified in fictional test",
        ),
        identity=ADMIN_A,
    )

    assert updated["status"] == "verified"
    assert updated["verified_at"] is not None
    assert updated["reviewer_notes"] == "Verified in fictional test"


def test_cross_tenant_document_access_denied(document_adapter):
    workspace.create_postgres_document(
        CASE_ID,
        DocumentInput(
            document_type="passport",
            title="Fictional Passport",
        ),
        identity=ADMIN_A,
    )

    with pytest.raises(HTTPException) as error:
        workspace.list_postgres_documents(
            CASE_ID,
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404


def test_non_owner_cannot_register_document(document_adapter):
    reviewer = {
        "id": "reviewer-a",
        "role": "reviewer",
        "tenant_id": TENANT_A,
    }

    with pytest.raises(HTTPException) as error:
        workspace.create_postgres_document(
            CASE_ID,
            DocumentInput(
                document_type="passport",
                title="Fictional Passport",
            ),
            identity=reviewer,
        )

    assert error.value.status_code in (403, 404)
    assert document_adapter.conn.documents == {}


def test_invalid_document_id_returns_404(document_adapter):
    with pytest.raises(HTTPException) as error:
        workspace.review_postgres_document(
            CASE_ID,
            "invalid-document-id",
            DocumentUpdate(
                document_type="passport",
                title="Fictional Passport",
                status="verified",
            ),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 404
    assert document_adapter.conn.documents == {}


def test_readiness_empty_registry(document_adapter):
    result = workspace.postgres_document_readiness(
        CASE_ID, identity=ADMIN_A
    )

    assert result['case_id'] == CASE_ID
    assert result['total_documents'] == 0
    assert result['outstanding_documents'] == 0
    assert result['readiness_status'] == 'not_assessed'


def test_readiness_mixed_statuses(document_adapter):
    for status in ('missing', 'requested', 'submitted', 'verified', 'rejected'):
        workspace.create_postgres_document(
            CASE_ID,
            DocumentInput(
                document_type='fictional_test',
                title=f'Fictional {status}',
                status=status,
            ),
            identity=ADMIN_A,
        )

    result = workspace.postgres_document_readiness(
        CASE_ID, identity=ADMIN_A
    )

    assert result['total_documents'] == 5
    assert result['verified_documents'] == 1
    assert result['outstanding_documents'] == 4
    assert result['readiness_status'] == 'action_required'
    assert all(
        result['status_counts'][status] == 1
        for status in ('missing', 'requested', 'submitted', 'verified', 'rejected')
    )


def test_readiness_cross_tenant_denied(document_adapter):
    workspace.create_postgres_document(
        CASE_ID,
        DocumentInput(
            document_type='passport',
            title='Fictional Passport',
            status='verified',
        ),
        identity=ADMIN_A,
    )

    with pytest.raises(HTTPException) as error:
        workspace.postgres_document_readiness(
            CASE_ID, identity=ADMIN_B
        )

    assert error.value.status_code == 404
