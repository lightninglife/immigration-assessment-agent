"""Sprint 21E: read-only SQLite retention reporting.

All case identifiers and records are fictional.
"""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import operations


@pytest.fixture
def retention_db(tmp_path):
    path = tmp_path / "retention.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE cases (
                id TEXT PRIMARY KEY,
                applicant_id TEXT NOT NULL,
                profile_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)

        for case_id, age in (
            ("fictional-old-case", 400),
            ("fictional-boundary-case", 365),
            ("fictional-recent-case", 30),
        ):
            conn.execute(
                """
                INSERT INTO cases
                    (id, applicant_id, profile_json, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    case_id,
                    "fictional-applicant-secret",
                    '{"sensitive_test_field":"do-not-expose"}',
                    (now - timedelta(days=age)).isoformat(),
                ),
            )

    return path


def test_retention_report_identifies_inactive_cases_without_pii(retention_db):
    report = operations.retention_report(
        days=365,
        db=retention_db,
        as_of=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
    )

    assert report["threshold_days"] == 365
    assert report["candidate_count"] == 2

    ids = {item["case_id"] for item in report["candidates"]}
    assert ids == {
        "fictional-old-case",
        "fictional-boundary-case",
    }

    assert "fictional-applicant-secret" not in str(report)
    assert "do-not-expose" not in str(report)


def test_retention_report_rejects_invalid_threshold(retention_db):
    with pytest.raises(ValueError):
        operations.retention_report(
            days=0,
            db=retention_db,
            as_of=datetime.now(timezone.utc),
        )


def test_retention_report_does_not_modify_database(retention_db):
    with sqlite3.connect(retention_db) as conn:
        before = conn.execute(
            "SELECT id, applicant_id, profile_json, updated_at "
            "FROM cases ORDER BY id"
        ).fetchall()

    operations.retention_report(
        days=365,
        db=retention_db,
        as_of=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
    )

    with sqlite3.connect(retention_db) as conn:
        after = conn.execute(
            "SELECT id, applicant_id, profile_json, updated_at "
            "FROM cases ORDER BY id"
        ).fetchall()

    assert after == before


def test_retention_report_normalizes_timezone_offsets(retention_db):
    with sqlite3.connect(retention_db) as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("2025-12-20T07:00:00-05:00", "fictional-boundary-case"),
        )

    report = operations.retention_report(
        days=365,
        db=retention_db,
        as_of=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
    )

    assert report["candidate_count"] == 2
    boundary = next(
        item for item in report["candidates"]
        if item["case_id"] == "fictional-boundary-case"
    )
    assert boundary["updated_at"] == "2025-12-20T12:00:00+00:00"


def test_retention_report_rejects_naive_timestamps(retention_db):
    with sqlite3.connect(retention_db) as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("2025-12-20T12:00:00", "fictional-boundary-case"),
        )

    with pytest.raises(ValueError, match="timezone-aware"):
        operations.retention_report(
            days=365,
            db=retention_db,
            as_of=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        )


def run_retention_cli(db_path, *arguments):
    import os
    import subprocess
    import sys

    environment = os.environ.copy()
    environment["IMMIGRATION_DB_PATH"] = str(db_path)

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "app.operations",
            "retention-report",
            *arguments,
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_retention_cli_returns_json(retention_db):
    import json

    result = run_retention_cli(retention_db, "--days", "365")

    assert result.returncode == 0, result.stderr

    report = json.loads(result.stdout)

    assert report["threshold_days"] == 365
    assert isinstance(report["candidate_count"], int)
    assert isinstance(report["candidates"], list)
    assert "fictional-applicant-secret" not in result.stdout
    assert "do-not-expose" not in result.stdout


def test_retention_cli_rejects_invalid_threshold(retention_db):
    result = run_retention_cli(retention_db, "--days", "0")

    assert result.returncode != 0
    assert "positive integer" in result.stderr


def test_retention_cli_does_not_create_missing_database(tmp_path):
    missing = tmp_path / "nonexistent.sqlite3"

    result = run_retention_cli(missing, "--days", "365")

    assert result.returncode != 0
    assert not missing.exists()
    assert "Database does not exist" in result.stderr


def test_retention_report_rejects_malformed_timestamp(retention_db):
    with sqlite3.connect(retention_db) as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            ("not-a-valid-timestamp", "fictional-old-case"),
        )

    with pytest.raises(ValueError, match="Invalid timestamp"):
        operations.retention_report(
            days=365,
            db=retention_db,
            as_of=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        )
