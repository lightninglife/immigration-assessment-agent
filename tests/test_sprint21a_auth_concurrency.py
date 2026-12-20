"""Sprint 21A: concurrent authentication throttling regression."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException

from app import security


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "auth-concurrency.sqlite3"),
    )
    return tmp_path


def test_concurrent_failed_logins_respect_threshold(isolated_db):
    security.create_user(
        "fictional-reviewer",
        "fictional-secure-password-123",
        "reviewer",
    )

    barrier = Barrier(6)

    def attempt():
        barrier.wait(timeout=10)
        try:
            security.login(
                security.LoginRequest(
                    username="fictional-reviewer",
                    password="incorrect-password",
                )
            )
        except HTTPException as exc:
            return exc.status_code
        return 200

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: attempt(), range(6)))

    assert results.count(401) == 5
    assert results.count(429) == 1
