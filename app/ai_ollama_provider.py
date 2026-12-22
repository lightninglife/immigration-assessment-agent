"""Opt-in local Ollama explanations from privacy-bounded assessment data."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from .ai_payload import SafeAIPayload
from .ai_provider import ExplanationDraft


class LocalOllamaProvider:
    """Generate bounded drafts using the local Ollama HTTP API."""

    URL = "http://127.0.0.1:11434/api/chat"
    MODEL = "qwen3:8b"
    TIMEOUT = 90

    def generate(self, payload: SafeAIPayload) -> ExplanationDraft:
        if not isinstance(payload, SafeAIPayload):
            raise TypeError("SafeAIPayload required")

        request_body = {
            "model": self.MODEL,
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "temperature": 0,
                "num_predict": 500,
            },
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You draft preliminary screening summaries FOR "
                        "licensed Canadian immigration professionals. "
                        "The applicant is NOT necessarily a licensed "
                        "professional. Do not attribute professional "
                        "credentials or other characteristics to the "
                        "applicant. Use ONLY the supplied JSON fields. "
                        "Do not introduce immigration rules, CLB scores, "
                        "thresholds, employment details, document types, "
                        "or applicant facts not present in the JSON. "
                        "Do not claim that an application was submitted "
                        "or is being processed by IRCC. "
                        "Do not determine eligibility or promise approval. "
                        "Use neutral wording such as preliminary screening "
                        "and information available for review. "
                        "Return a JSON object containing summary, "
                        "program_explanations, and follow_up_questions. "
                        "Professional review is always required."
                    ),
                },
                {
                    "role": "user",
                    "content": payload.model_dump_json(),
                },
            ],
        }

        request = Request(
            self.URL,
            data=json.dumps(request_body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.TIMEOUT) as response:
                result = json.load(response)

            content = json.loads(result["message"]["content"])

            draft = ExplanationDraft.model_validate(
                {
                    **content,
                    "provider": "local_ollama",
                    "professional_review_required": True,
                }
            )

            # Never publish model-authored eligibility explanations.
            # The screening engine remains authoritative.
            authoritative = {
                program: (
                    f"Preliminary screening result: {screening_result}. "
                    "A licensed professional must verify the findings."
                )
                for program, screening_result in payload.program_results.items()
            }
            # The safe payload has no document-level facts.
            # Do not publish model-invented evidence requirements.
            questions = [
                f"What additional information should a licensed "
                f"professional review for {program}?"
                for program, status in payload.program_results.items()
                if status == "insufficient_information"
            ]

            return draft.model_copy(
                update={
                    "summary": (
                        "Preliminary Canadian immigration screening "
                        "results are available for professional review. "
                        "CEC (Canadian Experience Class) and "
                        "FSW (Federal Skilled Worker) findings "
                        "must be verified by a licensed professional."
                    ),
                    "program_explanations": authoritative,
                    "follow_up_questions": questions,
                }
            )

        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ValidationError,
        ) as exc:
            raise RuntimeError(
                "Local AI explanation generation failed"
            ) from exc
