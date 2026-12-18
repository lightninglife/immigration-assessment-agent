"""Sprint 16A: deterministic explanation preparation tests."""

from datetime import date

from app.ai_explanation import prepare_explanation
from app.unified import UnifiedRequest, assess_all
from test_unified import profile


def test_explanation_preserves_screening_results():
    assessment = assess_all(
        UnifiedRequest(
            profile=profile(),
            as_of=date(2026, 12, 17),
        )
    )

    explanation = prepare_explanation(assessment)

    assert explanation.overall_status == assessment.overall_status
    assert explanation.ruleset == assessment.ruleset
    assert explanation.evaluated_as_of == "2026-12-17"
    assert explanation.professional_review_required is True

    for name, result in assessment.programs.items():
        assert explanation.program_results[name.upper()] == result.result


def test_explanation_excludes_applicant_identifier():
    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )

    explanation = prepare_explanation(assessment)
    serialized = explanation.model_dump_json()

    assert assessment.applicant_id not in serialized
    assert "applicant_id" not in explanation.model_fields_set


def test_explanation_preserves_evidence_items():
    assessment = assess_all(
        UnifiedRequest(profile=profile())
    )

    explanation = prepare_explanation(assessment)

    assert len(explanation.evidence_items) == len(
        assessment.evidence_checklist
    )

    for original, prepared in zip(
        assessment.evidence_checklist,
        explanation.evidence_items,
    ):
        assert prepared.program == original.program
        assert prepared.criterion == original.criterion
        assert prepared.status == original.status
        assert prepared.required_action == original.action
