"""Minimal, structured payload for future external AI providers.

No applicant identifiers, free-text evidence, or raw documents.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .ai_explanation import ExplanationPackage
from .unified import RULESET as UNIFIED_RULESET


def validate_ruleset(value: str) -> str:
    if value != UNIFIED_RULESET:
        raise ValueError('Unsupported unified assessment ruleset')
    return value


ProgramResult = Literal[
    "eligible",
    "not_eligible",
    "insufficient_information",
]


class SafeAIPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall_status: Literal[
        "potential_pathway_identified",
        "review_required",
        "no_pathway_identified",
    ]
    ruleset: Annotated[
        str, Field(min_length=1, max_length=120)
    ]
    program_results: dict[
        Literal["CEC", "FSW"], ProgramResult
    ] = Field(min_length=1, max_length=2)
    evidence_counts: dict[
        Literal["CEC", "FSW"],
        Annotated[int, Field(strict=True, ge=0, le=100)],
    ] = Field(min_length=1, max_length=2)


    @field_validator('ruleset')
    @classmethod
    def enforce_ruleset(cls, value: str) -> str:
        return validate_ruleset(value)


def build_safe_ai_payload(
    package: ExplanationPackage,
) -> SafeAIPayload:
    """Construct an allowlisted payload without copying free text."""

    counts = {"CEC": 0, "FSW": 0}

    for item in package.evidence_items:
        counts[item.program] += 1

    return SafeAIPayload(
        overall_status=package.overall_status,
        ruleset=package.ruleset,
        program_results=package.program_results,
        evidence_counts=counts,
    )
