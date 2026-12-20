"""Sprint 22K: PostgreSQL processing consent parity.

Uses fictional case data and mocked PostgreSQL behavior.
No live database required.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.postgres_workspace import _require_active_postgres_consent


def case_row(*, consent=True, withdrawn_at=None):
    """Minimal fictional PostgreSQL case row."""
    return (
        "fictional-case",
        1,
        None,
        None,
        {
            "applicant_id": "fictional-applicant",
            "consent_to_process": consent,
        },
        {},
        "fictional-owner",
        withdrawn_at,
    )


def test_active_consent_allows_processing():
    assert _require_active_postgres_consent(case_row()) is None


def test_withdrawal_timestamp_blocks_processing():
    with pytest.raises(HTTPException) as error:
        _require_active_postgres_consent(
            case_row(
                withdrawn_at=datetime.now(timezone.utc),
            )
        )

    assert error.value.status_code == 409
    assert "Consent withdrawn" in error.value.detail


def test_inactive_profile_consent_blocks_processing():
    with pytest.raises(HTTPException) as error:
        _require_active_postgres_consent(
            case_row(consent=False)
        )

    assert error.value.status_code == 409
    assert "consent" in error.value.detail.lower()


@pytest.mark.parametrize(
    "function_name",
    [
        "create_postgres_document",
        "review_postgres_document",
        "create_postgres_review",
        "transition_postgres_review",
    ],
)
def test_processing_mutations_lock_and_check_consent(function_name):
    """Guard must follow a locked case lookup in each mutation."""
    source = Path("app/postgres_workspace.py").read_text()

    start = source.index(f"def {function_name}(")
    end = source.find("\n@router.", start + 1)
    if end == -1:
        end = len(source)

    section = source[start:end]

    locked_lookup = (
        "case = _visible_case(conn, case_id, identity, lock=True)"
    )
    guard = "_require_active_postgres_consent(case)"

    assert locked_lookup in section
    assert guard in section
    assert section.index(locked_lookup) < section.index(guard)
