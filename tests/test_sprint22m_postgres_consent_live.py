"""Opt-in live PostgreSQL consent tests. Fictional data only."""

import os

import pytest

from test_postgres_reviews_live_http import (
    create_review_fixture,
    run_admin_sql,
)


pytestmark = pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)


def test_live_consent_withdrawal_is_atomic_and_irreversible():
    from fastapi.testclient import TestClient

    from app.main import app
    from app.security import require_identity

    tenant_id = None
    previous = app.dependency_overrides.get(require_identity)

    try:
        tenant_id, case_id, _, _ = create_review_fixture()

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        endpoint = (
            f"/v1/postgres-pilot/cases/{case_id}/consent/withdraw"
        )

        with TestClient(app) as client:
            response = client.post(
                endpoint,
                json={"expected_version": 1},
            )

            assert response.status_code == 200, response.text
            result = response.json()

            assert result["case_id"] == case_id
            assert result["version"] == 2
            assert result["consent_withdrawn_by"] == (
                "fictional-reviewer-001"
            )
            assert result["consent_withdrawn_at"]

            state_before_retry = run_admin_sql(f"""
                SELECT
                    version,
                    profile_json->>'consent_to_process',
                    consent_withdrawn_by,
                    consent_withdrawn_at IS NOT NULL
                FROM tenant_app.cases
                WHERE tenant_id = '{tenant_id}'
                  AND id = '{case_id}';
            """)

            assert state_before_retry == (
                "2|false|fictional-reviewer-001|t"
            )

            audit_before_retry = run_admin_sql(f"""
                SELECT
                    actor_id,
                    from_version,
                    to_version
                FROM tenant_app.consent_withdrawal_events
                WHERE tenant_id = '{tenant_id}'
                  AND case_id = '{case_id}';
            """)

            assert audit_before_retry == (
                "fictional-reviewer-001|1|2"
            )

            retry = client.post(
                endpoint,
                json={"expected_version": 2},
            )

            assert retry.status_code == 409, retry.text

            state_after_retry = run_admin_sql(f"""
                SELECT
                    version,
                    profile_json->>'consent_to_process',
                    consent_withdrawn_by,
                    consent_withdrawn_at IS NOT NULL
                FROM tenant_app.cases
                WHERE tenant_id = '{tenant_id}'
                  AND id = '{case_id}';
            """)

            audit_after_retry = run_admin_sql(f"""
                SELECT
                    actor_id,
                    from_version,
                    to_version
                FROM tenant_app.consent_withdrawal_events
                WHERE tenant_id = '{tenant_id}'
                  AND case_id = '{case_id}';
            """)

            assert state_after_retry == state_before_retry
            assert audit_after_retry == audit_before_retry

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        if tenant_id is not None:
            run_admin_sql(f"""
                BEGIN;

                DELETE FROM tenant_app.consent_withdrawal_events
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessment_review_events
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessment_reviews
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessments
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.cases
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.tenants
                WHERE id = '{tenant_id}';

                COMMIT;
            """)


def test_live_document_creation_waits_for_withdrawal_lock():
    """A blocked document writer must observe committed withdrawal."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    import psycopg
    from fastapi.testclient import TestClient

    from app.main import app
    from app.security import require_identity

    from app.postgres_workspace import adapter

    tenant_id = None
    previous = app.dependency_overrides.get(require_identity)

    # Set a test-only timeout before opening PostgreSQL connections.
    # This avoids modifying connection-pool internals.
    previous_pgoptions = os.environ.get("PGOPTIONS")
    os.environ["PGOPTIONS"] = "-c lock_timeout=5000"

    adapter.cache_clear()
    pg_adapter = adapter()
    pg_adapter.pool.wait()

    try:
        tenant_id, case_id, _, _ = create_review_fixture()

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        with psycopg.connect(
            os.environ["IMMIGRATION_PG_PILOT_DATABASE_URL"],
            autocommit=False,
        ) as locking_conn:
            locking_conn.execute(
                "SELECT set_config('app.tenant_id', %s, true)",
                (tenant_id,),
            )
            locking_conn.execute(
                """
                SELECT id FROM tenant_app.cases
                WHERE id = %s FOR UPDATE
                """,
                (case_id,),
            ).fetchone()

            def create_document():
                with TestClient(app) as client:
                    return client.post(
                        f"/v1/postgres-pilot/cases/{case_id}/documents",
                        json={
                            "document_type": "fictional-identity",
                            "title": "Fictional identity document",
                        },
                    )

            with ThreadPoolExecutor(max_workers=1) as executor:
                try:
                    future = executor.submit(create_document)

                    # Wait until the competing transaction is actually
                    # blocked on PostgreSQL's row lock.
                    deadline = monotonic() + 10
                    blocked = False

                    while monotonic() < deadline:
                        waiting = locking_conn.execute(
                            """
                            SELECT EXISTS (
                                SELECT 1
                                FROM pg_stat_activity
                                WHERE datname = current_database()
                                  AND usename = current_user
                                  AND wait_event_type = 'Lock'
                                  AND pid <> pg_backend_pid()
                            )
                            """
                        ).fetchone()[0]

                        if waiting:
                            blocked = True
                            break

                        if future.done():
                            break

                        sleep(0.05)

                    assert blocked, (
                        "Document request did not reach a PostgreSQL lock wait"
                    )

                    locking_conn.execute(
                        "SELECT set_config('app.actor_id', %s, true)",
                        ("fictional-reviewer-001",),
                    )
                    locking_conn.execute(
                        """
                        UPDATE tenant_app.cases
                        SET profile_json = jsonb_set(
                                profile_json,
                                '{consent_to_process}',
                                'false'::jsonb
                            ),
                            consent_withdrawn_at = NOW(),
                            consent_withdrawn_by = %s,
                            version = version + 1,
                            updated_at = NOW()
                        WHERE id = %s
                        """,
                        ("fictional-reviewer-001", case_id),
                    )

                    # Commit releases the row lock.
                    locking_conn.commit()

                    response = future.result(timeout=10)

                    assert response.status_code == 409, response.text
                finally:
                    if not locking_conn.closed:
                        locking_conn.rollback()

        document_count = run_admin_sql(f"""
            SELECT count(*)
            FROM tenant_app.documents
            WHERE tenant_id = '{tenant_id}'
              AND case_id = '{case_id}';
        """)

        assert document_count == "0"

        audit_count = run_admin_sql(f"""
            SELECT count(*)
            FROM tenant_app.consent_withdrawal_events
            WHERE tenant_id = '{tenant_id}'
              AND case_id = '{case_id}';
        """)

        assert audit_count == "1"

    finally:
        pg_adapter.pool.close()
        adapter.cache_clear()

        if previous_pgoptions is None:
            os.environ.pop("PGOPTIONS", None)
        else:
            os.environ["PGOPTIONS"] = previous_pgoptions

        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        if tenant_id is not None:
            run_admin_sql(f"""
                BEGIN;

                DELETE FROM tenant_app.consent_withdrawal_events
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.documents
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessment_review_events
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessment_reviews
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.assessments
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.cases
                WHERE tenant_id = '{tenant_id}';

                DELETE FROM tenant_app.tenants
                WHERE id = '{tenant_id}';

                COMMIT;
            """)
