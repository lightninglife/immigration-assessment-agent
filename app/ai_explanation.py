"""Prepare deterministic, bounded explanations for professional review.

No model calls, legal determinations, or applicant identifiers are included.
"""

from typing import Literal

from pydantic import BaseModel, Field

from .unified import UnifiedAssessment


class ExplanationItem(BaseModel):
    program: Literal["CEC", "FSW"]
    criterion: str = Field(min_length=1, max_length=120)
    status: Literal["met", "not_met", "needs_review"]
    required_action: str = Field(min_length=1, max_length=500)


class ExplanationPackage(BaseModel):
    overall_status: Literal[
        "potential_pathway_identified",
        "review_required",
        "no_pathway_identified",
    ]
    evaluated_as_of: str = Field(min_length=10, max_length=10)
    ruleset: str = Field(min_length=1, max_length=120)
    program_results: dict[str, str] = Field(max_length=2)
    summary: str = Field(min_length=1, max_length=600)
    evidence_items: list[ExplanationItem] = Field(
        default_factory=list,
        max_length=100,
    )
    professional_review_required: bool = True
    disclaimer: str = (
        "Preliminary decision support only. A licensed immigration "
        "professional must verify findings and current requirements. "
        "This is not legal advice or an IRCC determination."
    )


_SUMMARIES = {
    "potential_pathway_identified": (
        "At least one program has a potentially eligible preliminary "
        "screening result. Professional verification is required."
    ),
    "review_required": (
        "The preliminary screening requires additional evidence "
        "or professional review before conclusions can be drawn."
    ),
    "no_pathway_identified": (
        "Neither screened program identified a potential pathway "
        "under the evaluated inputs. Professional review remains required."
    ),
}


def prepare_explanation(
    assessment: UnifiedAssessment,
) -> ExplanationPackage:
    """Use only structured outputs from the deterministic rules engine."""

    return ExplanationPackage(
        overall_status=assessment.overall_status,
        evaluated_as_of=assessment.as_of.isoformat(),
        ruleset=assessment.ruleset,
        program_results={
            name.upper(): result.result
            for name, result in assessment.programs.items()
        },
        summary=_SUMMARIES[assessment.overall_status],
        evidence_items=[
            ExplanationItem(
                program=item.program,
                criterion=item.criterion,
                status=item.status,
                required_action=item.action,
            )
            for item in assessment.evidence_checklist
        ],
    )
