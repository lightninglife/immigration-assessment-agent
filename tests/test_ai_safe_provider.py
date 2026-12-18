"""Sprint 16C: privacy-bounded provider regression tests."""

import pytest

from app.ai_explanation import ExplanationItem, ExplanationPackage
from app.ai_payload import build_safe_ai_payload
from app.ai_safe_provider import LocalSafeProvider
from app.unified import RULESET


def make_package():
    return ExplanationPackage(
        overall_status="review_required",
        evaluated_as_of="2026-12-17",
        ruleset=RULESET,
        program_results={
            "CEC": "insufficient_information",
            "FSW": "insufficient_information",
        },
        summary="PRIVATE-SUMMARY-MARKER",
        evidence_items=[
            ExplanationItem(
                program="CEC",
                criterion="PRIVATE-CRITERION-MARKER",
                status="needs_review",
                required_action="PRIVATE-ACTION-MARKER",
            ),
        ],
    )


def test_safe_provider_generates_valid_draft():
    payload = build_safe_ai_payload(make_package())
    draft = LocalSafeProvider().generate(payload)

    assert draft.provider == "local_mock"
    assert draft.professional_review_required is True
    assert set(draft.program_explanations) == {"CEC", "FSW"}
    assert len(draft.follow_up_questions) == 1


def test_safe_provider_excludes_private_evidence():
    payload = build_safe_ai_payload(make_package())
    draft = LocalSafeProvider().generate(payload)
    output = draft.model_dump_json()

    assert "PRIVATE-SUMMARY-MARKER" not in output
    assert "PRIVATE-CRITERION-MARKER" not in output
    assert "PRIVATE-ACTION-MARKER" not in output


def test_safe_provider_rejects_full_explanation_package():
    with pytest.raises(TypeError, match="SafeAIPayload required"):
        LocalSafeProvider().generate(make_package())


def test_safe_provider_preserves_program_results():
    payload = build_safe_ai_payload(make_package())
    draft = LocalSafeProvider().generate(payload)

    for program, result in payload.program_results.items():
        assert result in draft.program_explanations[program]
