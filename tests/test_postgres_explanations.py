"""Sprint 16A: authenticated explanation endpoint tests."""

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import postgres_workspace as workspace
from app.unified import UnifiedRequest, assess_all
from test_unified import profile
from test_postgres_assessments import (
    CASE_ID, TENANT_A, ADMIN_A, ADMIN_B,
    FakeAdapter, add_case,
)


@pytest.fixture
def explanation_data(monkeypatch):
    fake = FakeAdapter()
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

    return fake, assessment_id, assessment


def test_explanation_from_stored_snapshot(explanation_data):
    _, assessment_id, assessment = explanation_data

    result = workspace.explain_postgres_assessment(
        CASE_ID, assessment_id, identity=ADMIN_A
    )

    assert result["assessment_id"] == assessment_id
    assert result["case_id"] == CASE_ID
    assert result["case_version"] == 2

    explanation = result["explanation"]

    assert explanation["overall_status"] == assessment.overall_status
    assert explanation["ruleset"] == assessment.ruleset
    assert explanation["professional_review_required"] is True
    assert "applicant_id" not in explanation

    draft = result["draft"]

    assert draft["provider"] == "local_mock"
    assert draft["professional_review_required"] is True

    for program, screening_result in explanation["program_results"].items():
        assert screening_result in draft["program_explanations"][program]

    programs_with_evidence = {
        item["program"]
        for item in explanation["evidence_items"]
    }

    assert len(draft["follow_up_questions"]) == len(programs_with_evidence)
    assert len(draft["follow_up_questions"]) <= 2

    assert assessment.applicant_id not in str(draft)


def test_cross_tenant_explanation_denied(explanation_data):
    _, assessment_id, _ = explanation_data

    with pytest.raises(HTTPException) as error:
        workspace.explain_postgres_assessment(
            CASE_ID, assessment_id, identity=ADMIN_B
        )

    assert error.value.status_code == 404


def test_invalid_assessment_id_returns_404(explanation_data):
    with pytest.raises(HTTPException) as error:
        workspace.explain_postgres_assessment(
            CASE_ID, "not-a-uuid", identity=ADMIN_A
        )

    assert error.value.status_code == 404


def test_missing_assessment_returns_404(explanation_data):
    with pytest.raises(HTTPException) as error:
        workspace.explain_postgres_assessment(
            CASE_ID, str(uuid4()), identity=ADMIN_A
        )

    assert error.value.status_code == 404


def test_corrupted_assessment_snapshot_returns_500(explanation_data):
    fake, assessment_id, _ = explanation_data

    fake.conn.assessments[(TENANT_A, assessment_id)] = (
        CASE_ID,
        {
            "case_version": 2,
            "assessment": {
                "overall_status": "invalid_status",
            },
        },
    )

    with pytest.raises(HTTPException) as error:
        workspace.explain_postgres_assessment(
            CASE_ID,
            assessment_id,
            identity=ADMIN_A,
        )

    assert error.value.status_code == 500
    assert error.value.detail == (
        "Stored assessment snapshot is invalid"
    )


def test_explanation_rejects_unsupported_ai_provider(
    explanation_data, monkeypatch
):
    from fastapi import HTTPException

    _, assessment_id, _ = explanation_data

    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", "external")

    with pytest.raises(HTTPException) as exc_info:
        workspace.explain_postgres_assessment(
            CASE_ID,
            assessment_id,
            identity=ADMIN_A,
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "AI explanation service unavailable"


def test_ollama_failure_returns_503(explanation_data, monkeypatch):
    from app import ai_factory

    _, assessment_id, _ = explanation_data

    class FailingProvider:
        def generate(self, payload):
            raise RuntimeError("Fictional local model unavailable")

    monkeypatch.setattr(
        ai_factory,
        "get_ai_provider",
        lambda: FailingProvider(),
    )

    with pytest.raises(HTTPException) as error:
        workspace.explain_postgres_assessment(
            CASE_ID,
            assessment_id,
            identity=ADMIN_A,
        )

    assert error.value.status_code == 503
    assert error.value.detail == "AI explanation service unavailable"
