"""Sprint 16C: explanation input validation boundaries."""

import pytest
from pydantic import ValidationError

from app.ai_explanation import ExplanationItem, ExplanationPackage


def valid_package():
    return {
        "overall_status": "review_required",
        "evaluated_as_of": "2026-12-17",
        "ruleset": "test-ruleset-v1",
        "program_results": {
            "CEC": "insufficient_information",
            "FSW": "insufficient_information",
        },
        "summary": "Professional review required.",
    }


def test_oversized_criterion_rejected():
    with pytest.raises(ValidationError):
        ExplanationItem(
            program="CEC",
            criterion="x" * 121,
            status="needs_review",
            required_action="Verify evidence.",
        )


def test_oversized_action_rejected():
    with pytest.raises(ValidationError):
        ExplanationItem(
            program="FSW",
            criterion="language",
            status="needs_review",
            required_action="x" * 501,
        )


def test_excessive_evidence_items_rejected():
    data = valid_package()
    data["evidence_items"] = [
        {
            "program": "CEC",
            "criterion": "language",
            "status": "needs_review",
            "required_action": "Verify evidence.",
        }
        for _ in range(101)
    ]

    with pytest.raises(ValidationError):
        ExplanationPackage.model_validate(data)


def test_invalid_overall_status_rejected():
    data = valid_package()
    data["overall_status"] = "guaranteed_approval"

    with pytest.raises(ValidationError):
        ExplanationPackage.model_validate(data)


def test_excessive_program_results_rejected():
    data = valid_package()
    data["program_results"]["OTHER"] = "eligible"

    with pytest.raises(ValidationError):
        ExplanationPackage.model_validate(data)


from app.ai_provider import ExplanationDraft


def valid_draft():
    return {
        "provider": "local_mock",
        "summary": "Professional review required.",
        "program_explanations": {
            "CEC": "Preliminary screening requires review.",
            "FSW": "Preliminary screening requires review.",
        },
        "follow_up_questions": ["What evidence is available?"],
        "professional_review_required": True,
    }


def test_provider_rejects_unknown_program():
    data = valid_draft()
    data["program_explanations"]["OTHER"] = "Guaranteed approval."

    with pytest.raises(ValidationError):
        ExplanationDraft.model_validate(data)


def test_provider_rejects_oversized_explanation():
    data = valid_draft()
    data["program_explanations"]["CEC"] = "x" * 1001

    with pytest.raises(ValidationError):
        ExplanationDraft.model_validate(data)


def test_provider_rejects_oversized_question():
    data = valid_draft()
    data["follow_up_questions"] = ["x" * 301]

    with pytest.raises(ValidationError):
        ExplanationDraft.model_validate(data)


def test_provider_cannot_disable_professional_review():
    data = valid_draft()
    data["professional_review_required"] = False

    with pytest.raises(ValidationError):
        ExplanationDraft.model_validate(data)


def test_provider_rejects_unexpected_fields():
    data = valid_draft()
    data["approval_guaranteed"] = True

    with pytest.raises(ValidationError):
        ExplanationDraft.model_validate(data)
