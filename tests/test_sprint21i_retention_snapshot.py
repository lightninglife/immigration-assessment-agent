"""Sprint 21I: consistent SQLite retention-preview snapshots.

Fictional applicant records only.
"""

from contextlib import contextmanager

import pytest

import app.workspace as workspace
from app.security import create_user
from tests.test_sprint21g_retention_pagination import (
    PASSWORD,
    client,
    create_old_case,
    isolated_database,
    login,
)


@pytest.fixture(autouse=True)
def isolated_sprint21i_database(isolated_database):
    yield


def test_retention_queries_share_explicit_read_transaction(monkeypatch):
    create_user("snapshot_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("snapshot_admin")
    create_old_case(admin, "fictional-snapshot-case", 500)

    original_connection = workspace.connection
    statements = []

    @contextmanager
    def traced_connection():
        with original_connection() as conn:
            conn.set_trace_callback(statements.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(workspace, "connection", traced_connection)

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 1, "offset": 0},
    )

    assert response.status_code == 200, response.text
    assert response.json()["candidate_count"] == 1

    statements = [statement.strip().upper() for statement in statements]

    begin_positions = [
        index for index, statement in enumerate(statements)
        if statement.startswith("BEGIN DEFERRED")
    ]
    validation_positions = [
        index for index, statement in enumerate(statements)
        if "COUNT(RETENTION_UTC_TIMESTAMP" in statement
    ]
    pagination_positions = [
        index for index, statement in enumerate(statements)
        if "LIMIT" in statement and "OFFSET" in statement
        and "FROM CASES" in statement
    ]

    assert len(begin_positions) == 1, statements
    assert validation_positions, statements
    assert pagination_positions, statements
    assert (
        begin_positions[0]
        < validation_positions[0]
        < pagination_positions[0]
    )


def test_concurrent_update_preserves_retention_snapshot(monkeypatch):
    """Count and page must use the same snapshot during a concurrent write."""
    import sqlite3
    from datetime import datetime, timezone

    create_user("snapshot_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("snapshot_admin")

    first = create_old_case(admin, "fictional-first", 500)
    second = create_old_case(admin, "fictional-second", 400)

    # WAL permits a writer to commit while an existing reader
    # continues observing its original snapshot.
    with workspace.connection() as conn:
        mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        assert mode.lower() == "wal"

    original_connection = workspace.connection
    injected = {"done": False, "committed": False, "error": None}

    @contextmanager
    def concurrent_connection():
        with original_connection() as conn:

            def trace(statement):
                if injected["done"]:
                    return

                if (
                    "SELECT COUNT(*)" in statement.upper()
                    and "RETENTION_UTC_TIMESTAMP" in statement.upper()
                ):
                    injected["done"] = True

                    writer = sqlite3.connect(
                        str(workspace.db_path()), timeout=5
                    )
                    try:
                        writer.execute(
                            "UPDATE cases SET updated_at=? WHERE id=?",
                            (datetime.now(timezone.utc).isoformat(), second),
                        )
                        writer.commit()
                        injected["committed"] = True
                    except Exception as exc:
                        injected["error"] = repr(exc)
                    finally:
                        writer.close()

            conn.set_trace_callback(trace)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(workspace, "connection", concurrent_connection)

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 10, "offset": 0},
    )

    assert injected["done"]
    assert injected["error"] is None, injected["error"]
    assert injected["committed"], "Concurrent writer did not commit"
    assert response.status_code == 200, response.text

    report = response.json()
    assert report["candidate_count"] == 2
    assert {
        item["case_id"] for item in report["candidates"]
    } == {first, second}

    # The concurrent update must still have committed successfully.
    with original_connection() as conn:
        updated = conn.execute(
            "SELECT updated_at FROM cases WHERE id=?",
            (second,),
        ).fetchone()[0]

    assert updated == report["as_of"] or (
        datetime.fromisoformat(updated) > datetime.fromisoformat(
            report["cutoff"]
        )
    )


def test_invalid_timestamp_rolls_back_read_transaction(monkeypatch):
    """Invalid timestamps must not leave a read transaction open."""
    create_user("snapshot_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("snapshot_admin")

    case_id = create_old_case(
        admin, "fictional-invalid-snapshot", 500
    )

    with workspace.connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("invalid-timestamp", case_id),
        )

    original_connection = workspace.connection
    observed = {"rolled_back": False, "closed": False}

    @contextmanager
    def monitored_connection():
        with original_connection() as conn:
            try:
                yield conn
            except Exception:
                observed["rolled_back"] = conn.in_transaction
                raise
            finally:
                observed["closed"] = True

    monkeypatch.setattr(
        workspace, "connection", monitored_connection
    )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365},
    )

    assert response.status_code == 500
    assert "Invalid case timestamp" in response.text
    assert "fictional-invalid-snapshot" not in response.text

    assert observed["rolled_back"]
    assert observed["closed"]

    # Confirm another connection can still write successfully.
    with original_connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("2026-01-01T00:00:00+00:00", case_id),
        )

    with original_connection() as conn:
        row = conn.execute(
            "SELECT updated_at FROM cases WHERE id=?",
            (case_id,),
        ).fetchone()

    assert row["updated_at"] == "2026-01-01T00:00:00+00:00"
