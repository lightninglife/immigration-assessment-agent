"""Sprint 20S: CSV export security tests.

Fictional data only. No live PostgreSQL required.
"""

import pytest

from app.postgres_workspace import _csv_safe


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=1+1", "'=1+1"),
        ("+SUM(1,2)", "'+SUM(1,2)"),
        ("-1+2", "'-1+2"),
        ("@SUM(1,2)", "'@SUM(1,2)"),
        ("  =1+1", "'  =1+1"),
        ("\t=1+1", "'\t=1+1"),
        ("\r=1+1", "'\r=1+1"),
        ("\n=1+1", "'\n=1+1"),
        ("Normal review notes", "Normal review notes"),
        ("", ""),
        (None, ""),
    ],
)
def test_csv_formula_injection_protection(value, expected):
    assert _csv_safe(value) == expected


def test_csv_export_rejects_more_than_1000_events(monkeypatch):
    """Oversized exports must fail rather than return incomplete CSV."""
    from fastapi import HTTPException
    from app import postgres_workspace as workspace

    def fake_history(**kwargs):
        assert kwargs["limit"] == 1000
        assert kwargs["offset"] == 0
        return {
            "total": 1001,
            "has_more": True,
            "items": [],
        }

    monkeypatch.setattr(
        workspace,
        "get_postgres_review_history",
        fake_history,
    )

    with pytest.raises(HTTPException) as exc:
        workspace.export_postgres_review_history(
            case_id="fictional-case",
            assessment_id="00000000-0000-4000-8000-000000000001",
            review_id="00000000-0000-4000-8000-000000000002",
            from_date=None,
            to_date=None,
            identity={
                "id": "fictional-reviewer",
                "role": "reviewer",
                "tenant_id": "fictional-tenant",
            },
        )

    assert exc.value.status_code == 413
    assert "1000" in str(exc.value.detail)
