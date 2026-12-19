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


@pytest.mark.parametrize(
    ("total", "has_more", "expected_status"),
    [
        (999, False, 200),
        (1000, False, 200),
        (1001, True, 413),
        (1000, True, 413),
    ],
)
def test_csv_export_event_boundaries(
    monkeypatch, total, has_more, expected_status
):
    """CSV export must not silently truncate audit history."""
    from fastapi import HTTPException
    from app import postgres_workspace as workspace

    def fake_history(**kwargs):
        assert kwargs["limit"] == 1000
        assert kwargs["offset"] == 0

        return {
            "review_id": "00000000-0000-4000-8000-000000000002",
            "total": total,
            "has_more": has_more,
            "items": [],
        }

    monkeypatch.setattr(
        workspace,
        "get_postgres_review_history",
        fake_history,
    )

    kwargs = {
        "case_id": "fictional-case",
        "assessment_id": "00000000-0000-4000-8000-000000000001",
        "review_id": "00000000-0000-4000-8000-000000000002",
        "from_date": None,
        "to_date": None,
        "identity": {
            "id": "fictional-reviewer",
            "role": "reviewer",
            "tenant_id": "fictional-tenant",
        },
    }

    if expected_status == 413:
        with pytest.raises(HTTPException) as exc:
            workspace.export_postgres_review_history(**kwargs)
        assert exc.value.status_code == 413
    else:
        response = workspace.export_postgres_review_history(**kwargs)
        assert response.status_code == 200
        assert response.media_type == "text/csv"


@pytest.mark.parametrize(
    "value",
    [
        "\x00=1+1",
        "\x1b=1+1",
        "\ufeff=1+1",
        "\u200b=1+1",
        "\t\r\n=1+1",
    ],
)
def test_csv_formula_control_character_hardening(value):
    """Control characters must not conceal formula prefixes."""
    from app.postgres_workspace import _csv_safe

    result = _csv_safe(value)

    assert result.startswith("'"), (
        f"Potentially unsafe CSV value: {value!r}"
    )


def test_csv_export_exactly_1000_rows(monkeypatch):
    """A 1000-event export must contain every event."""
    import csv
    import io
    from app import postgres_workspace as workspace

    review_id = "00000000-0000-4000-8000-000000000002"

    events = [
        {
            "id": f"fictional-event-{i:04d}",
            "actor_id": "fictional-reviewer",
            "from_status": "draft",
            "to_status": "in_review",
            "notes": f"Fictional event {i}",
            "created_at": "2026-12-19T12:00:00+00:00",
        }
        for i in range(1000)
    ]

    def fake_history(**kwargs):
        assert kwargs["limit"] == 1000
        assert kwargs["offset"] == 0
        return {
            "review_id": review_id,
            "total": 1000,
            "has_more": False,
            "items": events,
        }

    monkeypatch.setattr(
        workspace,
        "get_postgres_review_history",
        fake_history,
    )

    response = workspace.export_postgres_review_history(
        case_id="fictional-case",
        assessment_id="00000000-0000-4000-8000-000000000001",
        review_id=review_id,
        from_date=None,
        to_date=None,
        identity={
            "id": "fictional-reviewer",
            "role": "reviewer",
            "tenant_id": "fictional-tenant",
        },
    )

    assert response.status_code == 200

    rows = list(
        csv.DictReader(io.StringIO(response.body.decode("utf-8")))
    )

    assert len(rows) == 1000
    assert rows[0]["id"] == "fictional-event-0000"
    assert rows[-1]["id"] == "fictional-event-0999"
