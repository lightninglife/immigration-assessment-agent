"""Tests for the opt-in local Ollama explanation provider."""

import json
from urllib.error import URLError

import pytest

from app.ai_ollama_provider import LocalOllamaProvider
from app.ai_payload import SafeAIPayload
from app.unified import RULESET


@pytest.fixture
def payload():
    return SafeAIPayload(
        overall_status="review_required",
        ruleset=RULESET,
        program_results={
            "CEC": "insufficient_information",
            "FSW": "insufficient_information",
        },
        evidence_counts={"CEC": 1, "FSW": 0},
    )


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def read(self, *args):
        return json.dumps(self.content).encode("utf-8")

    def __exit__(self, *args):
        return False


def valid_content():
    return {
        "summary": "Professional review is required.",
        "program_explanations": {
            "CEC": "CEC: insufficient_information. Review required.",
            "FSW": "FSW: insufficient_information. Review required.",
        },
        "follow_up_questions": [
            "What evidence is available for professional review?"
        ],
    }


def mock_response(content):
    return FakeResponse({
        "message": {"content": json.dumps(content)}
    })


def test_success_and_privacy(monkeypatch, payload):
    def fake_urlopen(request, timeout):
        assert request.full_url == LocalOllamaProvider.URL
        assert timeout == 90

        body = json.loads(request.data)
        assert body["model"] == "qwen3:8b"
        assert body["stream"] is False

        sent = json.loads(body["messages"][1]["content"])
        assert set(sent) == {
            "overall_status",
            "ruleset",
            "program_results",
            "evidence_counts",
        }
        assert "applicant_id" not in json.dumps(body)

        return mock_response(valid_content())

    monkeypatch.setattr(
        "app.ai_ollama_provider.urlopen", fake_urlopen
    )

    draft = LocalOllamaProvider().generate(payload)

    assert draft.provider == "local_ollama"
    assert draft.professional_review_required is True
    assert set(draft.program_explanations) == {"CEC", "FSW"}


def test_connection_failure(monkeypatch, payload):
    def fail(*args, **kwargs):
        raise URLError("Connection refused")

    monkeypatch.setattr("app.ai_ollama_provider.urlopen", fail)

    with pytest.raises(
        RuntimeError, match="Local AI explanation generation failed"
    ):
        LocalOllamaProvider().generate(payload)


def test_invalid_json_rejected(monkeypatch, payload):
    monkeypatch.setattr(
        "app.ai_ollama_provider.urlopen",
        lambda *args, **kwargs: FakeResponse({
            "message": {"content": "not-json"}
        }),
    )

    with pytest.raises(RuntimeError):
        LocalOllamaProvider().generate(payload)


def test_missing_model_status_cannot_override_screening(
    monkeypatch, payload
):
    content = valid_content()
    content["program_explanations"]["CEC"] = (
        "The applicant is definitely eligible."
    )

    monkeypatch.setattr(
        "app.ai_ollama_provider.urlopen",
        lambda *args, **kwargs: mock_response(content),
    )

    draft = LocalOllamaProvider().generate(payload)

    assert draft.program_explanations["CEC"] == (
        "Preliminary screening result: insufficient_information. "
        "A licensed professional must verify the findings."
    )
    assert "definitely eligible" not in (
        draft.program_explanations["CEC"]
    )


def test_wrong_input_type_rejected():
    with pytest.raises(TypeError, match="SafeAIPayload required"):
        LocalOllamaProvider().generate({"applicant_id": "fictional"})


def test_model_cannot_override_program_explanations(
    monkeypatch, payload
):
    content = valid_content()
    content["program_explanations"]["CEC"] = (
        "insufficient_information. "
        "The applicant is guaranteed approval."
    )

    monkeypatch.setattr(
        "app.ai_ollama_provider.urlopen",
        lambda *args, **kwargs: mock_response(content),
    )

    draft = LocalOllamaProvider().generate(payload)

    assert "guaranteed approval" not in (
        draft.program_explanations["CEC"]
    )
    assert "insufficient_information" in (
        draft.program_explanations["CEC"]
    )
    assert draft.professional_review_required is True
