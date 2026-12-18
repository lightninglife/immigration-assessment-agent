"""Privacy-bounded provider interface for future external AI integration.

No network calls. Only SafeAIPayload is accepted.
"""

from typing import Protocol

from .ai_payload import SafeAIPayload
from .ai_provider import ExplanationDraft


class SafeExplanationProvider(Protocol):
    def generate(self, payload: SafeAIPayload) -> ExplanationDraft:
        ...


class LocalSafeProvider:
    """Deterministic provider using only approved payload fields."""

    def generate(self, payload: SafeAIPayload) -> ExplanationDraft:
        if not isinstance(payload, SafeAIPayload):
            raise TypeError("SafeAIPayload required")

        explanations = {
            program: (
                f"Preliminary screening result: {result}. "
                "A licensed professional must verify the findings."
            )
            for program, result in payload.program_results.items()
        }

        return ExplanationDraft(
            summary=(
                "This preliminary screening requires licensed "
                "professional review."
            ),
            program_explanations=explanations,
            follow_up_questions=[
                (
                    f"What supporting evidence is available for "
                    f"{program} screening?"
                )
                for program, count in payload.evidence_counts.items()
                if count > 0
            ],
        )
