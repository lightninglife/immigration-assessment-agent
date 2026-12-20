"""Sprint 21H: retention query correctness and scaling safeguards.

Fictional applicant data only.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.workspace import connection
from tests.test_sprint21g_retention_pagination import (
    PASSWORD,
    client,
    create_old_case,
    isolated_database,
    login,
)
from app.security import create_user


@pytest.fixture(autouse=True)
def isolated_sprint21h_database(isolated_database):
    yield


def test_timezone_offsets_order_by_utc_instant():
    create_user("scaling_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("scaling_admin")

    first = create_old_case(admin, "fictional-first", 500)
    second = create_old_case(admin, "fictional-second", 499)

    base = datetime.now(timezone.utc) - timedelta(days=500)

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (base.astimezone(
                timezone(timedelta(hours=12))
            ).isoformat(), first),
        )
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ((base + timedelta(hours=1)).astimezone(
                timezone(timedelta(hours=-10))
            ).isoformat(), second),
        )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 1, "offset": 0},
    )

    assert response.status_code == 200, response.text
    assert response.json()["candidate_count"] == 2
    assert [
        item["case_id"] for item in response.json()["candidates"]
    ] == [first]


def test_malformed_timestamp_outside_page_still_fails():
    create_user("scaling_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("scaling_admin")

    create_old_case(admin, "fictional-valid", 500)
    malformed = create_old_case(admin, "fictional-invalid", 400)

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("not-a-timestamp", malformed),
        )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 1, "offset": 0},
    )

    assert response.status_code == 500
    assert malformed not in response.text
    assert "fictional-invalid" not in response.text


def test_retention_preview_uses_sql_pagination(monkeypatch):
    """Require SQLite to paginate the candidate query."""
    from contextlib import contextmanager
    import app.workspace as workspace

    create_user("scaling_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("scaling_admin")

    create_old_case(admin, "fictional-oldest", 500)
    create_old_case(admin, "fictional-middle", 450)
    create_old_case(admin, "fictional-newest", 400)

    original_connection = workspace.connection
    executed_queries = []

    @contextmanager
    def traced_connection():
        with original_connection() as conn:
            conn.set_trace_callback(executed_queries.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(workspace, "connection", traced_connection)

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 1, "offset": 1},
    )

    assert response.status_code == 200, response.text
    assert response.json()["candidate_count"] == 3
    assert len(response.json()["candidates"]) == 1

    candidate_queries = [
        query.upper()
        for query in executed_queries
        if "FROM CASES" in query.upper()
        and "UPDATED_AT" in query.upper()
        and "SELECT" in query.upper()
    ]

    assert candidate_queries, executed_queries
    assert any(
        "LIMIT" in query and "OFFSET" in query
        and "TENANT_ID" in query
        for query in candidate_queries
    ), candidate_queries
