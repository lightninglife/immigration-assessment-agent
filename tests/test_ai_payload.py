"""Sprint 16C: external AI payload privacy boundary."""

import pytest
from pydantic import ValidationError

from app.ai_explanation import ExplanationItem, ExplanationPackage
from app.ai_payload import SafeAIPayload, build_safe_ai_payload
from app.unified import RULESET as UNIFIED_RULESET


def make_package():
    return ExplanationPackage(
        overall_status="review_required",
        evaluated_as_of="2026-12-17",
        ruleset=UNIFIED_RULESET,
        program_results={
            "CEC": "insufficient_information",
            "FSW": "insufficient_information",
        },
        summary="Professional review required.",
        evidence_items=[
            ExplanationItem(
                program="CEC",
                criterion="fictional-private-detail",
                status="needs_review",
                required_action="Do not transmit fictional-private-detail.",
            ),
            ExplanationItem(
                program="FSW",
                criterion="education",
                status="needs_review",
                required_action="Verify education.",
            ),
        ],
    )


def test_payload_contains_only_approved_fields():
    data = build_safe_ai_payload(make_package()).model_dump()

    assert set(data) == {
        "overall_status",
        "ruleset",
        "program_results",
        "evidence_counts",
    }


def test_payload_excludes_free_text_evidence():
    data = build_safe_ai_payload(make_package()).model_dump_json()

    assert "fictional-private-detail" not in data
    assert "Do not transmit" not in data
    assert "education" not in data


def test_payload_preserves_program_results():
    payload = build_safe_ai_payload(make_package())

    assert payload.program_results == {
        "CEC": "insufficient_information",
        "FSW": "insufficient_information",
    }
    assert payload.evidence_counts == {"CEC": 1, "FSW": 1}


def test_payload_rejects_unexpected_fields():
    data = build_safe_ai_payload(make_package()).model_dump()
    data["applicant_id"] = "fictional-123"

    with pytest.raises(ValidationError):
        SafeAIPayload.model_validate(data)


def test_payload_rejects_unknown_program():
    data = build_safe_ai_payload(make_package()).model_dump()
    data["program_results"]["OTHER"] = "eligible"

    with pytest.raises(ValidationError):
        SafeAIPayload.model_validate(data)


def test_payload_rejects_invalid_result():
    data = build_safe_ai_payload(make_package()).model_dump()
    data["program_results"]["CEC"] = "guaranteed_approval"

    with pytest.raises(ValidationError):
        SafeAIPayload.model_validate(data)


@pytest.mark.parametrize(
    "invalid_count",
    [-1, 101, 1.5, "5", True],
)
def test_payload_rejects_invalid_evidence_count(invalid_count):
    data = build_safe_ai_payload(make_package()).model_dump()
    data["evidence_counts"]["CEC"] = invalid_count

    with pytest.raises(ValidationError):
        SafeAIPayload.model_validate(data)


def test_payload_rejects_unknown_evidence_program():
    data = build_safe_ai_payload(make_package()).model_dump()
    data["evidence_counts"]["OTHER"] = 1

    with pytest.raises(ValidationError):
        SafeAIPayload.model_validate(data)


def test_payload_rejects_unsupported_ruleset():
    data = build_safe_ai_payload(make_package()).model_dump()
    data["ruleset"] = "UNAUTHORIZED-screen-2099-01-01-v1"

    with pytest.raises(ValidationError, match="Unsupported unified assessment ruleset"):
        SafeAIPayload.model_validate(data)
