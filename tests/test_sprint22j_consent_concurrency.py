"""Sprint 22J: consent withdrawal and processing transaction ordering."""

import sqlite3
import threading

from app.workspace import connection, get_case_row, require_active_case_consent
from app.security import create_user
from fastapi import HTTPException


def test_withdrawal_committed_before_processing_lock_blocks_mutation(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22j.sqlite3"),
    )

    admin_id = create_user(
        "sprint22j_admin",
        "fictional-pilot-password-123",
        "admin",
        bootstrap=True,
    )

    from app.models import ApplicantProfile
    from app.workspace import now
    from uuid import uuid4

    case_id = str(uuid4())
    profile = ApplicantProfile(
        applicant_id="fictional-concurrency-applicant",
        consent_to_process=True,
    )

    with connection() as conn:
        conn.execute(
            """
            INSERT INTO cases
            (id, applicant_id, profile_json, fsw_json,
             version, created_at, updated_at, tenant_id)
            VALUES (?, ?, ?, '{}', 1, ?, ?, 'legacy-default')
            """,
            (
                case_id,
                profile.applicant_id,
                profile.model_dump_json(),
                now(),
                now(),
            ),
        )

    withdrawal_started = threading.Event()
    withdrawal_finished = threading.Event()
    errors = []

    def withdraw():
        try:
            with connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                withdrawal_started.set()
                conn.execute(
                    """
                    UPDATE cases
                    SET consent_withdrawn_at=?,
                        consent_withdrawn_by=?
                    WHERE id=?
                    """,
                    (now(), admin_id, case_id),
                )
            withdrawal_finished.set()
        except Exception as exc:
            errors.append(exc)
            withdrawal_started.set()
            withdrawal_finished.set()

    thread = threading.Thread(target=withdraw)
    thread.start()

    assert withdrawal_started.wait(timeout=5)
    assert withdrawal_finished.wait(timeout=10)
    thread.join(timeout=5)
    assert not errors

    identity = {
        "id": admin_id,
        "role": "admin",
        "tenant_id": "legacy-default",
    }

    with connection() as conn:
        get_case_row(conn, case_id, identity)
        conn.execute("BEGIN IMMEDIATE")
        case = get_case_row(conn, case_id, identity)

        try:
            require_active_case_consent(case)
        except HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError(
                "Processing must be blocked after consent withdrawal"
            )


def test_processing_waits_for_concurrent_withdrawal(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22j_overlap.sqlite3"),
    )

    from uuid import uuid4
    from app.models import ApplicantProfile
    from app.workspace import now

    admin_id = create_user(
        "sprint22j_overlap_admin",
        "fictional-pilot-password-123",
        "admin",
        bootstrap=True,
    )

    case_id = str(uuid4())
    profile = ApplicantProfile(
        applicant_id="fictional-overlap-applicant",
        consent_to_process=True,
    )

    with connection() as conn:
        conn.execute(
            """
            INSERT INTO cases
            (id, applicant_id, profile_json, fsw_json,
             version, created_at, updated_at, tenant_id)
            VALUES (?, ?, ?, '{}', 1, ?, ?, 'legacy-default')
            """,
            (
                case_id,
                profile.applicant_id,
                profile.model_dump_json(),
                now(),
                now(),
            ),
        )

    identity = {
        "id": admin_id,
        "role": "admin",
        "tenant_id": "legacy-default",
    }

    lock_acquired = threading.Event()
    release_withdrawal = threading.Event()
    processing_started = threading.Event()
    processing_finished = threading.Event()
    results = []

    def withdrawal():
        with connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE cases
                SET consent_withdrawn_at=?, consent_withdrawn_by=?
                WHERE id=?
                """,
                (now(), admin_id, case_id),
            )
            lock_acquired.set()
            assert release_withdrawal.wait(timeout=5)

    def processing():
        try:
            with connection() as conn:
                get_case_row(conn, case_id, identity)
                processing_started.set()
                conn.execute("BEGIN IMMEDIATE")
                case = get_case_row(conn, case_id, identity)
                require_active_case_consent(case)
                results.append("allowed")
        except HTTPException as exc:
            results.append(exc.status_code)
        finally:
            processing_finished.set()

    withdrawal_thread = threading.Thread(target=withdrawal)
    processing_thread = threading.Thread(target=processing)

    withdrawal_thread.start()
    assert lock_acquired.wait(timeout=5)

    processing_thread.start()
    assert processing_started.wait(timeout=5)

    # Processing must not finish while withdrawal holds the write lock.
    assert not processing_finished.wait(timeout=0.2)

    release_withdrawal.set()

    withdrawal_thread.join(timeout=5)
    processing_thread.join(timeout=5)

    assert not withdrawal_thread.is_alive()
    assert not processing_thread.is_alive()
    assert results == [409]


def test_http_evidence_creation_blocked_by_overlapping_withdrawal(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity

    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint22j_http.sqlite3"),
    )
    monkeypatch.delitem(
        app.dependency_overrides, require_identity, raising=False
    )

    client = TestClient(app)
    password = "fictional-pilot-password-123"

    create_user(
        "sprint22j_http_admin",
        password,
        "admin",
        bootstrap=True,
    )

    login = client.post(
        "/v1/auth/login",
        json={
            "username": "sprint22j_http_admin",
            "password": password,
        },
    )
    assert login.status_code == 200, login.text
    auth = {
        "Authorization": "Bearer " + login.json()["access_token"]
    }

    created = client.post(
        "/v1/workspace/cases",
        headers=auth,
        json={
            "profile": {
                "applicant_id": "fictional-http-concurrency",
                "consent_to_process": True,
            }
        },
    )
    assert created.status_code == 201, created.text

    case_id = created.json()["id"]
    case_url = f"/v1/workspace/cases/{case_id}"

    lock_acquired = threading.Event()
    release_withdrawal = threading.Event()
    request_started = threading.Event()
    request_finished = threading.Event()
    responses = []
    errors = []

    def withdrawal():
        try:
            with connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE cases
                    SET consent_withdrawn_at=?
                    WHERE id=?
                    """,
                    (__import__(
                        "app.workspace", fromlist=["now"]
                    ).now(), case_id),
                )
                lock_acquired.set()
                assert release_withdrawal.wait(timeout=5)
        except Exception as exc:
            errors.append(exc)
            lock_acquired.set()

    def create_evidence():
        try:
            request_started.set()
            response = client.post(
                case_url + "/evidence",
                headers=auth,
                json={
                    "label": "Must not be created",
                    "status": "submitted",
                },
            )
            responses.append(response.status_code)
        except Exception as exc:
            errors.append(exc)
        finally:
            request_finished.set()

    withdrawal_thread = threading.Thread(target=withdrawal)
    request_thread = threading.Thread(target=create_evidence)

    withdrawal_thread.start()
    assert lock_acquired.wait(timeout=5)

    request_thread.start()
    assert request_started.wait(timeout=5)

    try:
        assert not request_finished.wait(timeout=0.2)
    finally:
        release_withdrawal.set()
        withdrawal_thread.join(timeout=10)
        request_thread.join(timeout=10)

    assert not errors, errors
    assert not withdrawal_thread.is_alive()
    assert not request_thread.is_alive()
    assert responses == [409]

    evidence = client.get(
        case_url + "/evidence", headers=auth
    )
    assert evidence.status_code == 200, evidence.text
    assert evidence.json()["items"] == []
