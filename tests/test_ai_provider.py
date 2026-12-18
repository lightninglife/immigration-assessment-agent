"""Sprint 16B: local explanation provider tests."""

from datetime import date

from app.ai_explanation import prepare_explanation
from app.ai_provider import LocalMockProvider
from app.unified import UnifiedRequest, assess_all
from test_unified import profile


def build_package():
    assessment = assess_all(
        UnifiedRequest(
            profile=profile(),
            as_of=date(2026, 12, 17),
        )
    )
    return assessment, prepare_explanation(assessment)


def test_local_provider_generates_draft():
    assessment, package = build_package()

    draft = LocalMockProvider().generate(package)

    assert draft.provider == "local_mock"
    assert draft.summary == package.summary
    assert draft.professional_review_required is True
    assert "licensed professional" in draft.disclaimer

    assert set(draft.program_explanations) == set(
        package.program_results
    )


def test_local_provider_preserves_program_results():
    assessment, package = build_package()

    draft = LocalMockProvider().generate(package)

    for program, result in package.program_results.items():
        assert result in draft.program_explanations[program]


def test_local_provider_generates_evidence_questions():
    assessment, package = build_package()

    draft = LocalMockProvider().generate(package)

    assert len(draft.follow_up_questions) == len(
        package.evidence_items
    )

    for item, question in zip(
        package.evidence_items,
        draft.follow_up_questions,
    ):
        assert item.program in question
        assert item.criterion in question


def test_local_provider_does_not_expose_applicant_id():
    assessment, package = build_package()

    draft = LocalMockProvider().generate(package)

    assert assessment.applicant_id not in draft.model_dump_json()
    assert "applicant_id" not in draft.model_dump()
