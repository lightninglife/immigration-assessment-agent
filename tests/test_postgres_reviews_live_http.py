"""Opt-in live PostgreSQL HTTP integration tests. Fictional data only."""

import os

import pytest

@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_live_postgres_configuration():
    assert os.getenv("IMMIGRATION_PG_PILOT_ENABLED") == "1"
    assert os.getenv("IMMIGRATION_PG_PILOT_DATABASE_URL"), (
        "Restricted PostgreSQL pilot connection URL is required"
    )

def run_admin_sql(sql: str) -> str:
    """Execute fixture SQL as PostgreSQL admin inside Docker."""
    import subprocess

    result = subprocess.run(
        [
            "docker", "exec", "-i",
            "immigration-assessment-agent-postgres-rls-1",
            "psql",
            "-X",
            "-v", "ON_ERROR_STOP=1",
            "-U", "postgres",
            "-d", "immigration_rls_lab",
            "-t", "-A",
        ],
        input=sql,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return result.stdout.strip()

def cleanup_review_fixture(tenant_id: str) -> None:
    """Remove only records belonging to this fictional test tenant."""
    from uuid import UUID

    tenant_id = str(UUID(tenant_id))

    run_admin_sql(f"""
        BEGIN;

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

def create_review_fixture():
    """Create isolated fictional records for a live review test."""
    from uuid import uuid4

    tenant_id = str(uuid4())
    case_id = str(uuid4())
    assessment_id = str(uuid4())
    review_id = str(uuid4())

    try:
        run_admin_sql(f"""
            BEGIN;

            INSERT INTO tenant_app.tenants (id, name)
            VALUES ('{tenant_id}', 'Sprint 18B Fictional Firm');

            INSERT INTO tenant_app.cases (
                tenant_id, id, applicant_id, owner_id, profile_json
            )
            VALUES (
                '{tenant_id}',
                '{case_id}',
                'fictional-review-applicant',
                'fictional-reviewer-001',
                '{{"applicant_id":"fictional-review-applicant","consent_to_process":true}}'::jsonb
            );

            INSERT INTO tenant_app.assessments (
                tenant_id, id, case_id, result_json
            )
            VALUES (
                '{tenant_id}',
                '{assessment_id}',
                '{case_id}',
                '{{}}'::jsonb
            );

            SET LOCAL ROLE app_runtime;

            SELECT set_config('app.tenant_id', '{tenant_id}', true);
            SELECT set_config('app.actor_id', 'fictional-reviewer-001', true);

            INSERT INTO tenant_app.assessment_reviews (
                tenant_id, id, assessment_id, explanation_json
            )
            VALUES (
                '{tenant_id}',
                '{review_id}',
                '{assessment_id}',
                '{{}}'::jsonb
            );

            COMMIT;
        """)
    except Exception:
        cleanup_review_fixture(tenant_id)
        raise

    return tenant_id, case_id, assessment_id, review_id


def create_two_tenant_review_fixtures():
    """Create two populated fictional tenants for isolation tests."""
    fixtures = []

    try:
        for _ in range(2):
            tenant_id, case_id, assessment_id, review_id = (
                create_review_fixture()
            )
            fixtures.append({
                "tenant_id": tenant_id,
                "case_id": case_id,
                "assessment_id": assessment_id,
                "review_id": review_id,
                "owner_id": "fictional-reviewer-001",
            })
    except Exception:
        for fixture in fixtures:
            cleanup_review_fixture(fixture["tenant_id"])
        raise

    assert fixtures[0]["tenant_id"] != fixtures[1]["tenant_id"]

    return fixtures

def create_additional_review_fixtures(tenant_id, case_id, count=3):
    """Add fictional draft reviews under an existing test case."""
    from uuid import UUID, uuid4

    tenant_id = str(UUID(tenant_id))
    case_id = str(UUID(case_id))

    records = [
        (str(uuid4()), str(uuid4()))
        for _ in range(count)
    ]

    statements = ["BEGIN;"]

    # Create assessments using the fixture administrator.
    for assessment_id, _ in records:
        statements.append(f"""
            INSERT INTO tenant_app.assessments (
                tenant_id, id, case_id, result_json
            )
            VALUES (
                '{tenant_id}', '{assessment_id}', '{case_id}',
                '{{}}'::jsonb
            );
        """)

    # Create reviews under the same restricted runtime role
    # used by the existing live PostgreSQL fixture.
    statements.extend([
        "SET LOCAL ROLE app_runtime;",
        f"SELECT set_config('app.tenant_id', '{tenant_id}', true);",
        "SELECT set_config('app.actor_id', 'fictional-reviewer-001', true);",
    ])

    for assessment_id, review_id in records:
        statements.append(f"""
            INSERT INTO tenant_app.assessment_reviews (
                tenant_id, id, assessment_id, explanation_json
            )
            VALUES (
                '{tenant_id}', '{review_id}', '{assessment_id}',
                '{{}}'::jsonb
            );
        """)

    statements.append("COMMIT;")
    run_admin_sql(chr(10).join(statements))
    return records


def create_multi_case_review_fixtures(tenant_id):
    """Create fictional reviews across separately owned cases."""
    from uuid import UUID, uuid4

    tenant_id = str(UUID(tenant_id))
    records = [
        {
            "case_id": str(uuid4()),
            "assessment_id": str(uuid4()),
            "review_id": str(uuid4()),
            "owner_id": owner,
        }
        for owner in (
            "fictional-reviewer-002",
            "fictional-reviewer-001",
        )
    ]

    statements = ["BEGIN;"]

    for record in records:
        statements.append(f"""
            INSERT INTO tenant_app.cases (
                tenant_id, id, applicant_id, owner_id, profile_json
            )
            VALUES (
                '{tenant_id}', '{record["case_id"]}',
                'fictional-multi-case-applicant',
                '{record["owner_id"]}',
                '{{"applicant_id":"fictional-multi-case-applicant","consent_to_process":true}}'::jsonb
            );
        """)
        statements.append(f"""
            INSERT INTO tenant_app.assessments (
                tenant_id, id, case_id, result_json
            )
            VALUES (
                '{tenant_id}', '{record["assessment_id"]}',
                '{record["case_id"]}', '{{}}'::jsonb
            );
        """)

    statements.extend([
        "SET LOCAL ROLE app_runtime;",
        f"SELECT set_config('app.tenant_id', '{tenant_id}', true);",
        "SELECT set_config('app.actor_id', 'fictional-reviewer-001', true);",
    ])

    for record in records:
        statements.append(f"""
            INSERT INTO tenant_app.assessment_reviews (
                tenant_id, id, assessment_id, explanation_json
            )
            VALUES (
                '{tenant_id}', '{record["review_id"]}',
                '{record["assessment_id"]}', '{{}}'::jsonb
            );
        """)

    statements.append("COMMIT;")
    run_admin_sql(chr(10).join(statements))
    return records


@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_live_http_review_transition():
    """Verify real HTTP transition, PostgreSQL state, and audit history."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity
    from app import postgres_workspace as workspace

    tenant_id = None
    previous = app.dependency_overrides.get(require_identity)

    try:
        tenant_id, case_id, assessment_id, review_id = create_review_fixture()

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        # Sprint 20A: draft reviews appear in the professional queue.
        queue_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert queue_response.status_code == 200, queue_response.text

        queue = queue_response.json()
        assert queue["total"] == 1
        assert queue["limit"] == 50
        assert queue["offset"] == 0
        assert len(queue["items"]) == 1

        queued = queue["items"][0]
        assert queued["id"] == review_id
        assert queued["case_id"] == case_id
        assert queued["assessment_id"] == assessment_id
        assert queued["status"] == "draft"
        assert queued["version"] == 1
        assert queued["created_at"]
        assert queued["updated_at"]
        assert "explanation" not in queued

        # Sprint 20F: dashboard summary for an authorized reviewer.
        summary_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary_response.status_code == 200, summary_response.text
        assert summary_response.json() == {
            "total": 1,
            "draft": 1,
            "in_review": 0,
        }

        # Sprint 20G: combined dashboard for an authorized reviewer.
        dashboard_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert dashboard_response.status_code == 200, dashboard_response.text

        dashboard = dashboard_response.json()
        assert dashboard["summary"] == {
            "total": 1,
            "draft": 1,
            "in_review": 0,
        }
        assert dashboard["queue"] == queue

        # Sprint 20C: filter draft reviews.
        draft_filter = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?status=draft"
        )
        assert draft_filter.status_code == 200, draft_filter.text
        assert draft_filter.json()["total"] == 1
        assert [item["id"] for item in draft_filter.json()["items"]] == [
            review_id
        ]

        empty_in_review_filter = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?status=in_review"
        )
        assert empty_in_review_filter.status_code == 200
        assert empty_in_review_filter.json()["total"] == 0
        assert empty_in_review_filter.json()["items"] == []

        for invalid_status in ("approved", "invalid", ""):
            response = TestClient(app).get(
                "/v1/postgres-pilot/reviews/queue",
                params={"status": invalid_status},
            )
            assert response.status_code == 422, response.text

        # Sprint 20B: same-tenant administrators can see reviews
        # even when they are not the case owner.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-admin-001",
            "role": "admin",
            "tenant_id": tenant_id,
        }

        admin_queue = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert admin_queue.status_code == 200, admin_queue.text
        assert admin_queue.json()["total"] == 1

        dashboard_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert dashboard_response.status_code == 200, dashboard_response.text
        assert dashboard_response.json()["summary"]["total"] == 1
        assert dashboard_response.json()["queue"]["total"] == 1
        assert len(dashboard_response.json()["queue"]["items"]) == 1

        summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary.status_code == 200, summary.text
        assert summary.json() == {'total': 1, 'draft': 1, 'in_review': 0}

        assert len(admin_queue.json()["items"]) == 1
        assert admin_queue.json()["items"][0]["id"] == review_id

        # Sprint 20B: verify queue pagination boundaries.
        first_page = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?limit=1&offset=0"
        )

        assert first_page.status_code == 200, first_page.text
        assert first_page.json()["total"] == 1
        assert first_page.json()["limit"] == 1
        assert first_page.json()["offset"] == 0
        assert len(first_page.json()["items"]) == 1
        assert first_page.json()["items"][0]["id"] == review_id

        second_page = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?limit=1&offset=1"
        )

        assert second_page.status_code == 200, second_page.text
        assert second_page.json()["total"] == 1
        assert second_page.json()["limit"] == 1
        assert second_page.json()["offset"] == 1
        assert second_page.json()["items"] == []

        # Sprint 20G: dashboard pagination and status filtering.
        dashboard_page = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard",
            params={"limit": 1, "offset": 1, "status": "in_review"},
        )
        assert dashboard_page.status_code == 200, dashboard_page.text
        assert dashboard_page.json()["summary"] == {
            "total": 1,
            "draft": 1,
            "in_review": 0,
        }
        assert dashboard_page.json()["queue"] == {
            "items": [],
            "total": 0,
            "limit": 1,
            "offset": 1,
        }

        dashboard_draft = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard",
            params={"limit": 1, "offset": 0, "status": "draft"},
        )
        assert dashboard_draft.status_code == 200, dashboard_draft.text
        assert dashboard_draft.json()["summary"]["total"] == 1
        assert dashboard_draft.json()["queue"]["total"] == 1
        assert dashboard_draft.json()["queue"]["items"][0]["id"] == review_id

        for invalid_query in (
            "limit=0",
            "limit=101",
            "offset=-1",
            "limit=abc",
            "status=approved",
        ):
            invalid_dashboard = TestClient(app).get(
                f"/v1/postgres-pilot/reviews/dashboard?{invalid_query}"
            )
            assert invalid_dashboard.status_code == 422, (
                invalid_query,
                invalid_dashboard.text,
            )

        # Sprint 20B: reject invalid pagination parameters.
        for invalid_query in (
            "limit=0",
            "limit=101",
            "offset=-1",
            "limit=abc",
        ):
            invalid_page = TestClient(app).get(
                f"/v1/postgres-pilot/reviews/queue?{invalid_query}"
            )
            assert invalid_page.status_code == 422, (
                invalid_query,
                invalid_page.text,
            )

        # Sprint 20B: viewer role cannot access the review queue.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-viewer-001",
            "role": "viewer",
            "tenant_id": tenant_id,
        }

        forbidden_queue = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        forbidden_summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert forbidden_summary.status_code == 403

        forbidden_dashboard = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert forbidden_dashboard.status_code == 403


        assert forbidden_queue.status_code == 403, (
            forbidden_queue.text
        )

        # Restore administrator identity for subsequent assertions.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-admin-001",
            "role": "admin",
            "tenant_id": tenant_id,
        }

        # Sprint 20A: non-owners cannot see another reviewer's queue.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-non-owner-reviewer",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        non_owner_queue = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert non_owner_queue.status_code == 200, non_owner_queue.text
        assert non_owner_queue.json()["total"] == 0

        dashboard_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert dashboard_response.status_code == 200, dashboard_response.text
        assert dashboard_response.json()["summary"]["total"] == 0
        assert dashboard_response.json()["queue"]["total"] == 0
        assert len(dashboard_response.json()["queue"]["items"]) == 0

        summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary.status_code == 200, summary.text
        assert summary.json() == {'total': 0, 'draft': 0, 'in_review': 0}

        assert non_owner_queue.json()["items"] == []

        # Sprint 20A: another tenant must see an empty queue.
        from uuid import uuid4

        other_queue_tenant_id = str(uuid4())

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-other-tenant-queue-reviewer",
            "role": "reviewer",
            "tenant_id": other_queue_tenant_id,
        }

        cross_tenant_queue = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert cross_tenant_queue.status_code == 200, (
            cross_tenant_queue.text
        )
        assert cross_tenant_queue.json()["items"] == []
        assert cross_tenant_queue.json()["total"] == 0

        dashboard_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert dashboard_response.status_code == 200, dashboard_response.text
        assert dashboard_response.json()["summary"]["total"] == 0
        assert dashboard_response.json()["queue"]["total"] == 0
        assert len(dashboard_response.json()["queue"]["items"]) == 0

        summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary.status_code == 200, summary.text
        assert summary.json() == {'total': 0, 'draft': 0, 'in_review': 0}

        # Restore the case owner for subsequent workflow tests.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        response = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={"status": "in_review", "expected_version": 1},
        )

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "in_review"
        assert response.json()["version"] == 2

        state = run_admin_sql(f"""
            SELECT status, version
            FROM tenant_app.assessment_reviews
            WHERE tenant_id = '{tenant_id}'
              AND id = '{review_id}';
        """)
        assert state == "in_review|2"

        # Sprint 20B: in_review items remain in the pending queue.
        in_review_queue_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert in_review_queue_response.status_code == 200, (
            in_review_queue_response.text
        )

        in_review_items = in_review_queue_response.json()["items"]
        assert len(in_review_items) == 1
        assert in_review_items[0]["id"] == review_id
        assert in_review_items[0]["status"] == "in_review"
        assert in_review_items[0]["version"] == 2

        # Sprint 20C: status filters follow workflow transitions.
        in_review_filter = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?status=in_review"
        )
        assert in_review_filter.status_code == 200, in_review_filter.text
        assert in_review_filter.json()["total"] == 1
        summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary.status_code == 200, summary.text
        assert summary.json() == {'total': 1, 'draft': 0, 'in_review': 1}

        assert [item["id"] for item in in_review_filter.json()["items"]] == [
            review_id
        ]

        no_drafts = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue?status=draft"
        )
        assert no_drafts.status_code == 200, no_drafts.text
        assert no_drafts.json()["total"] == 0
        assert no_drafts.json()["items"] == []

        events = run_admin_sql(f"""
            SELECT COALESCE(from_status, 'NULL'), to_status
            FROM tenant_app.assessment_review_events
            WHERE tenant_id = '{tenant_id}'
              AND review_id = '{review_id}'
            ORDER BY created_at;
        """)
        assert events.splitlines() == [
            "NULL|draft",
            "draft|in_review",
        ]

        # Approve the review through the real HTTP endpoint.
        approval = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "approved",
                "expected_version": 2,
                "reviewer_notes": "Fictional approval verified",
            },
        )

        assert approval.status_code == 200, approval.text
        assert approval.json()["status"] == "approved"
        assert approval.json()["version"] == 3
        assert approval.json()["reviewer_id"] == "fictional-reviewer-001"

        # Sprint 20M: authorized professionals can read audit history.
        history_url = (
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/history"
        )
        history_response = TestClient(app).get(history_url)

        assert history_response.status_code == 200, history_response.text

        history = history_response.json()
        assert history["review_id"] == review_id
        assert history["case_id"] == case_id
        assert history["assessment_id"] == assessment_id

        assert history["total"] == 3
        history_items = history["items"]
        assert len(history_items) == 3
        assert [
            (item["from_status"], item["to_status"])
            for item in history_items
        ] == [
            (None, "draft"),
            ("draft", "in_review"),
            ("in_review", "approved"),
        ]
        assert all(
            item["actor_id"] == "fictional-reviewer-001"
            for item in history_items
        )
        assert all(item["id"] and item["created_at"] for item in history_items)
        assert [
            (item["created_at"], item["id"])
            for item in history_items
        ] == sorted(
            (item["created_at"], item["id"])
            for item in history_items
        )

        # Sprint 20S: authorized audit-history CSV export.
        import csv
        import io

        export_response = TestClient(app).get(history_url + "/export")

        assert export_response.status_code == 200, export_response.text
        assert export_response.headers["content-type"].startswith("text/csv")
        assert "attachment" in export_response.headers[
            "content-disposition"
        ].lower()

        exported_rows = list(
            csv.DictReader(io.StringIO(export_response.text))
        )
        assert len(exported_rows) == 3
        assert list(exported_rows[0]) == [
            "id",
            "actor_id",
            "from_status",
            "to_status",
            "notes",
            "created_at",
        ]
        assert [
            row["id"] for row in exported_rows
        ] == [item["id"] for item in history_items]
        assert [
            row["to_status"] for row in exported_rows
        ] == ["draft", "in_review", "approved"]

        # Sprint 20S: public JSON pagination remains capped at 100.
        oversized_json_page = TestClient(app).get(
            history_url,
            params={"limit": 101},
        )
        assert oversized_json_page.status_code == 422, (
            oversized_json_page.text
        )

        # Sprint 20S: CSV export respects UTC date filters.
        export_date = history_items[0]["created_at"][:10]

        dated_export = TestClient(app).get(
            history_url + "/export",
            params={
                "from_date": export_date,
                "to_date": export_date,
            },
        )
        assert dated_export.status_code == 200, dated_export.text

        dated_rows = list(
            csv.DictReader(io.StringIO(dated_export.text))
        )
        assert [row["id"] for row in dated_rows] == [
            item["id"] for item in history_items
        ]

        empty_export = TestClient(app).get(
            history_url + "/export",
            params={"to_date": "2000-01-01"},
        )
        assert empty_export.status_code == 200, empty_export.text
        assert list(
            csv.DictReader(io.StringIO(empty_export.text))
        ) == []

        invalid_export = TestClient(app).get(
            history_url + "/export",
            params={
                "from_date": "2026-12-20",
                "to_date": "2026-12-19",
            },
        )
        assert invalid_export.status_code == 422

        # Sprint 20O: audit-history pagination preserves event ordering.
        first_page_response = TestClient(app).get(
            history_url, params={"limit": 2, "offset": 0}
        )
        assert first_page_response.status_code == 200, first_page_response.text

        first_page = first_page_response.json()
        assert first_page["total"] == 3
        assert first_page["limit"] == 2
        assert first_page["offset"] == 0
        assert first_page["has_more"] is True
        assert len(first_page["items"]) == 2

        second_page_response = TestClient(app).get(
            history_url, params={"limit": 2, "offset": 2}
        )
        assert second_page_response.status_code == 200, second_page_response.text

        second_page = second_page_response.json()
        assert second_page["total"] == 3
        assert second_page["limit"] == 2
        assert second_page["offset"] == 2
        assert second_page["has_more"] is False
        assert len(second_page["items"]) == 1

        combined_ids = [
            item["id"]
            for item in first_page["items"] + second_page["items"]
        ]
        assert combined_ids == [item["id"] for item in history_items]

        # Sprint 20O: pagination input validation.
        invalid_pagination = [
            {"limit": 0},
            {"limit": 101},
            {"limit": -1},
            {"offset": -1},
            {"limit": "invalid"},
            {"offset": "invalid"},
        ]

        for params in invalid_pagination:
            invalid_response = TestClient(app).get(
                history_url, params=params
            )
            assert invalid_response.status_code == 422, (
                invalid_response.text
            )

        # Sprint 20O: offsets beyond the final event return an empty page.
        empty_page_response = TestClient(app).get(
            history_url, params={"limit": 2, "offset": 100}
        )
        assert empty_page_response.status_code == 200, (
            empty_page_response.text
        )

        empty_page = empty_page_response.json()
        assert empty_page["total"] == 3
        assert empty_page["items"] == []
        assert empty_page["limit"] == 2
        assert empty_page["offset"] == 100
        assert empty_page["has_more"] is False

        # Sprint 20R: UTC calendar-day filtering and filtered totals.
        event_date = history_items[0]["created_at"][:10]

        filtered_response = TestClient(app).get(
            history_url,
            params={
                "from_date": event_date,
                "to_date": event_date,
                "limit": 2,
                "offset": 0,
            },
        )
        assert filtered_response.status_code == 200, filtered_response.text
        filtered = filtered_response.json()
        assert filtered["total"] == 3
        assert len(filtered["items"]) == 2
        assert filtered["has_more"] is True

        filtered_next = TestClient(app).get(
            history_url,
            params={
                "from_date": event_date,
                "to_date": event_date,
                "limit": 2,
                "offset": 2,
            },
        )
        assert filtered_next.status_code == 200, filtered_next.text
        assert filtered_next.json()["total"] == 3
        assert len(filtered_next.json()["items"]) == 1

        # Sprint 20R: a date before the events excludes all events.
        before_events = TestClient(app).get(
            history_url,
            params={"to_date": "2000-01-01", "limit": 1},
        )
        assert before_events.status_code == 200, before_events.text
        assert before_events.json()["total"] == 0
        assert before_events.json()["has_more"] is False

        # A date after the events also excludes all events.
        after_events = TestClient(app).get(
            history_url,
            params={"from_date": "9999-12-31"},
        )
        assert after_events.status_code == 200, after_events.text
        assert after_events.json()["total"] == 0
        assert after_events.json()["items"] == []

        no_match = TestClient(app).get(
            history_url,
            params={"to_date": "2000-01-01"},
        )
        assert no_match.status_code == 200, no_match.text
        assert no_match.json()["total"] == 0
        assert no_match.json()["items"] == []

        for params in [
            {"from_date": "not-a-date"},
            {"to_date": "2026-99-99"},
            {"from_date": "2026-12-20", "to_date": "2026-12-19"},
        ]:
            invalid_date = TestClient(app).get(
                history_url, params=params
            )
            assert invalid_date.status_code == 422, invalid_date.text

        # Sprint 20N: malformed audit-history identifiers return 404.
        malformed_history_urls = [
            (
                f"/v1/postgres-pilot/cases/{case_id}/assessments/"
                f"{assessment_id}/reviews/not-a-uuid/history"
            ),
            (
                f"/v1/postgres-pilot/cases/{case_id}/assessments/"
                f"not-a-uuid/reviews/{review_id}/history"
            ),
            (
                f"/v1/postgres-pilot/cases/not-a-uuid/assessments/"
                f"{assessment_id}/reviews/{review_id}/history"
            ),
        ]

        for malformed_url in malformed_history_urls:
            malformed_response = TestClient(app).get(malformed_url)
            assert malformed_response.status_code == 404, (
                malformed_response.text
            )

        # Sprint 20N: mismatched review resources return 404.
        from uuid import uuid4

        unrelated_assessment_id = str(uuid4())
        unrelated_review_id = str(uuid4())

        mismatched_history_urls = [
            (
                f"/v1/postgres-pilot/cases/{case_id}/assessments/"
                f"{unrelated_assessment_id}/reviews/{review_id}/history"
            ),
            (
                f"/v1/postgres-pilot/cases/{case_id}/assessments/"
                f"{assessment_id}/reviews/{unrelated_review_id}/history"
            ),
        ]

        for mismatched_url in mismatched_history_urls:
            mismatched_response = TestClient(app).get(mismatched_url)
            assert mismatched_response.status_code == 404, (
                mismatched_response.text
            )

        # Sprint 20N: viewer role cannot access review audit history.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "viewer",
            "tenant_id": tenant_id,
        }

        viewer_history = TestClient(app).get(history_url)
        assert viewer_history.status_code == 403, viewer_history.text

        # Sprint 20S: viewers cannot export audit history.
        viewer_export = TestClient(app).get(history_url + "/export")
        assert viewer_export.status_code == 403, viewer_export.text

        # Sprint 20P: pagination cannot bypass viewer-role restrictions.
        for params in ({'limit': 100, 'offset': 0},
                       {'limit': 100, 'offset': 10000}):
            response = TestClient(app).get(
                history_url,
                params=params,
            )
            assert response.status_code == 403, response.text

        # Restore authorized reviewer identity for subsequent tests.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        # Sprint 20A: approved reviews must leave the pending queue.
        approved_queue_response = TestClient(app).get(
            "/v1/postgres-pilot/reviews/queue"
        )

        assert approved_queue_response.status_code == 200, (
            approved_queue_response.text
        )

        approved_queue = approved_queue_response.json()
        assert approved_queue["total"] == 0
        summary = TestClient(app).get(
            "/v1/postgres-pilot/reviews/summary"
        )
        assert summary.status_code == 200, summary.text
        assert summary.json() == {'total': 0, 'draft': 0, 'in_review': 0}

        assert approved_queue["items"] == []

        final_state = run_admin_sql(f"""
            SELECT status, version, reviewer_id, reviewer_notes,
                   reviewed_at IS NOT NULL
            FROM tenant_app.assessment_reviews
            WHERE tenant_id = '{tenant_id}'
              AND id = '{review_id}';
        """)

        assert final_state == (
            "approved|3|fictional-reviewer-001|"
            "Fictional approval verified|t"
        )

        final_events = run_admin_sql(f"""
            SELECT COALESCE(from_status, 'NULL'), to_status
            FROM tenant_app.assessment_review_events
            WHERE tenant_id = '{tenant_id}'
              AND review_id = '{review_id}'
            ORDER BY created_at;
        """)

        assert final_events.splitlines() == [
            "NULL|draft",
            "draft|in_review",
            "in_review|approved",
        ]

        # Sprint 19A: retrieve the approved review through HTTP.
        review_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews"
        )

        assert review_list.status_code == 200, review_list.text

        items = review_list.json()["items"]
        assert len(items) == 1

        listed = items[0]
        assert listed["id"] == review_id
        assert listed["case_id"] == case_id
        assert listed["assessment_id"] == assessment_id
        assert listed["status"] == "approved"
        assert listed["version"] == 3
        assert listed["reviewer_id"] == "fictional-reviewer-001"
        assert listed["reviewer_notes"] == "Fictional approval verified"
        assert listed["reviewed_at"] is not None
        assert listed["created_at"]
        assert listed["updated_at"]
        assert "explanation" not in listed

        # Reject a stale update after the review reaches version 3.
        stale = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "rejected",
                "expected_version": 2,
                "reviewer_notes": "Fictional stale request",
            },
        )

        assert stale.status_code == 409, stale.text

        unchanged_state = run_admin_sql(f"""
            SELECT status, version, reviewer_notes
            FROM tenant_app.assessment_reviews
            WHERE tenant_id = '{tenant_id}'
              AND id = '{review_id}';
        """)

        assert unchanged_state == (
            "approved|3|Fictional approval verified"
        )

        unchanged_event_count = run_admin_sql(f"""
            SELECT COUNT(*)
            FROM tenant_app.assessment_review_events
            WHERE tenant_id = '{tenant_id}'
              AND review_id = '{review_id}';
        """)

        assert unchanged_event_count == "3"

        # Sprint 20L: a terminal review cannot transition backwards.
        invalid_transition = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "in_review",
                "expected_version": 3,
                "reviewer_notes": "Fictional invalid transition",
            },
        )

        assert invalid_transition.status_code == 409, invalid_transition.text

        invalid_state = run_admin_sql(f"""
            SELECT status, version, reviewer_notes
            FROM tenant_app.assessment_reviews
            WHERE tenant_id = '{tenant_id}'
              AND id = '{review_id}';
        """)

        assert invalid_state == (
            "approved|3|Fictional approval verified"
        )

        invalid_event_count = run_admin_sql(f"""
            SELECT COUNT(*)
            FROM tenant_app.assessment_review_events
            WHERE tenant_id = '{tenant_id}'
              AND review_id = '{review_id}';
        """)

        assert invalid_event_count == "3"

        # Sprint 19C: malformed assessment IDs must return 404.
        malformed_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            "not-a-valid-uuid/reviews"
        )

        assert malformed_list.status_code == 404, malformed_list.text

        # Sprint 19B: an unrelated assessment ID must return 404.
        from uuid import uuid4

        mismatched_assessment_id = str(uuid4())

        mismatched_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{mismatched_assessment_id}/reviews"
        )

        assert mismatched_list.status_code == 404, mismatched_list.text

        # Sprint 19C: an assessment cannot be listed under another case.
        unrelated_case_id = str(uuid4())

        wrong_case_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{unrelated_case_id}/assessments/"
            f"{assessment_id}/reviews"
        )

        assert wrong_case_list.status_code == 404, wrong_case_list.text

        # Sprint 19B: a same-tenant non-owner cannot list reviews.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-non-owner-reviewer",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        non_owner_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews"
        )

        assert non_owner_list.status_code == 404, non_owner_list.text

        # Sprint 20M: same-tenant non-owners cannot read audit history.
        non_owner_history = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/history"
        )
        assert non_owner_history.status_code == 404, (
            non_owner_history.text
        )

        # Sprint 20S: non-owner reviewers cannot export audit history.
        non_owner_export = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/history/export"
        )
        assert non_owner_export.status_code == 404, non_owner_export.text

        # Sprint 20P: pagination cannot bypass case ownership.
        for params in ({'limit': 100, 'offset': 0},
                       {'limit': 100, 'offset': 10000}):
            response = TestClient(app).get(
                f'/v1/postgres-pilot/cases/{case_id}/assessments/'
                f'{assessment_id}/reviews/{review_id}/history',
                params=params,
            )
            assert response.status_code == 404, response.text

        # A reviewer from another tenant cannot access this review.
        from uuid import uuid4

        other_tenant_id = str(uuid4())

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-other-tenant-reviewer",
            "role": "reviewer",
            "tenant_id": other_tenant_id,
        }

        cross_tenant = TestClient(app).post(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/transition",
            json={
                "status": "rejected",
                "expected_version": 3,
            },
        )

        assert cross_tenant.status_code == 404, cross_tenant.text

        # Sprint 20M: cross-tenant audit history must be denied.
        cross_tenant_history = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/history"
        )
        assert cross_tenant_history.status_code == 404, (
            cross_tenant_history.text
        )

        # Sprint 20S: cross-tenant CSV export must be denied.
        cross_tenant_export = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews/{review_id}/history/export"
        )
        assert cross_tenant_export.status_code == 404, (
            cross_tenant_export.text
        )

        # Sprint 20P: pagination cannot bypass tenant isolation.
        for params in ({'limit': 100, 'offset': 0},
                       {'limit': 100, 'offset': 10000}):
            response = TestClient(app).get(
                f'/v1/postgres-pilot/cases/{case_id}/assessments/'
                f'{assessment_id}/reviews/{review_id}/history',
                params=params,
            )
            assert response.status_code == 404, response.text

        # Sprint 19A: cross-tenant review listing must be denied.
        cross_tenant_list = TestClient(app).get(
            f"/v1/postgres-pilot/cases/{case_id}/assessments/"
            f"{assessment_id}/reviews"
        )

        assert cross_tenant_list.status_code == 404, cross_tenant_list.text

        isolated_state = run_admin_sql(f"""
            SELECT status, version
            FROM tenant_app.assessment_reviews
            WHERE tenant_id = '{tenant_id}'
              AND id = '{review_id}';
        """)

        assert isolated_state == "approved|3"

        isolated_event_count = run_admin_sql(f"""
            SELECT COUNT(*)
            FROM tenant_app.assessment_review_events
            WHERE tenant_id = '{tenant_id}'
              AND review_id = '{review_id}';
        """)

        assert isolated_event_count == "3"

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        if tenant_id is not None:
            cleanup_review_fixture(tenant_id)

        cached_adapter = workspace.adapter
        if hasattr(cached_adapter, "cache_clear"):
            cached = cached_adapter.cache_info()
            if cached.currsize:
                cached_adapter().pool.close()
            cached_adapter.cache_clear()


