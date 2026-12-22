"""Sprint 16B: local explanation provider.

No network requests, external AI services, or eligibility decisions.
"""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from .ai_explanation import ExplanationPackage


BoundedExplanation = Annotated[
    str, Field(min_length=1, max_length=1000)
]
BoundedQuestion = Annotated[
    str, Field(min_length=1, max_length=300)
]


class ExplanationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["local_mock", "local_ollama"] = "local_mock"
    summary: str = Field(min_length=1, max_length=1000)
    program_explanations: dict[
        Literal["CEC", "FSW"], BoundedExplanation
    ] = Field(min_length=1, max_length=2)
    follow_up_questions: list[BoundedQuestion] = Field(
        default_factory=list,
        max_length=100,
    )
    professional_review_required: Literal[True] = True
    disclaimer: str = (
        "Draft explanation for licensed professional review only. "
        "Not legal advice or an IRCC determination."
    )


class ExplanationProvider(Protocol):
    def generate(
        self,
        package: ExplanationPackage,
    ) -> ExplanationDraft:
        ...


class LocalMockProvider:
    """Deterministic stand-in for a future LLM."""

    def generate(
        self,
        package: ExplanationPackage,
    ) -> ExplanationDraft:
        explanations = {
            program: (
                f"Preliminary screening result: {result}. "
                "A licensed professional must verify the findings."
            )
            for program, result in package.program_results.items()
        }

        questions = [
            f"What supporting evidence is available for "
            f"{item.program} criterion '{item.criterion}'?"
            for item in package.evidence_items
        ]

        return ExplanationDraft(
            summary=package.summary,
            program_explanations=explanations,
            follow_up_questions=questions,
        )
