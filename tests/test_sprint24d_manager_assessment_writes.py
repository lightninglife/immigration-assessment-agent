"""Sprint 24D: manager-backed assessment write tests."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app import postgres_workspace as workspace


def _case():
    return (
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        1,
        None,
        None,
        {"applicant_id": "fictional-applicant", "consent_to_process": True},
        {},
        "fictional-owner",
    )


def _snapshot():
    return {
        "created_at": "2026-12-22T00:00:00Z",
        "case_version": 1,
        "ruleset": "fictional-test",
        "input_sha256": "fictional-test-only",
        "assessment": {},
    }


def test_manager_persistence_calls_database_function():
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = (
        "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
    )

    workspace._persist_manager_assessment(
        conn,
        _case(),
        "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
        _snapshot(),
    )

    sql, params = conn.execute.call_args.args

    assert "tenant_app.persist_manager_assessment" in sql
    assert len(params) == 6
    assert params[2] == 1


@pytest.mark.parametrize(
    ("message", "expected_detail"),
    [
        (
            "Stale case version",
            "Stale version: refresh case before updating",
        ),
        (
            "Assessment inputs are stale",
            "Assessment inputs changed: refresh case",
        ),
        (
            "Consent is not active",
            "Consent is not active",
        ),
    ],
)
def test_manager_conflicts_return_409(message, expected_detail):
    class DatabaseError(Exception):
        sqlstate = "P0001"

        def __init__(self):
            self.diag = SimpleNamespace(message_primary=message)
            super().__init__(message)

    conn = Mock()
    conn.execute.side_effect = DatabaseError()

    with pytest.raises(HTTPException) as caught:
        workspace._persist_manager_assessment(
            conn,
            _case(),
            "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
            _snapshot(),
        )

    assert caught.value.status_code == 409
    assert caught.value.detail == expected_detail


def test_unexpected_database_error_is_not_hidden():
    conn = Mock()
    conn.execute.side_effect = RuntimeError("database unavailable")

    with pytest.raises(RuntimeError, match="database unavailable"):
        workspace._persist_manager_assessment(
            conn,
            _case(),
            "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
            _snapshot(),
        )


def test_write_provider_flag_off_uses_legacy(monkeypatch):
    legacy = object()
    monkeypatch.delenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED",
        raising=False,
    )
    monkeypatch.setattr(workspace, "adapter", lambda: legacy)
    monkeypatch.setattr(
        workspace,
        "manager_provider",
        lambda: pytest.fail("Manager must not be used"),
    )

    assert workspace._assessment_write_provider() is legacy


def test_write_provider_flag_on_uses_manager(monkeypatch):
    manager = object()
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED", "1"
    )
    monkeypatch.setattr(workspace, "manager_provider", lambda: manager)
    monkeypatch.setattr(
        workspace,
        "adapter",
        lambda: pytest.fail("Legacy adapter must not be used"),
    )

    assert workspace._assessment_write_provider() is manager
