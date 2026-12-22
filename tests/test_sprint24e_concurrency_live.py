"""Sprint 24E: real PostgreSQL assessment concurrency tests.

Disposable PostgreSQL lab; fictional records only.
"""

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from test_sprint23b_live_manager import manager


TENANT_A = "11111111-1111-4111-8111-111111111111"
CASE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CONTAINER = "immigration-sprint23b-postgres"


def admin_sql(sql):
    result = subprocess.run(
        [
            "docker", "exec", "-i", CONTAINER,
            "psql", "-X", "-q", "-t", "-A",
            "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "immigration_lab",
        ],
        input=sql,
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    return result.stdout.strip()


def start_lock_holder(case_id=CASE_A):
    """Hold a case row lock in a privileged PostgreSQL transaction."""
    process = subprocess.Popen(
        [
            "docker", "exec", "-i", CONTAINER,
            "psql", "-X", "-q", "-t", "-A",
            "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "immigration_lab",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    application_name = f"sprint24e-holder-{uuid4().hex[:12]}"

    process.stdin.write(
        "BEGIN;\n"
        "SET LOCAL statement_timeout = '15000ms';\n"
        f"SET LOCAL application_name = '{application_name}';\n"
        "SELECT id FROM tenant_app.cases "
        f"WHERE id = '{case_id}' FOR UPDATE;\n"
    )
    process.stdin.flush()

    deadline = time.monotonic() + 5

    while time.monotonic() < deadline:
        state = admin_sql(
            "SELECT state FROM pg_stat_activity "
            f"WHERE application_name = '{application_name}' "
            "AND datname = current_database();"
        )

        if state == "idle in transaction":
            return process

        if process.poll() is not None:
            raise RuntimeError("Privileged lock holder exited unexpectedly")

        time.sleep(0.05)

    stop_lock_holder(process)
    raise TimeoutError("Privileged lock holder did not acquire case lock")


def stop_lock_holder(process):
    if process.poll() is None:
        try:
            process.stdin.write("ROLLBACK;\n")
            process.stdin.flush()
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)

    if process.stdout:
        process.stdout.close()
    if process.stderr:
        process.stderr.close()


def test_assessment_waits_for_case_lock(manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Disposable PostgreSQL lab disabled")

    assessment_id = str(uuid4())

    with manager.tenant_transaction(TENANT_A) as conn:
        row = conn.execute(
            """
            SELECT version, profile_json, fsw_json
            FROM tenant_app.cases
            WHERE id = %s
            """,
            (CASE_A,),
        ).fetchone()

    assert row is not None
    version, profile, fsw = row

    snapshot = {
        "created_at": "2026-12-22T12:00:00Z",
        "case_version": version,
        "ruleset": "sprint24e-fictional-test",
        "input_sha256": "sprint24e-fictional-test",
        "assessment": {},
    }

    def persist():
        with manager.tenant_transaction(TENANT_A) as conn:
            conn.execute("SET LOCAL lock_timeout = '8s'")
            return conn.execute(
                """
                SELECT tenant_app.persist_manager_assessment(
                    %s::uuid, %s::uuid, %s::integer,
                    %s::jsonb, %s::jsonb, %s::jsonb
                )
                """,
                (
                    CASE_A,
                    assessment_id,
                    version,
                    json.dumps(profile),
                    json.dumps(fsw),
                    json.dumps(snapshot),
                ),
            ).fetchone()[0]

    holder = None

    try:
        holder = start_lock_holder()

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(persist)

            deadline = time.monotonic() + 6
            blocked = False

            while time.monotonic() < deadline:
                waiting = admin_sql("""
                    SELECT EXISTS (
                        SELECT 1
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND usename = 'sprint22q_tenant_a'
                          AND wait_event_type = 'Lock'
                    );
                """)

                if waiting == "t":
                    blocked = True
                    break

                if future.done():
                    break

                time.sleep(0.05)

            stop_lock_holder(holder)
            holder = None

            assert blocked, (
                "Assessment writer did not reach a PostgreSQL lock wait"
            )

            assert str(future.result(timeout=10)) == assessment_id

    finally:
        if holder is not None:
            stop_lock_holder(holder)

        admin_sql(
            "DELETE FROM tenant_app.assessments "
            f"WHERE id = '{assessment_id}' "
            f"AND tenant_id = '{TENANT_A}';"
        )

    with manager.tenant_transaction(TENANT_A) as conn:
        remaining = conn.execute(
            "SELECT count(*) FROM tenant_app.assessments WHERE id = %s",
            (assessment_id,),
        ).fetchone()[0]

    assert remaining == 0


def test_assessment_rejects_committed_stale_version(manager):
    """A writer waiting on a case lock must reject a committed version change."""
    import psycopg

    case_id = str(uuid4())
    assessment_id = str(uuid4())
    applicant_id = f"sprint24e-fictional-{case_id}"

    admin_sql(
        "INSERT INTO tenant_app.cases "
        "(tenant_id, id, applicant_id, profile_json, fsw_json, version) "
        f"VALUES ('{TENANT_A}'::uuid, '{case_id}'::uuid, "
        f"'{applicant_id}', "
        f"'{{\"applicant_id\":\"{applicant_id}\","
        "\"consent_to_process\":true}'::jsonb, "
        "'{}'::jsonb, 1);"
    )

    try:
        with manager.tenant_transaction(TENANT_A) as conn:
            row = conn.execute(
                """
                SELECT version, profile_json, fsw_json
                FROM tenant_app.cases
                WHERE id = %s
                """,
                (case_id,),
            ).fetchone()

        assert row is not None
        version, profile, fsw = row

        snapshot = {
            "created_at": "2026-12-22T12:00:00Z",
            "case_version": version,
            "ruleset": "sprint24e-fictional-test",
            "input_sha256": "sprint24e-fictional-test",
            "assessment": {},
        }

        def persist():
            with manager.tenant_transaction(TENANT_A) as conn:
                conn.execute("SET LOCAL lock_timeout = '8s'")
                return conn.execute(
                    """
                    SELECT tenant_app.persist_manager_assessment(
                        %s::uuid, %s::uuid, %s::integer,
                        %s::jsonb, %s::jsonb, %s::jsonb
                    )
                    """,
                    (
                        case_id,
                        assessment_id,
                        version,
                        json.dumps(profile),
                        json.dumps(fsw),
                        json.dumps(snapshot),
                    ),
                ).fetchone()

        # Use a privileged transaction that commits a version increment
        # only after the manager writer is confirmed blocked.
        holder = start_lock_holder(case_id)

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(persist)

                deadline = time.monotonic() + 6
                blocked = False

                while time.monotonic() < deadline:
                    waiting = admin_sql("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_stat_activity
                            WHERE datname = current_database()
                              AND usename = 'sprint22q_tenant_a'
                              AND wait_event_type = 'Lock'
                        );
                    """)

                    if waiting == "t":
                        blocked = True
                        break

                    if future.done():
                        break

                    time.sleep(0.05)

                if not blocked:
                    stop_lock_holder(holder)
                    holder = None
                    pytest.fail("Assessment did not wait for the case lock")

                holder.stdin.write(
                    "UPDATE tenant_app.cases "
                    "SET version = version + 1, updated_at = NOW() "
                    f"WHERE id = '{case_id}';\n"
                    "COMMIT;\n"
                )
                holder.stdin.flush()
                holder.stdin.close()
                holder.wait(timeout=5)

                assert holder.returncode == 0

                with pytest.raises(
                    psycopg.errors.RaiseException,
                    match="Stale case version",
                ):
                    future.result(timeout=10)

        finally:
            if holder is not None:
                stop_lock_holder(holder)

        assert admin_sql(
            "SELECT count(*) FROM tenant_app.assessments "
            f"WHERE id = '{assessment_id}';"
        ) == "0"

    finally:
        admin_sql(
            "DELETE FROM tenant_app.assessments "
            f"WHERE id = '{assessment_id}'; "
            "DELETE FROM tenant_app.cases "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND id = '{case_id}';"
        )


def test_assessment_rejects_committed_consent_withdrawal(manager):
    """A waiting assessment cannot persist after consent withdrawal."""
    import psycopg

    case_id = str(uuid4())
    assessment_id = str(uuid4())
    applicant_id = f"sprint24e-fictional-{case_id}"
    actor_id = "sprint24e-fictional-reviewer"

    admin_sql(
        "INSERT INTO tenant_app.cases "
        "(tenant_id, id, applicant_id, profile_json, fsw_json, version) "
        f"VALUES ('{TENANT_A}'::uuid, '{case_id}'::uuid, "
        f"'{applicant_id}', "
        f"'{json.dumps({'applicant_id': applicant_id, 'consent_to_process': True})}'::jsonb, "
        "'{}'::jsonb, 1);"
    )

    holder = None

    try:
        with manager.tenant_transaction(TENANT_A) as conn:
            row = conn.execute(
                """
                SELECT version, profile_json, fsw_json
                FROM tenant_app.cases
                WHERE id = %s
                """,
                (case_id,),
            ).fetchone()

        assert row is not None
        version, profile, fsw = row
        assert version == 1

        snapshot = {
            "created_at": "2026-12-22T12:00:00Z",
            "case_version": version,
            "ruleset": "sprint24e-fictional-test",
            "input_sha256": "sprint24e-fictional-test",
            "assessment": {},
        }

        def persist():
            with manager.tenant_transaction(TENANT_A) as conn:
                conn.execute("SET LOCAL lock_timeout = '8s'")
                return conn.execute(
                    """
                    SELECT tenant_app.persist_manager_assessment(
                        %s::uuid, %s::uuid, %s::integer,
                        %s::jsonb, %s::jsonb, %s::jsonb
                    )
                    """,
                    (
                        case_id,
                        assessment_id,
                        version,
                        json.dumps(profile),
                        json.dumps(fsw),
                        json.dumps(snapshot),
                    ),
                ).fetchone()

        holder = start_lock_holder(case_id)

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(persist)

            deadline = time.monotonic() + 6
            blocked = False

            while time.monotonic() < deadline:
                waiting = admin_sql("""
                    SELECT EXISTS (
                        SELECT 1
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND usename = 'sprint22q_tenant_a'
                          AND wait_event_type = 'Lock'
                    );
                """)

                if waiting == "t":
                    blocked = True
                    break

                if future.done():
                    break

                time.sleep(0.05)

            # Release the writer even if the assertion fails.
            if not blocked:
                stop_lock_holder(holder)
                holder = None
                assert blocked, "Assessment did not reach a lock wait"

            holder.stdin.write(
                f"SET LOCAL app.tenant_id = '{TENANT_A}';\n"
                f"SET LOCAL app.actor_id = '{actor_id}';\n"
                "UPDATE tenant_app.cases "
                "SET profile_json = jsonb_set("
                "profile_json, '{consent_to_process}', "
                "'false'::jsonb), "
                "consent_withdrawn_at = NOW(), "
                f"consent_withdrawn_by = '{actor_id}', "
                "version = version + 1, "
                "updated_at = NOW() "
                f"WHERE tenant_id = '{TENANT_A}' "
                f"AND id = '{case_id}';\n"
                "COMMIT;\n"
            )
            holder.stdin.flush()
            holder.stdin.close()
            holder.wait(timeout=5)

            assert holder.returncode == 0, (
                "Consent-withdrawal transaction failed: "
                + holder.stderr.read()
            )

            with pytest.raises(
                psycopg.errors.RaiseException,
                match="Stale case version",
            ):
                future.result(timeout=10)

        state = admin_sql(
            "SELECT version, "
            "profile_json->>'consent_to_process', "
            "consent_withdrawn_by, "
            "consent_withdrawn_at IS NOT NULL "
            "FROM tenant_app.cases "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND id = '{case_id}';"
        )

        assert state == f"2|false|{actor_id}|t"

        audit = admin_sql(
            "SELECT actor_id, from_version, to_version "
            "FROM tenant_app.consent_withdrawal_events "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND case_id = '{case_id}';"
        )

        assert audit == f"{actor_id}|1|2"

        assessment_count = admin_sql(
            "SELECT count(*) FROM tenant_app.assessments "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND id = '{assessment_id}';"
        )

        assert assessment_count == "0"

    finally:
        if holder is not None:
            stop_lock_holder(holder)

        # Audit rows reference the case; delete them first.
        admin_sql(
            "DELETE FROM tenant_app.assessments "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND id = '{assessment_id}'; "
            "DELETE FROM tenant_app.consent_withdrawal_events "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND case_id = '{case_id}'; "
            "DELETE FROM tenant_app.cases "
            f"WHERE tenant_id = '{TENANT_A}' "
            f"AND id = '{case_id}';"
        )