@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_live_http_dashboard_multiple_reviews():
    """Verify dashboard counts and pagination across fictional reviews."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity
    from app import postgres_workspace as workspace

    tenant_id = None
    previous = app.dependency_overrides.get(require_identity)

    try:
        tenant_id, case_id, assessment_id, review_id = (
            create_review_fixture()
        )

        additional = create_additional_review_fixtures(
            tenant_id, case_id, count=3
        )

        expected_ids = {review_id}
        expected_ids.update(item[1] for item in additional)

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-001",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        client = TestClient(app)

        dashboard = client.get(
            "/v1/postgres-pilot/reviews/dashboard?limit=2&offset=0"
        )

        assert dashboard.status_code == 200, dashboard.text
        data = dashboard.json()

        assert data["summary"] == {
            "total": 4,
            "draft": 4,
            "in_review": 0,
        }

        assert data["queue"]["total"] == 4
        assert data["queue"]["limit"] == 2
        assert data["queue"]["offset"] == 0
        assert len(data["queue"]["items"]) == 2

        second_page = client.get(
            "/v1/postgres-pilot/reviews/dashboard?limit=2&offset=2"
        )

        assert second_page.status_code == 200, second_page.text

        second = second_page.json()
        assert second["summary"] == data["summary"]
        assert second["queue"]["total"] == 4
        assert len(second["queue"]["items"]) == 2

        observed_ids = {
            item["id"]
            for item in (
                data["queue"]["items"] + second["queue"]["items"]
            )
        }

        assert observed_ids == expected_ids

        # Sprint 20H: transition two reviews through the real API.
        in_review_assessment, in_review_id = additional[0]
        approved_assessment, approved_id = additional[1]

        def transition(assessment, review, status, version):
            return client.post(
                f"/v1/postgres-pilot/cases/{case_id}/assessments/"
                f"{assessment}/reviews/{review}/transition",
                json={
                    "status": status,
                    "expected_version": version,
                },
            )

        started = transition(
            in_review_assessment, in_review_id, "in_review", 1
        )
        assert started.status_code == 200, started.text

        approval_started = transition(
            approved_assessment, approved_id, "in_review", 1
        )
        assert approval_started.status_code == 200, approval_started.text

        approved = transition(
            approved_assessment, approved_id, "approved", 2
        )
        assert approved.status_code == 200, approved.text

        mixed = client.get("/v1/postgres-pilot/reviews/dashboard")
        assert mixed.status_code == 200, mixed.text

        mixed_data = mixed.json()
        assert mixed_data["summary"] == {
            "total": 3,
            "draft": 2,
            "in_review": 1,
        }

        assert mixed_data["queue"]["total"] == 3

        pending_items = mixed_data["queue"]["items"]
        pending_ids = {item["id"] for item in pending_items}

        assert pending_ids == expected_ids - {approved_id}
        assert approved_id not in pending_ids

        statuses = {item["id"]: item["status"] for item in pending_items}
        assert statuses[in_review_id] == "in_review"
        assert sum(status == "draft" for status in statuses.values()) == 2

        # Sprint 20H: pagination boundaries after status transitions.
        first_page = client.get(
            "/v1/postgres-pilot/reviews/dashboard?limit=2&offset=0"
        )
        last_page = client.get(
            "/v1/postgres-pilot/reviews/dashboard?limit=2&offset=2"
        )
        beyond_end = client.get(
            "/v1/postgres-pilot/reviews/dashboard?limit=2&offset=10"
        )

        for response in (first_page, last_page, beyond_end):
            assert response.status_code == 200, response.text
            assert response.json()["summary"] == mixed_data["summary"]
            assert response.json()["queue"]["total"] == 3

        first_items = first_page.json()["queue"]["items"]
        last_items = last_page.json()["queue"]["items"]

        assert len(first_items) == 2
        assert len(last_items) == 1
        assert beyond_end.json()["queue"]["items"] == []

        paginated_ids = {
            item["id"] for item in first_items + last_items
        }
        assert paginated_ids == pending_ids

        # Sprint 20H: non-owner reviewers cannot see these reviews.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-non-owner-reviewer",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        non_owner = client.get("/v1/postgres-pilot/reviews/dashboard")
        assert non_owner.status_code == 200, non_owner.text
        assert non_owner.json()["summary"] == {
            "total": 0,
            "draft": 0,
            "in_review": 0,
        }
        assert non_owner.json()["queue"]["total"] == 0
        assert non_owner.json()["queue"]["items"] == []

        # A reviewer from another tenant must see no records.
        from uuid import uuid4

        other_tenant_id = str(uuid4())
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-other-tenant-reviewer",
            "role": "reviewer",
            "tenant_id": other_tenant_id,
        }

        other_tenant = client.get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert other_tenant.status_code == 200, other_tenant.text
        assert other_tenant.json()["summary"] == {
            "total": 0,
            "draft": 0,
            "in_review": 0,
        }
        assert other_tenant.json()["queue"]["total"] == 0
        assert other_tenant.json()["queue"]["items"] == []

        # An administrator within the original tenant sees its queue.
        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-admin-001",
            "role": "admin",
            "tenant_id": tenant_id,
        }

        admin_dashboard = client.get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert admin_dashboard.status_code == 200, admin_dashboard.text
        assert admin_dashboard.json()["summary"] == mixed_data["summary"]
        assert admin_dashboard.json()["queue"]["total"] == 3
        assert {
            item["id"]
            for item in admin_dashboard.json()["queue"]["items"]
        } == pending_ids

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        if tenant_id is not None:
            cleanup_review_fixture(tenant_id)

        cached_adapter = workspace.adapter
        if hasattr(cached_adapter, "cache_clear"):
            cached = cached_adapter.cache_info()
            if cached.currsize:
                cached_adapter().pool.close()
            cached_adapter.cache_clear()


@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_live_http_dashboard_multi_case_ownership():
    """Verify reviewer ownership across multiple fictional cases."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity
    from app import postgres_workspace as workspace

    tenant_id = None
    previous = app.dependency_overrides.get(require_identity)

    try:
        tenant_id, case_id, assessment_id, review_id = (
            create_review_fixture()
        )
        additional = create_multi_case_review_fixtures(tenant_id)

        records = [
            {
                "case_id": case_id,
                "review_id": review_id,
                "owner_id": "fictional-reviewer-001",
            },
            *additional,
        ]

        client = TestClient(app)

        for reviewer_id, expected_count in (
            ("fictional-reviewer-001", 2),
            ("fictional-reviewer-002", 1),
        ):
            app.dependency_overrides[require_identity] = (
                lambda reviewer_id=reviewer_id: {
                    "id": reviewer_id,
                    "role": "reviewer",
                    "tenant_id": tenant_id,
                }
            )

            response = client.get(
                "/v1/postgres-pilot/reviews/dashboard"
            )
            assert response.status_code == 200, response.text

            data = response.json()
            assert data["summary"] == {
                "total": expected_count,
                "draft": expected_count,
                "in_review": 0,
            }
            assert data["queue"]["total"] == expected_count

            expected_ids = {
                record["review_id"]
                for record in records
                if record["owner_id"] == reviewer_id
            }
            actual_ids = {
                item["id"]
                for item in data["queue"]["items"]
            }
            assert actual_ids == expected_ids

            # Pagination must operate only on authorized reviews.
            paginated_ids = set()

            for offset in range(expected_count + 2):
                page = client.get(
                    "/v1/postgres-pilot/reviews/dashboard",
                    params={"limit": 1, "offset": offset},
                )
                assert page.status_code == 200, page.text

                page_data = page.json()
                assert page_data["summary"]["total"] == expected_count
                assert page_data["queue"]["total"] == expected_count

                items = page_data["queue"]["items"]

                if offset < expected_count:
                    assert len(items) == 1
                    paginated_ids.add(items[0]["id"])
                    assert items[0]["id"] in expected_ids
                else:
                    assert items == []

            assert paginated_ids == expected_ids

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-admin-001",
            "role": "admin",
            "tenant_id": tenant_id,
        }

        admin_response = client.get(
            "/v1/postgres-pilot/reviews/dashboard"
        )
        assert admin_response.status_code == 200, admin_response.text

        admin_data = admin_response.json()
        assert admin_data["summary"] == {
            "total": 3,
            "draft": 3,
            "in_review": 0,
        }
        assert admin_data["queue"]["total"] == 3
        assert {
            item["id"]
            for item in admin_data["queue"]["items"]
        } == {record["review_id"] for record in records}

        # Transition Reviewer 002's review using the real HTTP API.
        reviewer_002 = next(
            record for record in records
            if record["owner_id"] == "fictional-reviewer-002"
        )

        app.dependency_overrides[require_identity] = lambda: {
            "id": "fictional-reviewer-002",
            "role": "reviewer",
            "tenant_id": tenant_id,
        }

        transition = client.post(
            f"/v1/postgres-pilot/cases/{reviewer_002['case_id']}"
            f"/assessments/{reviewer_002['assessment_id']}"
            f"/reviews/{reviewer_002['review_id']}/transition",
            json={"status": "in_review", "expected_version": 1},
        )
        assert transition.status_code == 200, transition.text

        for reviewer_id, expected_summary in (
            (
                "fictional-reviewer-001",
                {"total": 2, "draft": 2, "in_review": 0},
            ),
            (
                "fictional-reviewer-002",
                {"total": 1, "draft": 0, "in_review": 1},
            ),
            (
                "fictional-admin-001",
                {"total": 3, "draft": 2, "in_review": 1},
            ),
        ):
            role = "admin" if reviewer_id == "fictional-admin-001" else "reviewer"

            app.dependency_overrides[require_identity] = (
                lambda reviewer_id=reviewer_id, role=role: {
                    "id": reviewer_id,
                    "role": role,
                    "tenant_id": tenant_id,
                }
            )

            for status in ("draft", "in_review"):
                response = client.get(
                    "/v1/postgres-pilot/reviews/dashboard",
                    params={"status": status},
                )
                assert response.status_code == 200, response.text

                data = response.json()
                assert data["summary"] == expected_summary
                assert data["queue"]["total"] == expected_summary[status]
                assert len(data["queue"]["items"]) == expected_summary[status]
                assert all(
                    item["status"] == status
                    for item in data["queue"]["items"]
                )

        # A different tenant must not see any of these reviews.
        from uuid import uuid4

        other_tenant_id = str(uuid4())

        for role in ("reviewer", "admin"):
            app.dependency_overrides[require_identity] = (
                lambda role=role: {
                    "id": "fictional-other-tenant-user",
                    "role": role,
                    "tenant_id": other_tenant_id,
                }
            )

            for params in (
                {},
                {"status": "draft"},
                {"status": "in_review"},
                {"limit": 1, "offset": 1},
            ):
                response = client.get(
                    "/v1/postgres-pilot/reviews/dashboard",
                    params=params,
                )
                assert response.status_code == 200, response.text

                data = response.json()
                assert data["summary"] == {
                    "total": 0,
                    "draft": 0,
                    "in_review": 0,
                }
                assert data["queue"]["total"] == 0
                assert data["queue"]["items"] == []

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        if tenant_id is not None:
            cleanup_review_fixture(tenant_id)

        cached_adapter = workspace.adapter
        if hasattr(cached_adapter, "cache_clear"):
            cached = cached_adapter.cache_info()
            if cached.currsize:
                cached_adapter().pool.close()
            cached_adapter.cache_clear()


