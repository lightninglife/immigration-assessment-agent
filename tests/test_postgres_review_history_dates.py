"""Sprint 20R: review-history UTC date-boundary tests.

Fictional data only. No live PostgreSQL required.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from app import postgres_workspace as workspace


def test_review_history_utc_date_boundaries(monkeypatch):
    tenant_id = str(uuid4())
    case_id = str(uuid4())
    assessment_id = str(uuid4())
    review_id = str(uuid4())

    queries = []

    class Result:
        def __init__(self, row=None, rows=None):
            self.row = row
            self.rows = rows or []

        def fetchone(self):
            return self.row

        def fetchall(self):
            return self.rows

    class Connection:
        def execute(self, sql, params=None):
            queries.append((sql, params))

            if "FROM tenant_app.assessment_reviews AS r" in sql:
                return Result(row=(review_id,))

            if "SELECT COUNT(*)" in sql:
                return Result(row=(0,))

            if "FROM tenant_app.assessment_review_events" in sql:
                return Result(rows=[])

            raise AssertionError(f"Unexpected SQL: {sql}")

    class Adapter:
        @contextmanager
        def tenant_transaction(self, tenant):
            assert tenant == tenant_id
            yield Connection()

    monkeypatch.setattr(workspace, "adapter", lambda: Adapter())
    monkeypatch.setattr(
        workspace,
        "_visible_case",
        lambda conn, case, identity: (case_id,),
    )

    from datetime import date

    response = workspace.get_postgres_review_history(
        case_id=case_id,
        assessment_id=assessment_id,
        review_id=review_id,
        limit=2,
        offset=0,
        from_date=date(2026, 12, 19),
        to_date=date(2026, 12, 19),
        identity={
            "id": "fictional-reviewer",
            "role": "reviewer",
            "tenant_id": tenant_id,
        },
    )

    assert response["total"] == 0
    assert response["items"] == []

    event_queries = [
        (sql, params)
        for sql, params in queries
        if "FROM tenant_app.assessment_review_events" in sql
    ]
    assert len(event_queries) == 2

    start = datetime(2026, 12, 19, tzinfo=timezone.utc)
    end = datetime(2026, 12, 20, tzinfo=timezone.utc)

    for sql, params in event_queries:
        assert "created_at >= %s" in sql
        assert "created_at < %s" in sql
        assert params[:4] == [tenant_id, review_id, start, end]

    assert event_queries[1][1][-2:] == [3, 0]