@pytest.mark.skipif(
    os.getenv("IMMIGRATION_PG_LIVE_TESTS") != "1",
    reason="Live PostgreSQL integration tests are opt-in",
)
def test_live_http_dashboard_two_populated_tenants():
    """Verify dashboard isolation between two populated tenants."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity
    from app import postgres_workspace as workspace

    fixtures = []
    previous = app.dependency_overrides.get(require_identity)

    try:
        fixtures = create_two_tenant_review_fixtures()
        client = TestClient(app)

        for fixture in fixtures:
            for role in ("reviewer", "admin"):
                app.dependency_overrides[require_identity] = (
                    lambda fixture=fixture, role=role: {
                        "id": (
                            "fictional-reviewer-001"
                            if role == "reviewer"
                            else "fictional-admin-001"
                        ),
                        "role": role,
                        "tenant_id": fixture["tenant_id"],
                    }
                )

                response = client.get(
                    "/v1/postgres-pilot/reviews/dashboard"
                )
                assert response.status_code == 200, response.text

                data = response.json()

                assert data["summary"] == {
                    "total": 1,
                    "draft": 1,
                    "in_review": 0,
                }

                assert data["queue"]["total"] == 1
                assert len(data["queue"]["items"]) == 1

                item = data["queue"]["items"][0]

                assert item["id"] == fixture["review_id"]
                assert item["case_id"] == fixture["case_id"]
                assert item["assessment_id"] == fixture["assessment_id"]

                other = next(
                    candidate for candidate in fixtures
                    if candidate["tenant_id"] != fixture["tenant_id"]
                )
                assert item["id"] != other["review_id"]

                # Standalone summary must include only this tenant.
                summary_response = client.get(
                    "/v1/postgres-pilot/reviews/summary"
                )
                assert summary_response.status_code == 200, (
                    summary_response.text
                )
                assert summary_response.json() == {
                    "total": 1,
                    "draft": 1,
                    "in_review": 0,
                }

                # Standalone queue must not expose the other tenant.
                for params, expected_total, expected_items in (
                    ({}, 1, 1),
                    ({"status": "draft"}, 1, 1),
                    ({"status": "in_review"}, 0, 0),
                    ({"limit": 1, "offset": 1}, 1, 0),
                ):
                    queue_response = client.get(
                        "/v1/postgres-pilot/reviews/queue",
                        params=params,
                    )
                    assert queue_response.status_code == 200, (
                        queue_response.text
                    )

                    queue = queue_response.json()
                    assert queue["total"] == expected_total
                    assert len(queue["items"]) == expected_items
                    assert all(
                        review["id"] == fixture["review_id"]
                        for review in queue["items"]
                    )

                # Own-tenant direct review listing must succeed.
                own_url = (
                    f"/v1/postgres-pilot/cases/{fixture['case_id']}"
                    f"/assessments/{fixture['assessment_id']}/reviews"
                )
                own_response = client.get(own_url)
                assert own_response.status_code == 200, own_response.text
                assert {
                    review["id"]
                    for review in own_response.json()["items"]
                } == {fixture["review_id"]}

                # Cross-tenant direct review listing must be denied.
                other_url = (
                    f"/v1/postgres-pilot/cases/{other['case_id']}"
                    f"/assessments/{other['assessment_id']}/reviews"
                )
                other_response = client.get(other_url)
                assert other_response.status_code == 404, (
                    other_response.text
                )

                # Cross-tenant status transitions must also be denied.
                transition_response = client.post(
                    other_url
                    + f"/{other['review_id']}/transition",
                    json={
                        "status": "in_review",
                        "expected_version": 1,
                    },
                )
                assert transition_response.status_code == 404, (
                    transition_response.text
                )

                # A denied transition must not mutate the target review.
                review_state = run_admin_sql(f"""
                    SELECT status, version
                    FROM tenant_app.assessment_reviews
                    WHERE tenant_id = '{other["tenant_id"]}'
                      AND id = '{other["review_id"]}';
                """)
                assert review_state == "draft|1"

                # Nor may it create unauthorized audit events.
                review_events = run_admin_sql(f"""
                    SELECT COALESCE(from_status, 'NULL'), to_status
                    FROM tenant_app.assessment_review_events
                    WHERE tenant_id = '{other["tenant_id"]}'
                      AND review_id = '{other["review_id"]}'
                    ORDER BY created_at;
                """)
                assert review_events.splitlines() == ["NULL|draft"]

    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous

        for fixture in fixtures:
            cleanup_review_fixture(fixture["tenant_id"])

        cached_adapter = workspace.adapter
        if hasattr(cached_adapter, "cache_clear"):
            cached = cached_adapter.cache_info()
            if cached.currsize:
                cached_adapter().pool.close()
            cached_adapter.cache_clear()
